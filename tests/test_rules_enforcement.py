"""Server-side enforcement: power prerequisites/amalgams, clan-limited merits,
predator locks, return-for-changes, Ingrained flag."""
import json as j
import re

from chargen.db import get_db, upsert_settings
from chargen.v5_traits import (effective_clan_disciplines, validate_merit_rules,
                               validate_powers, validate_ritual_prereqs)
from tests.conftest import csrf
from tests.test_flow import raw_traits, submit


def _pow(disc, name, level):
    return {"discipline": disc, "name": name, "level": level}


def _amalgam_power():
    from chargen.v5_traits import DISCIPLINE_POWERS
    for disc, lst in DISCIPLINE_POWERS.items():
        for p in lst:
            if p.get("amalgam") and p["level"] == 3:
                return disc, p
    raise AssertionError("no level-3 amalgam power in catalog")


def test_amalgam_is_enforced_on_the_server():
    disc, p = _amalgam_power()
    a = p["amalgam"][0]
    sheet = {disc: 3, "powers": [_pow(disc, "x1", 1), _pow(disc, "x2", 2), _pow(disc, p["name"], 3)]}
    # filler L1/L2 names must exist or be free text; free text has no catalog level -> uses stored level
    assert any("amalgam" in e for e in validate_powers(sheet))
    sheet[a["discipline"]] = a["level"]
    assert not any("amalgam" in e for e in validate_powers(sheet))


def test_one_power_per_dot_of_that_level_or_lower():
    """Core p.244: each dot gives one power at that level or below."""
    d = "disc_auspex"
    assert validate_powers({d: 2, "powers": [_pow(d, "Sense the Unseen", 1), _pow(d, "Premonition", 2)]}) == []
    assert validate_powers({d: 2, "powers": [_pow(d, "a", 1), _pow(d, "b", 1)]}) == []
    assert validate_powers({d: 2, "powers": [_pow(d, "a", 2), _pow(d, "b", 2)]})          # L2+L2 with 2 dots
    assert validate_powers({d: 1, "powers": [_pow(d, "a", 1), _pow(d, "b", 1)]})          # more powers than dots
    # No level-2 required before a level-3 (the old "chain" rule was wrong):
    assert validate_powers({d: 3, "powers": [_pow(d, "a", 1), _pow(d, "b", 1), _pow(d, "c", 3)]}) == []


def test_named_prerequisite_power():
    sheet = {"disc_dominate": 3, "powers": [_pow("disc_dominate", "Cloud Memory", 1),
                                           _pow("disc_dominate", "Compel", 2),
                                           _pow("disc_dominate", "Chain of Command", 3)]}
    assert any("Mesmerize" in e for e in validate_powers(sheet))


def test_ceremony_needs_one_of_its_oblivion_powers():
    sheet = {"ceremonies": [{"name": "Misfortune's Hand", "level": 3}], "powers": []}
    assert validate_ritual_prereqs(sheet)
    sheet["powers"] = [_pow("disc_oblivion", "Touch of Oblivion", 3)]
    assert not validate_ritual_prereqs(sheet)


def test_protean_sorcerer_and_oblivions_corruption():
    only_ministry = {"merits": [{"name": "Oblivion's Corruption", "dots": 0}]}
    assert validate_merit_rules(only_ministry, "ministry") == []
    assert validate_merit_rules(only_ministry, "brujah")
    both = {"merits": [{"name": "Oblivion's Corruption", "dots": 0},
                       {"name": "Protean Sorcerer", "dots": 0}]}
    assert any("can't be combined" in e for e in validate_merit_rules(both, "ministry"))
    assert validate_merit_rules({"merits": [{"name": "Protean Sorcerer", "dots": 0}]}, "tzimisce") == []
    assert validate_merit_rules({"merits": [{"name": "Protean Sorcerer", "dots": 0}]}, "ventrue")
    base = effective_clan_disciplines("ministry", [])
    assert "disc_protean" in base
    swapped = effective_clan_disciplines("ministry", ["oblivion's corruption"])
    assert "disc_oblivion" in swapped and "disc_protean" not in swapped
    assert "disc_blood_sorcery" in effective_clan_disciplines("gangrel", ["protean sorcerer"])


def test_wizard_blocks_both_ministry_merits(client_factory):
    c = client_factory("player")
    r = submit(c, "Dual", clan="ministry",
               **{**raw_traits("ministry", xp=0),
                  "xp_buys": _buys(("attr", "attr_wits", 15)), "attr_wits": "3",
                  "merits": j.dumps([{"name": "Protean Sorcerer", "dots": 0},
                                     {"name": "Oblivion's Corruption", "dots": 0}])})
    assert r.status_code == 200 and "can&#39;t be combined" in r.text or "can't be combined" in r.text


def test_wizard_rejects_unmet_amalgam_power(client_factory):
    disc, p = _amalgam_power()
    c = client_factory("player")
    t = raw_traits("brujah")
    t[disc] = "3"
    t["powers"] = j.dumps([_pow(disc, "a", 1), _pow(disc, "b", 2), _pow(disc, p["name"], 3)])
    r = c.post("/characters/new", data={"_csrf": csrf(c), "name": "Amal", "clan": "brujah",
                                        "character_type": "kindred", "character_tier": "neonate", **t},
               follow_redirects=False)
    assert r.status_code == 200 and "amalgam" in r.text


