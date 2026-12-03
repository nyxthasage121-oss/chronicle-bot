"""Retainers, Mawla / Mawlai and Famuli attached to a player character.

Retainers and Mawla draw on the character's Retainer / Mawla Background dots; the named NPCs together can't use more dots
than the character has. Mawlai (a group of Mawla) cost one dot more than a single Kindred of the same standing
(Corebook p.192). Neonate and Ancilla Mawla can be built here; Elders are coming soon (they need the Gehenna War book).
A character can have only one famulus (Corebook p.245)."""
from __future__ import annotations

import json

from . import v5_traits as v
from .blanking import today
from .db import _parse, get_settings

RETAINER_BG = ("retainer", "retainers")
MAWLA_BG = ("mawla", "mawali", "mawlai")
MAWLA_TIERS = {"neonate": ("Neonate", 1), "ancilla": ("Ancilla", 2)}
ELDER_NOTE = "Elder and older Mawla are coming soon — they're built from the Gehenna War book."
_KEYS = set(v._ATTR_KEYS) | set(v._SKILL_KEYS) | set(v._disc_keys())


def mawla_dots(tier: str, group: bool) -> int:
    return MAWLA_TIERS[tier][1] + (1 if group else 0)


def group_size(conn, dots: int) -> int:
    """Sheets a Mawlai group needs: one per dot unless staff set a fixed size (the books give no number)."""
    fixed = int((get_settings(conn) or {}).get("mawlai_group_size") or 0)
    return fixed if fixed > 0 else max(1, dots)


def _view(row):
    row = _parse(row, "sheet_json")
    if row is None:
        return None
    if not isinstance(row.get("sheet_json"), dict):
        row["sheet_json"] = {}
    row["is_ghoul"], row["is_group"] = bool(row.get("is_ghoul")), bool(row.get("is_group"))
    row["blanked"] = row.get("blanked_on") == today()
    return row


_SEL = ("SELECT c.*, ch.name AS sheet_name, ch.clan AS sheet_clan, ch.is_approved AS sheet_approved, ch.is_draft AS sheet_draft, "
        "ch.rejected_at AS sheet_rejected FROM companions c LEFT JOIN characters ch ON ch.id=c.sheet_character_id")


def sheet_state(c: dict) -> str:
    if not c.get("sheet_character_id"):
        return ""
    if c.get("sheet_approved"):
        return "approved"
    if c.get("sheet_draft"):
        return "draft"
    return "returned" if c.get("sheet_rejected") else "waiting for staff"


def list_for(conn, character_id: int, kind: str | None = None) -> list[dict]:
    q, a = _SEL + " WHERE c.parent_character_id=?", [character_id]
    if kind:
        q, a = q + " AND c.kind=?", a + [kind]
    out = [_view(r) for r in conn.execute(q + " ORDER BY c.kind, c.group_name, c.name", a)]
    for c in out:
        if c.get("sheet_name"):
            c["name"], c["clan"] = c["sheet_name"], c.get("sheet_clan") or c.get("clan")
        c["state"] = sheet_state(c)
    return out


def get(conn, companion_id: int, discord_id: str | None = None) -> dict | None:
    q, a = _SEL + " JOIN characters pc ON pc.id=c.parent_character_id WHERE c.id=?", [companion_id]
    if discord_id:
        q, a = q + " AND pc.discord_id=?", a + [discord_id]
    r = _view(conn.execute(q, a).fetchone())
    if r and r.get("sheet_name"):
        r["name"] = r["sheet_name"]
    return r


def _entries(char: dict, names: tuple[str, ...]) -> list[int]:
    """Each Retainer / Mawla Background entry on the sheet is one person (or one group): its dots."""
    sheet = char.get("sheet_json") if isinstance(char.get("sheet_json"), dict) else {}
    return sorted((int(b.get("dots") or 0) for b in sheet.get("backgrounds") or []
                   if isinstance(b, dict) and str(b.get("name", "")).strip().lower() in names and int(b.get("dots") or 0) > 0), reverse=True)


def units(conn, character_id: int, kind: str) -> list[dict]:
    """The people (or groups) already built: a Mawlai group is one unit however many sheets it has."""
    out, groups = [], {}
    for c in list_for(conn, character_id, kind):
        if c.get("group_name"):
            g = groups.setdefault(c["group_name"], {"dots": c["dots"], "name": c["group_name"], "members": [], "group": True})
            g["members"].append(c)
        else:
            out.append({"dots": c["dots"], "name": c["name"], "members": [c], "group": False})
    return out + list(groups.values())


def _free(char, conn, kind, skip_id=None) -> list[int]:
    have = _entries(char, RETAINER_BG if kind == "retainer" else MAWLA_BG)
    for u in units(conn, char["id"], kind):
        if skip_id and any(m["id"] == skip_id for m in u["members"]) and len(u["members"]) == 1:
            continue
        if u["dots"] in have:
            have.remove(u["dots"])
    return have


def allowance(conn, char: dict) -> dict:
    out = {}
    for kind, names in (("retainer", RETAINER_BG), ("mawla", MAWLA_BG)):
        have = _entries(char, names)
        out[kind] = {"have": have, "free": _free(char, conn, kind)}
    return out


