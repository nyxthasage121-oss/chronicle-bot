"""Retainers, Mawla / Mawlai and Famuli attached to a player character.

Retainers and Mawla draw on the character's Retainer / Mawla Background dots; the named NPCs together can't use more dots
than the character has. Mawlai (a group of Mawla) cost one dot more than a single Kindred of the same standing
(Corebook p.192). Neonate and Ancilla Mawla can be built here; Elders are coming soon (they need the Gehenna War book).
A character can have only one famulus (Corebook p.245)."""
from __future__ import annotations

import json

from . import v5_traits as v
from .db import _parse, get_settings

RETAINER_BG = ("retainer", "retainers")
MAWLA_BG = ("mawla", "mawali", "mawlai")
MAWLA_TIERS = {"neonate": ("Neonate", 1), "ancilla": ("Ancilla", 2)}
ELDER_NOTE = "Elder and older Mawla are coming soon — they're built from the Gehenna War book."
_KEYS = set(v._ATTR_KEYS) | set(v._SKILL_KEYS) | set(v._disc_keys())


def _bg_dots(char: dict, names: tuple[str, ...]) -> int:
    sheet = char.get("sheet_json") if isinstance(char.get("sheet_json"), dict) else {}
    return sum(int(b.get("dots") or 0) for b in sheet.get("backgrounds") or []
               if isinstance(b, dict) and str(b.get("name", "")).strip().lower() in names)


def mawla_dots(tier: str, group: bool) -> int:
    return MAWLA_TIERS[tier][1] + (1 if group else 0)


def _view(row):
    row = _parse(row, "sheet_json")
    if row is None:
        return None
    if not isinstance(row.get("sheet_json"), dict):
        row["sheet_json"] = {}
    row["is_ghoul"], row["is_group"] = bool(row.get("is_ghoul")), bool(row.get("is_group"))
    return row


def list_for(conn, character_id: int, kind: str | None = None) -> list[dict]:
    q, a = "SELECT * FROM companions WHERE parent_character_id=?", [character_id]
    if kind:
        q, a = q + " AND kind=?", a + [kind]
    return [_view(r) for r in conn.execute(q + " ORDER BY kind, name", a)]


def get(conn, companion_id: int, discord_id: str | None = None) -> dict | None:
    q, a = "SELECT c.* FROM companions c JOIN characters ch ON ch.id=c.parent_character_id WHERE c.id=?", [companion_id]
    if discord_id:
        q, a = q + " AND ch.discord_id=?", a + [discord_id]
    return _view(conn.execute(q, a).fetchone())


def allowance(conn, char: dict) -> dict:
    """Background dots the character has, how many named NPCs use, and what's left."""
    out = {}
    for kind, names in (("retainer", RETAINER_BG), ("mawla", MAWLA_BG)):
        have = _bg_dots(char, names)
        used = sum(c["dots"] for c in list_for(conn, char["id"], kind))
        out[kind] = {"have": have, "used": used, "left": have - used}
    return out


# ── sheets ───────────────────────────────────────────────────────────────────

def _lines(text: str) -> list[str]:
    return [ln.strip() for ln in (text or "").splitlines() if ln.strip()]


def _items(text: str) -> list[dict]:
    """'Name, 2' per line → [{name, dots}]."""
    out = []
    for ln in _lines(text):
        name, _, d = ln.rpartition(",")
        if not name:
            name, d = ln, "1"
        try:
            dots = max(0, min(5, int(d.strip())))
        except ValueError:
            name, dots = ln, 1
        out.append({"name": name.strip()[:60], "dots": dots})
    return out


def sheet_from_form(form) -> dict:
    sheet: dict = {}
    for k in _KEYS:
        try:
            n = int(form.get(k) or 0)
        except (TypeError, ValueError):
            n = 0
        if n > 0:
            sheet[k] = max(0, min(5, n))
    labels = {n.lower(): k for _c, tr in v.V5_SKILLS for k, n in tr}
    specs = []
    for ln in _lines(form.get("specialties") or ""):
        skill, _, name = ln.partition(":")
        if name.strip():
            specs.append({"skill": labels.get(skill.strip().lower(), ""), "name": name.strip()[:60]})
        else:
            specs.append({"skill": "", "name": ln[:60]})
    sheet["specialties"] = specs
    for key in ("merits", "flaws"):
        items = _items(form.get(key) or "")
        if items:
            sheet[key] = items
    return sheet


# ── validation ───────────────────────────────────────────────────────────────

