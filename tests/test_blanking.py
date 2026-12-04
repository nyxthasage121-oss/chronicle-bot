import pytest

from chargen import blanking, coterie as co
from chargen.db import get_character
from tests.test_xp import conn, make_char  # noqa: F401


def test_character_blanking_limits_and_restore(conn):
    ch = make_char(conn, sheet={"backgrounds": [{"name": "Resources", "dots": 3}, {"name": "Allies", "dots": 1, "detail": "Cops"}]})
    rows = {r["name"]: r for r in blanking.character_backgrounds(conn, ch)}
    assert rows["Resources"]["available"] == 3
    blanking.blank_character(conn, ch, "resources", 2)
    assert {r["name"]: r["available"] for r in blanking.character_backgrounds(conn, ch)}["Resources"] == 1
    with pytest.raises(ValueError):
        blanking.blank_character(conn, ch, "Resources", 2)          # only 1 left
    with pytest.raises(ValueError):
        blanking.blank_character(conn, ch, "Herd", 1)               # not theirs
    # a blank made on an earlier night no longer counts
    conn.execute("UPDATE background_blanks SET blank_date='2000-01-01'")
    assert {r["name"]: r["available"] for r in blanking.character_backgrounds(conn, ch)}["Resources"] == 3
    blanking.blank_character(conn, ch, "Allies", 1)
    assert blanking.restore(conn, "staff", character_id=ch["id"]) >= 1
    assert {r["name"]: r["available"] for r in blanking.character_backgrounds(conn, ch)}["Allies"] == 1


def test_coterie_blanking_takes_dots_from_everyone(conn):
    ch = make_char(conn)
    c = co.create(conn, ch, "Blankers", "", "", True)
    conn.execute("UPDATE coteries SET creation_state='active' WHERE id=?", (c["id"],))
    conn.execute("INSERT INTO coterie_traits (coterie_id, kind, name, dots, source, status) VALUES (?,?,?,?,?,?)",
                 (c["id"], "background", "Herd", 2, "creation_free", "active"))
    assert blanking.coterie_backgrounds(conn, c["id"])[0]["available"] == 2
    blanking.blank_coterie(conn, c["id"], "Herd", 1)
    assert blanking.coterie_backgrounds(conn, c["id"])[0]["available"] == 1
    assert blanking.restore(conn, "staff") >= 1
    assert blanking.coterie_backgrounds(conn, c["id"])[0]["available"] == 2


def test_blanking_pages(client_factory):
    from chargen.db import get_db
    from tests.conftest import csrf
    p = client_factory("player")
    with get_db() as c:
        ch = make_char(c, sheet={"backgrounds": [{"name": "Resources", "dots": 2}]})
        c.execute("UPDATE characters SET discord_id='111111111111111111' WHERE id=?", (ch["id"],))
    r = p.get(f"/characters/{ch['id']}")
    assert r.status_code == 200 and "Blanking Backgrounds" in r.text
    r = p.post(f"/characters/{ch['id']}/backgrounds/blank", data={"_csrf": csrf(p), "name": "Resources", "dots": "1"}, follow_redirects=True)
    assert r.status_code == 200 and "blanked until tomorrow" in r.text
    assert client_factory("staff").get("/staff/coteries").status_code == 200
