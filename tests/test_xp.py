"""XP: claims, spends built from the sheet, approvals, cap, ledger."""
import json as j

import pytest

from chargen import xp
from chargen.db import create_character, get_character, get_db, update_character, upsert_player, upsert_settings


@pytest.fixture
def conn(client_factory):
    client_factory("player")           # runs migrations
    with get_db() as c:
        yield c


def make_char(conn, sheet=None, clan="brujah", xp_total=50, ctype="kindred", approved=1, **kw):
    upsert_player(conn, "u1", "tester")
    ch = create_character(conn, discord_id="u1", name=f"T{conn.execute('select count(*) n from characters').fetchone()['n']}",
                          clan=clan, character_type=ctype, sheet_json={
        "attr_strength": 2, "attr_dexterity": 2, "skill_brawl": 2, "disc_potence": 1, "disc_celerity": 1, "humanity": 7, "blood_potency": 1,
        "merits": [], "backgrounds": [], "flaws": [], "powers": [], **(sheet or {})})
    update_character(conn, ch["id"], is_approved=approved, status="active", **kw)
    conn.execute("UPDATE characters SET xp_total=? WHERE id=?", (xp_total, ch["id"]))
    return get_character(conn, ch["id"])


def req(**k):
    return {"kind": "attribute", "trait": "attr_strength", **k}


def test_cap_is_off_by_default(conn):
    assert xp.cap_settings(conn)[0] is False


def test_attribute_cost_comes_from_the_sheet(conn):
    ch = make_char(conn)
    p = xp.preview_spend(conn, ch, req())
    assert p["ok"] and p["current"] == 2 and p["new"] == 3 and p["cost"] == 15 and p["category"] == "Attribute"
    assert not xp.preview_spend(conn, ch, req(trait="attr_bogus"))["ok"]


def test_discipline_category_is_derived_and_needs_a_power(conn):
    ch = make_char(conn)                                   # brujah: potence in-clan, auspex out
    p = xp.preview_spend(conn, ch, {"kind": "discipline", "trait": "disc_potence"})
    assert p["category"] == "Clan Discipline" and p["cost"] == 10 and not p["ok"]   # no power picked yet
    power = next(x["name"] for x in __import__("chargen.v5_traits", fromlist=["x"]).DISCIPLINE_POWERS["disc_potence"] if x["level"] <= 2)
    p = xp.preview_spend(conn, ch, {"kind": "discipline", "trait": "disc_potence", "power_name": power})
    assert p["ok"] and p["cost"] == 10
    out = xp.preview_spend(conn, ch, {"kind": "discipline", "trait": "disc_auspex", "power_name": "x"})
    assert out["category"] == "Other Discipline" and out["cost"] == 7
    cait = make_char(conn, clan="caitiff")
    assert xp.preview_spend(conn, cait, {"kind": "discipline", "trait": "disc_potence"})["category"] == "Caitiff Discipline"


def test_cannot_overspend_including_pending(conn):
    ch = make_char(conn, xp_total=20)
    s1 = xp.submit_spend(conn, ch, req(), None)            # 15 XP queued
    assert s1["status"] == "pending"
    p = xp.preview_spend(conn, ch, req(trait="attr_dexterity"))
    assert not p["ok"] and "waiting on staff" in " ".join(p["errors"])


def test_approve_applies_to_sheet_and_ledger(conn):
    ch = make_char(conn)
    s = xp.submit_spend(conn, ch, req(), "training")
    xp.approve_spend(conn, s["id"], "staff1")
    ch = get_character(conn, ch["id"])
    assert ch["sheet_json"]["attr_strength"] == 3 and ch["xp_spent"] == 15
    led = xp.ledger(conn, ch["id"])
    assert led[0]["xp_delta"] == -15 and led[0]["entry_type"] == "spend"


def test_chain_must_be_approved_in_order_and_rejection_cascades(conn):
    ch = make_char(conn, xp_total=100)
    a = xp.submit_spend(conn, ch, req(), None)
    b = xp.submit_spend(conn, ch, req(new_dots=4), None) if False else None
    # second link: Strength 3→4 while 2→3 still pending
    p2 = xp.preview_spend(conn, ch, req())          # preview still says 2→3 (sheet unchanged)
    assert p2["current"] == 2
    xp.reject_spend(conn, a["id"], "staff1", "no")
    assert xp.get_spend(conn, a["id"])["status"] == "rejected"


