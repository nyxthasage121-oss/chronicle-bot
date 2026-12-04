"""Staff content limits: whole books switched off, and individual items banned.

Items with no ``source`` are Core and can't be switched off. Limits only apply to
new picks: they hide items in the wizard and are checked again on submit."""
from __future__ import annotations

import json
from pathlib import Path

from . import v5_traits as v

BOOKS: list[dict] = json.loads(
    (Path(__file__).parent.parent / "packages" / "rules" / "books.json").read_text(encoding="utf-8"))
BOOK_NAMES = {b["slug"]: b["name"] for b in BOOKS}
LOCKED_BOOKS = {b["slug"] for b in BOOKS if b.get("locked")}

# kind -> label shown to staff
BAN_KINDS = {
    "loresheet": "Loresheets", "merit": "Merits", "flaw": "Flaws", "discipline": "Disciplines",
    "power": "Discipline powers", "formula": "Thin-Blood Alchemy formulae", "ritual": "Rituals", "ceremony": "Ceremonies",
    "bane": "Alternate clan Banes",
    "caitiff_trait": "Caitiff-only Merits & Flaws", "thinblood_trait": "Thin-blood-only Merits & Flaws",
}


ALCHEMY = "disc_thin_blood_alchemy"
_EXTRA_KIND = {"caitiff": "caitiff_trait", "thinblood": "thinblood_trait"}


def extra_kind(item: dict) -> str | None:
    """Caitiff / thin-blood-only Merits and Flaws have their own ban lists."""
    return _EXTRA_KIND.get(item.get("restriction")) if isinstance(item, dict) else None


def disabled_books(settings: dict | None) -> set[str]:
    val = (settings or {}).get("disabled_books")
    return {b for b in val if isinstance(b, str)} - LOCKED_BOOKS if isinstance(val, list) else set()


def banned_items(settings: dict | None) -> dict[str, set[str]]:
    val = (settings or {}).get("banned_items")
    out: dict[str, set[str]] = {k: set() for k in BAN_KINDS}
    if isinstance(val, dict):
        for k, items in val.items():
            if k in out and isinstance(items, list):
                out[k] = {str(i) for i in items}
    return out


def source_of(item: dict) -> str:
    return (item.get("source") or "core") if isinstance(item, dict) else "core"


def blocked(kind: str, key: str, source: str, settings: dict | None) -> str:
    """Why an item can't be picked ('' when it can)."""
    if source in disabled_books(settings):
        return f"is from {BOOK_NAMES.get(source, source)}, which this chronicle doesn't use"
    if key in banned_items(settings).get(kind, set()):
        return "has been banned by staff"
    return ""


def catalogs(settings: dict | None) -> dict:
    """Wizard catalogs with everything restricted taken out (template overrides)."""
    def keep(kind, items, keyf="name"):
        return [i for i in items if not blocked(kind, i[keyf], source_of(i), settings)
                and not (extra_kind(i) and blocked(extra_kind(i), i[keyf], source_of(i), settings))]
    powers = {}
    for disc, lst in v.DISCIPLINE_POWERS.items():
        powers[disc] = [] if disc in banned_items(settings)["discipline"] else keep("formula" if disc == ALCHEMY else "power", lst)
    banned_d = banned_items(settings)["discipline"]
    return {
        "merit_catalog": keep("merit", v.MERIT_CATALOG),
        "flaw_catalog": keep("flaw", v.FLAW_CATALOG),
        "ritual_catalog": keep("ritual", v.RITUAL_CATALOG),
        "ceremony_catalog": keep("ceremony", v.CEREMONY_CATALOG),
        "loresheet_picker": keep("loresheet", v.LORESHEET_PICKER, "id"),
        "discipline_powers": powers,
        "banned_disciplines": sorted(banned_d),
    }


def allowed_bane_variants(settings: dict | None) -> dict:
    """Alternate Banes the wizard may offer (banned clans' variants removed)."""
    off = banned_items(settings)["bane"]
    return {c: b for c, b in v.V5_CLAN_BANE_VARIANTS.items() if c not in off}


def loresheet_limit(settings: dict | None) -> int:
    """How many different loresheets a character may hold; 0 = no limit (the default)."""
    st = settings or {}
    return int(st.get("loresheet_limit") or 0) if int(st.get("loresheet_limit_enabled") or 0) else 0


