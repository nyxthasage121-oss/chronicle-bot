"""Character exports for other tools: Inconnu (Discord bot) JSON and Foundry VTT (WoD5e) actor JSON.

The field layouts follow the exporters in jkomg/mcbn-xp-tracker (MIT licensed,
``inconnuJsonCreator.ts`` / ``foundryWoDJsonCreator.ts``), re-implemented here for our sheet shape.
Foundry actor structure targets the WoD5e system (WoD5E-Developers/wod5e).
"""
from __future__ import annotations

import re

from .v5_traits import V5_DISCIPLINES

_ATTRS = ["strength", "dexterity", "stamina", "charisma", "manipulation",
          "composure", "intelligence", "wits", "resolve"]
_SKILLS = ["athletics", "brawl", "craft", "drive", "firearms", "melee", "larceny", "stealth",
           "survival", "animal_ken", "etiquette", "insight", "intimidation", "leadership",
           "performance", "persuasion", "streetwise", "subterfuge", "academics", "awareness",
           "finance", "investigation", "medicine", "occult", "politics", "science", "technology"]

# Inconnu trait names (no spaces/underscores for multi-word skills) and the Discipline names it expects.
_INCONNU_SKILL = {"animal_ken": "AnimalKen"}
_INCONNU_DISC = {"disc_blood_sorcery": "BloodSorcery", "disc_thin_blood_alchemy": "ThinBloodAlchemy"}
_INCONNU_RESERVED = {"willpower", "hunger", "humanity", "surge", "potency", "bane", "current_hunger"}

# Foundry (WoD5e) Discipline keys.
_FOUNDRY_DISC = {
    "disc_animalism": "animalism", "disc_auspex": "auspex", "disc_celerity": "celerity",
    "disc_dominate": "dominate", "disc_fortitude": "fortitude", "disc_obfuscate": "obfuscate",
    "disc_potence": "potence", "disc_presence": "presence", "disc_protean": "protean",
    "disc_blood_sorcery": "sorcery", "disc_oblivion": "oblivion", "disc_thin_blood_alchemy": "alchemy",
}
_FOUNDRY_SKILL = {"animal_ken": "animalken"}


def _i(v, default=0) -> int:
    try:
        return int(v or default)
    except (TypeError, ValueError):
        return default


def _s(char: dict) -> dict:
    return char.get("sheet_json") or {}


def _title(v: str) -> str:
    return (v or "").replace("-", " ").title()


def _entries(s: dict, *keys: str) -> list[dict]:
    out = []
    for k in keys:
        out += [e for e in (s.get(k) or []) if isinstance(e, dict) and e.get("name")]
    return out


def _label(e: dict) -> str:
    return f"{e['name']} ({e['detail']})" if e.get("detail") else e["name"]


def _health(s: dict) -> int:
    return _i(s.get("attr_stamina")) + 3


def _willpower(s: dict) -> int:
    return _i(s.get("attr_composure")) + _i(s.get("attr_resolve"))


def _splat(char: dict) -> str:
    clan = (char.get("clan") or "").lower()
    if clan == "thin-blood":
        return "thin-blood"
    if clan in ("ghoul",):
        return "ghoul"
    if clan in ("mortal",):
        return "mortal"
    return "vampire"


# ─────────────────────────── Inconnu ───────────────────────────

def _identifier(name: str, used: set) -> str:
    base = re.sub(r"[^A-Za-z0-9_]", "", (name or "").replace(" ", "_"))[:20] or "Trait"
    if base.lower() in _INCONNU_RESERVED:
        base = (base + "_Trait")[:20]
    out, n = base, 2
    while out.lower() in used:
        suffix = f"_{n}"
        out = base[:20 - len(suffix)] + suffix
        n += 1
    used.add(out.lower())
    return out


