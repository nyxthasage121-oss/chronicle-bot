from datetime import date, timedelta

from tests.conftest import csrf


def test_schedule_makes_and_opens_periods(client_factory):
    from chargen import nights
    from chargen.db import get_db
    with get_db() as conn:
        conn.execute("DELETE FROM period_schedules"); conn.execute("DELETE FROM play_periods")
        nights.save_schedule(conn, "t", name="Game", label_pattern="Night {n}", cadence_days=14, anchor_date="2026-01-01", open_days=14)
        # on day 30 we are in the third window (k=2): Night 3 opens 29 Jan
        assert nights.sync(conn, date(2026, 1, 31)) == 1
        p = conn.execute("SELECT * FROM play_periods WHERE is_active=1").fetchone()
        assert p["label"] == "Night 3" and p["opens_at"] == "2026-01-29" and p["closes_at"] == "2026-02-11"
        assert nights.sync(conn, date(2026, 1, 31)) == 0                 # idempotent
        nights.sync(conn, date(2026, 2, 12))                             # next window opens, the old one closes
        assert conn.execute("SELECT label FROM play_periods WHERE is_active=1").fetchone()["label"] == "Night 4"
        conn.execute("DELETE FROM period_schedules"); conn.execute("DELETE FROM play_periods")


def test_gap_between_windows_closes_period(client_factory):
    from chargen import nights
    from chargen.db import get_db
    with get_db() as conn:
        conn.execute("DELETE FROM period_schedules"); conn.execute("DELETE FROM play_periods")
        nights.save_schedule(conn, "t", name="Game", label_pattern="Night {n}", cadence_days=14, anchor_date="2026-01-01", open_days=3)
        nights.sync(conn, date(2026, 1, 2))
        assert conn.execute("SELECT COUNT(*) AS n FROM play_periods WHERE is_active=1").fetchone()["n"] == 1
        nights.sync(conn, date(2026, 1, 8))
        assert conn.execute("SELECT COUNT(*) AS n FROM play_periods WHERE is_active=1").fetchone()["n"] == 0
        conn.execute("DELETE FROM period_schedules"); conn.execute("DELETE FROM play_periods")


def test_nights_played_counts_approved_periods_once(client_factory):
    from chargen import nights
    from chargen.db import get_db
    from tests.test_xp import make_char
    with get_db() as conn:
        ch = make_char(conn)
        for pid, status in ((1, "approved"), (1, "approved"), (2, "rejected"), (3, "approved")):
            conn.execute("INSERT INTO xp_claims (character_id, play_period_id, status) VALUES (?,?,?)", (ch["id"], pid, status))
        assert nights.nights_played(conn, ch["id"]) == 2


def test_admin_page_gated(client_factory):
    assert client_factory("staff").get("/staff/nights").status_code == 403
    a = client_factory("admin")
    assert a.get("/staff/nights").status_code == 200
    r = a.post("/staff/nights/save", data={"_csrf": csrf(a), "name": "G", "label_pattern": "Night {n}", "cadence_days": "7",
                                           "anchor_date": date.today().isoformat(), "open_days": "7", "enabled": "on"}, follow_redirects=True)
    assert "Schedule saved" in r.text
    from chargen.db import get_db
    with get_db() as conn:
        conn.execute("DELETE FROM period_schedules"); conn.execute("DELETE FROM play_periods")
