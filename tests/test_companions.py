import pytest

from chargen import companions as cp
from tests.test_xp import conn, make_char  # noqa: F401


class F(dict):
    def get(self, k, d=None):
        return super().get(k, d)


# Weak mortal: two attributes at 2, rest 1; three skills at 2, five at 1
def weak(**extra):
    f = {"attr_strength": 2, "attr_dexterity": 2, "attr_stamina": 1, "attr_charisma": 1, "attr_manipulation": 1, "attr_composure": 1,
         "attr_intelligence": 1, "attr_wits": 1, "attr_resolve": 1,
         "skill_brawl": 2, "skill_athletics": 2, "skill_stealth": 2, "skill_awareness": 1, "skill_larceny": 1, "skill_streetwise": 1,
         "skill_survival": 1, "skill_drive": 1}
    return F({"name": "Joe", "kind": "retainer", "dots": "1", **f, **extra})


def char(conn, bgs):
    return make_char(conn, sheet={"backgrounds": bgs})


def test_retainer_entries_are_separate_people(conn):
    ch = char(conn, [])
    with pytest.raises(ValueError, match="free"):
        cp.save(conn, ch, weak())
    ch = char(conn, [{"name": "Retainer", "dots": 1}, {"name": "Retainer", "dots": 2}])
    cp.save(conn, ch, weak())
    assert cp.allowance(conn, ch)["retainer"] == {"have": [2, 1], "free": [2]}
    with pytest.raises(ValueError, match="free"):
        cp.save(conn, ch, weak(name="Two"))            # the other entry is ●●, not ●
    assert cp.to_build(conn, ch) == ["Retainer ●● — not built yet"]


def test_retainer_validated_against_template(conn):
    ch = char(conn, [{"name": "Retainer", "dots": 1}])
    with pytest.raises(ValueError):
        cp.save(conn, ch, weak(skill_brawl=5))


def test_mawla_sheet_starts_a_draft_character(conn):
    ch = char(conn, [{"name": "Mawla", "dots": 2}])
    sid = cp.start_mawla(conn, ch, "ancilla")
    sheet = conn.execute("SELECT * FROM characters WHERE id=?", (sid,)).fetchone()
    assert sheet["mawla_of_character_id"] == ch["id"] and sheet["is_draft"] == 1 and sheet["character_tier"] == "ancilla"
    from chargen.db import list_player_characters, count_active_player_characters
    assert sid not in [c["id"] for c in list_player_characters(conn, "u1")]
    assert sid in [c["id"] for c in list_player_characters(conn, "u1", include_mawla=True)]
    assert cp.allowance(conn, ch)["mawla"]["free"] == []
    assert any("finish it" in t for t in cp.to_build(conn, ch))
    with pytest.raises(ValueError, match="free"):
        cp.start_mawla(conn, ch, "ancilla")


def test_mawlai_group_needs_one_sheet_per_dot(conn):
    ch = char(conn, [{"name": "Mawla", "dots": 3}])                      # a group of Ancilla = 3 sheets
    ids = [cp.start_mawla(conn, ch, "ancilla", "Coven") for _ in range(3)]
    assert len(set(ids)) == 3
    with pytest.raises(ValueError, match="all 3"):
        cp.start_mawla(conn, ch, "ancilla", "Coven")
    with pytest.raises(ValueError, match="have to match|has to match|match"):
        cp.start_mawla(conn, ch, "neonate", "Coven")
    conn.execute("UPDATE chronicle_settings SET mawlai_group_size=2")
    assert cp.group_size(conn, 3) == 2
    conn.execute("UPDATE chronicle_settings SET mawlai_group_size=0")


def test_elder_not_yet_and_group_dots(conn):
    ch = char(conn, [{"name": "Mawla", "dots": 3}])
    with pytest.raises(ValueError, match="coming soon"):
        cp.start_mawla(conn, ch, "elder")
    assert cp.mawla_dots("neonate", True) == 2 and cp.mawla_dots("ancilla", True) == 3


