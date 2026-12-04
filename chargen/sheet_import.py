"""sheet_import.py — turn an existing character sheet (JSON) into one of ours.

Understands the Realm of Darkness V5 export (the one most Discord sheet tools produce) and our own sheet format.
Nothing is trusted: names are matched to the books' lists, dots are clamped to what the trait allows, and anything
that doesn't fit becomes a note for staff instead of being dropped silently. The result is checked against the
same rules check as every approved sheet before staff import it.
"""
from __future__ import annotations

import json
import re

from . import v5_traits as v

_ATTRS = [k for _, t in v.V5_ATTRIBUTES for k, _ in t]
_SKILLS = [k for _, t in v.V5_SKILLS for k, _ in t]
_DISCS = [k for k, _ in v.V5_DISCIPLINES]


def _squash(s) -> str:
    return re.sub(r"[^a-z0-9]", "", str(s or "").lower())


def _lookup(keys: list[str], prefix: str) -> dict[str, str]:
    return {_squash(k[len(prefix):]): k for k in keys}


_A, _S, _D = _lookup(_ATTRS, "attr_"), _lookup(_SKILLS, "skill_"), _lookup(_DISCS, "disc_")
_D.update({"sorcery": "disc_blood_sorcery", "alchemy": "disc_thin_blood_alchemy", "thinbloodalchemy": "disc_thin_blood_alchemy"})
_CATALOG = {m["name"].lower(): dict(m, kind="flaw") for m in v.FLAW_CATALOG}
_CATALOG.update({m["name"].lower(): m for m in v.MERIT_CATALOG})


def _int(x, lo=0, hi=5, default=0) -> int:
    try:
        n = int(float(x))
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, n))


def _text(x) -> str:
    return str(x).strip() if x not in (None, "") else ""


def _split_blocks(x) -> list[str]:
    if isinstance(x, str):
        return [b.strip() for b in re.split(r"\n\s*\n|\n", x) if b.strip()]
    out = []
    for i in x or []:
        out.append(_text(i if isinstance(i, str) else (i.get("name") or i.get("description") or "")) if i else "")
    return [o for o in out if o]


def _items(raw, kind_hint: str, notes: list[str]) -> list[tuple[str, dict]]:
    """[(bucket, {name, dots, ...})] with each entry filed under the book's own kind when we know it."""
    out = []
    for it in raw or []:
        if isinstance(it, str):
            it = {"name": it, "rating": 1}
        if not isinstance(it, dict) or not _text(it.get("name")):
            continue
        name = _text(it["name"])
        cat = _CATALOG.get(name.lower())
        dots = _int(it.get("rating", it.get("dots", it.get("level", it.get("value", 1)))), 0, 10, 1)
        bucket = kind_hint
        if cat:
            name = cat["name"]
            bucket = "flaws" if cat.get("kind") == "flaw" else ("backgrounds" if cat.get("kind") == "background" else "merits")
            if cat.get("costs") and dots not in cat["costs"] and kind_hint != "flaws":
                notes.append(f"{name}: {dots} dots isn't one of the book's levels {cat['costs']}.")
        else:
            notes.append(f"{name} isn't in the books' list; kept as typed.")
        entry = {"name": name, "dots": dots}
        if _text(it.get("description") or it.get("notes")):
            entry["detail"] = _text(it.get("description") or it.get("notes"))[:200]
        out.append((bucket, entry))
    return out


