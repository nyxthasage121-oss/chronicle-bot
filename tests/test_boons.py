import pytest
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


def _active_coterie(conn, founder, name):
    from chargen import coterie as co
    c = co.create(conn, founder, name, "", "", True)
    conn.execute("UPDATE coteries SET creation_state='active' WHERE id=?", (c["id"],))
    return c


def test_coterie_boons_any_member_acts_for_it(conn):
    from chargen import coterie as co
    a, b = make_char(conn), make_char(conn)
    k1 = _active_coterie(conn, a, "Holders")
    conn.execute("INSERT INTO coterie_members (coterie_id, character_id, role) VALUES (?,?,?)", (k1["id"], b["id"], "member"))
    bid = bn.propose(conn, "u1", "creditor", None, k1["id"], {"name": "Prince Vale"}, "major", "prince", "Saved the coterie's haven")
    assert bn.get(conn, bid)["status"] == "active"
    # either member can call it in and close it; the coterie shows it as held
    assert [x["id"] for x in bn.for_player(conn, "u1")["held"]] == [bid]
    bn.call_in(conn, bid, "u1", "now")
    bn.close(conn, bid, "u1", "discharged")
    assert bn.get(conn, bid)["status"] == "closed"


def test_coterie_to_coterie_needs_confirmation(conn):
    a = make_char(conn)
    k1 = _active_coterie(conn, a, "Alpha")
    other = make_char(conn)
    k2 = _active_coterie(conn, other, "Beta")
    bid = bn.propose(conn, "u1", "creditor", None, k1["id"], {"coterie_id": k2["id"]}, "minor", "ancilla", "Shared a feeding ground")
    assert bn.get(conn, bid)["status"] == "proposed"


def test_mawla_sheet_cannot_be_a_boon_party(conn):
    from chargen import companions as cp
    owner = make_char(conn, sheet={"backgrounds": [{"name": "Mawla", "dots": 1}]})
    sid = cp.start_mawla(conn, owner, "neonate")
    conn.execute("UPDATE characters SET is_approved=1, status='active' WHERE id=?", (sid,))
    mine = make_char(conn)
    with pytest.raises(ValueError, match="approved, active"):
        bn.propose(conn, "u1", "creditor", mine["id"], None, {"character_id": sid}, "minor", "ancilla", "Some favour here")
