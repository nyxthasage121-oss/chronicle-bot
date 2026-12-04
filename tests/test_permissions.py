from tests.conftest import csrf


def test_roles_gate_routes(client_factory):
    staff, helper, admin, player = (client_factory(r) for r in ("staff", "helper", "admin", "player"))
    assert staff.get("/staff/characters?queue=all").status_code == 200
    assert helper.get("/staff/xp").status_code == 200            # helper: approve_xp
    assert helper.get("/staff/coteries").status_code == 403      # not a helper job
    assert helper.get("/staff/audit").status_code == 403
    assert staff.get("/staff/audit").status_code == 200
    assert staff.get("/staff/settings").status_code == 403       # admin only
    assert staff.get("/staff/access").status_code == 403
    assert admin.get("/staff/settings").status_code == 200 and admin.get("/staff/access").status_code == 200
    assert player.get("/staff").status_code == 403


def test_admin_moves_responsibilities(client_factory):
    admin, helper = client_factory("admin"), client_factory("helper")
    assert helper.get("/staff/coteries").status_code == 403
    r = admin.post("/staff/access/matrix", data={"_csrf": csrf(admin), "perm_helper": ["approve_xp", "rules_reports", "manage_coteries"],
                                                 "perm_staff": ["review_characters"]}, follow_redirects=False)
    assert r.status_code == 303
    assert helper.get("/staff/coteries").status_code == 200       # moved to helpers
    assert admin.get("/staff/settings").status_code == 200        # admin always keeps everything
    # admin-only items can't be handed down
    admin.post("/staff/access/matrix", data={"_csrf": csrf(admin), "perm_helper": ["manage_settings"], "perm_staff": ["manage_staff"]})
    assert helper.get("/staff/settings").status_code == 403
    # put the defaults back: the test database is shared
    from chargen.db import get_db
    from chargen import permissions as P
    with get_db() as conn:
        conn.execute("DELETE FROM role_permissions")
        conn.execute("INSERT INTO role_permissions (role, permission) VALUES " + ",".join(["('helper','approve_xp')", "('helper','rules_reports')"] + [f"('staff','{k}')" for k in P.PERMISSIONS if k not in P.ADMIN_ONLY]))


def test_add_remove_staff_and_no_self_change(client_factory):
    admin = client_factory("admin")
    admin.post("/staff/access/set", data={"_csrf": csrf(admin), "discord_id": "777777777777777777", "role": "helper", "label": "Hel"})
    assert "777777777777777777" in admin.get("/staff/access").text
    admin.post("/staff/access/remove", data={"_csrf": csrf(admin), "discord_id": "777777777777777777"})
    assert "777777777777777777" not in admin.get("/staff/access").text
    r = admin.post("/staff/access/set", data={"_csrf": csrf(admin), "discord_id": "555555555555555555", "role": "helper"}, follow_redirects=True)
    assert "change your own role" in r.text


def test_notes_status_transfer_delete(client_factory):
    from tests.test_xp import make_char
    st, player = client_factory("staff"), client_factory("player")
    from chargen.db import get_db, get_character
    with get_db() as conn:
        ch = make_char(conn, approved=1, discord_id="111111111111111111")
    cid = ch["id"]
    assert st.post(f"/staff/characters/{cid}/notes", data={"_csrf": csrf(st), "st_notes": "SECRETNOTE"}).status_code in (200, 303)
    for url in ("/characters", f"/characters/{cid}"):
        assert "SECRETNOTE" not in player.get(url).text
    assert "SECRETNOTE" in st.get(f"/staff/characters/{cid}").text
    st.post(f"/staff/characters/{cid}/status", data={"_csrf": csrf(st), "status": "retired"})
    with get_db() as conn:
        assert get_character(conn, cid)["status"] == "retired"
    bad = st.post(f"/staff/characters/{cid}/delete", data={"_csrf": csrf(st), "confirm": "nope"})
    with get_db() as conn:
        assert get_character(conn, cid)
    st.post(f"/staff/characters/{cid}/delete", data={"_csrf": csrf(st), "confirm": ch["name"]})
    with get_db() as conn:
        assert get_character(conn, cid) is None
    assert client_factory("helper").post(f"/staff/characters/{cid}/notes", data={"_csrf": csrf(client_factory("helper")), "st_notes": "x"}).status_code == 403


def test_view_as_player_is_read_only(client_factory):
    st = client_factory("staff")
    client_factory("player")  # make sure the player profile exists
    r = st.post("/staff/view-as", data={"_csrf": csrf(st), "discord_id": "111111111111111111"}, follow_redirects=True)
    assert "Viewing as" in r.text and "TestPlayer" in r.text
    # writes are blocked while previewing
    assert st.post("/characters/999/withdraw", data={"_csrf": csrf(st)}).status_code == 403
    # staff pages still resolve to the real staff member
    assert st.get("/staff").status_code == 200
    st.post("/staff/view-as/exit", data={"_csrf": csrf(st)})
    assert "Viewing as" not in st.get("/characters").text


def test_xp_history_exports_and_bulk(client_factory):
    from tests.test_xp import make_char
    from chargen.db import get_db
    st, helper = client_factory("staff"), client_factory("helper")
    with get_db() as conn:
        ch = make_char(conn, approved=1)
    assert st.get(f"/staff/characters/{ch['id']}/xp").status_code == 200
    r = st.get("/staff/export/roster.csv")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv") and "name" in r.text.splitlines()[0]
    assert st.get("/staff/export/xp-ledger.csv").status_code == 200
    assert helper.get("/staff/export/roster.csv").status_code == 403
    assert st.post("/staff/xp/bulk-claims", data={"_csrf": csrf(st)}, follow_redirects=False).status_code == 303
    assert st.post("/staff/xp/bulk-spends", data={"_csrf": csrf(st)}, follow_redirects=False).status_code == 303


def test_delete_character_with_history(client_factory):
    from tests.test_xp import make_char
    from chargen import xp
    from chargen.db import get_db, get_character
    st = client_factory("staff")
    with get_db() as conn:
        ch = make_char(conn, approved=1)
        xp.adjust_xp(conn, ch["id"], 3, "test", "u")
    st.post(f"/staff/characters/{ch['id']}/delete", data={"_csrf": csrf(st), "confirm": ch["name"]})
    with get_db() as conn:
        assert get_character(conn, ch["id"]) is None
        assert conn.execute("SELECT COUNT(*) AS n FROM ledger_entries WHERE character_id=?", (ch["id"],)).fetchone()["n"] == 0


def test_sidebar_is_short_and_admin_is_separate(client_factory):
    import re
    def nav(who):
        html = client_factory(who).get("/characters").text
        side = html[html.index('class="w-52'):html.index("</nav>")]
        return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", side))
    p, s, a = nav("player"), nav("staff"), nav("admin")
    for t in ("My Characters", "Coteries", "Hunting Sites", "Boons"):
        assert t in p
    assert "Dashboard" not in p and "Settings &amp; Tools" not in p and "Animals" not in p
    assert "Review Queue" in s and "Settings &amp; Tools" not in s      # staff without admin permissions: no Admin section
    assert "Settings &amp; Tools" in a and "Night Cycles" not in a      # admin tools live behind one link, as tabs
