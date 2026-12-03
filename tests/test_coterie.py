"""Coterie rules: formation, creation dots, invites, sign-off, donations."""
import pytest

from chargen import coterie as co
from chargen.db import create_character, get_character, get_db, update_character, upsert_player, upsert_settings


@pytest.fixture
def conn(client_factory):
    client_factory("player")
    with get_db() as c:
        upsert_settings(c, coterie_free_dots_per_member=1, coterie_small_group_bonus=0, coterie_bonus_pool=0, coterie_flaw_cap=0,
                        coterie_domain_creation_cap=5, coterie_multi_allowed=0, coterie_donation_cap=0, coterie_max_members=6, coterie_min_members=2)
        yield c


def mk(conn, name, owner, bg=None):
    upsert_player(conn, owner, owner)
    ch = create_character(conn, discord_id=owner, name=name, clan="brujah", character_type="kindred",
                          sheet_json={"backgrounds": bg or [], "merits": [], "flaws": []})
    update_character(conn, ch["id"], is_approved=1, status="active")
    return get_character(conn, ch["id"])


def formed(conn, tag):
    a, b = mk(conn, f"A{tag}", f"pa{tag}"), mk(conn, f"B{tag}", f"pb{tag}", [{"name": "Resources", "dots": 3}])
    c = co.create(conn, a, f"Cot{tag}-{__import__('uuid').uuid4().hex[:6]}", "", "", True)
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


def agree_all(conn, c, *chars):
    for ch in chars:
        co.agree(conn, c["id"], ch["id"])


def test_pool_follows_the_book_and_toggles(conn):
    c, a, b = formed(conn, "1")
    assert co.budget(conn, c["id"])["total"] == 2                       # one free dot per player
    upsert_settings(conn, coterie_small_group_bonus=1)
    assert co.budget(conn, c["id"])["total"] == 4                       # groups of 3 or fewer get 2 each
    upsert_settings(conn, coterie_small_group_bonus=0, coterie_bonus_pool=2)
    assert co.budget(conn, c["id"])["total"] == 4                       # "strong coteries"
    upsert_settings(conn, coterie_bonus_pool=0, coterie_domain_creation_cap=1)
    co.add_free_dots(conn, c["id"], a["id"], "chasse", None, 1)
    with pytest.raises(ValueError):
        co.add_free_dots(conn, c["id"], b["id"], "chasse", None, 1)     # house cap on Domain traits
    upsert_settings(conn, coterie_domain_creation_cap=5)
    co.add_free_dots(conn, c["id"], b["id"], "lien", None, 1)
    with pytest.raises(ValueError):
        co.add_free_dots(conn, c["id"], b["id"], "portillon", None, 1)  # pool empty


def test_flaws_add_dots_and_optional_cap(conn):
    c, a, b = formed(conn, "2")
    co.add_flaw(conn, c["id"], "Under Siege", 2)
    assert co.budget(conn, c["id"])["total"] == 4
    upsert_settings(conn, coterie_flaw_cap=3)
    with pytest.raises(ValueError):
        co.add_flaw(conn, c["id"], "Cursed", 2)                        # 2 + 2 > cap of 3
    co.add_flaw(conn, c["id"], "Bullies", 1)
    upsert_settings(conn, coterie_flaw_cap=0)
    with pytest.raises(ValueError):
        co.add_flaw(conn, c["id"], "Made-up Flaw", 1)                  # must come from the books' list


def test_catalog_domain_merits_and_clan_merits(conn):
    c, a, b = formed(conn, "3")
    upsert_settings(conn, coterie_bonus_pool=5)
    with pytest.raises(ValueError):
        co.add_free_dots(conn, c["id"], a["id"], "background", "Invented Background", 1)
    co.add_free_dots(conn, c["id"], a["id"], "merit", "Nightlife", 3)
    assert co.rating(conn, c["id"], "chasse") == 3                     # a Domain Merit boosts its trait
    with pytest.raises(ValueError):
        co.add_free_dots(conn, c["id"], a["id"], "merit", "Pack Tactics", 3)   # no Gangrel in the coterie
    co.add_free_dots(conn, c["id"], a["id"], "merit", "Boot and Rally", 1)     # Brujah present
    co.add_free_dots(conn, c["id"], a["id"], "background", "Haven", 2)
    assert co.sheet(conn, c["id"])["backgrounds"] == {"Haven": 2}


def test_everyone_must_agree_and_changes_reset_it(conn):
    c, a, b = formed(conn, "4")
    co.add_free_dots(conn, c["id"], a["id"], "chasse", None, 1)
    with pytest.raises(ValueError):
        co.submit(conn, c["id"], a["discord_id"])
    co.agree(conn, c["id"], a["id"])
    with pytest.raises(ValueError):
        co.submit(conn, c["id"], a["discord_id"])                      # b hasn't agreed
    co.agree(conn, c["id"], b["id"])
    co.add_free_dots(conn, c["id"], b["id"], "lien", None, 1)          # a change clears agreement
    with pytest.raises(ValueError):
        co.submit(conn, c["id"], a["discord_id"])
    agree_all(conn, c, a, b)
    co.submit(conn, c["id"], a["discord_id"])


def test_removing_a_flaw_trims_overspent_dots(conn):
    c, a, b = formed(conn, "5")
    co.add_flaw(conn, c["id"], "Under Siege", 2)
    co.add_free_dots(conn, c["id"], a["id"], "chasse", None, 3)
    co.add_free_dots(conn, c["id"], b["id"], "lien", None, 1)
    flaw = next(t for t in co.traits(conn, c["id"]) if t["kind"] == "flaw")
    co.remove_trait(conn, c["id"], flaw["id"])
    assert co.budget(conn, c["id"])["used"] <= co.budget(conn, c["id"])["total"]