def test_predator_lock_and_unlock(client_factory):
    player, staff = client_factory("player"), client_factory("staff")
    page = player.get("/characters/new").text
    assert '<option value="Tithe Collector">' not in page
    r = staff.post("/staff/settings", data={"_csrf": csrf(staff), "creation_mode": "guided",
                                            "max_chars_per_player": "0",
                                            "unlock_predator_Tithe Collector": "on"},
                   follow_redirects=False)
    assert r.status_code == 303
    assert '<option value="Tithe Collector">' in player.get("/characters/new").text
    staff.post("/staff/settings", data={"_csrf": csrf(staff), "creation_mode": "guided",
                                        "max_chars_per_player": "0"}, follow_redirects=False)
    assert '<option value="Tithe Collector">' not in player.get("/characters/new").text
    r = submit(player, "Locked", predator_type="Tithe Collector")
    assert r.status_code == 200 and "locked" in r.text


def test_return_for_changes_banner_and_resubmit(client_factory):
    player, staff = client_factory("player"), client_factory("staff")
    r = submit(player, "Kickback")
    assert r.status_code == 303
    cid = int(r.headers["location"].rstrip("/").split("/")[-1]) if "/characters/" in r.headers["location"] else None
    if cid is None:
        with get_db() as conn:
            cid = conn.execute("SELECT id FROM characters WHERE name='Kickback'").fetchone()["id"]
    staff.get(f"/staff/characters/{cid}")
    staff.post(f"/staff/characters/{cid}/reject",
               data={"_csrf": csrf(staff), "reason": "Fix the skills", "sections": ["Skills", "Attributes"]},
               follow_redirects=False)
    page = player.get(f"/characters/{cid}/resume-draft", follow_redirects=True)
    assert "Fix the skills" in page.text and "Skills, Attributes" in page.text
    r = submit(player, "Kickback", draft_id=str(cid))
    assert r.status_code == 303
    with get_db() as conn:
        row = conn.execute("SELECT is_draft, rejected_at FROM characters WHERE id=?", (cid,)).fetchone()
    assert not row["is_draft"] and not row["rejected_at"]


def test_staff_can_set_ingrained(client_factory):
    player, staff = client_factory("player"), client_factory("staff")
    r = submit(player, "Ingr")
    with get_db() as conn:
        cid = conn.execute("SELECT id FROM characters WHERE name='Ingr'").fetchone()["id"]
    staff.post(f"/staff/characters/{cid}/set-ingrained",
               data={"_csrf": csrf(staff), "discipline": "disc_celerity"}, follow_redirects=False)
    with get_db() as conn:
        row = conn.execute("SELECT has_ingrained_flaw, ingrained_discipline FROM characters WHERE id=?",
                           (cid,)).fetchone()
    assert row["has_ingrained_flaw"] and row["ingrained_discipline"] == "disc_celerity"


def test_thinblood_and_caitiff_are_offered(client_factory):
    page = client_factory("player").get("/characters/new").text
    assert "Caitiff" in page and "Thin-Blood" in page


# ── Ingrained flaw, occult swap, predator gating (this round) ────────────────
from chargen.v5_traits import predator_grant_options, validate_ingrained


def test_ingrained_rank_rules():
    base = {"disc_dominate": 4}
    ok = {**base, "powers": [_pow("disc_dominate", "Cloud Memory", 1) | {"ingrained": True},
                             _pow("disc_dominate", "Compel", 2) | {"ingrained": True}]}
    assert validate_ingrained(ok, "ventrue", True, "disc_dominate") == []
    too_many = {**base, "powers": [_pow("disc_dominate", "a", 2) | {"ingrained": True},
                                   _pow("disc_dominate", "b", 2) | {"ingrained": True}]}
    assert any("3 ranks" in e for e in validate_ingrained(too_many, "ventrue", True, "disc_dominate"))
    assert any("at least 3 dots" in e for e in validate_ingrained({"disc_dominate": 2}, "ventrue", True, "disc_dominate"))
    assert any("clan Discipline" in e for e in validate_ingrained({"disc_celerity": 3}, "ventrue", True, "disc_celerity"))
    assert validate_ingrained({"disc_celerity": 3}, "caitiff", True, "disc_celerity") == []
    assert validate_ingrained(ok, "ventrue", False, None)          # powers without the flaw
    assert validate_ingrained({}, "ventrue", True, None)           # flaw without a Discipline


def test_ingrained_powers_dont_use_slots_or_levels():
    sheet = {"disc_dominate": 3,
             "powers": [_pow("disc_dominate", "Cloud Memory", 1), _pow("disc_dominate", "Compel", 2),
                        _pow("disc_dominate", "Mesmerize", 3),
                        _pow("disc_dominate", "Dementation Extra", 4) | {"ingrained": True}]}
    assert not [e for e in validate_powers(sheet) if "Dementation" in e]


def test_predator_clan_restrictions():
    opts = ["disc_blood_sorcery", "disc_oblivion", "disc_obfuscate"]
    bagger = {"disc_blood_sorcery": ["tremere", "banu-haqim"], "disc_oblivion": ["hecata"]}
    assert predator_grant_options(opts, "brujah", restrict=bagger) == ["disc_obfuscate"]
    assert predator_grant_options(opts, "tremere", restrict=bagger) == ["disc_blood_sorcery", "disc_obfuscate"]
    assert predator_grant_options(opts, "hecata", restrict=bagger) == ["disc_oblivion", "disc_obfuscate"]
    # Without a printed restriction (Graverobber-style) any clan may take it ...
    assert predator_grant_options(["disc_fortitude", "disc_oblivion"], "brujah") == ["disc_fortitude", "disc_oblivion"]
    # ... unless the optional occult rules are on (Courts of the Damned p.166).
    assert predator_grant_options(["disc_fortitude", "disc_oblivion"], "brujah", strict=True) == ["disc_fortitude"]
    assert "disc_oblivion" in predator_grant_options(["disc_oblivion"], "lasombra", strict=True)
    assert "disc_blood_sorcery" in predator_grant_options(opts, "gangrel", ["protean sorcerer"], strict=True)


