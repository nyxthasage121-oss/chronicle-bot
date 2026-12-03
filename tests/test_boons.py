from chargen import boons as bn
from chargen import xp
from tests.test_xp import conn, make_char  # noqa: F401


def test_dots_table():
    assert bn.dots("boon", "minor", "prince") == 3
    assert bn.dots("boon", "life", "elder") == 5
    assert bn.dots("debt", "life", "council") == 3
    assert bn.dots("debt", "major", "elder") == 2


def test_npc_boon_is_active_and_holder_closes(conn):
    a = make_char(conn)
    bid = bn.propose(conn, "u1", "creditor", a["id"], None, {"name": "Prince Vale"}, "minor", "prince", "Vouched for me at Elysium")
    assert bn.get(conn, bid)["status"] == "active"
    book = bn.for_player(conn, "u1")
    assert [b["id"] for b in book["held"]] == [bid]
    bn.call_in(conn, bid, "u1", "please")
    bn.close(conn, bid, "u1", "discharged", "done")
    assert bn.get(conn, bid)["status"] == "closed"


def test_debtor_cannot_close(conn):
    a = make_char(conn)
    bid = bn.propose(conn, "u1", "debtor", a["id"], None, {"name": "Sire"}, "major", "elder", "Saved my unlife")
    try:
        bn.close(conn, bid, "u1", "forgiven")
        assert False
    except (ValueError, PermissionError):
        pass


def test_validation(conn):
    a = make_char(conn)
    for size, tier, desc in (("trivial", "elder", "something"), ("minor", "bogus", "something"), ("minor", "elder", "x")):
        try:
            bn.propose(conn, "u1", "creditor", a["id"], None, {"name": "N"}, size, tier, desc)
            assert False
        except ValueError:
            pass


def test_xp_cannot_buy_boon(conn):
    ch = make_char(conn)
    r = xp.preview_spend(conn, ch, {"kind": "advantage", "trait": "Minor Boon", "new": 1})
    assert not r.get("ok", not r.get("errors")) or r.get("errors")
    assert any("Boons and Debts" in e for e in r.get("errors", []))


def test_pages_render(client_factory):
    assert client_factory("player").get("/boons").status_code == 200
    assert client_factory("staff").get("/staff/boons").status_code == 200
