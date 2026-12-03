"""Coterie rules: formation, creation dots, invites, sign-off, donations."""
import pytest

from chargen import coterie as co
from chargen.db import create_character, get_character, get_db, update_character, upsert_player, upsert_settings


@pytest.fixture
def conn(client_factory):
    client_factory("player")
    with get_db() as c:
        yield c


def mk(conn, name, owner, bg=None):
    upsert_player(conn, owner, owner)
    ch = create_character(conn, discord_id=owner, name=name, clan="brujah", character_type="kindred",
                          sheet_json={"backgrounds": bg or [], "merits": [], "flaws": []})
    update_character(conn, ch["id"], is_approved=1, status="active")
    return get_character(conn, ch["id"])


def formed(conn, tag):
    a, b = mk(conn, f"A{tag}", f"pa{tag}"), mk(conn, f"B{tag}", f"pb{tag}", [{"name": "Resources", "dots": 3}])
    c = co.create(conn, a, f"Cot{tag}", "", "", True)
    iid = co.invite(conn, c["id"], b["id"], a["discord_id"])
    assert co.respond_invite(conn, iid, b["discord_id"], True) == "joined"
    return c, a, b


def test_founding_needs_approval_and_acquaintance(conn):
    a = mk(conn, "Founder1", "f1")
    with pytest.raises(ValueError):
        co.create(conn, a, "X", "", "", False)
    c = co.create(conn, a, "X", "", "", True)
    assert co.is_leader(conn, c["id"], a["id"]) and c["creation_state"] == "forming"
    with pytest.raises(ValueError):
        co.create(conn, a, "Y", "", "", True)           # already in one


def test_free_dots_budget_caps_and_flaw_bonus(conn):
    c, a, b = formed(conn, "1")
    assert co.budget(conn, c["id"])["total"] == 4
    co.add_free_dots(conn, c["id"], a["id"], "chasse", None, 3)
    with pytest.raises(ValueError):
        co.add_free_dots(conn, c["id"], a["id"], "chasse", None, 1)   # domain cap 3 at creation
    co.add_free_dots(conn, c["id"], b["id"], "lien", None, 1)
    with pytest.raises(ValueError):
        co.add_free_dots(conn, c["id"], b["id"], "merit", "Haven", 2)  # only 0 left
    co.add_flaw(conn, c["id"], "Hunted", 2)
    assert co.budget(conn, c["id"])["total"] == 6
    co.add_free_dots(conn, c["id"], b["id"], "merit", "Haven", 2)
    with pytest.raises(ValueError):
        co.add_flaw(conn, c["id"], "Another", 3)                      # flaw dots cap at 4 total
    co.add_flaw(conn, c["id"], "Another", 2)
    assert co.rating(conn, c["id"], "chasse") == 3


def test_removing_a_flaw_trims_overspent_dots(conn):
    c, a, b = formed(conn, "2")
    co.add_flaw(conn, c["id"], "Hunted", 2)
    co.add_free_dots(conn, c["id"], a["id"], "chasse", None, 3)
    co.add_free_dots(conn, c["id"], b["id"], "lien", None, 3)
    flaw = next(t for t in co.traits(conn, c["id"]) if t["kind"] == "flaw")
    co.remove_trait(conn, c["id"], flaw["id"])
    assert co.budget(conn, c["id"])["used"] <= co.budget(conn, c["id"])["total"]


def test_invites_need_consent_and_respect_cap(conn):
    c, a, b = formed(conn, "3")
    upsert_settings(conn, coterie_max_members=2)
    x = mk(conn, "X3", "px3")
    with pytest.raises(ValueError):
        co.invite(conn, c["id"], x["id"], a["discord_id"])             # full
    upsert_settings(conn, coterie_max_members=6)
    iid = co.invite(conn, c["id"], x["id"], a["discord_id"])
    with pytest.raises(ValueError):
        co.respond_invite(conn, iid, "someone-else", True)             # not their invitation
    assert not co.is_member(conn, c["id"], x["id"])
    assert co.respond_invite(conn, iid, x["discord_id"], False) == "declined"
    with pytest.raises(ValueError):
        co.invite(conn, c["id"], mk(conn, "Dup3", a["discord_id"])["id"], a["discord_id"])   # same player twice


def test_signoff_then_new_members_need_staff_and_donations(conn):
    c, a, b = formed(conn, "4")
    co.add_free_dots(conn, c["id"], a["id"], "chasse", None, 2)
    co.submit(conn, c["id"], a["discord_id"])
    with pytest.raises(ValueError):
        co.add_free_dots(conn, c["id"], a["id"], "lien", None, 1)      # locked while submitted
    co.send_back(conn, c["id"], "staff", "Needs a Flaw")
    assert co.get(conn, c["id"])["creation_state"] == "forming"
    co.submit(conn, c["id"], a["discord_id"]); co.approve(conn, c["id"], "staff")
    assert co.get(conn, c["id"])["creation_state"] == "active"
    n = mk(conn, "N4", "pn4")
    iid = co.invite(conn, c["id"], n["id"], a["discord_id"])
    assert co.respond_invite(conn, iid, n["discord_id"], True) == "awaiting_staff"
    assert not co.is_member(conn, c["id"], n["id"])
    co.decide_member_request(conn, iid, "staff", True)
    assert co.is_member(conn, c["id"], n["id"])
    with pytest.raises(ValueError):
        co.request_donation(conn, c["id"], b["id"], "Resources", 4)    # sheet only has 3
    co.request_donation(conn, c["id"], b["id"], "Resources", 2)
    assert co.sheet(conn, c["id"])["backgrounds"] == {}                # not counted until staff approve
    d = co.pending_donations(conn)[0]
    co.decide_donation(conn, d["id"], "staff", True)
    assert co.sheet(conn, c["id"])["backgrounds"] == {"Resources": 2}


def test_leaving_takes_your_dots_and_passes_leadership(conn):
    c, a, b = formed(conn, "5")
    co.add_free_dots(conn, c["id"], a["id"], "chasse", None, 2)
    co.leave(conn, c["id"], a["id"])
    assert co.rating(conn, c["id"], "chasse") == 0
    assert co.is_leader(conn, c["id"], b["id"])
    co.leave(conn, c["id"], b["id"])
    assert co.get(conn, c["id"])["status"] == "disbanded"
