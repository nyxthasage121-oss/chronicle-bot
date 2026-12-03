"""Thin-blood creation rule: thin-blood-specific Merits and Flaws are a separate
1:1 balanced set (each tb Merit funded by a tb Flaw) and are free of the normal
Advantages pool / flaw cap. Enforced in validate_chargen_raw."""
from chargen.v5_traits import validate_chargen_raw, MERIT_CATALOG, FLAW_CATALOG

_TB_MERITS = [m["name"] for m in MERIT_CATALOG if m.get("restriction") == "thinblood"]
_TB_FLAWS = [f["name"] for f in FLAW_CATALOG if f.get("restriction") == "thinblood"]


def test_catalog_has_thinblood_traits():
    assert len(_TB_MERITS) >= 3 and len(_TB_FLAWS) >= 3


def test_thinblood_merits_must_be_matched_by_flaws():
    over = {
        "merits": [{"name": _TB_MERITS[0], "dots": 1}, {"name": _TB_MERITS[1], "dots": 1}],
        "flaws":  [{"name": _TB_FLAWS[0], "dots": 1}],
    }  # 2 tb merits, 1 tb flaw → unbalanced
    errs = validate_chargen_raw(over, clan="thin-blood", advantage_pool=7,
                                flaw_cap=2, flaw_min=0)
    assert any("Thin-Blood Merits" in e for e in errs)

    ok = {
        "merits": [{"name": _TB_MERITS[0], "dots": 1}],
        "flaws":  [{"name": _TB_FLAWS[0], "dots": 1}],
    }  # 1:1 balanced
    assert not any("Thin-Blood Merits" in e
                   for e in validate_chargen_raw(ok, clan="thin-blood",
                                                 advantage_pool=7, flaw_cap=2, flaw_min=0))


def test_thinblood_traits_are_free_of_pool_and_cap():
    sheet = {
        "merits":      [{"name": n, "dots": 1} for n in _TB_MERITS[:3]],
        "flaws":       [{"name": n, "dots": 1} for n in _TB_FLAWS[:3]],
        "backgrounds": [{"name": "Resources", "dots": 7}],   # fills the pool exactly
    }
    errs = validate_chargen_raw(sheet, clan="thin-blood", advantage_pool=7,
                                flaw_cap=0, flaw_min=0)
    assert not any("Advantages" in e for e in errs)    # tb merits don't eat the pool
    assert not any("Flaws total" in e for e in errs)   # tb flaws don't hit the cap


def _tb_sheet(extra_m=(), extra_f=(), alch=1, **disc):
    import json as j
    from tests.test_flow import raw_traits
    t = raw_traits("brujah", 0)
    for k in [k for k in t if k.startswith("disc_")]:
        t.pop(k)
    t["merits"] = j.dumps([{"name": "Iron Will", "dots": 2}, *({"name": n, "dots": 1} for n in extra_m)])
    t["flaws"] = j.dumps([{"name": "Enemy", "dots": 1, "detail": "A rival"}, {"name": "Disliked", "dots": 1},
                          *({"name": n, "dots": 1} for n in extra_f)])
    t["disc_thin_blood_alchemy"] = str(alch)
    t.update({k: str(n) for k, n in disc.items()})
    return t


def test_thinblood_wizard_submission_end_to_end(client_factory):
    """Clan thin-blood forces the thin-blood tier: BP 0, Alchemy, no Discipline spread."""
    import re
    from chargen.db import get_character
    from chargen.db import get_db
    from tests.conftest import csrf
    p = client_factory("player")
    data = {"_csrf": csrf(p), "name": "TB Wizard", "clan": "thin-blood", "character_type": "kindred", "character_tier": "neonate",
            **_tb_sheet(["Day Drinker"], ["Baby Teeth"])}
    r = p.post("/characters/new", data=data, follow_redirects=False)
    assert r.status_code == 303, r.text[:400]
    cid = int(re.search(r"/characters/(\d+)", r.headers["location"]).group(1))
    with get_db() as conn:
        ch = get_character(conn, cid)
    assert ch["character_tier"] == "thinblood" and ch["clan"] == "thin-blood"
    assert ch["sheet_json"]["blood_potency"] == 0 and ch["sheet_json"]["disc_thin_blood_alchemy"] == 1


def test_thinblood_alchemist_and_affinity_rules():
    from chargen import v5_traits as v
    base = {"humanity": 7}
    def errs(sheet):
        return v.validate_chargen_raw(sheet, character_type="kindred", clan="thin-blood", character_tier="thinblood")
    # Alchemist grants a second Alchemy dot; Affinity needs its Discipline dot
    s = {"merits": [{"name": "Thin-blood Alchemist", "dots": 1}], "flaws": [{"name": "Baby Teeth", "dots": 1}], "disc_thin_blood_alchemy": 2}
    assert not any("Alchemy" in e for e in errs({**base, **s}))
    s["disc_thin_blood_alchemy"] = 1
    assert any("2 dots of Thin-Blood Alchemy" in e for e in errs({**base, **s}))
    s = {"merits": [{"name": "Discipline Affinity", "dots": 1}], "flaws": [{"name": "Baby Teeth", "dots": 1}], "disc_thin_blood_alchemy": 1}
    assert any("Discipline Affinity" in e for e in errs({**base, **s}))
    s["disc_potence"] = 1
    assert not any("Discipline Affinity" in e for e in errs({**base, **s}))


def test_thinblood_has_no_clan_bane_text():
    from chargen import v5_traits as v
    assert v.V5_CLAN_INFO["thin-blood"]["bane"].startswith("None")


def test_clan_curse_needs_a_clan_bane_and_prerequisites():
    from chargen import v5_traits as v
    def errs(detail, merits=(), flaws=()):
        sheet = {"flaws": [{"name": "Clan Curse", "dots": 1, "detail": detail}, *({"name": n, "dots": 1} for n in flaws)],
                 "merits": [{"name": n, "dots": 1} for n in merits]}
        return [e for e in v.validate_merit_rules(sheet, "thin-blood") if "Clan Curse" in e]
    assert errs("")                                     # must pick
    assert errs("Caitiff")
    assert not errs("Nosferatu")
    assert errs("Brujah") and not errs("Brujah", flaws=["Bestial Temper"])
    assert errs("Tremere") and not errs("Tremere", merits=["Catenating Blood"])



def test_caitiff_clan_curse_flaw_picks_the_sires_clan():
    from chargen import v5_traits as v
    def errs(detail):
        sheet = {"flaws": [{"name": "Clan Curse (Caitiff)", "dots": 2, "detail": detail}]}
        return [e for e in v.validate_merit_rules(sheet, "caitiff") if "Clan Curse" in e]
    assert errs("") and errs("Caitiff") and not errs("Ventrue")
    # it's Caitiff-only
    assert any("only for Caitiff" in e for e in v.validate_merit_rules({"flaws": [{"name": "Clan Curse (Caitiff)", "dots": 2, "detail": "Ventrue"}]}, "brujah"))