def test_occult_merits_need_the_setting_and_stay_off_the_legacy_list(client_factory):
    from chargen.db import upsert_settings
    player = client_factory("player")
    t = raw_traits("ministry", xp=0)
    t.update(xp_buys=_buys(("attr", "attr_wits", 15)), attr_wits="3")
    t["merits"] = j.dumps([{"name": "Protean Sorcerer", "dots": 0}])
    t.update({"disc_celerity": "0", "disc_potence": "0", "disc_presence": "1", "disc_obfuscate": "2"})
    with get_db() as conn:
        upsert_settings(conn, optional_occult_rules=0)
    r = submit(player, "NoRule", clan="ministry", **{k: v for k, v in t.items()})
    assert r.status_code == 200 and "enabled" in r.text and "optional rules" in r.text
    with get_db() as conn:
        upsert_settings(conn, optional_occult_rules=1)
    r = submit(player, "WithRule", clan="ministry", **{k: v for k, v in t.items()})
    assert r.status_code == 303, re.findall(r"(?:Disciplines must|Attributes must|Skills|can.t be|needs|only available|Choose|Ingrained|isn.t)[^<]{0,160}", r.text)[:6]
    with get_db() as conn:
        upsert_settings(conn, optional_occult_rules=0)


def test_thinblood_merits_and_flaws_must_be_equal_one_to_three():
    from chargen.v5_traits import MERIT_CATALOG, FLAW_CATALOG, validate_chargen_raw
    tm = [m["name"] for m in MERIT_CATALOG if m.get("restriction") == "thinblood"]
    tf = [f["name"] for f in FLAW_CATALOG if f.get("restriction") == "thinblood"]
    def errs(m, f):
        sheet = {"merits": [{"name": n, "dots": 1} for n in tm[:m]],
                 "flaws": [{"name": n, "dots": 1} for n in tf[:f]]}
        return [e for e in validate_chargen_raw(sheet, clan="thin-blood", advantage_pool=7,
                                                flaw_cap=2, flaw_min=0) if ("Thin-Blood" in e or "Thin-bloods take" in e) and "Alchemy" not in e]
    assert errs(1, 1) == [] and errs(3, 3) == []
    assert errs(0, 0)                    # at least one pair
    assert errs(2, 1) and errs(1, 2)     # unequal either way
    assert errs(4, 4)                    # more than three


def test_thinblood_exclusions_from_core_p183():
    from chargen.v5_traits import MERIT_CATALOG, FLAW_CATALOG
    by = {x["name"]: x for x in MERIT_CATALOG + FLAW_CATALOG}
    for a, b in (("Dead Flesh", "Lifelike"), ("Mortal Frailty", "Vampiric Resilience"),
                 ("Shunned by the Anarchs", "Anarch Comrades")):
        assert b in by[a]["excludes"] and a in by[b]["excludes"]


def test_ceremony_names_match_the_players_guide():
    from chargen.v5_traits import CEREMONY_CATALOG, DISCIPLINE_POWERS
    powers = {p["name"] for ps in DISCIPLINE_POWERS.values() for p in ps}
    assert "Where the Veil Thins" in powers and "Where the Shroud Thins" not in powers
    for c in CEREMONY_CATALOG:
        for r in c.get("prerequisite_powers") or []:
            assert r in powers, (c["name"], r)


# ── Starting XP cap, loresheet clan limits, staff warnings ───────────────────
def _buys(*items):
    return j.dumps([{"cat": c, "key": k, "label": k, "cost": cost} for c, k, cost in items])


def test_starting_xp_cannot_be_overspent(client_factory):
    c = client_factory("player")
    # Neonate pool is 15. Raise attr_wits 2->3 (15 XP) and skill_awareness 1->2 (6) = 21.
    t = raw_traits("brujah")
    t["attr_wits"] = "4"; t["skill_awareness"] = "2"
    r = submit(c, "Over", xp_buys=_buys(("attr", "attr_wits", 15), ("attr", "attr_wits", 20),
                                        ("skill", "skill_awareness", 6)), **{k: v for k, v in t.items() if k.startswith(("attr_wits", "skill_awareness"))})
    assert r.status_code == 200 and "Starting XP" in r.text


def test_xp_cost_cannot_be_underreported(client_factory):
    c = client_factory("player")
    t = {"attr_wits": "3"}          # base spread has Wits 2, so one bought dot = 3 x 5 = 15
    r = submit(c, "Cheat", xp_buys=_buys(("attr", "attr_wits", 1)), **t)
    assert r.status_code == 200 and "lower than the rules allow" in r.text


def test_exact_pool_is_allowed_and_total_is_recomputed(client_factory):
    c = client_factory("player")
    r = submit(c, "Exact", xp_buys=_buys(("attr", "attr_wits", 15)), xp_spent="1", attr_wits="3",
               disc_presence="0")
    assert r.status_code == 303
    with get_db() as conn:
        row = conn.execute("SELECT sheet_json FROM characters WHERE name='Exact'").fetchone()
    assert j.loads(row["sheet_json"])["xp_spent"] == 15


def test_clan_limited_loresheet_is_enforced(client_factory):
    from chargen.v5_traits import LORESHEET_CATALOG
    hecata = next(l for l in LORESHEET_CATALOG if l.get("clan_restriction") == ["Hecata"])
    c = client_factory("player")
    r = submit(c, "Wrong Clan", loresheets=j.dumps([{"id": hecata["id"], "name": hecata["name"], "levels": [1]}]))
    assert r.status_code == 200 and "only for" in r.text


