"""One player must never be able to read or change another player's things."""
import re

import pytest

from chargen import boons as bn
from chargen import companions as cp
from chargen.db import create_character, get_db, update_character, upsert_player
from tests.conftest import csrf

ME, OTHER = "111111111111111111", "222222222222222222"


@pytest.fixture(scope="module")
def world(client_factory):
    with get_db() as conn:
        upsert_player(conn, ME, "me")
        upsert_player(conn, OTHER, "other")
        o = create_character(conn, discord_id=OTHER, name="Secretive", clan="brujah", character_type="kindred",
                             sheet_json={"disc_animalism": 1, "backgrounds": [{"name": "Retainer", "dots": 1}, {"name": "Mawla", "dots": 1}]})
        update_character(conn, o["id"], is_approved=1, status="active", st_notes="STAFF ONLY SECRET", submission_notes="PRIVATE NOTE")
        sheet = cp.start_mawla(conn, o, "neonate")
        bid = bn.propose(conn, OTHER, "creditor", o["id"], None, {"name": "Prince"}, "minor", "prince", "A very private favour")
        ret = conn.execute("INSERT INTO companions (parent_character_id, kind, name, dots, template, sheet_json) VALUES (?,?,?,?,?,?)",
                           (o["id"], "retainer", "Hidden Randy", 1, "weak", "{}")).lastrowid
        fam = cp.bond(conn, o, 1, "Secret Wolf")
    return {"char": o["id"], "sheet": sheet, "boon": bid, "retainer": ret, "bond": fam}


GETS = ["/characters/{char}", "/characters/{sheet}", "/characters/{char}/print", "/characters/{char}/sheet.pdf",
        "/characters/{char}/export/inconnu.json", "/characters/{char}/export/foundry.json", "/characters/{char}/xp",
        "/characters/{char}/companions", "/characters/{char}/familiars", "/characters/{char}/transition",
        "/characters/{char}/predator", "/characters/{char}/resume-draft"]
POSTS = ["/characters/{char}/withdraw", "/characters/{char}/submit-for-review", "/characters/{char}/about",
         "/characters/{char}/backgrounds/blank", "/characters/{char}/companions", "/characters/{char}/mawla/start",
         "/characters/{char}/familiars/bond", "/characters/{char}/xp/claim", "/characters/{char}/xp/spend",
         "/characters/{char}/xp/preview", "/characters/{char}/transition", "/characters/{char}/predator",
         "/companions/{retainer}/edit", "/companions/{retainer}/delete", "/companions/{retainer}/blank",
         "/familiars/bonds/{bond}/unbond", "/boons/{boon}/call", "/boons/{boon}/satisfied", "/boons/{boon}/forgive",
         "/boons/{boon}/accept", "/boons/{boon}/withdraw"]


@pytest.mark.parametrize("path", GETS)
def test_player_cannot_read_anothers_pages(client_factory, world, path):
    c = client_factory("player")
    r = c.get(path.format(**world), follow_redirects=False)
    assert r.status_code in (403, 404), f"{path} -> {r.status_code}"
    assert "Secretive" not in r.text and "STAFF ONLY" not in r.text


@pytest.mark.parametrize("path", POSTS)
def test_player_cannot_change_anothers_things(client_factory, world, path):
    c = client_factory("player")
    r = c.post(path.format(**world), data={"_csrf": csrf(c), "name": "x", "dots": "1", "tier": "neonate", "familiar_id": "1"},
               follow_redirects=False)
    # the boon routes report an error and redirect; nothing may actually change
    assert r.status_code in (303, 403, 404, 400)
    with get_db() as conn:
        assert conn.execute("SELECT status FROM boons WHERE id=?", (world["boon"],)).fetchone()["status"] == "active"
        assert conn.execute("SELECT called_at FROM boons WHERE id=?", (world["boon"],)).fetchone()["called_at"] is None
        assert conn.execute("SELECT name FROM companions WHERE id=?", (world["retainer"],)).fetchone()["name"] == "Hidden Randy"
        assert conn.execute("SELECT COUNT(*) n FROM character_familiars WHERE id=?", (world["bond"],)).fetchone()["n"] == 1


def test_other_players_data_never_in_my_pages(client_factory, world):
    c = client_factory("player")
    for path in ("/characters", "/boons", "/coteries"):
        t = c.get(path).text
        assert "A very private favour" not in t and "STAFF ONLY SECRET" not in t and "Hidden Randy" not in t and "Secret Wolf" not in t, path


def test_staff_notes_never_reach_the_owner(client_factory):
    with get_db() as conn:
        ch = create_character(conn, discord_id=ME, name="Mine", clan="brujah", character_type="kindred", sheet_json={})
        update_character(conn, ch["id"], is_approved=1, status="active", st_notes="ST EYES ONLY")
    c = client_factory("player")
    for p in (f"/characters/{ch['id']}", f"/characters/{ch['id']}/print", f"/characters/{ch['id']}/export/inconnu.json",
              f"/characters/{ch['id']}/export/foundry.json"):
        assert "ST EYES ONLY" not in c.get(p).text, p


def test_staff_pages_need_staff(client_factory):
    c = client_factory("player")
    for p in ("/staff", "/staff/characters", "/staff/xp", "/staff/coteries", "/staff/boons", "/staff/transitions", "/staff/familiars", "/dev"):
        assert c.get(p, follow_redirects=False).status_code in (302, 303, 307, 401, 403), p


def test_logged_out_sees_nothing(client_factory):
    c = client_factory()
    for p in ("/characters", "/boons", "/coteries", "/staff", "/characters/1"):
        r = c.get(p, follow_redirects=False)
        assert r.status_code in (302, 303, 307, 401, 403), p


def test_picture_is_private_and_checked(client_factory, world):
    import io
    png = b"\x89PNG\r\n\x1a\n" + b"0" * 40
    with get_db() as conn:
        conn.execute("INSERT INTO character_images (character_id, content_type, data) VALUES (?,?,?)", (world["char"], "image/png", png))
    assert client_factory("player").get(f"/characters/{world['char']}/image").status_code == 404      # someone else's
    assert client_factory("staff").get(f"/characters/{world['char']}/image").status_code == 200
    assert client_factory().get(f"/characters/{world['char']}/image", follow_redirects=False).status_code in (302, 303, 307)
    assert client_factory("player").get("/static/uploads/character_1.png").status_code == 404
    from chargen.routes.player import _looks_like
    assert _looks_like(png, "png") and not _looks_like(b"<script>alert(1)</script>", "png")


def test_security_headers(client_factory):
    r = client_factory("player").get("/characters")
    assert r.headers["cache-control"] == "private, no-store"
    assert r.headers["x-frame-options"] == "DENY" and r.headers["x-content-type-options"] == "nosniff"
