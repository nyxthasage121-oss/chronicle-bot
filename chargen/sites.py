"""sites.py — hunting sites: where Kindred feed, how hard it is, and which coterie holds the area.

* Every site has three difficulties, one per hunting style (Force, Stealth, Seduction). Each Predator Type belongs
  to one style (Admin can move them), so a player just looks up the style of their own type.
* A coterie's Chasse lowers the difficulty by 1 per dot (never below 1) for its own members at the site they hold.
  Everyone else gets the base.
* Two ways to run a site (Admin picks): "single" = one coterie owns it and any other coterie in the area shows as
  contesting; "pool" = the site has a set amount of Chasse and any number of coteries can fit inside it.
* Domain Merits are tags on a site and tell players which Predator Types get +1 die there.
* A coterie names its site when it is founded. The claim is checked by staff at sign-off. Nothing here rolls dice or logs hunts.
* The Rack is an optional site of type "rack", used only when Admin turns it on.
"""
from __future__ import annotations

import json

from . import coterie as co
from .db import get_settings, write_audit

STYLES = ("force", "stealth", "seduction")
STYLE_LABELS = {"force": "Force", "stealth": "Stealth", "seduction": "Seduction"}
MODES = {"single": "One coterie owns each site; others in the area contest it",
         "pool": "Each site has an amount of Chasse that any coterie can take a share of"}
_FAVOURED = {m["name"]: m.get("favoured", []) for m in co.catalog()["domain_merits"]}
DOMAIN_MERITS = [{"name": m["name"], "boosts": m["boosts"], "favoured": m.get("favoured", [])} for m in co.catalog()["domain_merits"]]


def mode(conn) -> str:
    m = (get_settings(conn) or {}).get("site_mode")
    return m if m in MODES else "single"


def rack_enabled(conn) -> bool:
    return bool((get_settings(conn) or {}).get("rack_enabled"))


def style_map(conn) -> dict:
    return {r["predator_type"]: r["style"] for r in conn.execute("SELECT * FROM predator_styles")}


def style_of(conn, predator_type: str | None) -> str | None:
    return style_map(conn).get(predator_type or "")


def _clean_dc(v, default=3) -> int:
    try:
        return max(1, min(10, int(v)))
    except (TypeError, ValueError):
        return default


def _tags(raw) -> list[str]:
    try:
        return [t for t in json.loads(raw or "[]") if t in _FAVOURED]
    except (TypeError, ValueError):
        return []


def get(conn, site_id: int) -> dict | None:
    r = conn.execute("SELECT * FROM hunting_sites WHERE id=?", (site_id,)).fetchone()
    return dict(r) if r else None


def claimable(conn) -> list[dict]:
    """Sites a coterie can claim (the Rack is never claimed)."""
    return [dict(r) for r in conn.execute("SELECT * FROM hunting_sites WHERE active=1 AND site_type='hunting' ORDER BY area, name")]