def test_staff_review_flags_st_permission_loresheets(client_factory):
    from chargen.v5_traits import LORESHEET_CATALOG
    free = next(l for l in LORESHEET_CATALOG if not l.get("clan_restriction") and l.get("requires_st_permission"))
    player, staff = client_factory("player"), client_factory("staff")
    r = submit(player, "Lore", merits="[]",
               loresheets=j.dumps([{"id": free["id"], "name": free["name"], "levels": [1]}]))
    assert r.status_code == 303, r.text[:200]
    with get_db() as conn:
        cid = conn.execute("SELECT id FROM characters WHERE name='Lore'").fetchone()["id"]
    page = staff.get(f"/staff/characters/{cid}").text
    assert "needs Storyteller approval" in page and free["name"] in page


# ── Loresheet Discipline access, Low/High Clan, Mawla ────────────────────────
from chargen.db import DEFAULT_LOW_CLANS, low_clans
from chargen.v5_traits import (effective_clan_disciplines as _eff, loresheet_access,
                               low_clan_disciplines, validate_discipline_access)

_LOW = list(DEFAULT_LOW_CLANS)


def _ls(lid, *levels):
    return {"id": lid, "levels": list(levels)}


def test_default_low_clans_follow_the_chronicle_list():
    assert "brujah" not in low_clans({}) and "salubri" in low_clans({})
    assert low_clans({"low_clans": ["brujah"]}) == ["brujah"]


def test_out_of_clan_discipline_needs_a_mawla():
    sheet = {"disc_potence": 1, "backgrounds": []}
    assert any("Mawla" in e for e in validate_discipline_access(sheet, "toreador", _LOW))
    sheet["backgrounds"] = [{"name": "Mawla", "dots": 1}]
    assert validate_discipline_access(sheet, "toreador", _LOW) == []
    # in-clan, the predator's free dot, and clanless need no teacher
    assert validate_discipline_access({"disc_auspex": 2}, "toreador", _LOW) == []
    assert validate_discipline_access({"disc_potence": 1, "predator_choices": {"d0": "disc_potence"}},
                                      "toreador", _LOW) == []
    assert validate_discipline_access({"disc_potence": 1}, "caitiff", _LOW) == []


def test_in_clan_loresheet_dot_waives_the_teacher_and_the_cost():
    sheet = {"disc_protean": 2, "loresheets": [_ls("descendant-of-baron-vollgirre", 2)]}
    assert any("Mawla" in e for e in validate_discipline_access({"disc_protean": 2}, "toreador", _LOW))
    assert validate_discipline_access(sheet, "toreador", _LOW) == []
    assert "disc_protean" in _eff("toreador", [], loresheet_access(sheet, "toreador", _LOW))


def test_kerwiya_waives_the_teacher_but_not_the_cost():
    sheet = {"disc_obfuscate": 1, "loresheets": [_ls("descendant-of-kerwiya", 1)]}
    assert validate_discipline_access(sheet, "gangrel", _LOW) == []
    assert "disc_obfuscate" not in (_eff("gangrel", [], loresheet_access(sheet, "gangrel", _LOW)) or [])


def test_trade_among_equals_needs_a_pick_a_mawla_and_a_low_clan():
    sheet = {"loresheets": [_ls("low-clan", 4)]}
    assert any("choose which Discipline" in e for e in validate_discipline_access(sheet, "gangrel", _LOW))
    opts = low_clan_disciplines("gangrel", _LOW)
    assert "disc_animalism" not in opts and "disc_potence" in opts       # own Disciplines excluded
    sheet.update({"discipline_access_picks": {"ls:low-clan:4": "disc_potence"}, "disc_potence": 1})
    assert any("Mawla" in e for e in validate_discipline_access(sheet, "gangrel", _LOW))
    sheet["backgrounds"] = [{"name": "Mawla", "dots": 1}]
    assert validate_discipline_access(sheet, "gangrel", _LOW) == []
    assert "disc_potence" in _eff("gangrel", [], loresheet_access(sheet, "gangrel", _LOW))
    # a High Clan or clanless character can't take it
    assert any("Low Clan" in e for e in validate_discipline_access(sheet, "ventrue", _LOW))
    assert any("Low Clan" in e for e in validate_discipline_access(sheet, "caitiff", _LOW))


def test_high_clan_loresheet_follows_the_staff_list():
    sheet = {"loresheets": [_ls("high-clan", 1)]}
    assert validate_discipline_access(sheet, "ventrue", _LOW) == []
    assert any("High Clan" in e for e in validate_discipline_access(sheet, "nosferatu", _LOW))
    assert validate_discipline_access(sheet, "brujah", _LOW) == []        # High in this domain


def test_clan_limits_added_to_vasantasena_and_dracula():
    from chargen.v5_traits import validate_loresheets
    assert validate_loresheets({"loresheets": [_ls("descendant-of-vasantasena", 1)]}, "toreador")
    assert not validate_loresheets({"loresheets": [_ls("descendant-of-vasantasena", 1)]}, "malkavian")
    assert validate_loresheets({"loresheets": [_ls("descendant-of-dracula", 1)]}, "ventrue")


def test_at_most_five_unspent_starting_xp(client_factory):
    c = client_factory("player")
    none_spent = submit(c, "Hoarder", **raw_traits(xp=0), xp_buys="[]")
    assert none_spent.status_code == 200 and "unspent" in none_spent.text