def test_blanking_a_person_blanks_all_of_them(conn):
    from chargen import blanking
    ch = char(conn, [{"name": "Mawla", "dots": 3}, {"name": "Resources", "dots": 2}])
    for _ in range(3):
        cp.start_mawla(conn, ch, "ancilla", "Coven")
    ids = [c["id"] for c in cp.list_for(conn, ch["id"], "mawla")]
    assert [r["name"] for r in blanking.character_backgrounds(conn, ch)] == ["Resources"]
    cp.blank(conn, ids[0])
    assert all(cp.get(conn, i)["blanked"] for i in ids)
    blanking.restore(conn, "staff", character_id=ch["id"])
    assert not any(cp.get(conn, i)["blanked"] for i in ids)


def test_removing_unsubmitted_mawla_deletes_its_draft(conn):
    ch = char(conn, [{"name": "Mawla", "dots": 1}])
    sid = cp.start_mawla(conn, ch, "neonate")
    cid = cp.list_for(conn, ch["id"])[0]["id"]
    cp.delete(conn, cid)
    assert conn.execute("SELECT 1 FROM characters WHERE id=?", (sid,)).fetchone() is None


def test_one_famulus_and_homebrew_toggle(conn):
    ch = make_char(conn, sheet={"disc_animalism": 1}, clan="gangrel")
    names = {a["name"] for a in cp.catalog(conn, player=True)}
    assert {"Wolf", "Rat", "Bear", "Guard Dog", "Horse", "Bird of Prey", "Bat (Large)"} <= names
    wolf = next(a for a in cp.catalog(conn) if a["name"] == "Wolf")
    cp.bond(conn, ch, wolf["id"], "Fenris")
    with pytest.raises(ValueError, match="only have one"):
        cp.bond(conn, ch, wolf["id"], "Second")
    hb = cp.save_animal(conn, F(name="Raven Swarm", physical="2"), "staff")
    assert "Raven Swarm" not in {a["name"] for a in cp.catalog(conn, player=True)}
    conn.execute("UPDATE chronicle_settings SET homebrew_animals_enabled=1")
    assert "Raven Swarm" in {a["name"] for a in cp.catalog(conn, player=True)}
    assert cp.delete_animal(conn, hb) and not cp.delete_animal(conn, wolf["id"])


def test_bond_needs_animalism(conn):
    ch = make_char(conn)
    with pytest.raises(ValueError, match="Animalism"):
        cp.bond(conn, ch, 1, "x")


def test_pages_render(client_factory):
    assert client_factory("staff").get("/staff/familiars").status_code == 200


def test_player_pages_and_post(client_factory):
    from chargen.db import create_character, get_db, update_character, upsert_player
    from tests.conftest import csrf
    with get_db() as conn:
        upsert_player(conn, "111111111111111111", "dev")
        ch = create_character(conn, discord_id="111111111111111111", name="Pages", clan="gangrel", character_type="kindred",
                              sheet_json={"disc_animalism": 1, "backgrounds": [{"name": "Retainer", "dots": 1}]})
        update_character(conn, ch["id"], is_approved=1, status="active")
    c = client_factory("player")
    for path in (f"/characters/{ch['id']}/companions", f"/characters/{ch['id']}/familiars", f"/characters/{ch['id']}"):
        r = c.get(path)
        assert r.status_code == 200, path
    tok = csrf(c)
    r = c.post(f"/characters/{ch['id']}/companions", data={"_csrf": tok, "kind": "retainer", "name": "Bad", "dots": "1"})
    assert r.status_code == 200 and "Attributes must be" in r.text
    r = c.post(f"/characters/{ch['id']}/familiars/bond", data={"_csrf": tok, "familiar_id": "1", "name": "Fido"}, follow_redirects=False)
    assert r.status_code == 303
    assert "Fido" in c.get(f"/characters/{ch['id']}/familiars").text