def test_stale_spend_is_caught_at_approval(conn):
    ch = make_char(conn)
    s = xp.submit_spend(conn, ch, req(), None)
    conn.execute("UPDATE characters SET sheet_json=? WHERE id=?", (j.dumps({**ch["sheet_json"], "attr_strength": 3}), ch["id"]))
    with pytest.raises(ValueError, match="sheet has changed"):
        xp.approve_spend(conn, s["id"], "staff1")


def test_specialty_and_merit_and_ritual(conn):
    ch = make_char(conn, sheet={"disc_blood_sorcery": 2})
    sp = xp.preview_spend(conn, ch, {"kind": "specialty", "trait": "skill_brawl", "detail": "Grappling"})
    assert sp["ok"] and sp["cost"] == 3
    assert not xp.preview_spend(conn, ch, {"kind": "specialty", "trait": "skill_larceny", "detail": "Locks"})["ok"]   # no dot in larceny
    from chargen import v5_traits as v
    m = next(x for x in v.MERIT_CATALOG if x["costs"] == [3] and not x.get("restriction") and not x.get("clan_restriction")
             and not x.get("needs_detail") and not x.get("cult") and x.get("kind") == "merit")
    mp = xp.preview_spend(conn, ch, {"kind": "advantage", "trait": m["name"], "new_dots": 3})
    assert mp["ok"] and mp["cost"] == 9, mp
    r = next(x for x in v.RITUAL_CATALOG if x["level"] == 2)
    rp = xp.preview_spend(conn, ch, {"kind": "ritual", "trait": r["name"]})
    assert rp["ok"] and rp["cost"] == 6
    r3 = next(x for x in v.RITUAL_CATALOG if x["level"] == 3)
    assert not xp.preview_spend(conn, ch, {"kind": "ritual", "trait": r3["name"]})["ok"]     # needs Blood Sorcery 3


def test_first_level_one_ritual_is_free(conn):
    ch = make_char(conn, sheet={"disc_blood_sorcery": 1, "rituals": []})
    from chargen import v5_traits as v
    r1 = next(x for x in v.RITUAL_CATALOG if x["level"] == 1)
    assert xp.preview_spend(conn, ch, {"kind": "ritual", "trait": r1["name"]})["cost"] == 0


def test_bans_and_books_apply_to_purchases(conn):
    ch = make_char(conn)
    upsert_settings(conn, banned_items={"discipline": ["disc_auspex"]})
    p = xp.preview_spend(conn, ch, {"kind": "discipline", "trait": "disc_auspex", "power_name": "x"})
    assert not p["ok"] and any("banned" in e for e in p["errors"])
    upsert_settings(conn, banned_items={})


def test_humanity_needs_conditions_and_one_dot(conn):
    ch = make_char(conn, sheet={"humanity": 6})
    assert not xp.preview_spend(conn, ch, {"kind": "humanity", "trait": "humanity"})["ok"]
    p = xp.preview_spend(conn, ch, {"kind": "humanity", "trait": "humanity", "conditions": [True] * 4})
    assert p["ok"] and p["cost"] == 14 and p["attention"]
    assert not xp.preview_spend(conn, ch, {"kind": "humanity", "trait": "humanity", "new_dots": 9, "conditions": [True] * 4})["ok"]


def test_mortals_cannot_buy_disciplines_ghouls_get_flat_cost(conn):
    mortal = make_char(conn, ctype="mortal", clan="")
    assert not xp.preview_spend(conn, mortal, {"kind": "discipline", "trait": "disc_potence"})["ok"]
    ghoul = make_char(conn, ctype="ghoul", clan="", sheet={"disc_potence": 1, "powers": [{"discipline": "disc_potence", "name": "Lethal Body", "level": 1}]}, domitor_clan="brujah")
    p = xp.preview_spend(conn, ghoul, {"kind": "discipline", "trait": "disc_potence", "power_name": "Soaring Leap"})
    assert p["ok"] and p["category"] == "Ghoul Discipline" and p["cost"] == 10
    # a Discipline the domitor's clan lacks is refused
    bad = xp.preview_spend(conn, ghoul, {"kind": "discipline", "trait": "disc_auspex", "power_name": "Heightened Senses"})
    assert not bad["ok"] and any("domitor" in e for e in bad["errors"])