def occupants(conn, site_id: int, include_forming: bool = False) -> list[dict]:
    states = "('forming','submitted','active')" if include_forming else "('submitted','active')"
    rows = conn.execute(f"SELECT id, name, creation_state FROM coteries WHERE site_id=? AND status='active' AND creation_state IN {states} ORDER BY name", (site_id,)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["chasse"] = co.rating(conn, d["id"], "chasse")
        out.append(d)
    return out


def view(conn, site: dict) -> dict:
    """A site with everything the pages show: tags, who is there, contested flag, Chasse used."""
    s = dict(site)
    s["tag_list"] = [{"name": t, "favoured": _FAVOURED.get(t, [])} for t in _tags(s.get("tags"))]
    s["favoured"] = sorted({p for t in s["tag_list"] for p in t["favoured"]})
    s["occupants"] = occ = occupants(conn, s["id"])
    live = [o for o in occ if o["creation_state"] == "active"]
    m = mode(conn)
    s["owner"] = next((o for o in occ if o["id"] == s.get("owner_coterie_id")), None)
    if m == "single":
        s["holders"] = [s["owner"]] if s["owner"] and s["owner"]["creation_state"] == "active" else []
        s["contesting"] = [o for o in occ if not s["owner"] or o["id"] != s["owner"]["id"]]
    else:
        s["holders"] = live
        s["contesting"] = []
    s["is_contested"] = bool(s.get("contested")) or (m == "single" and bool(s["contesting"]) and bool(s["owner"] or len(occ) > 1))
    s["chasse_used"] = sum(o["chasse"] for o in s["holders"]) if m == "pool" else None
    cap = int(s.get("chasse_capacity") or 0)
    s["chasse_free"] = (cap - s["chasse_used"]) if (m == "pool" and cap) else None
    s["dcs"] = {k: s[f"dc_{k}"] for k in STYLES}
    return s


def list_view(conn, include_inactive: bool = False) -> list[dict]:
    q = "SELECT * FROM hunting_sites" + ("" if include_inactive else " WHERE active=1") + " ORDER BY site_type DESC, area, name"
    rows = [view(conn, dict(r)) for r in conn.execute(q)]
    if not rack_enabled(conn):
        rows = [r for r in rows if r["site_type"] != "rack"]
    return rows


def my_dcs(conn, site: dict, characters: list[dict]) -> list[dict]:
    """For each of a player's characters: their style, the base difficulty and the one their coterie's Chasse gives them."""
    styles = style_map(conn)
    out = []
    for ch in characters:
        pred = ch.get("predator_type")
        style = styles.get(pred or "")
        if not style or not ch.get("is_approved"):
            continue
        base = site["dcs"][style]
        mine = co.for_character(conn, ch["id"])
        cut = 0
        if mine and any(h["id"] == mine["id"] for h in site["holders"]):
            cut = co.rating(conn, mine["id"], "chasse")
        out.append({"name": ch["name"], "predator": pred, "style": style, "base": base, "dc": max(1, base - cut), "cut": base - max(1, base - cut),
                    "die": pred in site["favoured"]})
    return out


def warnings_for(conn, site_id: int, coterie_id: int = 0) -> list[str]:
    """Heads-up (never a block) that another coterie is already at this site or in the same area."""
    site = get(conn, site_id)
    if not site:
        return []
    area = (site.get("area") or "").strip().lower()
    rows = conn.execute("""SELECT c.id, c.name, c.creation_state, s.name AS site_name FROM coteries c JOIN hunting_sites s ON s.id=c.site_id
                           WHERE c.status='active' AND c.id!=? AND (c.site_id=? OR (? != '' AND LOWER(COALESCE(s.area,''))=?))""",
                        (coterie_id, site_id, area, area)).fetchall()
    out = []
    for r in rows:
        where = "this site" if r["site_name"] == site["name"] else f"the same area ({r['site_name']})"
        out.append(f"{r['name']} is also in {where}" if r["creation_state"] != "forming" else f"A coterie that hasn't been submitted yet is also in {where}")
    return out


def info_for_picker(conn) -> dict:
    """What the founding form needs to warn live: per site, who else is there."""
    return {str(s["id"]): warnings_for(conn, s["id"]) for s in claimable(conn)}


def set_claim(conn, coterie_id: int, site_id: int | None, actor: str) -> None:
    if site_id:
        s = get(conn, site_id)
        if not s or not s["active"] or s["site_type"] != "hunting":
            raise ValueError("Pick one of the listed hunting sites.")
    elif claimable(conn):
        raise ValueError("Pick the hunting site your coterie is claiming.")
    old = conn.execute("SELECT site_id FROM coteries WHERE id=?", (coterie_id,)).fetchone()
    conn.execute("UPDATE coteries SET site_id=? WHERE id=?", (site_id or None, coterie_id))
    conn.execute("UPDATE hunting_sites SET owner_coterie_id=NULL WHERE owner_coterie_id=? AND id!=?", (coterie_id, site_id or 0))
    write_audit(conn, actor, "coterie_site", "coterie", coterie_id, before={"site_id": old["site_id"] if old else None}, after={"site_id": site_id})


def on_approved(conn, coterie_id: int) -> None:
    """Sign-off: in single-owner mode the first coterie to be approved at a site becomes its owner."""
    c = co.get(conn, coterie_id)
    if not c or not c["site_id"] or mode(conn) != "single":
        return
    conn.execute("UPDATE hunting_sites SET owner_coterie_id=? WHERE id=? AND owner_coterie_id IS NULL", (coterie_id, c["site_id"]))


def on_disbanded(conn, coterie_id: int) -> None:
    conn.execute("UPDATE hunting_sites SET owner_coterie_id=NULL WHERE owner_coterie_id=?", (coterie_id,))


# ── Admin ────────────────────────────────────────────────────────────────────

def save_site(conn, actor: str, site_id: int | None, f) -> int:
    name = (f.get("name") or "").strip()[:80]
    if not name:
        raise ValueError("Give the site a name.")
    kind = "rack" if f.get("site_type") == "rack" and rack_enabled(conn) else "hunting"
    tags = [t for t in f.getlist("tags") if t in _FAVOURED] if hasattr(f, "getlist") else []
    try:
        cap = max(0, min(50, int(f.get("chasse_capacity") or 0)))
    except ValueError:
        cap = 0
    vals = (name, (f.get("area") or "").strip()[:80], (f.get("description") or "").strip()[:1500], kind,
            _clean_dc(f.get("dc_force")), _clean_dc(f.get("dc_stealth")), _clean_dc(f.get("dc_seduction")), cap,
            1 if f.get("contested") == "on" else 0, json.dumps(tags), 1 if f.get("active", "on") == "on" else 0)
    if site_id:
        conn.execute("UPDATE hunting_sites SET name=?, area=?, description=?, site_type=?, dc_force=?, dc_stealth=?, dc_seduction=?, chasse_capacity=?, contested=?, tags=?, active=? WHERE id=?", vals + (site_id,))
    else:
        site_id = conn.execute("INSERT INTO hunting_sites (name, area, description, site_type, dc_force, dc_stealth, dc_seduction, chasse_capacity, contested, tags, active) VALUES (?,?,?,?,?,?,?,?,?,?,?)", vals).lastrowid
    write_audit(conn, actor, "site_saved", "site", site_id, after={"name": name, "tags": tags})
    return site_id


def delete_site(conn, actor: str, site_id: int) -> None:
    if conn.execute("SELECT 1 FROM coteries WHERE site_id=? AND status='active'", (site_id,)).fetchone():
        raise ValueError("A coterie is still on this site. Move them first, or just hide the site.")
    conn.execute("DELETE FROM hunting_sites WHERE id=?", (site_id,))
    write_audit(conn, actor, "site_deleted", "site", site_id)


def set_owner(conn, actor: str, site_id: int, coterie_id: int | None) -> None:
    if coterie_id and not conn.execute("SELECT 1 FROM coteries WHERE id=? AND site_id=?", (coterie_id, site_id)).fetchone():
        raise ValueError("That coterie isn't claiming this site.")
    conn.execute("UPDATE hunting_sites SET owner_coterie_id=? WHERE id=?", (coterie_id or None, site_id))
    write_audit(conn, actor, "site_owner", "site", site_id, after={"coterie_id": coterie_id})


def assign(conn, actor: str, site_id: int, coterie_id: int) -> None:
    if not co.get(conn, coterie_id):
        raise ValueError("Coterie not found.")
    set_claim(conn, coterie_id, site_id, actor)
    if co.get(conn, coterie_id)["creation_state"] == "active":
        on_approved(conn, coterie_id)    # an empty site goes to the coterie that moves in


def save_styles(conn, actor: str, f) -> None:
    for pred in list(style_map(conn)):
        v = f.get(f"style_{pred}")
        if v in STYLES:
            conn.execute("UPDATE predator_styles SET style=? WHERE predator_type=?", (v, pred))
    write_audit(conn, actor, "predator_styles_saved", "settings", None)
