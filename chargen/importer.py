"""importer.py — bring an existing chronicle in: a roster of characters, and XP history.

Two CSV imports, both with a check step first (nothing is written until staff press Import):

* Roster: one row per character. Needs `character_name` and `player_discord` (the numeric Discord ID).
  Optional: clan, character_type (kindred/ghoul/mortal), predator_type, status (active/retired/dead),
  xp_total, xp_spent, creation_xp, notes. Characters are created approved with an empty sheet and a note that the
  sheet still has to be entered. A character that already exists for that player (same name) is skipped.
* XP history: one row per change. Needs `character_name` and `xp` (+ or −). Optional: player_discord (to tell two
  characters with one name apart), note, date. Written as ledger entries and added to the character's XP.
"""
from __future__ import annotations

import csv
import io
import re

from .db import _now, create_character, get_character, update_character, upsert_player, write_audit

MAX_ROWS = 500
_ALIASES = {"name": "character_name", "character": "character_name", "discord_id": "player_discord", "discord": "player_discord",
            "player": "player_discord", "type": "character_type", "predator": "predator_type", "xp_earned": "xp_total",
            "xp_delta": "xp", "amount": "xp", "reason": "note", "notes": "note"}
ROSTER_COLUMNS = "character_name, player_discord, clan, character_type, predator_type, status, xp_total, xp_spent, creation_xp, note"
LEDGER_COLUMNS = "character_name, xp, player_discord, note, date"


def parse(text: str) -> list[dict]:
    text = (text or "").lstrip("﻿").strip()
    if not text:
        raise ValueError("Paste the CSV or choose a file first.")
    rows = list(csv.reader(io.StringIO(text)))
    if len(rows) < 2:
        raise ValueError("The first row has to be a header, followed by at least one row.")
    head = [_ALIASES.get(h.strip().lower().replace(" ", "_"), h.strip().lower().replace(" ", "_")) for h in rows[0]]
    if len(rows) - 1 > MAX_ROWS:
        raise ValueError(f"That's more than {MAX_ROWS} rows. Split the file and import it in parts.")
    return [{head[i]: (v or "").strip() for i, v in enumerate(r) if i < len(head)} for r in rows[1:] if any((c or "").strip() for c in r)]


def _int(v, default=0):
    try:
        return int(str(v if v is not None else "").strip() or default)
    except ValueError:
        return None


def _is_id(v: str) -> bool:
    return bool(re.fullmatch(r"\d{15,22}", v or ""))


def check_roster(conn, rows: list[dict]) -> list[dict]:
    out, seen = [], set()
    for r in rows:
        name, did = r.get("character_name", ""), r.get("player_discord", "")
        item = {"row": r, "label": name or "(no name)", "state": "ok", "message": ""}
        xt, xs, cx = _int(r.get("xp_total")), _int(r.get("xp_spent")), _int(r.get("creation_xp"))
        status = (r.get("status") or "active").lower()
        ctype = (r.get("character_type") or "kindred").lower()
        key = (did, name.lower())
        if not name:
            item.update(state="error", message="No character name.")
        elif not _is_id(did):
            item.update(state="error", message="player_discord must be the numeric Discord ID.")
        elif None in (xt, xs, cx) or min(xt, xs, cx) < 0:
            item.update(state="error", message="XP columns must be whole numbers, 0 or more.")
        elif cx > xt:
            item.update(state="error", message="creation_xp is more than xp_total (xp_total includes creation XP).")
        elif xs > xt:
            item.update(state="error", message="xp_spent is more than xp_total.")
        elif status not in ("active", "retired", "dead"):
            item.update(state="error", message="status must be active, retired or dead.")
        elif ctype not in ("kindred", "ghoul", "mortal"):
            item.update(state="error", message="character_type must be kindred, ghoul or mortal.")
        elif key in seen or conn.execute("SELECT 1 FROM characters WHERE discord_id=? AND LOWER(name)=LOWER(?)", (did, name)).fetchone():
            item.update(state="skip", message="Already exists.")
        seen.add(key)
        out.append(item)
    return out


def commit_roster(conn, actor: str, rows: list[dict]) -> dict:
    made = 0
    checked = check_roster(conn, rows)
    for it in checked:
        if it["state"] != "ok":
            continue
        r = it["row"]
        did = r["player_discord"]
        if not conn.execute("SELECT 1 FROM player_profiles WHERE discord_id=?", (did,)).fetchone():
            upsert_player(conn, did, "Imported player")
        from .sheet_import import _clan
        c = create_character(conn, did, r["character_name"], _clan(r.get("clan")) or r.get("clan") or "Unknown", r.get("predator_type") or None,
                             character_type=(r.get("character_type") or "kindred").lower(), sheet_json={})
        xt, xs, cx = _int(r.get("xp_total")), _int(r.get("xp_spent")), _int(r.get("creation_xp"))
        update_character(conn, c["id"], is_approved=1, approved_by=actor, approved_at=_now(), status=(r.get("status") or "active").lower(),
                         submission_notes=("Imported from CSV: the sheet hasn't been entered yet. " + (r.get("note") or "")).strip())
        conn.execute("UPDATE characters SET xp_total=?, xp_spent=?, creation_xp=?, post_wizard=1 WHERE id=?", (xt, xs, cx, c["id"]))
        if xt - cx > 0:      # creation XP is counted separately from the ledger
            conn.execute("INSERT INTO ledger_entries (character_id, entry_type, xp_delta, reference_type, note, created_by) VALUES (?, 'adjustment', ?, 'import', ?, ?)",
                         (c["id"], xt - cx, "Imported balance", actor))
        if xs:
            conn.execute("INSERT INTO ledger_entries (character_id, entry_type, xp_delta, reference_type, note, created_by) VALUES (?, 'spend', ?, 'import', ?, ?)",
                         (c["id"], -xs, "Imported spent XP", actor))
        made += 1
    write_audit(conn, actor, "import_roster", "import", None, after={"created": made, "rows": len(rows)})
    return {"created": made, "skipped": sum(1 for i in checked if i["state"] == "skip"), "errors": sum(1 for i in checked if i["state"] == "error")}


