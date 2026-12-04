import pytest

from tests.conftest import csrf


@pytest.fixture
def rules(client_factory):
    from chargen.db import get_db, upsert_settings
    def setm(**kw):
        with get_db() as conn:
            upsert_settings(conn, actor_id="t", **kw)
    yield setm
    setm(legacy_mode="off", legacy_amount=0, legacy_percent=0, legacy_nights=0, legacy_max=0, retirement_forced_days=None, xp_cap_enabled=0)


def _char(player="111111111111111111", xp_total=60, creation_xp=10):
    from chargen.db import get_db
    from tests.test_xp import make_char
    from chargen.db import get_character, upsert_player
    with get_db() as conn:
        upsert_player(conn, player, "TestPlayer")
        c = make_char(conn, approved=1, xp_total=xp_total)
        conn.execute("UPDATE characters SET discord_id=?, creation_xp=? WHERE id=?", (player, creation_xp, c["id"]))
        return get_character(conn, c["id"])


def test_modes_compute(client_factory, rules):
    from chargen import legacy
    from chargen.db import get_db, get_character
    c = _char()
    cases = [({"legacy_mode": "off"}, 0), ({"legacy_mode": "percent", "legacy_percent": 20}, 10),
             ({"legacy_mode": "percent", "legacy_percent": 20, "legacy_max": 4}, 4), ({"legacy_mode": "flat", "legacy_amount": 15}, 15),
             ({"legacy_mode": "flat_at_cap", "legacy_amount": 15, "xp_cap_amount": 300}, 0), ({"legacy_mode": "flat_at_cap", "legacy_amount": 15, "xp_cap_amount": 50}, 15),
             ({"legacy_mode": "flat_after_nights", "legacy_amount": 9, "legacy_nights": 2}, 0)]
    for kw, want in cases:
        rules(**{"legacy_max": 0, **kw})
        with get_db() as conn:
            assert legacy.compute(conn, get_character(conn, c["id"])) == want, kw
    rules(xp_cap_amount=350)


def test_retire_bonus_use_and_lock(client_factory, rules):
    from chargen import legacy
    from chargen.db import get_db, get_character, approve_character
    rules(legacy_mode="flat", legacy_amount=12)
    p, st = client_factory("player"), client_factory("staff")
    c = _char()
    r = p.post(f"/characters/{c['id']}/retire", data={"_csrf": csrf(p)}, follow_redirects=True)
    assert "is retired" in r.text and "12 XP" in r.text
    with get_db() as conn:
        ch = get_character(conn, c["id"]); assert ch["status"] == "retired"
        b = legacy.available_for(conn, "111111111111111111")[0]
        assert b["amount"] == 12 and b["source_name"] == ch["name"]
        # a retired character can't claim XP
        with pytest.raises(ValueError):
            legacy.active_xp_block(ch) and (_ for _ in ()).throw(ValueError("x"))
        # a new character reserves it
        new = _char()
        legacy.set_reservation(conn, "111111111111111111", new["id"], b["id"])
        assert legacy.for_character(conn, new["id"])["status"] == "reserved"
        with pytest.raises(ValueError):                       # can't come back while reserved
            legacy.reactivate(conn, get_character(conn, c["id"]), "s")
        approve_character(conn, new["id"], "s")
        assert legacy.for_character(conn, new["id"])["status"] == "used"
        with pytest.raises(ValueError):                       # nor once used
            legacy.reactivate(conn, get_character(conn, c["id"]), "s")


def test_unused_bonus_voided_on_reactivation_and_staff_adjust(client_factory, rules):
    from chargen import legacy
    from chargen.db import get_db, get_character
    rules(legacy_mode="flat", legacy_amount=8)
    st = client_factory("staff")
    c = _char()
    with get_db() as conn:
        b = legacy.end_career(conn, get_character(conn, c["id"]), "dead", "s")
        assert b and b["amount"] == 8                          # death pays the same as retirement
        legacy.staff_adjust(conn, b["id"], "s", 20, False, "generous")
        assert legacy.available_for(conn, c["discord_id"])[0]["amount"] == 20
        legacy.reactivate(conn, get_character(conn, c["id"]), "s")
        assert not [x for x in legacy.available_for(conn, c["discord_id"]) if x["source_character_id"] == c["id"]]
        assert get_character(conn, c["id"])["status"] == "active"