def inconnu_json(char: dict) -> dict:
    s = _s(char)
    name = re.sub(r"[^A-Za-z0-9 _'-]", "", char.get("name") or "Character")[:30].strip() or "Character"
    splat = _splat(char)
    traits: list[dict] = []
    used: set = set()

    for a in _ATTRS:
        traits.append({"name": a.capitalize(), "rating": _i(s.get(f"attr_{a}")), "type": "attribute"})
        used.add(a)
    for sk in _SKILLS:
        nm = _INCONNU_SKILL.get(sk, sk.capitalize())
        subs = [_identifier(sp["name"], set()) for sp in (s.get("specialties") or [])
                if isinstance(sp, dict) and sp.get("skill") == f"skill_{sk}" and sp.get("name")]
        traits.append({"name": nm, "rating": _i(s.get(f"skill_{sk}")), "type": "skill",
                       **({"subtraits": subs} if subs else {})})
        used.add(nm.lower())

    powers = s.get("powers") or []
    for key, label in V5_DISCIPLINES:
        rating = _i(s.get(key))
        if rating <= 0:
            continue
        nm = _INCONNU_DISC.get(key, label.replace(" ", ""))
        subs = [p["name"] for p in powers if isinstance(p, dict) and p.get("discipline") == key and p.get("name")]
        if key == "disc_blood_sorcery":
            subs += [r["name"] for r in _entries(s, "rituals")]
        if key == "disc_oblivion":
            subs += [r["name"] for r in _entries(s, "ceremonies")]
        if key == "disc_thin_blood_alchemy":
            subs += [r["name"] for r in _entries(s, "formulae")]
        subs = [_identifier(x, set()) for x in subs]
        traits.append({"name": nm, "rating": rating, "type": "discipline",
                       **({"subtraits": subs} if subs else {})})
        used.add(nm.lower())

    for e in _entries(s, "backgrounds", "merits", "advantages", "flaws"):
        traits.append({"name": _identifier(e["name"], used), "rating": _i(e.get("dots")), "type": "custom"})

    ts = [t for t in (s.get("touchstones") or []) if isinstance(t, dict) and (t.get("name") or t.get("conviction"))]
    convictions = [str(t["conviction"])[:200] for t in ts if t.get("conviction")][:3]
    bio_lines = [f"Clan: {_title(char.get('clan'))}"]
    for lbl, v in (("Predator", char.get("predator_type")), ("Sect", char.get("covenant")),
                   ("Sire", char.get("sire")), ("Ambition", char.get("ambition")),
                   ("Desire", char.get("desire"))):
        if v:
            bio_lines.append(f"{lbl}: {v}")
    if ts:
        bio_lines.append("Touchstones: " + "; ".join(
            f"{t.get('name', '?')}" + (f" ({t['conviction']})" if t.get("conviction") else "") for t in ts))
    out = {
        "name": name, "splat": splat,
        "health": max(4, min(20, _health(s))),
        "willpower": max(2, min(10, _willpower(s))),
        "humanity": max(0, min(10, _i(s.get("humanity"), 7))),
        "convictions": convictions,
        "biography": "\n".join(bio_lines)[:1024],
        "description": (char.get("concept") or "")[:1024],
        "traits": traits,
    }
    if splat in ("vampire", "thin-blood"):
        out["blood_potency"] = _i(s.get("blood_potency"))
    return out


# ─────────────────────────── Foundry VTT (WoD5e) ───────────────────────────

def _power_item(name, desc, disc, level, cost=0, pool=None):
    return {"name": name, "type": "power",
            "system": {"description": desc or "", "discipline": disc, "level": _i(level),
                       "cost": _i(cost), "dicepool": pool or {}, "bonuses": []}}


def _feature_item(e: dict, kind: str) -> dict:
    return {"name": _label(e), "type": "feature",
            "system": {"description": e.get("summary") or "", "featuretype": kind,
                       "points": _i(e.get("dots")), "bonuses": [],
                       "uses": {"max": 0, "current": 0, "enabled": False}}}