def _find(conn, name: str, did: str):
    q, args = "SELECT * FROM characters WHERE LOWER(name)=LOWER(?)", [name]
    if did:
        q += " AND discord_id=?"; args.append(did)
    return conn.execute(q, args).fetchall()


def check_ledger(conn, rows: list[dict]) -> list[dict]:
    out = []
    running: dict[int, int] = {}
    for r in rows:
        item = {"row": r, "label": r.get("character_name") or "(no name)", "state": "ok", "message": "", "char_id": None}
        amt = _int(r.get("xp"))
        found = _find(conn, r.get("character_name", ""), r.get("player_discord", "")) if r.get("character_name") else []
        if not r.get("character_name"):
            item.update(state="error", message="No character name.")
        elif amt in (None, 0):
            item.update(state="error", message="xp must be a whole number that isn't 0.")
        elif r.get("date") and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", r["date"]):
            item.update(state="error", message="date must look like 2025-03-14.")
        elif not found:
            item.update(state="error", message="No such character.")
        elif len(found) > 1:
            item.update(state="error", message="More than one character has that name. Add player_discord.")
        else:
            c = found[0]
            bal = running.get(c["id"], 0) + amt
            running[c["id"]] = bal
            if c["xp_total"] + bal < c["xp_spent"]:
                item.update(state="error", message="That would take them below the XP they've already spent.")
            else:
                item["char_id"] = c["id"]
        out.append(item)
    return out


def commit_ledger(conn, actor: str, rows: list[dict]) -> dict:
    n = 0
    for it in check_ledger(conn, rows):
        if it["state"] != "ok":
            continue
        r, amt = it["row"], int(it["row"]["xp"])
        when = (r["date"] + "T12:00:00Z") if r.get("date") else _now()
        conn.execute("UPDATE characters SET xp_total = xp_total + ?, updated_at=? WHERE id=?", (amt, _now(), it["char_id"]))
        conn.execute("INSERT INTO ledger_entries (character_id, entry_type, xp_delta, reference_type, note, created_by, created_at) VALUES (?, 'adjustment', ?, 'import', ?, ?, ?)",
                     (it["char_id"], amt, ("Imported: " + (r.get("note") or "XP history"))[:200], actor, when))
        n += 1
    write_audit(conn, actor, "import_ledger", "import", None, after={"entries": n, "rows": len(rows)})
    return {"entries": n}


# ── Character sheets ─────────────────────────────────────────────────────────

def importable_characters(conn) -> list[dict]:
    """Approved characters, the ones still waiting for a sheet first."""
    rows = conn.execute("""SELECT c.id, c.name, c.clan, c.sheet_json, COALESCE(p.username, c.discord_id) AS player FROM characters c
                           LEFT JOIN player_profiles p ON p.discord_id=c.discord_id WHERE c.is_approved=1 AND c.mawla_of_character_id IS NULL
                           ORDER BY c.name LIMIT 600""").fetchall()
    out = [{"id": r["id"], "name": r["name"], "player": r["player"], "empty": (r["sheet_json"] or "{}").strip() in ("", "{}")} for r in rows]
    return sorted(out, key=lambda x: (not x["empty"], x["name"].lower()))


def check_sheet(conn, character_id: int, text: str) -> dict:
    from .db import get_character, get_settings
    from .sheet_import import convert, summary
    from .staff_tools import check_character
    char = get_character(conn, character_id)
    if not char:
        raise ValueError("Pick a character.")
    sheet, header, notes = convert(text)
    trial = dict(char, sheet_json=sheet, **{k: x for k, x in header.items() if k in ("clan", "predator_type")})
    problems = check_character(conn, trial, dict(get_settings(conn) or {}))
    return {"char": char, "sheet": sheet, "header": header, "notes": notes, "problems": problems, "summary": summary(sheet)}


def commit_sheet(conn, actor: str, character_id: int, text: str) -> dict:
    res = check_sheet(conn, character_id, text)
    char = res["char"]
    fields = {"sheet_json": res["sheet"]}
    for k in ("clan", "predator_type", "ambition", "desire", "concept"):
        if res["header"].get(k):
            fields[k] = res["header"][k]
    note = (char.get("submission_notes") or "").replace("Imported from CSV: the sheet hasn't been entered yet.", "").strip()
    fields["submission_notes"] = (note + " Sheet imported from JSON.").strip()
    from .db import write_audit
    write_audit(conn, actor, "import_sheet", "character", character_id, before={"had_sheet": bool(char.get("sheet_json"))},
                after={"notes": res["notes"][:20], "problems": res["problems"][:20]})
    update_character(conn, character_id, **fields)
    return res