def to_build(conn, char: dict) -> list[str]:
    """What still has to be built before play: unfilled Retainer / Mawla dots and unfinished Mawlai groups."""
    todo = []
    for kind in ("retainer", "mawla"):
        for d in _free(char, conn, kind):
            if kind == "retainer":
                todo.append(f"Retainer {'●' * d} — not built yet")
            elif d == 1:
                todo.append("Mawla ● — a Neonate, not built yet")
            elif d == 2:
                todo.append(f"Mawla ●● — an Ancilla, or a group of Neonates ({group_size(conn, 2)} sheets), not built yet")
            else:
                todo.append(f"Mawla {'●' * d} — a group of Ancilla ({group_size(conn, d)} sheets); Elder is coming soon")
    for u in units(conn, char["id"], "mawla"):
        need = group_size(conn, u["dots"])
        if u["group"] and len(u["members"]) < need:
            todo.append(f"Mawlai “{u['name']}” — {len(u['members'])} of {need} sheets started")
        for m in u["members"]:
            if m["state"] in ("draft", "returned"):
                todo.append(f"{m['name']} — sheet is a {m['state']}: finish it and submit it for review")
            elif m["state"] == "waiting for staff":
                todo.append(f"{m['name']} — sheet is waiting for staff")
    return todo


def blank(conn, companion_id: int) -> str:
    c = get(conn, companion_id)
    if c["group_name"]:
        conn.execute("UPDATE companions SET blanked_on=? WHERE parent_character_id=? AND group_name=?", (today(), c["parent_character_id"], c["group_name"]))
        return f"{c['group_name']} (the whole group) is blanked until tomorrow."
    conn.execute("UPDATE companions SET blanked_on=? WHERE id=?", (today(), companion_id))
    return f"{c['name']} is blanked until tomorrow."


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
           "tier": None, "is_group": 0, "clan": None, "group_name": None}
    dots = None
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
        raise ValueError("Mawla are built on their own: use “Start a Mawla sheet”.")
    if errs:
        raise ValueError(" ".join(errs))
    if kind == "retainer":
        dots = row["dots"]
    if dots is not None:
        free = _free(char, conn, kind, prev["id"] if prev else None)
        if dots not in free:
            what = ("a Mawlai group of " + MAWLA_TIERS[row["tier"]][0] + " Kindred" if row.get("group_name") else f"a {kind.title()}")
            raise ValueError(f"You don't have a free {'●' * row['dots']} {kind.title()} entry on your sheet for {what}. "
                             "Add one through your sheet or XP first.")
    cols = ("kind", "name", "dots", "template", "is_ghoul", "tier", "is_group", "clan", "group_name", "concept", "description")
    vals = [row[c] for c in cols] + [json.dumps(sheet, separators=(",", ":"))]
    if prev:
        conn.execute("UPDATE companions SET " + ",".join(f"{c}=?" for c in cols) + ", sheet_json=?, "
                     "updated_at=strftime('%Y-%m-%dT%H:%M:%SZ','now') WHERE id=?", (*vals, companion_id))
        return companion_id
    return conn.execute("INSERT INTO companions (parent_character_id, " + ",".join(cols) + ", sheet_json) VALUES (?,"
                        + ",".join("?" * (len(cols) + 1)) + ")", (char["id"], *vals)).lastrowid


def start_mawla(conn, char: dict, tier: str, group_name: str = "") -> int:
    """Claim a free Mawla entry and open a draft character for it; the player then builds it in the wizard.
    Returns the new character's id."""
    tier = (tier or "").strip().lower()
    if tier in ("elder", "primogen", "prince"):
        raise ValueError(ELDER_NOTE)
    if tier not in MAWLA_TIERS:
        raise ValueError("Pick Neonate or Ancilla.")
    gname = (group_name or "").strip()[:60]
    dots = mawla_dots(tier, bool(gname))
    if gname:
        mates = [m for m in list_for(conn, char["id"], "mawla") if m.get("group_name") == gname]
        if mates and (mates[0]["dots"] != dots or mates[0]["tier"] != tier):
            raise ValueError(f"“{gname}” is a group of {mates[0]['tier'].title()} Kindred — every sheet in it has to match.")
        if len(mates) >= group_size(conn, dots):
            raise ValueError(f"“{gname}” already has all {group_size(conn, dots)} of its sheets.")
        need_slot = not mates
    else:
        need_slot = True
    if need_slot and dots not in _free(char, conn, "mawla"):
        raise ValueError(f"You don't have a free {'●' * dots} Mawla entry on your sheet for "
                         + (f"a Mawlai group of {MAWLA_TIERS[tier][0]} Kindred" if gname else f"a {MAWLA_TIERS[tier][0]} Mawla")
                         + ". Add one through your sheet or XP first.")
    from .db import create_character, update_character
    sheet = create_character(conn, discord_id=char["discord_id"], name="New Mawla", clan="", character_type="kindred")
    update_character(conn, sheet["id"], is_draft=1, character_tier=tier, mawla_of_character_id=char["id"])
    conn.execute("INSERT INTO companions (parent_character_id, kind, name, dots, tier, is_group, group_name, sheet_character_id, sheet_json) "
                 "VALUES (?,?,?,?,?,?,?,?,?)", (char["id"], "mawla", "New Mawla", dots, tier, int(bool(gname)), gname or None, sheet["id"], "{}"))
    return sheet["id"]


def delete(conn, companion_id: int) -> None:
    c = get(conn, companion_id)
    conn.execute("DELETE FROM companions WHERE id=?", (companion_id,))
    if c and c.get("sheet_character_id") and not c.get("sheet_approved"):
        conn.execute("DELETE FROM characters WHERE id=? AND mawla_of_character_id IS NOT NULL", (c["sheet_character_id"],))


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