def foundry_json(char: dict) -> dict:
    s = _s(char)
    disc_vals = {v: {"value": 0, "powers": []} for v in
                 ["animalism", "auspex", "celerity", "dominate", "fortitude", "obfuscate", "potence",
                  "presence", "protean", "sorcery", "oblivion", "alchemy", "rituals", "ceremonies"]}
    for key, fk in _FOUNDRY_DISC.items():
        disc_vals[fk]["value"] = _i(s.get(key))

    items: list[dict] = []
    clan = _title(char.get("clan"))
    if clan:
        items.append({"name": clan, "type": "clan", "system": {"description": "", "bane": "", "bonuses": []}})
    if char.get("predator_type"):
        items.append({"name": char["predator_type"], "type": "predatorType",
                      "system": {"description": "", "bonuses": [], "dicepool": {}}})
    for p in s.get("powers") or []:
        fk = _FOUNDRY_DISC.get(p.get("discipline")) if isinstance(p, dict) else None
        if not fk or not p.get("name"):
            continue
        disc_vals[fk]["powers"].append(p["name"])
        items.append(_power_item(p["name"], p.get("summary"), fk, p.get("level"), p.get("rouse_checks")))
    for list_key, disc in (("rituals", "rituals"), ("ceremonies", "ceremonies")):
        for r in _entries(s, list_key):
            disc_vals[disc]["powers"].append(r["name"])
            items.append(_power_item(r["name"], r.get("summary"), disc, r.get("level"), r.get("rouse_checks")))
    for r in _entries(s, "formulae"):
        disc_vals["alchemy"]["powers"].append(r["name"])
        items.append(_power_item(r["name"], r.get("summary"), "alchemy", r.get("level"), r.get("rouse_checks")))

    for e in _entries(s, "backgrounds", "merits", "advantages"):
        items.append(_feature_item(e, "merit"))
    for e in _entries(s, "flaws"):
        items.append(_feature_item(e, "flaw"))

    skills = {}
    for sk in _SKILLS:
        fk = _FOUNDRY_SKILL.get(sk, sk.replace("_", ""))
        bonuses = [{"source": sp["name"], "value": 1, "paths": [f"skills.{fk}"],
                    "displayWhenInactive": True, "activeWhen": {"check": "never"}}
                   for sp in (s.get("specialties") or [])
                   if isinstance(sp, dict) and sp.get("skill") == f"skill_{sk}" and sp.get("name")]
        skills[fk] = {"value": _i(s.get(f"skill_{sk}")), "bonuses": bonuses}

    ts = [t for t in (s.get("touchstones") or []) if isinstance(t, dict) and (t.get("name") or t.get("conviction"))]
    gen = str(s.get("generation") or "")
    health, wp = _health(s), _willpower(s)
    xp_total = _i(char.get("xp_total"))
    return {
        "name": char.get("name") or "Character",
        "type": "vampire",
        "system": {
            "locked": False, "hasSkillAttributeData": True, "group": "", "biography": "",
            "appearance": "", "equipment": "", "notes": "", "privatenotes": "",
            "bio": {"age": {"trueage": "", "apparent": ""}, "dateof": {"birth": "", "death": ""}, "history": ""},
            "headers": {
                "concept": char.get("concept") or "", "chronicle": "",
                "ambition": char.get("ambition") or "", "desire": char.get("desire") or "",
                "touchstones": ", ".join(f"{t.get('name', '')} ({t.get('conviction', '')})" for t in ts),
                "tenets": "", "sire": char.get("sire") or "", "generation": gen,
            },
            "exp": {"value": max(0, xp_total - _i(char.get("xp_spent"))), "max": 0},
            "humanity": {"value": _i(s.get("humanity"), 7), "stains": 0},
            "hunger": {"value": 1, "max": 5},
            "health": {"aggravated": 0, "superficial": 0, "max": health, "value": health},
            "willpower": {"aggravated": 0, "superficial": 0, "max": wp, "value": wp},
            "blood": {"potency": _i(s.get("blood_potency")), "generation": gen},
            "attributes": {a: {"value": _i(s.get(f"attr_{a}"))} for a in _ATTRS},
            "skills": skills,
            "disciplines": {k: disc_vals[k] for k in
                            ["animalism", "auspex", "celerity", "dominate", "fortitude", "obfuscate",
                             "potence", "presence", "protean", "sorcery", "oblivion"]},
            "settings": {"headerbg": "", "background": "",
                         "limited": {"biography": True, "appearance": True, "touchstones": False, "tenets": False},
                         "skillAttributeInputs": False},
        },
        "items": items,
    }


def safe_filename(char: dict) -> str:
    return "".join(c for c in (char.get("name") or "character") if c.isalnum() or c in " -_").strip() or "character"
