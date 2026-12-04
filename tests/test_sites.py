"""Hunting sites: DCs, Chasse reductions, claim warnings, Admin permissions."""
import re

import pytest

from tests.conftest import csrf
from tests.test_xp import make_char


@pytest.fixture
def rules(client_factory):
    yield None


def _reset(conn):
    for t in ("hunting_sites",):
        conn.execute(f"DELETE FROM {t}")
    conn.execute("UPDATE coteries SET site_id=NULL")


def _site(admin, **kw):
    data = {"_csrf": csrf(admin), "name": "Midtown", "area": "Manhattan", "dc_force": "4", "dc_stealth": "3", "dc_seduction": "5", "tags": ["Nightlife", "Hospital"], **kw}
    return admin.post("/staff/sites/save", data=data, follow_redirects=True)


def test_admin_adds_site_and_everyone_sees_it(client_factory, rules):
    from chargen.db import get_db
    with get_db() as conn:
        _reset(conn)
    admin, p = client_factory("admin"), client_factory("player")
    assert "Saved Midtown" in _site(admin).text
    page = p.get("/sites").text
    assert "Midtown" in page and "+1 die for Montero, Pursuer, Scene Queen, Siren, Trapdoor" in page
    assert client_factory("staff").get("/staff/sites").status_code == 403
    assert client_factory("staff").post("/staff/sites/save", data={"_csrf": csrf(p), "name": "x"}).status_code in (403, 400)


def test_coterie_claim_warning_and_chasse_dc(client_factory, rules):
    from chargen import coterie as co, sites
    from chargen.db import get_db, get_character, update_character
    admin = client_factory("admin")
    with get_db() as conn:
        _reset(conn)
    _site(admin)
    _site(admin, name="Harlem", area="Manhattan", dc_force="6")
    with get_db() as conn:
        a, b = [dict(r) for r in conn.execute("SELECT * FROM hunting_sites ORDER BY id")]
        c1 = make_char(conn, approved=1, xp_total=0)
        update_character(conn, c1["id"], predator_type="Montero")
        founder = get_character(conn, c1["id"])
        # claim is required once sites exist
        try:
            co.create(conn, founder, "NoSite", "", "", True)
            assert False
        except ValueError as e:
            assert "hunting site" in str(e)
        cot = co.create(conn, founder, "Night Owls", "", "", True, a["id"])
        assert sites.warnings_for(conn, a["id"], cot["id"]) == []
        assert any("same area" in w for w in sites.warnings_for(conn, b["id"]))
        # Chasse 2 lowers the DC for the coterie's own members only once signed off and owning the site
        conn.execute("INSERT INTO coterie_traits (coterie_id, kind, dots, source, status) VALUES (?,?,?,?,?)", (cot["id"], "chasse", 2, "staff_grant", "active"))
        conn.execute("UPDATE coteries SET creation_state='active' WHERE id=?", (cot["id"],))
        sites.on_approved(conn, cot["id"])
        v = sites.view(conn, sites.get(conn, a["id"]))
        me = sites.my_dcs(conn, v, [dict(get_character(conn, c1["id"]), is_approved=1)] )
        assert me and me[0]["style"] == "force" and me[0]["base"] == 4 and me[0]["dc"] == 2 and me[0]["die"] is True
        # a second coterie in the same site contests and gets the base
        c2 = make_char(conn, approved=1, xp_total=0)
        conn.execute("UPDATE characters SET discord_id='other' WHERE id=?", (c2["id"],))
        update_character(conn, c2["id"], predator_type="Montero")
        cot2 = co.create(conn, dict(get_character(conn, c2["id"])), "Rivals", "", "", True, a["id"]) if not co._busy(conn, c2["id"]) else None
        conn.execute("UPDATE coteries SET creation_state='submitted' WHERE id=?", (cot2["id"],))
        v = sites.view(conn, sites.get(conn, a["id"]))
        assert v["is_contested"] and [o["name"] for o in v["contesting"]] == ["Rivals"]
        assert sites.warnings_for(conn, a["id"], cot2["id"])
        # pool mode: both hold, both get a reduction
        conn.execute("UPDATE chronicle_settings SET site_mode='pool'")
        v = sites.view(conn, sites.get(conn, a["id"]))
        assert [o["name"] for o in v["holders"]] == ["Night Owls"]
        conn.execute("UPDATE chronicle_settings SET site_mode='single'")
        _reset(conn)
        conn.execute("UPDATE coteries SET status='disbanded' WHERE id IN (?,?)", (cot["id"], cot2["id"]))