def test_donating_leftover_dots_shares_one_limit(conn):
    c, a, b = formed(conn, "6")
    co.add_personal_dots(conn, c["id"], a["id"], 2)                    # no limit by default: it's separate from the free dot
    assert co.budget(conn, c["id"])["total"] == 4
    upsert_settings(conn, coterie_donation_cap=2)
    with pytest.raises(ValueError):
        co.add_personal_dots(conn, c["id"], a["id"], 1)                # staff can cap it
    upsert_settings(conn, coterie_donation_cap=0)


def test_second_coterie_is_off_by_default_and_needs_staff_when_on(conn):
    c, a, b = formed(conn, "9")
    c2 = co.create(conn, mk(conn, "Other9", "po9"), "Second9", "", "", True)
    with pytest.raises(ValueError):
        co.invite(conn, c2["id"], a["id"], "po9")                      # a is already in a coterie
    upsert_settings(conn, coterie_multi_allowed=1)
    iid = co.invite(conn, c2["id"], a["id"], "po9")
    assert co.respond_invite(conn, iid, a["discord_id"], True) == "awaiting_staff"
    assert not co.is_member(conn, c2["id"], a["id"])
    co.decide_member_request(conn, iid, "staff", True)
    assert co.is_member(conn, c2["id"], a["id"]) and co.is_member(conn, c["id"], a["id"])
    upsert_settings(conn, coterie_multi_allowed=0)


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
    c, a, b = formed(conn, "7")
    co.add_free_dots(conn, c["id"], a["id"], "chasse", None, 1)
    agree_all(conn, c, a, b)
    co.submit(conn, c["id"], a["discord_id"])
    with pytest.raises(ValueError):
        co.add_free_dots(conn, c["id"], a["id"], "lien", None, 1)      # locked while submitted
    co.send_back(conn, c["id"], "staff", "Needs a Flaw")
    assert co.get(conn, c["id"])["creation_state"] == "forming"
    agree_all(conn, c, a, b)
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
    upsert_settings(conn, coterie_donation_cap=1)
    with pytest.raises(ValueError):
        co.request_donation(conn, c["id"], b["id"], "Resources", 2)    # staff cap of 1
    co.request_donation(conn, c["id"], b["id"], "Resources", 1)
    upsert_settings(conn, coterie_donation_cap=0)
    assert co.sheet(conn, c["id"])["backgrounds"] == {}                # not counted until staff approve
    d = co.pending_donations(conn)[0]
    co.decide_donation(conn, d["id"], "staff", True)
    assert co.sheet(conn, c["id"])["backgrounds"] == {"Resources": 1}


def test_leaving_takes_your_dots_and_passes_leadership(conn):
    c, a, b = formed(conn, "8")
    co.add_free_dots(conn, c["id"], a["id"], "chasse", None, 1)
    co.leave(conn, c["id"], a["id"])
    assert co.rating(conn, c["id"], "chasse") == 0
    assert co.is_leader(conn, c["id"], b["id"])
    co.leave(conn, c["id"], b["id"])
    assert co.get(conn, c["id"])["status"] == "disbanded"


def test_growth_needs_a_project_confirmed_and_one_payer(conn):
    c, a, b = formed(conn, "10")
    co.add_free_dots(conn, c["id"], a["id"], "lien", None, 1)
    agree_all(conn, c, a, b); co.submit(conn, c["id"], a["discord_id"]); co.approve(conn, c["id"], "staff")
    conn.execute("UPDATE characters SET xp_total=10 WHERE id=?", (b["id"],))
    with pytest.raises(ValueError):
        co.request_advance(conn, c["id"], b["id"], "lien", None, "short")        # needs a real project description
    aid = co.request_advance(conn, c["id"], b["id"], "lien", None, "Cleared the rats out of the old cannery")
    with pytest.raises(ValueError):
        co.decide_advance(conn, aid, "staff", True, project_done=False)          # staff must confirm the project
    co.decide_advance(conn, aid, "staff", True, project_done=True)
    ch = get_character(conn, b["id"])
    assert co.rating(conn, c["id"], "lien") == 2 and ch["xp_spent"] == 3          # one member paid the whole 3 XP
    forming = formed(conn, "11")[0]
    with pytest.raises(ValueError):
        co.request_advance(conn, forming["id"], co.members(conn, forming["id"])[0]["character_id"], "lien", None, "A long enough project note")


def test_default_minimum_is_three_characters(conn):
    upsert_settings(conn, coterie_min_members=3)
    a, b, c = mk(conn, "A1", "9001"), mk(conn, "B1", "9002"), mk(conn, "C1", "9003")
    cot = co.create(conn, a, "Trio", "", "", True)
    for ch in (b,):
        assert co.respond_invite(conn, co.invite(conn, cot["id"], ch["id"], a["discord_id"]), ch["discord_id"], True) == "joined"
    agree_all(conn, cot, a, b)
    with pytest.raises(ValueError, match="at least 3 characters"):
        co.submit(conn, cot["id"], a["discord_id"])
    assert co.respond_invite(conn, co.invite(conn, cot["id"], c["id"], a["discord_id"]), c["discord_id"], True) == "joined"
    agree_all(conn, cot, a, b, c)
    co.submit(conn, cot["id"], a["discord_id"])
    assert co.get(conn, cot["id"])["creation_state"] == "submitted"
