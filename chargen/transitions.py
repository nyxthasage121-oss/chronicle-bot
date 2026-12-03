"""Changing what a character is after creation: Mortal -> Ghoul, Mortal -> Kindred, Ghoul -> Kindred.

Rules come from the V5 Players Guide p.143 ("What Happens If a Ghoul is Embraced?") and p.151
("Corrupting Embrace"), and Corebook p.214 (Generation and Blood Potency table):
  * The new Kindred's clan is their sire's, and their generation is one lower than the sire's.
  * Blood Potency starts at the lowest value of that generation's bracket.
  * A Ghoul's Humanity stays the same; a Mortal loses 1 (the Corrupting Embrace option).
  * Ghoul-specific Merits and Flaws are lost and their points refunded, to be spent on other
    Advantages the Storyteller agrees to — or the ST may let them stay.
  * Disciplines a ghoul already has are kept (the books don't reset them); the ST reviews them.
The player asks, the Storyteller approves, and may change any number in the plan first.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from . import embrace_creation, restrictions
from . import v5_traits as v
from .db import _j, _now, get_character, get_settings, write_audit

# generation -> lowest Blood Potency in its bracket (Corebook p.214)
BP_MIN = {4: 5, 5: 4, 6: 3, 7: 3, 8: 2, 9: 2, 10: 1, 11: 1, 12: 1, 13: 1, 14: 0, 15: 0, 16: 0}
_GHOUL_ONLY = {m["name"].lower() for m in v.MERIT_CATALOG + v.FLAW_CATALOG if m.get("category") == "Ghoul specific"}
XP_PER_DOT = 3


def starting_blood_potency(generation: int | None) -> int | None:
    if generation is None:
        return None
    return BP_MIN.get(generation, 5 if generation < 4 else 0)


def _ghoul_traits(sheet: dict) -> list[dict]:
    out = []
    for key, label in (("merits", "Merit"), ("flaws", "Flaw")):
        for e in sheet.get(key) or []:
            if isinstance(e, dict) and str(e.get("name", "")).lower() in _GHOUL_ONLY:
                out.append({"name": e["name"], "dots": int(e.get("dots") or 0), "kind": label})
    return out


def plan(conn, char: dict, kind: str, *, sire_id: int | None = None, sire_name: str = "", sire_clan: str = "",
         sire_generation: int | None = None, domitor: str = "", domitor_clan: str = "",
         discipline: str = "", power: str = "", outcome: str = "clan", bane_choice: str = "standard",
         creation: dict | None = None) -> dict:
    """Work out what would change. Returns {errors, notes, ...numbers}; the ST can edit the numbers."""
    errors: list[str] = []
    notes: list[str] = []
    ctype = char.get("character_type") or "kindred"
    sheet = char.get("sheet_json") if isinstance(char.get("sheet_json"), dict) else {}
    out = {"kind": kind, "errors": errors, "notes": notes, "from_type": ctype}
    if not char.get("is_approved") or char.get("status") != "active":
        errors.append("Only an approved, active character can change.")
    if kind == "ghoul":
        if ctype != "mortal":
            errors.append("Only a mortal can become a ghoul.")
        if not (domitor or "").strip():
            errors.append("Name the Kindred whose blood sustains them (the domitor).")
        dclan = v.clan_slug(domitor_clan)
        if dclan not in v.CLAN_DISCIPLINES:
            errors.append("Pick the domitor's clan — it decides which Disciplines you can learn.")
        elif discipline not in v.CLAN_DISCIPLINES[dclan]:
            errors.append("Pick one of the Disciplines your domitor's clan has.")
        else:
            entry = next((x for x in v.DISCIPLINE_POWERS.get(discipline, [])
                          if x["name"].lower() == (power or "").strip().lower()), None)
            if not entry or int(entry["level"]) != 1:
                errors.append("Pick a level 1 power from that Discipline.")
            else:
                power = entry["name"]
        out.update({"domitor": (domitor or "").strip(), "domitor_clan": dclan, "discipline": discipline, "power": power})
        notes.append("A sip of Kindred blood is enough; the Storyteller confirms the domitor is on the server. "
                     "More level 1 powers in the domitor's Disciplines can be bought later (10 XP each).")
        return out
    if kind != "embrace":
        errors.append("Choose what is changing.")
        return out
    if ctype not in ("mortal", "ghoul"):
        errors.append("Only a mortal or ghoul can be Embraced.")
    sire = get_character(conn, sire_id) if sire_id else None
    if sire_id and (not sire or (sire.get("character_type") or "kindred") != "kindred" or not sire.get("is_approved")):
        errors.append("The sire has to be an approved Kindred character on this server.")
        sire = None
    if sire and sire["id"] == char["id"]:
        errors.append("A character can't Embrace themselves.")
    if sire and sire["discord_id"] == char["discord_id"]:
        errors.append("The sire has to be someone else's character.")
    if not sire and not sire_id:
        # an NPC sire: the requester says what they are and the ST checks it
        if not (sire_name or "").strip():
            errors.append("Name who Embraced this character.")
        notes.append("Sire isn't a character on the server — the Storyteller will check the clan and generation.")
    clan = v.clan_slug(sire["clan"]) if sire else v.clan_slug(sire_clan)
    gen_src = (sire.get("sheet_json") or {}).get("generation") if sire else sire_generation
    try:
        sire_gen = int(gen_src) if gen_src not in (None, "") else None
    except (TypeError, ValueError):
        sire_gen = None
    if not clan:
        errors.append("The sire's clan is needed.")
    if sire_gen is None:
        errors.append("The sire's generation isn't on their sheet — enter it" if sire else "Enter the sire's generation.")
    new_gen = (sire_gen + 1) if sire_gen else None
    if new_gen and new_gen > 16:
        errors.append("That would be past 16th generation.")
    thin = bool(new_gen and new_gen >= 14)
    if thin:
        # Core p.111: a 13th-or-higher sire makes a thin-blood: BP 0, always clanless, no clan Bane or Compulsion.
        clan = "thin-blood"
        notes.append("A 13th generation or higher sire makes a thin-blood: Blood Potency 0, no clan, no clan Bane or Compulsion. "
                     "Thin-bloods have no Disciplines of their own — Thin-Blood Alchemy and Merits like Discipline Affinity instead; "
                     "the Storyteller reviews any Disciplines the character already has.")
    elif outcome == "caitiff":
        clan = "caitiff"
        notes.append("Caitiff are clanless: no in-clan Disciplines (every Discipline costs the Caitiff rate in XP).")
    variants = restrictions.allowed_bane_variants(get_settings(conn))
    if bane_choice == "variant" and (thin or clan not in variants):
        errors.append("That clan has no alternate Bane here — use the standard one.")
        bane_choice = "standard"
    hum = int(sheet.get("humanity") or 7)
    if ctype == "mortal":
        hum = max(0, hum - 1)
        notes.append("Corrupting Embrace: a mortal loses 1 Humanity (Players Guide p.151).")
    else:
        notes.append("A ghoul keeps the Humanity they had (Players Guide p.143).")
    dropped = _ghoul_traits(sheet) if ctype == "ghoul" else []
    merit_dots = sum(d["dots"] for d in dropped if d["kind"] == "Merit")
    flaw_dots = sum(d["dots"] for d in dropped if d["kind"] == "Flaw")
    if dropped:
        notes.append("Ghoul-specific Merits and Flaws are lost; the points are refunded for other Advantages the ST agrees to.")
    ghoul_discs = []
    if ctype == "ghoul":
        labels = dict(v.V5_DISCIPLINES)
        for k, label in v.V5_DISCIPLINES:
            if int(sheet.get(k) or 0) > 0:
                held = [p["name"] for p in sheet.get("powers") or [] if isinstance(p, dict) and p.get("discipline") == k]
                ghoul_discs.append({"key": k, "label": label, "dots": int(sheet.get(k) or 0), "powers": held})
        if ghoul_discs:
            notes.append("Disciplines they already have are kept; the Storyteller reviews them against their new clan.")
    if sire and v.clan_slug(sire["clan"]) in ("thin-blood",):
        notes.append("The sire is a thin-blood — the Storyteller decides what that means for the childe.")
    settings = get_settings(conn)
    c_errs, c_clean = embrace_creation.validate(char, clan, thin, creation, settings) if clan and new_gen else ([], {})
    errors += c_errs
    out.update({"creation_options": embrace_creation.options(char, clan, thin, settings) if clan else {}, "creation": c_clean,
                "sire_id": sire["id"] if sire else None, "sire_name": sire["name"] if sire else (sire_name or "").strip(),
                "new_clan": clan, "new_generation": new_gen, "new_blood_potency": starting_blood_potency(new_gen),
                "new_humanity": hum, "dropped": dropped, "keep_ghoul_traits": False,
                "new_tier": "thinblood" if thin else "fledgling", "bane_choice": bane_choice, "ghoul_disciplines": ghoul_discs,
                "bane_options": {"variant": variants.get(clan)} if clan in variants and not thin else {},
                "refund_xp": max(0, merit_dots - flaw_dots) * XP_PER_DOT})
    return out


def request(conn, char: dict, kind: str, p: dict, note: str = "") -> int:
    if p["errors"]:
        raise ValueError(" ".join(p["errors"]))
    if conn.execute("SELECT 1 FROM transition_requests WHERE character_id=? AND status='pending'", (char["id"],)).fetchone():
        raise ValueError("This character already has a change waiting on staff.")
    cur = conn.execute("INSERT INTO transition_requests (character_id, kind, from_type, domitor_name, sire_character_id, sire_name, plan, note, created_at) "
                       "VALUES (?,?,?,?,?,?,?,?,?)",
                       (char["id"], kind, p["from_type"], p.get("domitor"), p.get("sire_id"), p.get("sire_name"),
                        json.dumps({k: p[k] for k in ("new_clan", "new_generation", "new_blood_potency", "new_humanity", "dropped",
                                                      "keep_ghoul_traits", "refund_xp", "notes", "domitor_clan", "discipline", "power", "new_tier", "bane_choice", "creation", "ghoul_disciplines") if k in p}),
                        (note or "").strip()[:500] or None, _now()))
    return cur.lastrowid


def get(conn, rid: int) -> dict | None:
    r = conn.execute("SELECT * FROM transition_requests WHERE id=?", (rid,)).fetchone()
    if r:
        r["plan"] = json.loads(r["plan"] or "{}")
    return r


def list_requests(conn, status: str | None = None, character_id: int | None = None) -> list[dict]:
    where, args = ["1=1"], []
    if status:
        where.append("t.status=?"); args.append(status)
    if character_id:
        where.append("t.character_id=?"); args.append(character_id)
    rows = conn.execute(f"""SELECT t.*, c.name AS character_name, c.clan AS old_clan, COALESCE(pp.username, c.discord_id) AS player
                            FROM transition_requests t JOIN characters c ON c.id=t.character_id
                            LEFT JOIN player_profiles pp ON pp.discord_id=c.discord_id
                            WHERE {' AND '.join(where)} ORDER BY t.id DESC LIMIT 100""", args).fetchall()
    for r in rows:
        r["plan"] = json.loads(r["plan"] or "{}")
    return rows


def cancel(conn, rid: int, character_id: int) -> bool:
    return conn.execute("UPDATE transition_requests SET status='cancelled', reviewed_at=? WHERE id=? AND character_id=? AND status='pending'",
                        (_now(), rid, character_id)).rowcount > 0


def reject(conn, rid: int, reviewer: str, reason: str) -> None:
    reason = (reason or "").strip()
    if not reason:
        raise ValueError("Say why.")
    if not conn.execute("UPDATE transition_requests SET status='rejected', reviewed_by=?, reviewed_at=?, rejection_reason=? "
                        "WHERE id=? AND status='pending'", (reviewer, _now(), reason[:300], rid)).rowcount:
        raise ValueError("That request isn't waiting.")
    write_audit(conn, reviewer, "reject_transition", "transition", rid, after={"reason": reason})
    from . import notify
    r = conn.execute("SELECT character_id FROM transition_requests WHERE id=?", (rid,)).fetchone()
    if r:
        notify.tell_owner(conn, r["character_id"], "📋 Request not approved", reason[:300], f"/characters/{r['character_id']}")


def approve(conn, rid: int, reviewer: str, edits: dict | None = None) -> dict:
    """The ST approves, optionally changing the plan's numbers first. Applies the change to the character."""
    req = get(conn, rid)
    if not req or req["status"] != "pending":
        raise ValueError("That request isn't waiting.")
    char = get_character(conn, req["character_id"])
    if not char or char["status"] != "active":
        raise ValueError("The character isn't active.")
    p = {**req["plan"], **{k: x for k, x in (edits or {}).items() if x is not None}}
    sheet = json.loads(json.dumps(char["sheet_json"] if isinstance(char["sheet_json"], dict) else {}))
    now = _now()
    if req["kind"] == "predator":
        from . import predator
        summary = predator.apply(conn, char, p["predator_type"], p.get("choices") or {}, reviewer)
    elif req["kind"] == "ghoul":
        if (char.get("character_type") or "kindred") != "mortal":
            raise ValueError("The character is no longer a mortal.")
        sheet.pop("blood_potency", None)
        disc, power = p.get("discipline"), p.get("power")
        if disc and power:
            sheet[disc] = max(1, int(sheet.get(disc) or 0))
            sheet["powers"] = [*(sheet.get("powers") or []), {"discipline": disc, "name": power, "level": 1}]
        conn.execute("UPDATE characters SET character_type='ghoul', character_tier='ghoul', ghoul_regnant=?, domitor_clan=?, sheet_json=?, updated_at=? WHERE id=?",
                     (req["domitor_name"], p.get("domitor_clan"), _j(sheet), now, char["id"]))
        summary = {"became": "ghoul", "domitor": req["domitor_name"], "discipline": disc, "power": power}
    else:
        if (char.get("character_type") or "kindred") not in ("mortal", "ghoul"):
            raise ValueError("The character is already Kindred.")
        clan, gen = (p.get("new_clan") or "").strip(), p.get("new_generation")
        if not clan or not gen:
            raise ValueError("Set the clan and generation before approving.")
        bp = p.get("new_blood_potency")
        bp = starting_blood_potency(int(gen)) if bp in (None, "") else int(bp)
        dropped = [] if p.get("keep_ghoul_traits") else _ghoul_traits(sheet)
        names = {d["name"].lower() for d in dropped}
        for key in ("merits", "flaws"):
            sheet[key] = [e for e in (sheet.get(key) or []) if not (isinstance(e, dict) and str(e.get("name", "")).lower() in names)]
        tier = p.get("new_tier") if p.get("new_tier") in ("fledgling", "thinblood") else "fledgling"
        choice = p.get("bane_choice") if p.get("bane_choice") == "variant" and v.clan_slug(clan) in v.V5_CLAN_BANE_VARIANTS else "standard"
        sheet["bane_choice"] = choice
        if choice == "variant":
            sheet["bane_variant_name"] = v.V5_CLAN_BANE_VARIANTS[v.clan_slug(clan)]["name"]
        else:
            sheet.pop("bane_variant_name", None)
        sheet["flaws"] = [f for f in (sheet.get("flaws") or []) if not (isinstance(f, dict) and f.get("src") == "clan_bane")]
        bane_flaw = v.V5_CLAN_BANE_FLAWS.get((v.clan_slug(clan), choice))
        if bane_flaw:
            sheet["flaws"].append({"name": bane_flaw["name"], "dots": bane_flaw["dots"], "src": "clan_bane"})
        c_errs, c_clean = embrace_creation.validate(char, clan, tier == "thinblood", p.get("creation"), get_settings(conn))
        if c_errs:
            raise ValueError("The creation picks don't fit what this character becomes: " + " ".join(c_errs))
        embrace_creation.apply(sheet, c_clean)
        sheet["generation"] = int(gen)
        sheet["blood_potency"] = bp
        sheet["humanity"] = int(p.get("new_humanity") if p.get("new_humanity") not in (None, "") else sheet.get("humanity") or 7)
        refund = 0 if p.get("keep_ghoul_traits") else int(p.get("refund_xp") or 0)
        delay = int((get_settings(conn) or {}).get("predator_delay_days") or 60)
        avail = (__import__("chargen.clock", fromlist=["x"]).now() + timedelta(days=delay)).strftime("%Y-%m-%d")
        conn.execute("UPDATE characters SET character_type='kindred', character_tier=?, clan=?, sire=?, ghoul_regnant=NULL, "
                     "domitor_clan=NULL, predator_available_at=?, sheet_json=?, updated_at=? WHERE id=?",
                     (tier, clan, req["sire_name"], avail, _j(sheet), now, char["id"]))
        if refund:
            conn.execute("UPDATE characters SET xp_total = xp_total + ? WHERE id=?", (refund, char["id"]))
            conn.execute("INSERT INTO ledger_entries (character_id, entry_type, xp_delta, reference_type, reference_id, note, created_by, created_at) "
                         "VALUES (?, 'adjustment', ?, 'transition', ?, ?, ?, ?)",
                         (char["id"], refund, rid, "Refund for ghoul-specific Advantages lost in the Embrace", reviewer, now))
        summary = {"became": "kindred", "clan": clan, "generation": int(gen), "blood_potency": bp, "humanity": sheet["humanity"],
                   "dropped": [d["name"] for d in dropped], "refund_xp": refund, "predator_available_at": avail,
                   "bane": None if tier == "thinblood" else (v.V5_CLAN_BANE_VARIANTS[v.clan_slug(clan)]["name"] if choice == "variant"
                                                          else (v.V5_CLAN_INFO.get(v.clan_slug(clan)) or {}).get("bane"))}
    conn.execute("UPDATE transition_requests SET status='approved', reviewed_by=?, reviewed_at=?, plan=? WHERE id=?",
                 (reviewer, now, json.dumps({**p, "applied": summary}), rid))
    write_audit(conn, reviewer, "approve_transition", "character", char["id"], after=summary)
    from . import notify
    notify.tell_owner(conn, char["id"], f"✅ Request approved for {char['name']}", "Staff approved it — check your character page for what changed.", f"/characters/{char['id']}")
    return summary