def test_forced_retirement_sweep(client_factory, rules):
    from chargen import legacy
    from chargen.db import get_db, get_character
    rules(retirement_forced_days=30, legacy_mode="flat", legacy_amount=5)
    c = _char()
    with get_db() as conn:
        conn.execute("UPDATE characters SET retirement_eligible_at='2000-01-01T00:00:00Z' WHERE id=?", (c["id"],))
        assert c["name"] in legacy.sweep_forced(conn)
        assert get_character(conn, c["id"])["status"] == "retired"
    rules(retirement_forced_days=None)
    d = _char()
    with get_db() as conn:
        conn.execute("UPDATE characters SET retirement_eligible_at='2000-01-01T00:00:00Z' WHERE id=?", (d["id"],))
        assert legacy.sweep_forced(conn) == []                  # never forced when the setting is blank


def test_wizard_offers_bonus_and_pool_includes_it(client_factory, rules):
    from chargen import legacy
    from chargen.db import get_db, get_character
    rules(legacy_mode="flat", legacy_amount=7)
    p = client_factory("player")
    c = _char()
    with get_db() as conn:
        legacy.end_career(conn, get_character(conn, c["id"]), "retired", "s")
    html = p.get("/characters/new").text
    assert "Retirement bonus" in html and '"amount": 7' in html.replace("&#34;", '"') or "amount&#34;: 7" in html or "&quot;amount&quot;: 7" in html


def test_pages_render_and_admin_saves(client_factory, rules):
    admin, p = client_factory("admin"), client_factory("player")
    html = admin.get("/staff/settings").text
    assert "Retirement bonus for the next character" in html
    r = admin.post("/staff/settings/retirement", data={"_csrf": csrf(admin), "legacy_mode": "flat", "legacy_amount": "9", "retirement_forced_days": "60"}, follow_redirects=True)
    assert "Retirement settings saved" in r.text
    assert client_factory("staff").post("/staff/settings/retirement", data={"_csrf": csrf(admin)}).status_code == 403
    c = _char()
    assert "Retire this character" in p.get(f"/characters/{c['id']}").text
    p.post(f"/characters/{c['id']}/retire", data={"_csrf": csrf(p)})
    page = p.get(f"/characters/{c['id']}").text
    assert "retirement bonus" in page and "Retire this character" not in page
    st = client_factory("staff")
    assert "Retirement bonus (available)" in st.get(f"/staff/characters/{c['id']}").text
    # staff status route honours the lock rules
    st.post(f"/staff/characters/{c['id']}/status", data={"_csrf": csrf(st), "status": "active"})
    from chargen.db import get_db, get_character
    with get_db() as conn:
        assert get_character(conn, c["id"])["status"] == "active"


def test_per_night_rule(client_factory, rules, monkeypatch):
    from chargen import legacy, nights
    from chargen.db import get_db, get_character
    c = _char()
    cases = [(3, 3), (30, 20), (40, 30)]   # 1/night, per-night part stops at 20, +10 milestone at 40 nights
    for n, want in cases:
        monkeypatch.setattr(nights, "nights_played", lambda conn, cid, n=n: n)
        rules(legacy_mode="per_night", legacy_per_night=1, legacy_night_cap=20, legacy_nights=40, legacy_amount=10, legacy_max=0)
        with get_db() as conn:
            assert legacy.compute(conn, get_character(conn, c["id"])) == want, n


def test_retiring_removes_the_character_from_their_coterie(client_factory):
    from chargen import coterie as co, legacy
    from chargen.db import create_character, get_character, get_db, update_character, upsert_player
    def mk(conn, name, owner):
        upsert_player(conn, owner, owner)
        ch = create_character(conn, discord_id=owner, name=name, clan="brujah", character_type="kindred", sheet_json={"backgrounds": [], "merits": [], "flaws": []})
        update_character(conn, ch["id"], is_approved=1, status="active")
        return get_character(conn, ch["id"])
    with get_db() as conn:
        a, b = mk(conn, "Leaver1", "rl1"), mk(conn, "Stayer1", "rl2")
        c = co.create(conn, a, "Leavers", "", "", True)
        co.respond_invite(conn, co.invite(conn, c["id"], b["id"], a["discord_id"]), b["discord_id"], True)
        legacy.end_career(conn, get_character(conn, a["id"]), "retired", a["discord_id"])
        assert not co.is_member(conn, c["id"], a["id"]) and co.is_leader(conn, c["id"], b["id"])