def test_unspent_limit_allows_carrying_five():
    from chargen.db import MAX_BANKED_XP
    from chargen.routes.player import _unspent_errors
    assert MAX_BANKED_XP == 5
    assert _unspent_errors(10, "kindred", "neonate", {}, False, True) == []
    assert _unspent_errors(9, "kindred", "neonate", {}, False, True)
    assert _unspent_errors(30, "kindred", "ancilla", {}, False, True) == []
    assert _unspent_errors(29, "kindred", "ancilla", {}, False, True)
    assert _unspent_errors(0, "kindred", "neonate", {}, False, False) == []     # Open mode
    assert _unspent_errors(0, "kindred", "neonate", {}, True, True) == []       # In Memoriam


# ── Mystic of the Void and the free Level 1 ritual / ceremony ───────────────
def _oblivion_powers():
    from chargen.v5_traits import DISCIPLINE_POWERS
    return {p["level"]: p["name"] for p in reversed(DISCIPLINE_POWERS["disc_oblivion"])}


def test_mystic_of_the_void_rules():
    from chargen.v5_traits import validate_mystic
    lv = _oblivion_powers()
    base = {"merits": [{"name": "Mystic of the Void", "dots": 1}], "disc_oblivion": 2,
            "powers": [], "mystic_powers": [lv[1]]}
    assert validate_mystic(base, "hecata") == []
    assert validate_mystic({**base, "mystic_powers": []}, "hecata")              # must choose
    assert validate_mystic({**base, "mystic_powers": [lv[3]]}, "hecata")         # above Oblivion rating
    assert validate_mystic({**base, "powers": [{"name": lv[1], "level": 1}]}, "hecata")   # already known
    two = {**base, "merits": [{"name": "Mystic of the Void", "dots": 2}], "mystic_powers": [lv[1], lv[2], "Ashes to Ashes"]}
    assert any("only for Hecata" in e for e in validate_mystic(two, "toreador"))
    assert not any("only for Hecata" in e for e in validate_mystic(two, "lasombra"))
    assert validate_mystic({"mystic_powers": [lv[1]]}, "hecata")                 # no merit


def test_mystic_counts_for_ceremony_prerequisites():
    from chargen.v5_traits import validate_ritual_prereqs
    sheet = {"ceremonies": [{"name": "Gift of False Life", "level": 1}], "powers": []}
    sheet["ceremonies"][0]["name"] = "The Gift of False Life"
    assert validate_ritual_prereqs(sheet)
    assert validate_ritual_prereqs({**sheet, "mystic_powers": ["Ashes to Ashes"]}) == []


def test_free_level_one_ritual_and_ceremony_are_required_at_creation():
    from chargen.v5_traits import validate_creation_rituals
    assert validate_creation_rituals({"disc_blood_sorcery": 1})
    assert validate_creation_rituals({"disc_blood_sorcery": 1, "rituals": [{"name": "x", "level": 1}]}) == []
    assert validate_creation_rituals({"disc_blood_sorcery": 1,
                                      "rituals": [{"name": "x", "level": 1}, {"name": "y", "level": 1}]})
    assert validate_creation_rituals({"disc_oblivion": 2, "ceremonies": [{"name": "c", "level": 2}]})
    assert validate_creation_rituals({"disc_oblivion": 2, "ceremonies": [{"name": "c", "level": 1}]}) == []
    assert validate_creation_rituals({"disc_celerity": 3}) == []


# ── Loresheet specialty grants ───────────────────────────────────────────────
def _spec(gkey, sid, skill, name):
    return {"skill": skill, "name": name, "src": "loresheet", "gkey": gkey, "sid": sid}


def test_loresheet_specialty_grants_are_checked():
    from chargen.v5_traits import validate_loresheet_specialties as v
    base = {"loresheets": [_ls("nashville-sewers", 1)]}
    assert v(base)                                                   # nothing chosen yet
    ok = {**base, "specialties": [_spec("ls:nashville-sewers:1", "0.0", "skill_streetwise", "Sewer Echoes")]}
    assert v(ok) == []
    bad = {**base, "specialties": [_spec("ls:nashville-sewers:1", "0.0", "skill_streetwise", "Other")]}
    assert v(bad)
    assert v({"loresheets": [{**_ls("nashville-sewers", 1), "src": "xp"}]}) == []   # XP-bought: no creation grant


def test_loresheet_specialty_options_and_counts():
    from chargen.v5_traits import validate_loresheet_specialties as v
    g = "ls:descendant-of-the-ankou:1"
    sheet = {"loresheets": [_ls("descendant-of-the-ankou", 1)]}
    three = [_spec(g, "0.0", "skill_brawl", "Fangs"), _spec(g, "0.1", "skill_melee", "Blades"),
             _spec(g, "0.2", "skill_science", "Hematology")]
    assert v({**sheet, "specialties": three}) == []
    assert v({**sheet, "specialties": three[:2]})                    # needs three
    assert v({**sheet, "specialties": three[:2] + [_spec(g, "0.2", "skill_brawl", "Fangs")]})   # duplicate
    assert v({**sheet, "specialties": three[:2] + [_spec(g, "0.2", "skill_occult", "Hematology")]})  # wrong skill


def test_loresheet_can_grant_an_extra_free_ritual():
    from chargen.v5_traits import validate_creation_rituals
    two = {"disc_blood_sorcery": 2, "rituals": [{"name": "a", "level": 1}, {"name": "b", "level": 2}]}
    assert validate_creation_rituals(two)
    assert validate_creation_rituals({**two, "loresheets": [_ls("descendant-of-al-ashrad", 5)]}) == []
    assert validate_creation_rituals({**two, "loresheets": [{**_ls("descendant-of-al-ashrad", 5), "src": "xp"}]})


