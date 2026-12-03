"""Picking a Predator Type after the Embrace: opens on the character's unlock date, ST approves, grants applied here."""
from __future__ import annotations

import json
from datetime import datetime
from zoneinfo import ZoneInfo

from . import v5_traits as v
from .db import _j, _now, get_character, is_component_allowed, write_audit


def today() -> str:
    return datetime.now(ZoneInfo("America/New_York")).strftime("%Y-%m-%d")


def available_types(conn) -> list[str]:
    return [p for p in v.V5_PREDATOR_TYPES if is_component_allowed(conn, "predator_type", p, v.V5_RESTRICTED_PREDATOR_TYPES)]


def status(conn, char: dict) -> dict:
    """{state: na|locked|open|pending|chosen, opens: date}"""
    if (char.get("character_type") or "kindred") != "kindred" or not char.get("predator_available_at"):
        return {"state": "chosen" if char.get("predator_type") else "na"}
    if char.get("predator_type"):
        return {"state": "chosen"}
    if conn.execute("SELECT 1 FROM transition_requests WHERE character_id=? AND kind='predator' AND status='pending'", (char["id"],)).fetchone():
        return {"state": "pending", "opens": char["predator_available_at"]}
    return {"state": "open" if char["predator_available_at"] <= today() else "locked", "opens": char["predator_available_at"]}


def _thin(char: dict) -> bool:
    return v.clan_slug(char.get("clan") or "") == "thin-blood" or char.get("character_tier") == "thinblood"


def plan(conn, char: dict, ptype: str, choices: dict | None, *, check_status: bool = True) -> dict:
    """Validate a pick and list what it grants. choices keys follow the wizard: s<i> option index, d<i> Discipline,
    c<i> option index, p<i> {name: dots}."""
    errors: list[str] = []
    choices = choices if isinstance(choices, dict) else {}
    st = status(conn, char) if check_status else {"state": "open"}
    if st["state"] == "locked":
        errors.append(f"You can pick your Predator Type from {st['opens']}.")
    elif st["state"] in ("chosen", "na"):
        errors.append("This character has no Predator Type to pick.")
    elif st["state"] == "pending":
        errors.append("You already have a pick waiting on staff.")
    info = v.V5_PREDATOR_INFO.get(ptype)
    if not info or ptype not in available_types(conn):
        errors.append("Pick a Predator Type from the list.")
        return {"errors": errors, "grants": []}
    clan = v.clan_slug(char.get("clan") or "")
    thin = _thin(char)
    out: list[dict] = []
    for gi, g in enumerate(info["grants"]):
        k = g["kind"]
        if k == "specialty":
            try:
                o = g["options"][int(choices.get(f"s{gi}"))]
                out.append({"kind": "specialty", "skill": o["skill"], "name": o["name"]})
            except (TypeError, ValueError, IndexError):
                errors.append("Choose a specialty.")
        elif k == "discipline" and not thin:
            opts = v.predator_grant_options(list(g["options"]), clan, None, restrict=g.get("restrict"))
            d = choices.get(f"d{gi}")
            if d not in opts:
                errors.append("Choose the Discipline you gain a dot in.")
            elif int(char["sheet_json"].get(d) or 0) >= 5:
                errors.append("That Discipline is already at 5.")
            else:
                out.append({"kind": "discipline", "trait": d})
        elif k == "delta":
            out.append(dict(g))
        elif k == "fixed":
            out.append({"kind": "fixed", "list": g["list"], "name": g["name"], "dots": g["dots"]})
        elif k == "choice":
            try:
                sub = g["options"][int(choices.get(f"c{gi}"))]
                out.append({"kind": "fixed", "list": sub["list"], "name": sub["name"], "dots": sub["dots"]})
            except (TypeError, ValueError, IndexError):
                errors.append(f"Choose: {g.get('prompt', 'an option')}.")
        elif k == "pool":
            alloc = choices.get(f"p{gi}") or {}
            used = 0
            for name in g["options"]:
                try:
                    d = max(0, int(alloc.get(name) or 0))
                except (TypeError, ValueError):
                    d = 0
                used += d
                if d:
                    out.append({"kind": "fixed", "list": g["list"], "name": name, "dots": d})
            if used != g["dots"]:
                errors.append(f"Spend exactly {g['dots']} dots across {' / '.join(g['options'])}.")
    return {"errors": errors, "grants": out, "predator_type": ptype, "benefits": info.get("benefits", ""),
            "restricted": ptype in v.V5_RESTRICTED_PREDATOR_TYPES}


def request(conn, char: dict, ptype: str, choices: dict, note: str = "") -> int:
    p = plan(conn, char, ptype, choices)
    if p["errors"]:
        raise ValueError(" ".join(p["errors"]))
    cur = conn.execute("INSERT INTO transition_requests (character_id, kind, from_type, plan, note, created_at) VALUES (?,?,?,?,?,?)",
                       (char["id"], "predator", "kindred", json.dumps({"predator_type": ptype, "choices": choices}),
                        (note or "").strip()[:500] or None, _now()))
    return cur.lastrowid


def apply(conn, char: dict, ptype: str, choices: dict, reviewer: str) -> dict:
    """Re-validate and write the grants onto the sheet. Called from transitions.approve."""
    p = plan(conn, char, ptype, choices, check_status=False)
    if p["errors"]:
        raise ValueError(" ".join(p["errors"]))
    sheet = json.loads(json.dumps(char["sheet_json"] if isinstance(char["sheet_json"], dict) else {}))
    for g in p["grants"]:
        k = g["kind"]
        if k == "specialty":
            sheet.setdefault("specialties", []).append({"skill": g["skill"], "name": g["name"], "src": "predator"})
        elif k == "discipline":
            sheet[g["trait"]] = int(sheet.get(g["trait"]) or 0) + 1
        elif k == "delta" and g.get("trait") in ("humanity", "blood_potency"):
            sheet[g["trait"]] = max(0, min(10, int(sheet.get(g["trait"]) or 0) + int(g.get("delta", 0))))
        elif k == "fixed":
            sheet.setdefault(g["list"], []).append({"name": g["name"], "dots": g["dots"], "src": "predator"})
    sheet["predator_choices"] = choices
    conn.execute("UPDATE characters SET predator_type=?, sheet_json=?, updated_at=? WHERE id=?", (ptype, _j(sheet), _now(), char["id"]))
    return {"predator_type": ptype, "grants": [g.get("name") or g.get("trait") or g.get("skill") for g in p["grants"]]}