def test_staff_group_size_setting(client_factory):
    from chargen.db import get_db, get_settings
    from tests.conftest import csrf
    c = client_factory("staff")
    r = c.post("/staff/familiars/mawlai", data={"_csrf": csrf(c), "mawlai_group_size": "4"}, follow_redirects=False)
    assert r.status_code == 303
    with get_db() as conn:
        assert get_settings(conn)["mawlai_group_size"] == 4
        conn.execute("UPDATE chronicle_settings SET mawlai_group_size=0")


def test_mawla_sheet_through_the_wizard(client_factory):
    from chargen.db import create_character, get_character, get_db, update_character, upsert_player
    from tests.conftest import csrf
    with get_db() as conn:
        upsert_player(conn, "111111111111111111", "dev")
        ch = create_character(conn, discord_id="111111111111111111", name="Owner", clan="brujah", character_type="kindred",
                              sheet_json={"backgrounds": [{"name": "Mawla", "dots": 2}]})
        update_character(conn, ch["id"], is_approved=1, status="active")
    c = client_factory("player")
    r = c.post(f"/characters/{ch['id']}/mawla/start", data={"_csrf": csrf(c), "tier": "ancilla"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].endswith("/resume-draft")
    sid = int(r.headers["location"].split("/")[2])
    assert c.get(r.headers["location"]).status_code == 200
    # the wizard may not turn it into a different tier or an In Memoriam sheet
    r = c.post("/characters/new", data={"_csrf": csrf(c), "autosave": "1", "draft_id": str(sid), "name": "Aunt", "clan": "brujah",
                                        "character_type": "ghoul", "character_tier": "fledgling", "ancilla_mode": "in_memoriam"})
    assert r.status_code == 200
    with get_db() as conn:
        m = get_character(conn, sid)
    assert (m["character_type"], m["character_tier"], m["ancilla_mode"], m["name"]) == ("kindred", "ancilla", "standard", "Aunt")
    assert "Aunt" in c.get(f"/characters/{ch['id']}/companions").text
    assert f'/characters/{m["id"]}/resume-draft' not in c.get("/characters").text  # not in the roster (it may appear under "Needs you")


def test_elder_mawla_warning_for_staff():
    from chargen.review_warnings import review_warnings
    w = review_warnings({"character_type": "kindred", "clan": "brujah"}, {"backgrounds": [{"name": "Mawla", "dots": 3}]}, {})
    assert any("Elder creation isn't built yet" in x["text"] for x in w)
    assert not any("Elder" in x["text"] for x in review_warnings({"clan": "brujah"}, {"backgrounds": [{"name": "Mawla", "dots": 2}]}, {}))


def test_staff_approves_a_mawla_sheet(client_factory):
    from chargen.db import create_character, get_character, get_db, update_character, upsert_player
    from tests.conftest import csrf
    with get_db() as conn:
        upsert_player(conn, "111111111111111111", "dev")
        owner = create_character(conn, discord_id="111111111111111111", name="Owner2", clan="brujah", character_type="kindred",
                                 sheet_json={"backgrounds": [{"name": "Mawla", "dots": 1}]})
        update_character(conn, owner["id"], is_approved=1, status="active")
        sid = cp.start_mawla(conn, get_character(conn, owner["id"]), "neonate")
        update_character(conn, sid, name="Sam", clan="ventrue", is_draft=0)          # submitted for review
        ch = get_character(conn, owner["id"])
        assert any("waiting for staff" in t for t in cp.to_build(conn, ch))
    staff = client_factory("staff")
    assert staff.get("/staff/characters?queue=pending").status_code == 200
    assert staff.get(f"/staff/characters/{sid}").status_code == 200                  # review screen renders
    r = staff.post(f"/staff/characters/{sid}/approve", data={"_csrf": csrf(staff)}, follow_redirects=False)
    assert r.status_code == 303
    with get_db() as conn:
        assert get_character(conn, sid)["is_approved"] == 1
        assert cp.to_build(conn, get_character(conn, owner["id"])) == []
        assert cp.list_for(conn, owner["id"])[0]["state"] == "approved"
    owner_page = client_factory("player").get(f"/characters/{owner['id']}")
    assert "Sam" in owner_page.text