# ── Required detail boxes and the creation dot cap ───────────────────────────
def test_named_traits_need_their_detail_filled_in():
    from chargen.v5_traits import validate_details
    for name in ("Contacts", "Mawla", "Allies", "Enemy", "Dark Secret", "Prey Exclusion", "Status"):
        key = "flaws" if name in ("Enemy", "Dark Secret", "Prey Exclusion") else "backgrounds"
        assert validate_details({key: [{"name": name, "dots": 1}]}), name
        assert validate_details({key: [{"name": name, "dots": 1, "detail": "x"}]}) == [], name
    assert validate_details({"backgrounds": [{"name": "Haven", "dots": 1}]}) == []       # Haven needs none
    assert validate_details({"backgrounds": [{"name": "Contacts", "dots": 1, "src": "predator"}]}) == []


def test_nothing_above_the_creation_cap():
    from chargen.db import creation_max_dots
    from chargen.v5_traits import validate_creation_max
    assert creation_max_dots({}) == 4 and creation_max_dots({"creation_max_dots": 5}) == 5
    assert validate_creation_max({"attr_wits": 5}, 4)
    assert validate_creation_max({"attr_wits": 4, "skill_brawl": 4, "disc_potence": 3}, 4) == []
    assert validate_creation_max({"backgrounds": [{"name": "Resources", "dots": 5}]}, 4)
    assert validate_creation_max({"loresheets": [{"id": "low-clan", "name": "Low Clan", "levels": [5]}]}, 4)
    assert validate_creation_max({"loresheets": [{"id": "low-clan", "name": "Low Clan", "levels": [5]}]}, 5) == []
    assert validate_creation_max({"flaws": [{"name": "Enemy", "dots": 5}]}, 4) == []     # flaws aren't capped


def test_discipline_cap_can_differ_from_the_rest():
    from chargen.db import creation_max_disc
    from chargen.v5_traits import validate_creation_max
    assert creation_max_disc({}) == 4 and creation_max_disc({"creation_max_disc": 3}) == 3
    sheet = {"disc_potence": 4, "attr_wits": 4, "skill_brawl": 4}
    assert validate_creation_max(sheet, 4) == []
    errs = validate_creation_max(sheet, 4, 3)
    assert len(errs) == 1 and "Potence" in errs[0] and "3" in errs[0]


def test_loresheet_grants_added_in_the_flaw_sweep():
    from chargen.v5_traits import get_loresheet
    def g(i, dot): return next(x for x in get_loresheet(i)["dots"] if x["dot"] == dot).get("grants") or []
    assert any(x["kind"] == "choice" and x["dots"] == 3 for x in g("cainite-heresy", 2))
    assert any(x["kind"] == "flaw" and x["name"] == "Shunned" for x in g("temple-of-boom-contract", 5))


def test_merit_flaw_sweep():
    # exclusions hold both ways, wherever the catalog lists them
    a = {"merits": [{"name": "Surgery", "dots": 1}], "flaws": [{"name": "No Haven", "dots": 1}]}
    assert any("can't be combined" in e for e in validate_merit_rules(a, "brujah"))
    # type-restricted entries
    tb = {"merits": [{"name": "Day Drinker", "dots": 1}]}
    assert validate_merit_rules(tb, "brujah") and validate_merit_rules(tb, "thin-blood") == []
    cf = {"flaws": [{"name": "Muddled Blood", "dots": 1}]}
    assert validate_merit_rules(cf, "ventrue") and validate_merit_rules(cf, "caitiff") == []
    assert validate_merit_rules({"merits": [{"name": "Blood Empathy", "dots": 2}]}, "caitiff")
    # entries granted by a predator type / loresheet are exempt
    assert validate_merit_rules({"merits": [{"name": "Day Drinker", "dots": 1, "src": "predator"}]}, "brujah") == []
    # more traits that need their detail box
    from chargen.v5_traits import validate_details
    for nm in ("Life Debt", "Minor Boon", "Linguistics", "Banned From...", "Clan Curse", "Cursed Object"):
        bucket = "flaws" if nm in ("Life Debt", "Banned From...", "Clan Curse", "Cursed Object") else "merits"
        assert validate_details({bucket: [{"name": nm, "dots": 1}]}), nm
        assert validate_details({bucket: [{"name": nm, "dots": 1, "detail": "x"}]}) == [], nm


def test_cult_merits_need_the_right_cult():
    from chargen.v5_traits import validate_cult_traits
    gardener = {"merits": [{"name": "Gardener", "dots": 1}]}
    assert validate_cult_traits(gardener)                                   # no cult
    assert validate_cult_traits({**gardener, "cult": "Cult of Mithras"})    # wrong cult
    assert validate_cult_traits({**gardener, "cult": "The Bahari"}) == []
    # unassigned cult entries open to any cult member
    vig = {"merits": [{"name": "Vigilant", "dots": 2}]}
    assert validate_cult_traits(vig) and validate_cult_traits({**vig, "cult": "Church of Set"}) == []
    assert validate_cult_traits({"flaws": [{"name": "Schism", "dots": 1}]})
    # granted entries exempt
    assert validate_cult_traits({"merits": [{"name": "Gardener", "dots": 1, "src": "loresheet"}]}) == []
    assert validate_cult_traits({"merits": [{"name": "Iron Will", "dots": 1}]}) == []