def from_rod(data: dict) -> tuple[dict, dict, list[str]]:
    """Realm of Darkness export → (our sheet, header fields, notes)."""
    notes: list[str] = []
    sheet: dict = {}
    for name, val in (data.get("attributes") or {}).items():
        k = _A.get(_squash(str(name).replace("attr_", "")))
        if k:
            sheet[k] = _int(val, 0, 5)
        else:
            notes.append(f"Attribute '{name}' not recognised.")
    specs = []
    for name, val in (data.get("skills") or {}).items():
        k = _S.get(_squash(str(name).replace("skill_", "")))
        if not k:
            notes.append(f"Skill '{name}' not recognised.")
            continue
        n = val.get("value", 0) if isinstance(val, dict) else val
        sheet[k] = _int(n, 0, 5)
        for sp in (val.get("spec") or val.get("specialties") or []) if isinstance(val, dict) else []:
            if _text(sp):
                specs.append({"skill": k, "name": _text(sp)})
    if specs:
        sheet["specialties"] = specs
    powers = []
    for dname, d in (data.get("disciplines") or {}).items():
        k = _D.get(_squash(str((d.get("name") if isinstance(d, dict) else None) or dname).replace("disc_", "")))
        if not k:
            notes.append(f"Discipline '{dname}' not recognised.")
            continue
        level_from_value = _int(d.get("value", d.get("rating", d.get("level", 0))), 0, 5) if isinstance(d, dict) else _int(d, 0, 5)
        top = 0
        for lvl, p in ((d.get("powers") or {}) if isinstance(d, dict) else {}).items():
            if not p:
                continue
            level = _int(lvl, 1, 5, 1)
            pname = _text(p.get("name") if isinstance(p, dict) else p)
            if not pname:
                continue
            known = next((x for x in v.DISCIPLINE_POWERS.get(k, []) if x["name"].lower() == pname.lower()), None)
            if not known:
                notes.append(f"{pname} ({k.replace('disc_', '').replace('_', ' ')}) isn't in the books' list; kept as typed.")
            powers.append({"discipline": k, "name": known["name"] if known else pname, "level": known["level"] if known else level})
            top = max(top, level)
        sheet[k] = max(level_from_value, top)
    if powers:
        sheet["powers"] = powers
    sheet["humanity"] = _int(data.get("humanity"), 0, 10, 7)
    sheet["blood_potency"] = _int(data.get("blood_potency", data.get("bloodPotency")), 0, 10, 0)
    buckets: dict[str, list] = {"merits": [], "backgrounds": [], "flaws": []}
    for hint in ("merits", "backgrounds", "flaws"):
        for bucket, entry in _items(data.get(hint), hint, notes):
            buckets[bucket].append(entry)
    sheet.update(buckets)
    sheet["advantages"] = []
    stones, convs = _split_blocks(data.get("touchstones")), _split_blocks(data.get("convictions"))
    if stones:
        sheet["touchstones"] = [{"name": s, "conviction": convs[i] if i < len(convs) else ""} for i, s in enumerate(stones)]
    elif convs:
        notes.append("Convictions had no Touchstones to attach to; they were left out.")
    if data.get("loresheets"):
        notes.append("Loresheets were left out: add them by hand so staff can check each dot.")
    clan = _clan(data.get("clan"))
    if data.get("clan") and not clan:
        notes.append(f"Clan '{data.get('clan')}' isn't one we know; set it by hand.")
    header = {"clan": clan, "predator_type": _pred(data.get("predator_type") or data.get("predatorType")), "ambition": _text(data.get("ambition")),
              "desire": _text(data.get("desire")), "concept": _text(data.get("concept"))}
    if data.get("predator_type") and not header["predator_type"]:
        notes.append(f"Predator Type '{data.get('predator_type')}' isn't one we know.")
    return sheet, {k: x for k, x in header.items() if x}, notes


def _clan(x) -> str:
    if not x:
        return ""
    slug = v.clan_slug(str(x))
    return (v.V5_CLAN_INFO.get(slug) or {}).get("name", "")


def _pred(x) -> str:
    return next((p for p in v.V5_PREDATOR_TYPES if p.lower() == _text(x).lower()), "")


def from_native(data: dict) -> tuple[dict, dict, list[str]]:
    """Our own sheet shape (what the Backup/Export files hold) — kept as is, with ranges clamped."""
    s = dict(data.get("sheet_json") if isinstance(data.get("sheet_json"), dict) else data)
    notes: list[str] = []
    for k in _ATTRS + _SKILLS + _DISCS:
        if k in s:
            s[k] = _int(s[k], 0, 5)
    for k, hi in v.SHEET_LIMITS.items():
        if k in s:
            s[k] = _int(s[k], 0, hi)
    header = {"clan": _clan(data.get("clan")), "predator_type": _pred(data.get("predator_type")), "ambition": _text(data.get("ambition")),
              "desire": _text(data.get("desire")), "concept": _text(data.get("concept"))}
    return s, {k: x for k, x in header.items() if x}, notes


def convert(text: str) -> tuple[dict, dict, list[str]]:
    try:
        data = json.loads(text)
    except (TypeError, ValueError):
        raise ValueError("That isn't valid JSON. Copy the whole export, from the first { to the last }.")
    if not isinstance(data, dict):
        raise ValueError("Expected one character sheet (a JSON object).")
    if any(str(k).startswith(("attr_", "skill_", "disc_")) for k in (data.get("sheet_json") or data)):
        return from_native(data)
    if "attributes" not in data:
        raise ValueError("This doesn't look like a V5 character sheet export (no attributes found).")
    return from_rod(data)


def summary(sheet: dict) -> dict:
    return {
        "attributes": sum(int(sheet.get(k) or 0) for k in _ATTRS), "skills": sum(int(sheet.get(k) or 0) for k in _SKILLS),
        "disciplines": [(lbl, sheet[k]) for k, lbl in v.V5_DISCIPLINES if sheet.get(k)],
        "powers": len(sheet.get("powers") or []),
        "merits": [f"{m['name']} {m['dots']}" for key in ("merits", "backgrounds") for m in sheet.get(key, [])],
        "flaws": [f"{m['name']} {m['dots']}" for m in sheet.get("flaws", [])],
        "humanity": sheet.get("humanity"), "blood_potency": sheet.get("blood_potency"),
    }
