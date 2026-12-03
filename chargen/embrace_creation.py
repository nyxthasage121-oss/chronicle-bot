"""The creation picks that come with being Embraced: Disciplines, thin-blood / Caitiff Merits and Flaws, Alchemy.

Mirrors the wizard's rules: clan Kindred take the standard 2+1 Discipline spread in-clan; Caitiff take it in any
Discipline; thin-bloods take 1 dot of Thin-Blood Alchemy with a formula, 1-3 thin-blood Merits and as many thin-blood
Flaws. A ghoul keeps the Disciplines they have, so they don't pick a spread."""
from __future__ import annotations

import copy

from . import restrictions
from . import v5_traits as v

_AFFINITY = ["disc_animalism", "disc_auspex", "disc_blood_sorcery", "disc_celerity", "disc_dominate", "disc_fortitude",
             "disc_obfuscate", "disc_oblivion", "disc_potence", "disc_presence", "disc_protean"]
_LABELS = dict(v.V5_DISCIPLINES)


def _traits(kind: str, restriction: str, settings) -> list[dict]:
    cat = v.MERIT_CATALOG if kind == "merit" else v.FLAW_CATALOG
    extra = {"caitiff": "caitiff_trait", "thinblood": "thinblood_trait"}[restriction]
    return [m for m in cat if m.get("restriction") == restriction
            and not restrictions.blocked(extra, m["name"], restrictions.source_of(m), settings)]


def kind_of(clan: str, thin: bool) -> str:
    return "thin-blood" if thin else ("caitiff" if v.clan_slug(clan) == "caitiff" else "clan")


def options(char: dict, clan: str, thin: bool, settings: dict | None) -> dict:
    """What the player can choose from for this Embrace (sent to the form)."""
    ctype = char.get("character_type") or "mortal"
    banned = restrictions.banned_items(settings)["discipline"]
    out: dict = {"kind": kind_of(clan, thin), "ghoul_keeps": ctype == "ghoul"}   # a ghoul keeps what they had
    if thin:
        tb_m, tb_f = _traits("merit", "thinblood", settings), _traits("flaw", "thinblood", settings)
        out.update({
            "merits": [{"name": m["name"], "summary": m["summary"], "detail": bool(m.get("needs_detail"))} for m in tb_m],
            "flaws": [{"name": m["name"], "summary": m["summary"], "detail": bool(m.get("needs_detail"))} for m in tb_f],
            "clan_curse": [{"name": c["name"]} for k, c in v.V5_CLAN_INFO.items() if k not in ("caitiff", "thin-blood")],
            "formulas": [p["name"] for p in v.DISCIPLINE_POWERS.get("disc_thin_blood_alchemy", []) if p["level"] == 1],
            "affinity": [{"key": k, "label": _LABELS[k]} for k in _AFFINITY if k not in banned]})
        return out
    if ctype == "mortal" or out["kind"] == "clan":      # a ghoul Embraced into a clan can learn that clan's Disciplines
        keys = v.effective_clan_disciplines(v.clan_slug(clan), []) if kind_of(clan, thin) == "clan" else \
            [k for k, _ in v.V5_DISCIPLINES if k != "disc_thin_blood_alchemy"]
        out["disciplines"] = [{"key": k, "label": _LABELS[k]} for k in (keys or []) if k not in banned]
        out["spread"] = "Two dots in one Discipline, one dot in another"
    out["clan_curse"] = [{"name": c["name"]} for k, c in v.V5_CLAN_INFO.items() if k not in ("caitiff", "thin-blood")]
    if kind_of(clan, thin) == "caitiff":
        out["merits"] = [{"name": m["name"], "costs": m["costs"], "summary": m["summary"], "detail": bool(m.get("needs_detail"))}
                         for m in _traits("merit", "caitiff", settings)]
        out["flaws"] = [{"name": m["name"], "costs": m["costs"], "summary": m["summary"], "detail": bool(m.get("needs_detail"))}
                        for m in _traits("flaw", "caitiff", settings)]
    return out


def _entries(raw, pool: list[dict], label: str, errors: list[str]) -> list[dict]:
    by = {m["name"].lower(): m for m in pool}
    out = []
    for it in raw if isinstance(raw, list) else []:
        m = by.get(str((it or {}).get("name", "")).strip().lower())
        if not m:
            errors.append(f"{(it or {}).get('name', 'That')} isn't an available {label}.")
            continue
        try:
            dots = int(it.get("dots") or m["costs"][0])
        except (TypeError, ValueError):
            dots = m["costs"][0]
        if dots not in m["costs"]:
            errors.append(f"{m['name']} can't be {dots} dots.")
        e = {"name": m["name"], "dots": dots}
        if m.get("needs_detail"):
            d = str(it.get("detail") or "").strip()[:60]
            if not d:
                errors.append(f"{m['name']}: say which one.")
            e["detail"] = d
        out.append(e)
    return out