def test_loresheet_flaw_choice_must_be_picked():
    from chargen.v5_traits import validate_loresheets
    sheet = {"loresheets": [{"id": "minneapolis", "levels": [1]}], "flaws": []}
    assert any("choose one" in e for e in validate_loresheets(sheet, "brujah"))
    sheet["flaws"] = [{"name": "Addiction", "dots": 1, "src": "loresheet", "gkey": "ls:minneapolis:1"}]
    assert validate_loresheets(sheet, "brujah") == []
    sheet["flaws"][0]["name"] = "Enemy"
    assert validate_loresheets(sheet, "brujah")
    from chargen.v5_traits import LORESHEET_CATALOG
    aid = next(l["id"] for l in LORESHEET_CATALOG if "ankou" in l["name"].lower())
    ank = {"loresheets": [{"id": aid, "levels": [2]}],
           "flaws": [{"name": "Folkloric Bane", "dots": 1, "src": "loresheet", "gkey": f"ls:{aid}:2"}]}
    assert any("say which" in e for e in validate_loresheets(ank, "malkavian"))
    ank["flaws"][0]["detail"] = "garlic"
    assert validate_loresheets(ank, "malkavian") == []


def _marc(levels, ceremonies, flaws=(), **extra):
    return {"loresheets": [{"id": "descendant-of-marconius", "levels": list(levels)}],
            "ceremonies": list(ceremonies), "flaws": list(flaws), **extra}


def _mflaw(dot, ceremony, name="Folkloric Bane", detail="garlic"):
    return {"name": name, "dots": 1, "src": "loresheet", "gkey": f"ls:descendant-of-marconius:{dot}",
            "ceremony": ceremony, "detail": detail}


def test_marconius_ward_ceremonies_and_first_flaw():
    from chargen.v5_traits import validate_marconius, validate_ritual_prereqs
    ward = {"name": "Letter Ward", "level": 1}
    # wards are Blood Sorcery rituals: not allowed as ceremonies without entry 1
    assert any("only Descendant of Marconius" in e for e in validate_marconius({"ceremonies": [ward]}))
    # with entry 1 the first ward needs exactly one flaw
    assert any("first Warding Ceremony" in e for e in validate_marconius(_marc([1], [ward])))
    assert validate_marconius(_marc([1], [ward], [_mflaw(1, "Letter Ward")])) == []
    # a second ward adds no further flaw
    two = [ward, {"name": "Ward Against Ghouls", "level": 1}]
    assert validate_marconius(_marc([1], two, [_mflaw(1, "Letter Ward")])) == []
    # flaw must be Bane/Block with a detail
    assert validate_marconius(_marc([1], [ward], [_mflaw(1, "Letter Ward", detail="")]))
    assert validate_marconius(_marc([1], [ward], [_mflaw(1, "Letter Ward", name="Enemy")]))
    # entry 1 alone does not lift a normal ceremony's prerequisite
    assert validate_ritual_prereqs(_marc([1], [{"name": "Knowing Stone", "level": 1}]))


def test_marconius_second_entry_flaw_per_ceremony_and_mystic():
    from chargen.v5_traits import validate_marconius, validate_ritual_prereqs
    ks = {"name": "Knowing Stone", "level": 1}
    ss = {"name": "Summon Spirit", "level": 1}
    sheet = _marc([2], [ks, ss], [_mflaw(2, "Knowing Stone")])
    assert validate_ritual_prereqs(sheet) == []            # prerequisite waived…
    errs = validate_marconius(sheet)                       # …but Summon Spirit still needs its own flaw
    assert len(errs) == 1 and "Summon Spirit" in errs[0]
    sheet["flaws"].append(_mflaw(2, "Summon Spirit", name="Folkloric Block", detail="running water"))
    assert validate_marconius(sheet) == []
    # prerequisite met (real power or Mystic of the Void): no flaw needed
    have = _marc([2], [ks], powers=[{"discipline": "disc_oblivion", "name": "Ashes to Ashes", "level": 1}])
    assert validate_marconius(have) == []
    mystic = _marc([2], [ks], mystic_powers=["The Binding Fetter"])
    assert validate_marconius(mystic) == []


def test_loresheet_flaw_choice_survives_a_save_and_reload(client_factory):
    from tests.test_save_features import autosave, char_by_name
    p = client_factory("player")
    flaw = {"name": "Addiction", "dots": 1, "src": "loresheet", "gkey": "ls:minneapolis:1"}
    assert autosave(p, name="Gkey Test", clan="brujah", flaws=j.dumps([flaw]),
                    loresheets=j.dumps([{"id": "minneapolis", "name": "Minneapolis", "levels": [1]}])).json()["ok"]
    saved = char_by_name("Gkey Test")["sheet_json"]["flaws"][0]
    assert saved["gkey"] == "ls:minneapolis:1"


def test_cult_merits_follow_the_wiki_table():
    from chargen.v5_traits import MERIT_CATALOG, FLAW_CATALOG, CULTS, validate_cult_traits
    by = {e["name"]: e for e in MERIT_CATALOG + FLAW_CATALOG}
    assert by["Vigilant"]["cult"] == ["Church of Set"] and by["Bull-Slayer"]["cult"] == ["Mithraic Mysteries"]
    assert by["Streamer"]["cult"] == ["Ashfinders"] and by["Apocryphal Texts"]["cult"] == ["any"]
    for e in by.values():
        for c in e.get("cult") or []:
            assert c == "any" or c in CULTS, (e["name"], c)
    assert validate_cult_traits({"merits": [{"name": "Vigilant", "dots": 2}], "cult": "Church of Set"}) == []
    assert validate_cult_traits({"merits": [{"name": "Vigilant", "dots": 2}], "cult": "Ashfinders"})


