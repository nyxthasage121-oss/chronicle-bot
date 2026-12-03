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