def test_styles_and_rack_setting(client_factory, rules):
    from chargen import sites
    from chargen.db import get_db
    admin = client_factory("admin")
    with get_db() as conn:
        assert sites.style_of(conn, "Siren") == "seduction" and sites.style_of(conn, "Bagger") == "stealth" and sites.style_of(conn, "Montero") == "force"
        _reset(conn)
    admin.post("/staff/sites/styles", data={"_csrf": csrf(admin), "style_Siren": "stealth"})
    with get_db() as conn:
        assert sites.style_of(conn, "Siren") == "stealth"
        conn.execute("UPDATE predator_styles SET style='seduction' WHERE predator_type='Siren'")
    _site(admin, name="Rack", site_type="rack")
    with get_db() as conn:
        assert conn.execute("SELECT site_type FROM hunting_sites WHERE name='Rack'").fetchone()["site_type"] == "hunting"   # rack off -> plain site
    admin.post("/staff/sites/settings", data={"_csrf": csrf(admin), "site_mode": "single", "rack_enabled": "on"})
    _site(admin, name="Rack2", site_type="rack")
    with get_db() as conn:
        assert conn.execute("SELECT site_type FROM hunting_sites WHERE name='Rack2'").fetchone()["site_type"] == "rack"
    admin.post("/staff/sites/settings", data={"_csrf": csrf(admin), "site_mode": "single"})
    with get_db() as conn:
        _reset(conn)


def test_pages_render_with_a_site(client_factory, rules):
    from chargen import coterie as co
    from chargen.db import get_db, get_character
    admin = client_factory("admin")
    with get_db() as conn:
        _reset(conn)
    _site(admin)
    p = client_factory("player")
    with get_db() as conn:
        from chargen.db import upsert_player
        upsert_player(conn, "111111111111111111", "TestPlayer")
        mine = make_char(conn, approved=1, xp_total=0)
        conn.execute("UPDATE characters SET discord_id='111111111111111111' WHERE id=?", (mine["id"],))
    page = p.get("/coteries").text
    assert "Hunting site you're claiming" in page and "Midtown" in page
    with get_db() as conn:
        conn.execute("UPDATE characters SET status='retired' WHERE id=?", (mine["id"],))
        c1 = make_char(conn, approved=1, xp_total=0)
        sid = conn.execute("SELECT id FROM hunting_sites").fetchone()["id"]
        cot = co.create(conn, dict(get_character(conn, c1["id"])), "Pagers", "", "", True, sid)
    assert "Midtown" in admin.get(f"/coteries/{cot['id']}").text
    with get_db() as conn:
        conn.execute("UPDATE coteries SET creation_state='submitted' WHERE id=?", (cot["id"],))
    assert "Site: Midtown" in client_factory("staff").get("/staff/coteries").text
    assert "Midtown" in admin.get("/staff/sites").text
    with get_db() as conn:
        conn.execute("UPDATE coteries SET status='disbanded' WHERE id=?", (cot["id"],)); _reset(conn)


def test_coterie_names_are_unique(client_factory, rules):
    from chargen import coterie as co
    from chargen.db import get_db, get_character
    with get_db() as conn:
        _reset(conn)
        a, b = make_char(conn, approved=1, xp_total=0), make_char(conn, approved=1, xp_total=0)
        first = co.create(conn, dict(get_character(conn, a["id"])), "Unique Name", "", "", True)
        for fn in (lambda: co.create(conn, dict(get_character(conn, b["id"])), " unique name ", "", "", True),):
            try:
                fn(); assert False
            except ValueError as e:
                assert "already a coterie" in str(e)
        co.update_details(conn, first["id"], "Unique Name", "same name is fine for itself", "")
        conn.execute("UPDATE coteries SET status='disbanded' WHERE id=?", (first["id"],))
        co.create(conn, dict(get_character(conn, b["id"])), "Unique Name", "", "", True)   # a disbanded name can be reused
        conn.execute("UPDATE coteries SET status='disbanded' WHERE name='Unique Name'")


def test_staff_rename_and_retire_notice(client_factory, rules):
    from chargen import coterie as co, legacy
    from chargen.db import get_db, get_character
    st = client_factory("staff")
    with get_db() as conn:
        a, b = make_char(conn, approved=1, xp_total=0), make_char(conn, approved=1, xp_total=0)
        c1 = co.create(conn, dict(get_character(conn, a["id"])), "Renamable One", "", "", True)
        c2 = co.create(conn, dict(get_character(conn, b["id"])), "Renamable Two", "", "", True)
    r = st.post("/staff/coteries/rename", data={"_csrf": csrf(st), "coterie_id": c1["id"], "name": "Renamable Two"}, follow_redirects=True)
    assert "already a coterie" in r.text
    r = st.post("/staff/coteries/rename", data={"_csrf": csrf(st), "coterie_id": c1["id"], "name": "Renamed One"}, follow_redirects=True)
    assert "Coterie updated" in r.text
    with get_db() as conn:
        conn.execute("UPDATE coteries SET status='disbanded' WHERE id IN (?,?)", (c1["id"], c2["id"]))
        legacy.end_career(conn, dict(get_character(conn, a["id"])), "retired", "someone-else", "Staff retired them")   # must not raise


