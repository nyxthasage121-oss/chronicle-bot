"""XP pages render and nothing is approved without staff."""
import re

from chargen import xp
from chargen.db import create_character, get_character, get_db, update_character
from tests.conftest import csrf


def _setup(client_factory):
    player = client_factory("player")
    with get_db() as conn:
        did = "111111111111111111"
        ch = create_character(conn, discord_id=did, name="Routey", clan="brujah", character_type="kindred", sheet_json={
            "attr_strength": 2, "disc_potence": 1, "humanity": 7, "blood_potency": 1, "merits": [], "backgrounds": [], "flaws": [], "powers": []})
        update_character(conn, ch["id"], is_approved=1, status="active")
        conn.execute("UPDATE characters SET xp_total=30 WHERE id=?", (ch["id"],))
        period = xp.create_period(conn, "Test", "2020-01-01", "2099-01-01", "t")
        xp.set_active_period(conn, period["id"], "t")
    return player, ch["id"]


def test_pages_render_and_cap_defaults_off(client_factory):
    staff = client_factory("staff")
    r = staff.get("/staff/xp")
    assert r.status_code == 200 and "Nothing here is approved automatically" in r.text
    with get_db() as conn:
        assert xp.cap_settings(conn)[0] is False


def test_claim_and_spend_wait_for_staff(client_factory):
    player, cid = _setup(client_factory)
    page = player.get(f"/characters/{cid}/xp")
    assert page.status_code == 200 and "Spend XP" in page.text
    tok = csrf(player)
    with get_db() as conn:
        crit = xp.list_criteria(conn, active_only=True)[0]["id"]
    r = player.post(f"/characters/{cid}/xp/claim", data={"_csrf": tok, "criteria": crit, "rp_links": "https://example.com/a"}, follow_redirects=True)
    assert r.status_code == 200
    r = player.post(f"/characters/{cid}/xp/preview", data={"_csrf": tok, "kind": "attribute", "trait": "attr_strength"})
    assert r.json()["cost"] == 15 and r.json()["ok"]
    player.post(f"/characters/{cid}/xp/spend", data={"_csrf": tok, "kind": "attribute", "trait": "attr_strength"})
    with get_db() as conn:
        assert get_character(conn, cid)["xp_total"] == 30 and get_character(conn, cid)["xp_spent"] == 0
        assert [s["status"] for s in xp.list_spends(conn, character_id=cid)] == ["pending"]
        assert [c["status"] for c in xp.list_claims(conn, character_id=cid)] == ["pending"]
    staff = client_factory("staff")
    q = staff.get("/staff/xp")
    assert q.status_code == 200 and "Routey" in q.text
    st = csrf(staff)
    with get_db() as conn:
        sid = xp.list_spends(conn, status="pending")[0]["id"]
        clid = xp.list_claims(conn, status="pending")[0]["id"]
    staff.post(f"/staff/xp/spends/{sid}/approve", data={"_csrf": st})
    staff.post(f"/staff/xp/claims/{clid}/approve", data={"_csrf": st})
    with get_db() as conn:
        ch = get_character(conn, cid)
        assert ch["xp_spent"] == 15 and ch["sheet_json"]["attr_strength"] == 3 and ch["xp_total"] > 30


def test_player_cannot_reach_staff_queue_or_others(client_factory):
    player, cid = _setup(client_factory)
    assert player.get("/staff/xp", follow_redirects=False).status_code in (302, 303, 401, 403)
    other = client_factory("staff")
    assert other.get(f"/characters/{cid}/xp").status_code == 404


def test_wishlist_saves_prices_and_sends(client_factory):
    player, cid = _setup(client_factory)
    tok = csrf(player)
    player.post(f"/characters/{cid}/xp/wishlist", data={"_csrf": tok, "kind": "attribute", "trait": "attr_strength", "new_dots": 5})
    player.post(f"/characters/{cid}/xp/wishlist", data={"_csrf": tok, "kind": "attribute", "trait": "attr_strength", "new_dots": 3})
    with get_db() as conn:
        w = xp.wishlist(conn, get_character(conn, cid))
        big, small = w["items"]
        assert big["cost"] == 60 and not big["can_send_now"] and big["short"] == 30     # saved even though unaffordable
        assert small["cost"] == 15 and small["can_send_now"]
    assert "Wishlist" in player.get(f"/characters/{cid}/xp").text
    player.post(f"/characters/{cid}/xp/wishlist/{small['id']}/send", data={"_csrf": tok})
    with get_db() as conn:
        assert len(xp.wishlist(conn, get_character(conn, cid))["items"]) == 1
        assert [s["status"] for s in xp.list_spends(conn, character_id=cid)] == ["pending"]


def test_coterie_pages_flow(client_factory):
    from chargen import coterie as co
    player, cid = _setup(client_factory)
    with get_db() as conn:
        from chargen.db import upsert_settings
        upsert_settings(conn, coterie_min_members=2)
    tok = csrf(player)
    assert "Coteries" in player.get("/coteries").text
    player.post("/coteries", data={"_csrf": tok, "character_id": cid, "name": "Night Owls", "acquainted": "on"})
    with get_db() as conn:
        c = co.for_character(conn, cid)
        assert c and c["name"] == "Night Owls"
        other = create_character(conn, discord_id="222222222222222222", name="Friend", clan="toreador", character_type="kindred",
                                 sheet_json={"backgrounds": [], "merits": [], "flaws": []})
        update_character(conn, other["id"], is_approved=1, status="active")
    page = player.get(f"/coteries/{c['id']}")
    assert page.status_code == 200 and "Coterie pool" in page.text
    player.post(f"/coteries/{c['id']}/invite", data={"_csrf": tok, "character_id": other["id"]})
    p2 = client_factory("player2")
    t2 = csrf(p2)
    with get_db() as conn:
        iid = co.invites_for_player(conn, "222222222222222222")[0]["id"]
    p2.post(f"/coteries/invites/{iid}/accept", data={"_csrf": t2})
    player.post(f"/coteries/{c['id']}/dots", data={"_csrf": tok, "kind": "chasse", "dots": 2})
    player.post(f"/coteries/{c['id']}/agree", data={"_csrf": tok})
    p2.post(f"/coteries/{c['id']}/agree", data={"_csrf": t2})
    player.post(f"/coteries/{c['id']}/submit", data={"_csrf": tok})
    staff = client_factory("staff")
    assert "Night Owls" in staff.get("/staff/coteries").text
    staff.post("/staff/coteries/approve", data={"_csrf": csrf(staff), "coterie_id": c["id"]})
    with get_db() as conn:
        assert co.get(conn, c["id"])["creation_state"] == "active" and co.rating(conn, c["id"], "chasse") == 2
    stranger = client_factory("dev")
    assert stranger.get(f"/coteries/{c['id']}").status_code == 200      # staff/dev may look