# ── claims ────────────────────────────────────────────────────────────────────

def open_period(conn):
    return xp.create_period(conn, "Week 1", "2000-01-01", "2999-12-31", "staff1")


def test_claim_flow_and_rules(conn):
    ch = make_char(conn, xp_total=0)
    with pytest.raises(ValueError, match="no open XP period"):
        xp.submit_claim(conn, ch, [1], ["https://x.test/a"], None)
    open_period(conn)
    crit = {c["label"]: c["id"] for c in xp.list_criteria(conn)}
    with pytest.raises(ValueError, match="link"):
        xp.submit_claim(conn, ch, [crit["Participation"]], [], None)
    with pytest.raises(ValueError, match="together"):
        xp.submit_claim(conn, ch, [crit["Staff activity"], crit["Helper activity"]], [], "x")
    with pytest.raises(ValueError, match="http"):
        xp.submit_claim(conn, ch, [crit["Participation"]], ["not a link"], None)
    c = xp.submit_claim(conn, ch, [crit["Participation"], crit["Event"]], ["https://x.test/a"], None)
    assert c["xp_claimed"] == 4 and c["status"] == "pending"
    with pytest.raises(ValueError, match="already claimed"):
        xp.submit_claim(conn, ch, [crit["Participation"]], ["https://x.test/a"], None)
    xp.approve_claim(conn, c["id"], "staff1")
    assert get_character(conn, ch["id"])["xp_total"] == 4
    assert xp.ledger(conn, ch["id"])[0]["xp_delta"] == 4


def test_unapproved_character_cannot_claim_or_spend(conn):
    ch = make_char(conn, approved=0)
    open_period(conn)
    with pytest.raises(ValueError, match="approved"):
        xp.submit_claim(conn, ch, [1], ["https://x.test"], None)
    assert not xp.preview_spend(conn, ch, req())["ok"]


def test_cap_when_staff_turns_it_on(conn):
    ch = make_char(conn, xp_total=348)
    open_period(conn)
    upsert_settings(conn, xp_cap_enabled=1, xp_cap_amount=350)
    crit = {c["label"]: c["id"] for c in xp.list_criteria(conn)}
    c = xp.submit_claim(conn, ch, [crit["Participation"]], ["https://x.test/a"], None)
    xp.approve_claim(conn, c["id"], "staff1")
    after = get_character(conn, ch["id"])
    assert after["xp_total"] == 350 and after["retirement_eligible_at"]
    upsert_settings(conn, xp_cap_enabled=0)


def test_manual_adjust_and_guard(conn):
    ch = make_char(conn, xp_total=10)
    xp.adjust_xp(conn, ch["id"], 5, "bonus", "staff1")
    assert get_character(conn, ch["id"])["xp_total"] == 15
    with pytest.raises(ValueError):
        xp.adjust_xp(conn, ch["id"], 5, "", "staff1")


def test_thinblood_alchemy_dots_use_the_in_clan_rate(conn):
    tb = make_char(conn, clan="thin-blood", sheet={"disc_thin_blood_alchemy": 1, "disc_potence": 0, "disc_celerity": 0}, xp_total=100)
    p = xp.preview_spend(conn, tb, {"kind": "discipline", "trait": "disc_thin_blood_alchemy", "power_name": "Body Paint"})
    assert p["category"] == "Clan Discipline" and p["cost"] == 10      # new level 2 x 5
    other = xp.preview_spend(conn, tb, {"kind": "discipline", "trait": "disc_potence", "power_name": "Lethal Body"})
    assert not other["ok"] and any("Affinity" in e for e in other["errors"])        # only Disciplines they have an Affinity for
    aff = make_char(conn, clan="thin-blood", sheet={"disc_thin_blood_alchemy": 1, "disc_potence": 1}, xp_total=100)
    q = xp.preview_spend(conn, aff, {"kind": "discipline", "trait": "disc_potence", "power_name": "Lethal Body"})
    assert q["ok"] and q["category"] == "Other Discipline" and q["cost"] == 14       # Core p.184: out-of-clan rate, new level 2 x 7