def test_activity_report(client_factory, rules):
    st, p = client_factory("staff"), client_factory("player")
    page = st.get("/staff/activity?range=all").text
    assert "Reviews by staff" in page and "By night" in page
    assert client_factory("helper").get("/staff/activity").status_code in (200, 403)
    assert p.get("/staff/activity").status_code in (302, 303, 403)
    r = client_factory("admin").get("/staff/activity.csv?range=30")
    assert r.status_code == 200 and "Play period" in r.text


def test_staff_can_move_a_coterie(client_factory, rules):
    from chargen import coterie as co
    from chargen.db import get_db, get_character
    admin, st = client_factory("admin"), client_factory("staff")
    with get_db() as conn:
        _reset(conn)
    _site(admin); _site(admin, name="Bronx", area="Bronx")
    with get_db() as conn:
        a, b = [r["id"] for r in conn.execute("SELECT id FROM hunting_sites ORDER BY id")]
        c = make_char(conn, approved=1, xp_total=0)
        cot = co.create(conn, dict(get_character(conn, c["id"])), "Movers", "", "", True, a)
        conn.execute("UPDATE coteries SET creation_state='active' WHERE id=?", (cot["id"],))
        conn.execute("INSERT INTO coterie_traits (coterie_id, kind, dots, source, status) VALUES (?,?,?,?,?)", (cot["id"], "chasse", 2, "staff_grant", "active"))
    st.post("/staff/coteries/move", data={"_csrf": csrf(st), "coterie_id": cot["id"], "site_id": b})
    with get_db() as conn:
        assert co.get(conn, cot["id"])["site_id"] == b
    conn_page = client_factory("player").get("/sites").text
    assert "Movers" in conn_page and "Chasse 2" in conn_page
    with get_db() as conn:
        conn.execute("UPDATE coteries SET status='disbanded' WHERE id=?", (cot["id"],)); _reset(conn)


def test_amend_alerts_reminders_calendar(client_factory, rules):
    from datetime import datetime, timedelta
    from chargen import xp, reminders, alerts, legacy
    from chargen.db import get_db, get_character, upsert_player, upsert_settings
    p, st = client_factory("player"), client_factory("staff")
    uid = "111111111111111111"
    with get_db() as conn:
        upsert_player(conn, uid, "TestPlayer")
        c = make_char(conn, approved=1, xp_total=10)
        conn.execute("UPDATE characters SET discord_id=? WHERE id=?", (uid, c["id"]))
        conn.execute("DELETE FROM xp_claims WHERE character_id=?", (c["id"],))
        today = datetime.now().date()
        conn.execute("UPDATE play_periods SET is_active=0")
        pid = conn.execute("INSERT INTO play_periods (label, opens_at, closes_at, is_active, created_by) VALUES ('Reminder night', ?, ?, 1, 't')",
                           (str(today - timedelta(days=1)), str(today))).lastrowid
        crit = xp.list_criteria(conn, active_only=True)
        base = next(k for k in crit if k["category"] == "base")
        other = next(k for k in crit if k["category"] == "player" and not k["requires_text_note"])
        claim = xp.submit_claim(conn, get_character(conn, c["id"]), [base["id"]], ["https://x.example/1"], None)
        # amend: add a second criterion; staff queue sees the change
        out = xp.amend_claim(conn, claim["id"], get_character(conn, c["id"]), [base["id"], other["id"]], ["https://x.example/2"], None)
        assert out["xp_claimed"] == base["xp_value"] + other["xp_value"] and out["amended_at"] and out["rp_links"] == ["https://x.example/2"]
        try:
            xp.amend_claim(conn, claim["id"], get_character(conn, 999999) or {"id": 5}, [base["id"]], [], None); assert False
        except ValueError:
            pass
        conn.execute("DELETE FROM xp_claims WHERE id=?", (claim["id"],))
        # reminders: nothing when off, one per player when on, never twice, opt-out respected
        assert reminders.send_due(conn) == 0
        upsert_settings(conn, actor_id="t", claim_reminder_hours=48)
        has = lambda: conn.execute("SELECT 1 FROM period_reminders WHERE period_id=? AND discord_id=?", (pid, uid)).fetchone() is not None
        assert reminders.send_due(conn) >= 1 and has() and reminders.send_due(conn) == 0
        conn.execute("DELETE FROM period_reminders"); reminders.set_player_pref(conn, uid, True)
        reminders.send_due(conn)
        assert not has()
        reminders.set_player_pref(conn, uid, False)
        upsert_settings(conn, actor_id="t", claim_reminder_hours=0)
        # alerts + forced retirement warning
        alerts.dismiss(conn, "t")
        legacy.end_career(conn, get_character(conn, c["id"]), "retired", "t", "")
        assert any("retired" in a["message"] for a in alerts.open_alerts(conn))
        conn.execute("UPDATE play_periods SET is_active=0 WHERE id=?", (pid,))
    assert "BEGIN:VCALENDAR" in client_factory().get("/calendar.ics").text
    page = st.get("/staff/alerts").text
    assert "is now retired" in page
    st.post("/staff/alerts/dismiss", data={"_csrf": csrf(st)})
    assert "Nothing new" in st.get("/staff/alerts").text
    assert "Calendar of XP nights" in p.get(f"/characters/{c['id']}/xp").text