def validate(char: dict, clan: str, thin: bool, picks: dict | None, settings: dict | None) -> tuple[list[str], dict]:
    """(errors, cleaned picks). `picks` is what the form sent."""
    errors: list[str] = []
    picks = picks if isinstance(picks, dict) else {}
    opts = options(char, clan, thin, settings)
    clean: dict = {}
    if thin:
        merits = _entries(picks.get("merits"), _traits("merit", "thinblood", settings), "thin-blood Merit", errors)
        flaws = _entries(picks.get("flaws"), _traits("flaw", "thinblood", settings), "thin-blood Flaw", errors)
        if not 1 <= len(merits) <= 3:
            errors.append(f"Take between one and three thin-blood Merits (you picked {len(merits)}).")
        if len(merits) != len(flaws):
            errors.append(f"Thin-blood Merits ({len(merits)}) and Flaws ({len(flaws)}) must be equal — each Flaw balances a Merit.")
        names = {m["name"].lower() for m in merits}
        formulas = [f for f in (picks.get("formulas") or []) if f in opts["formulas"]]
        need = 2 if "thin-blood alchemist" in names else 1
        if len(set(formulas)) != need or len(formulas) != need:
            errors.append(f"Choose {need} level 1 Thin-Blood Alchemy formula{'s' if need > 1 else ''}.")
        aff = picks.get("affinity")
        if "discipline affinity" in names and aff not in [a["key"] for a in opts["affinity"]]:
            errors.append("Discipline Affinity: choose the Discipline.")
        clean = {"merits": merits, "flaws": flaws, "formulas": formulas, "affinity": aff if "discipline affinity" in names else None}
    else:
        if "disciplines" in opts:
            allowed = {d["key"] for d in opts["disciplines"]}
            dots = {k: int(n) for k, n in (picks.get("disciplines") or {}).items() if str(n).isdigit() and int(n) > 0}
            if any(k not in allowed for k in dots):
                errors.append("Pick Disciplines from the list" + (" — they must be your clan's." if opts["kind"] == "clan" else "."))
            if sorted(dots.values(), reverse=True) != [2, 1]:
                errors.append("Disciplines: two dots in one and one dot in another.")
            clean["disciplines"] = dots
        if opts["kind"] == "caitiff":
            clean["merits"] = _entries(picks.get("merits"), _traits("merit", "caitiff", settings), "Caitiff Merit", errors)
            clean["flaws"] = _entries(picks.get("flaws"), _traits("flaw", "caitiff", settings), "Caitiff Flaw", errors)
    if not errors:
        after = copy.deepcopy(char["sheet_json"] if isinstance(char.get("sheet_json"), dict) else {})
        ghoul_only = {m["name"].lower() for m in v.MERIT_CATALOG + v.FLAW_CATALOG if m.get("restriction") == "ghoul"}
        for key in ("merits", "flaws"):     # ghoul-specific Advantages are dropped by the Embrace
            after[key] = [e for e in after.get(key) or [] if str((e or {}).get("name", "")).lower() not in ghoul_only]
        after = apply(after, clean)
        errors += v.validate_merit_rules(after, v.clan_slug(clan))
        errors += restrictions.validate_restrictions(after, settings, clan)
    return errors, clean


def apply(sheet: dict, c: dict) -> dict:
    """Write validated picks onto a sheet (returns it)."""
    for k, n in (c.get("disciplines") or {}).items():
        sheet[k] = max(int(sheet.get(k) or 0), int(n))
    for key in ("merits", "flaws"):
        if c.get(key):
            sheet[key] = [*(sheet.get(key) or []), *c[key]]
    if c.get("formulas"):
        names = {m["name"].lower() for m in c.get("merits") or []}
        sheet["disc_thin_blood_alchemy"] = 1 + (1 if "thin-blood alchemist" in names else 0)
        sheet["formulae"] = [*(sheet.get("formulae") or []), *({"name": f, "level": 1} for f in c["formulas"])]
        if c.get("affinity"):
            sheet[c["affinity"]] = max(int(sheet.get(c["affinity"]) or 0), 1)
    return sheet