def _retainer_errors(char: dict, sheet: dict, dots: int, ghoul: bool) -> list[str]:
    errs = v.validate_retainer_template(sheet, v.RETAINER_DOTS_TO_TEMPLATE.get(dots, "weak"), is_ghoul=ghoul)
    if ghoul:
        slug = v.clan_slug(char.get("clan") or "")
        inclan = set(v.CLAN_DISCIPLINES.get(slug) or [])
        if slug in ("caitiff", "thin-blood") or not inclan:
            errs.append("A ghoul needs a domitor with a clan Discipline to pass on — Caitiff and thin-blood can't make one.")
        else:
            for k in v._disc_keys():
                if int(sheet.get(k) or 0) > 0 and k not in inclan:
                    errs.append("A ghoul Retainer's Discipline dot must be one of your clan's Disciplines.")
    return errs


def _mawla_errors(sheet: dict, clan: str, tier: str) -> list[str]:
    errs = v.validate_mawla_kindred(sheet, v.clan_slug(clan))
    if tier == "ancilla":      # Ancilla can also take the larger Discipline spreads
        spreads = ("standard", "focused", "strategic")
        base = [int(sheet.get(k) or 0) for k in v._disc_keys()]
        if any(v._disc_alloc_ok(base, v._spread_shape(v.V5_DISCIPLINE_SPREADS[s]["levels"]), 0) for s in spreads):
            errs = [e for e in errs if not e.startswith("Disciplines must follow")]
    return errs


def save(conn, char: dict, form, companion_id: int | None = None) -> int:
    """Create or update a companion from a posted form. Raises ValueError with a joined message."""
    kind = (form.get("kind") or "").strip().lower()
    prev = get(conn, companion_id) if companion_id else None
    if prev:
        kind = prev["kind"]
    if kind not in ("retainer", "mawla"):
        raise ValueError("Pick Retainer or Mawla.")
    name = (form.get("name") or "").strip()[:80]
    if not name:
        raise ValueError("Give them a name.")
    sheet = sheet_from_form(form)
    concept, desc = (form.get("concept") or "").strip()[:200] or None, (form.get("description") or "").strip()[:2000] or None
    row = {"kind": kind, "name": name, "concept": concept, "description": desc, "template": None, "is_ghoul": 0,
           "tier": None, "is_group": 0, "clan": None}
    if kind == "retainer":
        try:
            dots = int(form.get("dots") or 0)
        except ValueError:
            dots = 0
        if dots not in v.RETAINER_DOTS_TO_TEMPLATE:
            raise ValueError("A Retainer is one to three dots.")
        ghoul = form.get("is_ghoul") == "on"
        errs = _retainer_errors(char, sheet, dots, ghoul)
        row.update(dots=dots, template=v.RETAINER_DOTS_TO_TEMPLATE[dots], is_ghoul=int(ghoul), clan=char.get("clan") if ghoul else None)
    else:
        tier = (form.get("tier") or "").strip().lower()
        if tier in ("elder", "primogen", "prince"):
            raise ValueError(ELDER_NOTE)
        if tier not in MAWLA_TIERS:
            raise ValueError("Pick Neonate or Ancilla.")
        group = form.get("is_group") == "on"
        clan = (form.get("clan") or "").strip()
        if clan not in v.CLAN_DISCIPLINES and v.clan_slug(clan) not in v.CLAN_DISCIPLINES:
            raise ValueError("Pick the Mawla's clan.")
        errs = _mawla_errors(sheet, clan, tier)
        row.update(dots=mawla_dots(tier, group), tier=tier, is_group=int(group), clan=clan)
    if errs:
        raise ValueError(" ".join(errs))
    room = allowance(conn, char)[kind]["left"] + (prev["dots"] if prev else 0)
    have = allowance(conn, char)[kind]["have"]
    if row["dots"] > room:
        raise ValueError(f"That takes {row['dots']} dot{'s' if row['dots'] != 1 else ''} of {kind.title()}, "
                         f"and you have {max(room, 0)} free (of {have}). Add dots on your sheet first.")
    cols = ("kind", "name", "dots", "template", "is_ghoul", "tier", "is_group", "clan", "concept", "description")
    vals = [row[c] for c in cols] + [json.dumps(sheet, separators=(",", ":"))]
    if prev:
        conn.execute("UPDATE companions SET " + ",".join(f"{c}=?" for c in cols) + ", sheet_json=?, "
                     "updated_at=strftime('%Y-%m-%dT%H:%M:%SZ','now') WHERE id=?", (*vals, companion_id))
        return companion_id
    return conn.execute("INSERT INTO companions (parent_character_id, " + ",".join(cols) + ", sheet_json) VALUES (?,"
                        + ",".join("?" * (len(cols) + 1)) + ")", (char["id"], *vals)).lastrowid


def delete(conn, companion_id: int) -> None:
    conn.execute("DELETE FROM companions WHERE id=?", (companion_id,))


# ── familiars ────────────────────────────────────────────────────────────────

def _fam(row):
    row = _parse(row, "exceptional")
    if row is None:
        return None
    if not isinstance(row.get("exceptional"), dict):
        row["exceptional"] = {}
    row["is_standard"] = bool(row.get("is_standard"))
    return row