def validate_restrictions(sheet: dict, settings: dict | None, clan: str | None = None) -> list[str]:
    """Errors for anything on the sheet the chronicle no longer allows. Granted
    entries (src tag) are skipped — the player didn't pick those."""
    errors: list[str] = []
    cat = {"merit": {m["name"].lower(): m for m in v.MERIT_CATALOG},
           "flaw": {m["name"].lower(): m for m in v.FLAW_CATALOG},
           "ritual": {m["name"].lower(): m for m in v.RITUAL_CATALOG},
           "ceremony": {m["name"].lower(): m for m in v.CEREMONY_CATALOG}}
    power_src = {p["name"].lower(): source_of(p) for ps in v.DISCIPLINE_POWERS.values() for p in ps}

    def check(kind, label, key, source):
        why = blocked(kind, key, source, settings)
        if why:
            errors.append(f"{label} {why}.")

    for list_key, kind in (("merits", "merit"), ("advantages", "merit"), ("backgrounds", "merit"), ("flaws", "flaw")):
        for e in sheet.get(list_key) or []:
            if isinstance(e, dict) and e.get("name") and not e.get("src"):
                item = cat[kind].get(str(e["name"]).lower()) or cat["merit" if kind == "flaw" else "flaw"].get(str(e["name"]).lower())
                if item:
                    check(kind, e["name"], item["name"], source_of(item))
                    if extra_kind(item):
                        check(extra_kind(item), e["name"], item["name"], source_of(item))
    for list_key, kind in (("rituals", "ritual"), ("ceremonies", "ceremony")):
        for e in sheet.get(list_key) or []:
            if isinstance(e, dict) and e.get("name"):
                item = cat[kind].get(str(e["name"]).lower())
                if item:
                    check(kind, e["name"], item["name"], source_of(item))
    for ls in sheet.get("loresheets") or []:
        if isinstance(ls, dict) and not ls.get("src"):
            item = v.get_loresheet(str(ls.get("id", "")))
            if item:
                check("loresheet", item["name"], item["id"], source_of(item))
    for p in sheet.get("powers") or []:
        if isinstance(p, dict) and p.get("name") and not p.get("src"):
            check("formula" if p.get("discipline") == ALCHEMY else "power", p["name"], p["name"], power_src.get(str(p["name"]).lower(), "core"))
    for f in sheet.get("formulae") or []:
        if isinstance(f, dict) and f.get("name") and not f.get("src"):
            check("formula", f["name"], f["name"], power_src.get(str(f["name"]).lower(), "core"))
    cap = loresheet_limit(settings)
    held = {str(ls.get("id")) for ls in sheet.get("loresheets") or [] if isinstance(ls, dict) and ls.get("id")}
    if cap and len(held) > cap:
        errors.append(f"This chronicle allows {cap} loresheet{'s' if cap != 1 else ''} per character (you have {len(held)}).")
    clan_slug = v.clan_slug(clan or "")
    if sheet.get("bane_choice") == "variant" and clan_slug in banned_items(settings)["bane"]:
        name = v.V5_CLAN_BANE_VARIANTS.get(clan_slug, {}).get("name", "alternate Bane")
        errors.append(f"The alternate Bane {name} has been banned by staff — use the standard clan Bane.")
    labels = dict(v.V5_DISCIPLINES)
    for key in banned_items(settings)["discipline"]:
        if int(sheet.get(key) or 0) > 0:
            errors.append(f"{labels.get(key, key)} has been banned by staff.")
    return errors


def form_values(form) -> dict:
    """Read the staff form: ``book_<slug>`` checkboxes (checked = on) and
    ``ban_<kind>`` multi-values. Returns {} when the form didn't include the block."""
    if form.get("restrictions_present") != "1":
        return {}
    off = [b["slug"] for b in BOOKS if b["slug"] not in LOCKED_BOOKS and form.get(f"book_{b['slug']}") != "on"]
    bans = {k: sorted(set(form.getlist(f"ban_{k}"))) for k in BAN_KINDS}
    return {"disabled_books": off, "banned_items": bans}


def ban_options() -> dict:
    """Everything staff can ban, for the settings page: kind -> [{key, label, book}]."""
    def row(key, label, src):
        return {"key": key, "label": label, "book": BOOK_NAMES.get(src or "core", src or "core")}
    return {
        "loresheet": [row(l["id"], l["name"], source_of(l)) for l in v.LORESHEET_CATALOG],
        "merit": [row(m["name"], m["name"], source_of(m)) for m in v.MERIT_CATALOG if not extra_kind(m)],
        "flaw": [row(m["name"], m["name"], source_of(m)) for m in v.FLAW_CATALOG if not extra_kind(m)],
        "caitiff_trait": [row(m["name"], f"{m['name']} ({m.get('kind', 'merit')})", source_of(m))
                          for m in v.MERIT_CATALOG + v.FLAW_CATALOG if extra_kind(m) == "caitiff_trait"],
        "thinblood_trait": [row(m["name"], f"{m['name']} ({m.get('kind', 'merit')})", source_of(m))
                            for m in v.MERIT_CATALOG + v.FLAW_CATALOG if extra_kind(m) == "thinblood_trait"],
        "bane": [row(c, f"{c.replace('-', ' ').title()}: {b['name']}", "core") for c, b in v.V5_CLAN_BANE_VARIANTS.items()],
        "discipline": [row(k, label, "core") for k, label in v.V5_DISCIPLINES],
        "power": sorted((row(p["name"], f"{p['name']} ({dict(v.V5_DISCIPLINES).get(d, d)} {p.get('level', '')})", source_of(p))
                         for d, ps in v.DISCIPLINE_POWERS.items() if d != ALCHEMY for p in ps), key=lambda r: r["label"]),
        "formula": [row(p["name"], f"{p['name']} (L{p.get('level', '')})", source_of(p)) for p in v.DISCIPLINE_POWERS.get(ALCHEMY, [])],
        "ritual": [row(r["name"], f"{r['name']} (L{r.get('level', '')})", source_of(r)) for r in v.RITUAL_CATALOG],
        "ceremony": [row(r["name"], f"{r['name']} (L{r.get('level', '')})", source_of(r)) for r in v.CEREMONY_CATALOG],
    }