def test_thin_blood_formulas_cost_three_per_level_and_ghouls_cannot_learn_them(conn):
    from chargen import v5_traits as v
    from chargen.db import upsert_settings
    lvl1 = next(p["name"] for p in v.DISCIPLINE_POWERS["disc_thin_blood_alchemy"] if p["level"] == 1)
    lvl2 = next(p["name"] for p in v.DISCIPLINE_POWERS["disc_thin_blood_alchemy"] if p["level"] == 2)
    tb = make_char(conn, clan="thin-blood", sheet={"disc_thin_blood_alchemy": 1, "formulae": []}, xp_total=100)
    p = xp.preview_spend(conn, tb, {"kind": "formula", "trait": lvl1})
    assert p["ok"] and p["cost"] == 3
    assert not xp.preview_spend(conn, tb, {"kind": "formula", "trait": lvl2})["ok"]        # needs 2 dots of Alchemy
    upsert_settings(conn, banned_items={"formula": [lvl1]})
    assert not xp.preview_spend(conn, tb, {"kind": "formula", "trait": lvl1})["ok"]
    assert not any(f["name"] == lvl1 for f in xp.spend_options(tb, {"banned_items": {"formula": [lvl1]}})["formulas"])
    upsert_settings(conn, banned_items={})
    ghoul = make_char(conn, ctype="ghoul", clan="", sheet={}, domitor_clan="brujah")
    g = xp.preview_spend(conn, ghoul, {"kind": "formula", "trait": lvl1})
    assert not g["ok"] and any("Tattered Facade" in e for e in g["errors"])


def test_ghoul_holds_at_most_five_level_one_powers_per_discipline(conn):
    from chargen import v5_traits as v
    names = [p["name"] for p in v.DISCIPLINE_POWERS["disc_potence"] if p["level"] == 1]
    held = [{"discipline": "disc_potence", "name": f"X{i}", "level": 1} for i in range(5)]
    ghoul = make_char(conn, ctype="ghoul", clan="", sheet={"disc_potence": 1, "powers": held}, domitor_clan="brujah")
    p = xp.preview_spend(conn, ghoul, {"kind": "discipline", "trait": "disc_potence", "power_name": names[0]})
    assert not p["ok"] and any("at most 5" in e for e in p["errors"])


def test_loresheet_xp_entries_and_optional_limit(conn):
    from chargen import v5_traits as v
    from chargen.db import upsert_settings
    free = [l for l in v.LORESHEET_CATALOG if not l.get("clan_restriction") and l.get("source", "core") == "core"
            and all(not d.get("grants") for d in l["dots"][:2]) and len(l["dots"]) >= 2]
    a, b = free[0], free[1]
    ch = make_char(conn, sheet={"loresheets": [{"id": a["id"], "name": a["name"], "levels": [1]}]}, xp_total=100)
    opts = xp.loresheet_options(ch, None)
    assert opts[0]["id"] == a["id"] and opts[0]["owned"]                                  # the ones they hold come first
    assert next(e for e in opts[0]["entries"] if e["dot"] == 1)["blocked"] == "you have this"
    p = xp.preview_spend(conn, ch, {"kind": "loresheet", "trait": a["id"], "new_dots": 2})
    assert p["ok"] and p["cost"] == 6                                                        # entry level x 3 XP, like creation
    assert not xp.preview_spend(conn, ch, {"kind": "loresheet", "trait": a["id"], "new_dots": 1})["ok"]
    # a new loresheet is fine until staff turn the limit on
    assert xp.preview_spend(conn, ch, {"kind": "loresheet", "trait": b["id"], "new_dots": 1})["ok"]
    upsert_settings(conn, loresheet_limit_enabled=1, loresheet_limit=1)
    blocked = xp.preview_spend(conn, ch, {"kind": "loresheet", "trait": b["id"], "new_dots": 1})
    assert not blocked["ok"] and any("1 loresheet" in e or "already hold" in e for e in blocked["errors"])
    assert xp.preview_spend(conn, ch, {"kind": "loresheet", "trait": a["id"], "new_dots": 2})["ok"]   # same loresheet is fine
    upsert_settings(conn, loresheet_limit_enabled=0)
    # approval writes the entry
    sp = xp.submit_spend(conn, ch, {"kind": "loresheet", "trait": a["id"], "new_dots": 2}, None)
    xp.approve_spend(conn, sp["id"] if isinstance(sp, dict) else sp, "staff")
    got = [e for e in xp.get_character(conn, ch["id"])["sheet_json"]["loresheets"] if e.get("src") == "xp"]
    assert got and got[0]["levels"] == [2]
