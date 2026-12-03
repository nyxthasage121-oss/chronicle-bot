import pytest

from chargen import staff_tools as st
from chargen import xp
from chargen.db import get_character, get_db, write_audit
from tests.conftest import csrf
from tests.test_xp import conn, make_char, req  # noqa: F401


from chargen import v5_traits as v

FULL = {k: 1 for k in v._ATTR_KEYS}


def test_a_normal_character_passes_and_ledger_matches_after_real_xp_flow(conn):
    ch = make_char(conn, sheet=dict(FULL, attr_strength=2), xp_total=0)
    xp.adjust_xp(conn, ch["id"], 40, "seed", "staff")
    ch = get_character(conn, ch["id"])
    s = xp.submit_spend(conn, ch, req(), None)
    xp.approve_spend(conn, s["id"], "staff")
    ch = get_character(conn, ch["id"])
    assert st.check_character(conn, ch) == []                       # books balance after a real earn + spend


def test_problems_are_found(conn):
    ch = make_char(conn, sheet=dict(FULL, attr_strength=0, blood_potency=12), xp_total=10)
    conn.execute("INSERT INTO ledger_entries (character_id, entry_type, xp_delta, note, created_by) VALUES (?,?,?,?,?)",
                 (ch["id"], "earn", 3, "x", "staff"))
    found = st.check_character(conn, get_character(conn, ch["id"]))
    assert any("Strength" in p for p in found) and any("Blood Potency" in p for p in found) and any("XP doesn't add up" in p for p in found)


def test_rules_check_lists_only_characters_with_problems(conn):
    bad = make_char(conn, sheet=dict(FULL, attr_strength=0))
    names = [r["char"]["id"] for r in st.rules_check(conn)]
    assert bad["id"] in names


def test_outstanding_and_queue(conn):
    ch = make_char(conn, sheet={"backgrounds": [{"name": "Retainer", "dots": 2}, {"name": "Mawla", "dots": 3}]})
    texts = " | ".join(i["text"] for i in st.outstanding(conn, ch))
    assert "Retainer ●●" in texts and "Elder creation" in texts
    assert isinstance(st.queue(conn), list)


def test_reports_flow(conn):
    with pytest.raises(ValueError):
        st.report(conn, "u1", "/x", "", "bad")
    rid = st.report(conn, "u1", "/characters/1/xp", "PG p.124", "Thin-blood Alchemy costs look wrong here")
    assert any(r["id"] == rid for r in st.reports(conn, "open"))
    st.resolve_report(conn, rid, "staff", "fixed", "corrected")
    assert not any(r["id"] == rid for r in st.reports(conn, "open"))


def test_audit_filters(conn):
    write_audit(conn, "staff-x", "approve_character", "character", 1, after={"a": 1})
    write_audit(conn, "staff-y", "reject_claim", "claim", 2, after={"reason": "no"})
    a = st.audit(conn, action="reject_claim")
    assert a["rows"] and all(r["action"] == "reject_claim" for r in a["rows"])
    assert st.audit(conn, actor="staff-x")["total"] >= 1 and st.audit(conn, q="zzzzqqq")["total"] == 0


def test_pages(client_factory):
    s = client_factory("staff")
    for p in ("/staff/audit", "/staff/audit?action=approve_character&page=1", "/staff/checklist", "/staff/rules-check"):
        assert s.get(p).status_code == 200, p
    p = client_factory("player")
    for path in ("/staff/audit", "/staff/checklist", "/staff/rules-check"):
        assert p.get(path, follow_redirects=False).status_code in (302, 303, 307, 403)
    assert p.get("/report?page=/characters").status_code == 200
    r = p.post("/report", data={"_csrf": csrf(p), "body": "This price is wrong for Blood Potency", "book_ref": "Core p.1"}, follow_redirects=False)
    assert r.status_code == 303
    assert "This price is wrong" in s.get("/staff/rules-check").text


def test_player_dashboard_needs_you(client_factory):
    c = client_factory("player")
    assert c.get("/characters").status_code == 200
    d = client_factory("dev")
    assert d.get("/dev").status_code == 200


def test_staff_dev_split(client_factory):
    from tests.conftest import csrf
    st, dv = client_factory("admin"), client_factory("dev")
    assert "Chronicle Settings" in st.get("/staff/settings").text
    assert "Books in use" not in st.get("/staff").text and "Books in use" not in dv.get("/dev").text
    # dev save must not wipe what staff set
    st.post("/staff/settings", data={"_csrf": csrf(st), "creation_mode": "guided", "max_chars_per_player": "3", "creation_max_dots": "3", "creation_max_disc": "3"})
    dv.post("/dev/settings", data={"_csrf": csrf(dv), "active_ruleset": "standard", "require_sheet_on_create": "on", "homebrew_tier_budgets": "{}"})
    page = st.get("/staff/settings").text
    assert 'value="3"' in page
    assert dv.get("/dev").status_code == 200


def test_nav_badges(client_factory):
    from tests.test_xp import make_char
    s = client_factory("staff")
    html = s.get("/staff").text
    assert "Review Queue" in html
    from chargen.staff_tools import nav_counts
    from chargen.db import get_db
    with get_db() as conn:
        assert set(nav_counts(conn)) == {"review", "xp", "transitions", "coteries", "reports", "alerts"}