def test_jocalo_free_specialty_or_first_dot():
    from chargen.v5_traits import base_trait_value, validate_loresheet_specialties
    sk = ["skill_insight", "skill_larceny", "skill_persuasion"]
    ls = [{"id": "descendant-of-count-jocalo", "levels": [2]}]
    g = "ls:descendant-of-count-jocalo:2"
    spec = lambda s, n, i: {"skill": s, "name": n, "src": "loresheet", "gkey": g, "sid": f"0.{i}"}
    dot = lambda s, i: {"skill": s, "gkey": g, "sid": f"0.{i}"}
    # has Insight + Larceny already (specialties), lacks Persuasion (free first dot, sitting at exactly one dot)
    ok = {"loresheets": ls, "skill_insight": 2, "skill_larceny": 1, "skill_persuasion": 1,
          "specialties": [spec(sk[0], "Reading people", 0), spec(sk[1], "Pickpocketing", 1)],
          "lore_dots": [dot(sk[2], 2)]}
    assert validate_loresheet_specialties(ok) == []
    assert base_trait_value(ok, "skill_persuasion") == 0 and base_trait_value(ok, "skill_insight") == 2
    # free dot on a Skill you also raised → rejected
    raised = {**ok, "skill_persuasion": 2}
    assert any("only applies if you have no other dots" in e for e in validate_loresheet_specialties(raised))
    # a specialty in a Skill you don't have → must take the dot instead
    lacking = {**ok, "skill_larceny": 0}
    assert any("take its free first dot" in e for e in validate_loresheet_specialties(lacking))
    # wrong count
    assert validate_loresheet_specialties({**ok, "lore_dots": []})


def _dot_of(id_, dot):
    from chargen.v5_traits import get_loresheet
    return next(d for d in get_loresheet(id_)["dots"] if d["dot"] == dot)


def test_loresheet_bundles_exclusions_and_notes():
    from chargen.v5_traits import validate_loresheets
    # Child of the Angel Michael 1: not for Nosferatu
    sheet = {"loresheets": [{"id": "child-of-the-angel-michael", "levels": [1]}]}
    assert any("isn't available to Nosferatu" in e for e in validate_loresheets(sheet, "nosferatu"))
    assert not any("isn't available" in e for e in validate_loresheets(sheet, "toreador"))
    # Kirin Taunk 4 grants Status in both sects, Temple of Boom 4 its +1 dots and the Compromised flaw
    k = [g for g in _dot_of("student-of-kirin-taunk", 4)["grants"]]
    assert {(g["name"], g["detail"]) for g in k} == {("Status", "Camarilla"), ("Status", "Anarch")}
    t = _dot_of("temple-of-boom-contract", 4)["grants"]
    assert {g["name"] for g in t if g["kind"] == "background_boost"} == {"Haven", "Fame", "Resources", "Herd"}
    assert any(g["kind"] == "flaw" and g["name"] == "Compromised" for g in t)
    # Anarch Revolt 1: exactly one bundle (status + matching flaw)
    gk = "ls:anarch-revolt:1"
    sheet = {"loresheets": [{"id": "anarch-revolt", "levels": [1]}]}
    assert any("choose one of its options" in e for e in validate_loresheets(sheet, "brujah"))
    sheet["backgrounds"] = [{"name": "Status", "dots": 1, "detail": "Anarch", "src": "loresheet", "gkey": gk}]
    sheet["flaws"] = [{"name": "Suspect", "dots": 1, "detail": "Camarilla", "src": "loresheet", "gkey": gk}]
    assert validate_loresheets(sheet, "brujah") == []
    sheet["flaws"][0]["detail"] = "Anarch"        # mismatched pair
    assert validate_loresheets(sheet, "brujah")
    # Vienna Zero 4: the grimoire and four rituals must be named
    sheet = {"loresheets": [{"id": "vienna-zero", "levels": [4]}]}
    assert any("fill in" in e for e in validate_loresheets(sheet, "tremere"))
    sheet["lore_notes"] = {"ls:vienna-zero:4": ["Grimoire X", "a", "b", "c", "d"]}
    assert validate_loresheets(sheet, "tremere") == []


def test_loresheet_plus_one_dots_merge_into_the_players_own():
    from chargen.v5_traits import validate_creation_max, validate_loresheets
    gk = "ls:temple-of-boom-contract:4"
    base = {"loresheets": [{"id": "temple-of-boom-contract", "levels": [4]}]}
    # no Haven of their own → a free granted entry is fine, for all four backgrounds
    free = {**base, "backgrounds": [{"name": n, "dots": 1, "src": "loresheet", "gkey": gk} for n in ("Haven", "Fame", "Resources", "Herd")]}
    assert not any("dot is missing" in e or "must be added" in e for e in validate_loresheets(free, "toreador"))
    # own Haven 3 merged with the +1 → shown as 4, costs 3, and may sit above the creation limit of 4
    merged = {**base, "backgrounds": [{"name": "Haven", "dots": 4, "boosts": [gk]}] + free["backgrounds"][1:]}
    assert not any("must be added" in e for e in validate_loresheets(merged, "toreador"))
    assert validate_creation_max({"backgrounds": [{"name": "Haven", "dots": 5, "boosts": [gk]}]}, 4) == []
    assert validate_creation_max({"backgrounds": [{"name": "Haven", "dots": 5}]}, 4)
    # a separate granted Haven next to the player's own Haven is not allowed
    split = {**base, "backgrounds": [{"name": "Haven", "dots": 3}] + free["backgrounds"]}
    assert any("must be added to your own Haven" in e for e in validate_loresheets(split, "toreador"))
    # a +1 left behind after the loresheet is gone is rejected
    stale = {"backgrounds": [{"name": "Haven", "dots": 4, "boosts": [gk]}], "loresheets": []}
    assert any("no longer have" in e for e in validate_loresheets(stale, "toreador"))
