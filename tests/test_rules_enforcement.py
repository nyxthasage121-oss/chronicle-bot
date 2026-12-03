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


def test_power_needs_dots_and_lower_levels():
    sheet = {"disc_auspex": 1, "powers": [_pow("disc_auspex", "Premonition", 2)]}
    errs = validate_powers(sheet)
    assert any("dots" in e for e in errs) and any("level-1" in e for e in errs)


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
               **{**raw_traits("ministry"),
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
    t = raw_traits("ministry")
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