def homebrew_enabled(conn) -> bool:
    return bool((get_settings(conn) or {}).get("homebrew_animals_enabled"))


def catalog(conn, *, player: bool = False) -> list[dict]:
    """Animals players may choose. Staff see everything; homebrew ones show to players only when staff turn them on."""
    rows = [_fam(r) for r in conn.execute("SELECT * FROM familiars ORDER BY is_standard DESC, sort_order, name")]
    return [r for r in rows if r["is_standard"] or not player or homebrew_enabled(conn)]


def get_animal(conn, familiar_id: int) -> dict | None:
    return _fam(conn.execute("SELECT * FROM familiars WHERE id=?", (familiar_id,)).fetchone())


def bonded(conn, character_id: int) -> list[dict]:
    out = []
    for r in conn.execute("SELECT cf.*, f.name AS catalog_name, f.description, f.physical, f.social, f.mental, f.health, f.willpower,"
                          " f.exceptional, f.special FROM character_familiars cf LEFT JOIN familiars f ON f.id=cf.familiar_id "
                          "WHERE cf.character_id=? ORDER BY cf.created_at", (character_id,)):
        r = _fam(r)
        r["animal"] = r.get("catalog_name") or r.get("animal_name") or "Unknown animal"
        out.append(r)
    return out


def animalism(char: dict) -> int:
    try:
        return int((char.get("sheet_json") or {}).get("disc_animalism") or 0)
    except (TypeError, ValueError):
        return 0


def bond(conn, char: dict, familiar_id: int, name: str, notes: str = "") -> int:
    if char.get("character_type") != "kindred" or animalism(char) < 1:
        raise ValueError("Bonding a famulus needs a Kindred with Animalism •.")
    if bonded(conn, char["id"]):
        raise ValueError("A vampire can only have one famulus. Release it first (a new one is allowed when it dies).")
    name = (name or "").strip()[:80]
    if not name:
        raise ValueError("Give your famulus a name.")
    animal = get_animal(conn, familiar_id)
    if not animal or not (animal["is_standard"] or homebrew_enabled(conn)):
        raise ValueError("Choose an animal from the list.")
    return conn.execute("INSERT INTO character_familiars (character_id, familiar_id, animal_name, name, notes) VALUES (?,?,?,?,?)",
                        (char["id"], animal["id"], animal["name"], name, (notes or "").strip()[:500] or None)).lastrowid


def unbond(conn, bond_id: int, discord_id: str) -> int | None:
    r = conn.execute("SELECT cf.id, cf.character_id FROM character_familiars cf JOIN characters ch ON ch.id=cf.character_id "
                     "WHERE cf.id=? AND ch.discord_id=?", (bond_id, discord_id)).fetchone()
    if not r:
        return None
    conn.execute("DELETE FROM character_familiars WHERE id=?", (bond_id,))
    return r["character_id"]


def _stats(form) -> dict:
    def n(k, lo=1, hi=12):
        try:
            return max(lo, min(hi, int(form.get(k) or lo)))
        except ValueError:
            return lo
    exc = {}
    for ln in _lines(form.get("exceptional") or ""):
        nm, _, d = ln.rpartition(" ")
        try:
            if nm.strip():
                exc[nm.strip()[:30]] = max(0, min(12, int(d)))
        except ValueError:
            pass
    return dict(name=(form.get("name") or "").strip()[:60], description=(form.get("description") or "").strip()[:500] or None,
                physical=n("physical"), social=n("social"), mental=n("mental"), health=n("health"), willpower=n("willpower"),
                exceptional=json.dumps(exc, separators=(",", ":")), special=(form.get("special") or "").strip()[:300] or None)


def save_animal(conn, form, staff_id: str, familiar_id: int | None = None) -> int:
    s = _stats(form)
    if not s["name"]:
        raise ValueError("Name the animal.")
    if familiar_id:
        cur = get_animal(conn, familiar_id)
        if not cur or cur["is_standard"]:
            raise ValueError("Corebook animals can't be edited.")
        conn.execute("UPDATE familiars SET name=?, description=?, physical=?, social=?, mental=?, health=?, willpower=?, "
                     "exceptional=?, special=? WHERE id=?", (*s.values(), familiar_id))
        return familiar_id
    nxt = conn.execute("SELECT COALESCE(MAX(sort_order),0)+1 n FROM familiars").fetchone()["n"]
    return conn.execute("INSERT INTO familiars (name, description, physical, social, mental, health, willpower, exceptional, special,"
                        " is_standard, sort_order, created_by) VALUES (?,?,?,?,?,?,?,?,?,0,?,?)", (*s.values(), nxt, staff_id)).lastrowid


def delete_animal(conn, familiar_id: int) -> bool:
    a = get_animal(conn, familiar_id)
    if not a or a["is_standard"]:
        return False
    conn.execute("DELETE FROM familiars WHERE id=?", (familiar_id,))
    return True