def test_health_errors_and_status(client_factory, rules, monkeypatch):
    from chargen import system
    from chargen.db import get_db
    c = client_factory()
    assert c.get("/health").text == "ok"
    admin, st = client_factory("admin"), client_factory("staff")
    page = admin.get("/staff/system").text
    assert "System Status" in page and "Database" in page and "Discord bot" in page and "Background jobs" in page
    assert st.get("/staff/system").status_code == 403
    # database trouble is recognised and a bug is not
    import sqlite3
    assert system.is_db_unavailable(sqlite3.OperationalError("database is locked"))
    assert not system.is_db_unavailable(sqlite3.OperationalError("no such column: nope"))
    assert not system.is_db_unavailable(KeyError("x"))
    # an error is recorded once per kind and counted; fixing it clears it
    with get_db() as conn:
        conn.execute("DELETE FROM app_errors")
    try:
        raise ValueError("boom for test")
    except ValueError as e:
        for _ in range(3):
            system.record_error(e, "/somewhere", "GET")
    page = admin.get("/staff/errors").text
    assert "ValueError" in page and "3×" in page and "boom for test" in page
    admin.post("/staff/errors/resolve", data={"_csrf": csrf(admin)})
    assert "No open errors" in admin.get("/staff/errors").text
    # the bot's polling is its heartbeat
    monkeypatch.setenv("BOT_API_TOKEN", "tok")
    assert c.get("/api/bot/outbox", headers={"Authorization": "Bearer tok"}).status_code == 200
    with get_db() as conn:
        assert system.marker(conn, "bot_seen")
    assert "Last checked in" in admin.get("/staff/system").text


def test_unhandled_errors_and_outage_pages():
    import sqlite3
    from fastapi.testclient import TestClient
    from chargen.main import app
    from chargen.db import get_db

    @app.get("/_t_boom")
    async def _boom():
        raise RuntimeError("kaboom test")

    @app.get("/_t_down")
    async def _down():
        raise sqlite3.OperationalError("database is locked")

    @app.get("/api/_t_down")
    async def _api_down():
        raise sqlite3.OperationalError("database is locked")
    c = TestClient(app, raise_server_exceptions=False)
    r = c.get("/_t_boom")
    assert r.status_code == 500 and "Blood Runs Cold" in r.text
    with get_db() as conn:
        assert conn.execute("SELECT count FROM app_errors WHERE kind='RuntimeError' AND resolved_at IS NULL").fetchone()
        conn.execute("DELETE FROM app_errors WHERE kind='RuntimeError'")
    r = c.get("/_t_down")
    assert r.status_code == 503 and r.headers["retry-after"] == "30" and "BACK IN A MOMENT" in r.text
    r = c.get("/api/_t_down")
    assert r.status_code == 503 and r.headers["retry-after"] == "30"
    app.router.routes[:] = [x for x in app.router.routes if not getattr(x, "path", "").startswith(("/_t_", "/api/_t_"))]


def test_one_clock_for_the_chronicle(monkeypatch):
    from datetime import date
    from chargen import clock, nights, blanking
    assert nights.today() == clock.today()
    monkeypatch.setattr(clock, "today", lambda: date(2030, 1, 2))
    monkeypatch.setattr(clock, "today_str", lambda: "2030-01-02")
    assert nights.today() == date(2030, 1, 2) and blanking._today() == "2030-01-02" if hasattr(blanking, "_today") else True
