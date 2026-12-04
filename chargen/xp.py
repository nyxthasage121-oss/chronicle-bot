"""XP tracking: earn claims, spend requests, ledger.

Ported from Enoch and generalised. Differences worth knowing:
  * Spends are built from the character's own sheet, so the current dots, the cost
    category (in-clan / out-of-clan / Caitiff / ghoul) and the limits come from the
    sheet instead of being typed by the player.
  * The creation rules are reused: clan/cult limits, exclusions, power prerequisites,
    disabled books and banned items all apply to what a character buys later.
  * Nothing is approved automatically — staff approve every claim and spend.
  * The XP cap is off unless staff turns it on.
"""
from __future__ import annotations

import copy
import json
import re

from . import restrictions, v5_traits as v
from .db import _j, _now, _parse, get_character, get_settings, write_audit
LORESHEET_DOT_XP = v.LORESHEET_DOT_XP
from .xp_rules import HUMANITY_CONDITIONS, INGRAINED_XP_CAP, RULES, calculate_cost, validate_humanity_conditions

URL_RE = re.compile(r"^https?://\S+$")
SPEND_KINDS = ("attribute", "skill", "discipline", "specialty", "advantage", "ritual",
               "ceremony", "formula", "loresheet", "blood_potency", "humanity")
_ATTR_KEYS = [k for _, traits in v.V5_ATTRIBUTES for k, _ in traits]
_SKILL_KEYS = [k for _, traits in v.V5_SKILLS for k, _ in traits]
_DISC_LABELS = dict(v.V5_DISCIPLINES)
_LABELS = {**{k: l for _, t in v.V5_ATTRIBUTES for k, l in t}, **{k: l for _, t in v.V5_SKILLS for k, l in t},
           **_DISC_LABELS, "blood_potency": "Blood Potency", "humanity": "Humanity"}


# ── Periods & criteria ───────────────────────────────────────────────────────

def list_periods(conn, limit: int = 30) -> list[dict]:
    return conn.execute("SELECT * FROM play_periods ORDER BY opens_at DESC, id DESC LIMIT ?", (limit,)).fetchall()


def active_period(conn) -> dict | None:
    from .nights import sync_throttled
    sync_throttled(conn)
    return conn.execute("SELECT * FROM play_periods WHERE is_active=1 ORDER BY id DESC LIMIT 1").fetchone()


def create_period(conn, label: str, opens_at: str, closes_at: str, actor_id: str, make_active: bool = True) -> dict:
    label = (label or "").strip()
    if not label:
        raise ValueError("Give the period a name.")
    if not opens_at or not closes_at or closes_at < opens_at:
        raise ValueError("The period needs an open date and a close date after it.")
    if make_active:
        conn.execute("UPDATE play_periods SET is_active=0")
    cur = conn.execute(
        "INSERT INTO play_periods (label, opens_at, closes_at, is_active, created_by) VALUES (?,?,?,?,?)",
        (label[:80], opens_at, closes_at, int(make_active), actor_id))
    write_audit(conn, actor_id, "create_period", "period", cur.lastrowid, after={"label": label})
    return conn.execute("SELECT * FROM play_periods WHERE id=?", (cur.lastrowid,)).fetchone()


def set_active_period(conn, period_id: int, actor_id: str) -> None:
    conn.execute("UPDATE play_periods SET is_active=0")
    conn.execute("UPDATE play_periods SET is_active=1 WHERE id=?", (period_id,))
    write_audit(conn, actor_id, "activate_period", "period", period_id)


def list_criteria(conn, active_only: bool = False) -> list[dict]:
    q = "SELECT * FROM criteria" + (" WHERE active=1" if active_only else "") + " ORDER BY sort_order, id"
    return conn.execute(q).fetchall()


def save_criterion(conn, actor_id: str, *, criterion_id: int | None, label: str, xp_value: int,
                   category: str, description: str = "", requires_rp_links: bool = True,
                   requires_text_note: bool = False, active: bool = True) -> None:
    label = (label or "").strip()
    if not label:
        raise ValueError("A criterion needs a name.")
    if category not in ("base", "player", "staff", "helper"):
        raise ValueError("Unknown criterion type.")
    xp_value = max(0, min(50, int(xp_value)))
    vals = (label[:60], description[:200], xp_value, category, int(requires_rp_links), int(requires_text_note), int(active))
    if criterion_id:
        conn.execute("UPDATE criteria SET label=?, description=?, xp_value=?, category=?, requires_rp_links=?, "
                     "requires_text_note=?, active=? WHERE id=?", (*vals, criterion_id))
    else:
        nxt = conn.execute("SELECT COALESCE(MAX(sort_order),0)+1 AS n FROM criteria").fetchone()["n"]
        conn.execute("INSERT INTO criteria (label, description, xp_value, category, requires_rp_links, "
                     "requires_text_note, active, sort_order) VALUES (?,?,?,?,?,?,?,?)", (*vals, nxt))
    write_audit(conn, actor_id, "save_criterion", "criteria", criterion_id, after={"label": label, "xp": xp_value})


# ── Cap, balance, ledger ─────────────────────────────────────────────────────

def cap_settings(conn) -> tuple[bool, int]:
    s = get_settings(conn) or {}
    return bool(s.get("xp_cap_enabled", 0)), int(s.get("xp_cap_amount", 350) or 350)


def pending_spend_total(conn, character_id: int) -> int:
    return int(conn.execute("SELECT COALESCE(SUM(verified_cost),0) AS n FROM spend_requests "
                            "WHERE character_id=? AND status='pending'", (character_id,)).fetchone()["n"])


def summary(conn, char: dict) -> dict:
    cap_on, cap = cap_settings(conn)
    pending = pending_spend_total(conn, char["id"])
    earned = int(char["xp_total"]) - int(char.get("creation_xp") or 0)
    return {"total": int(char["xp_total"]), "spent": int(char["xp_spent"]), "available": int(char["xp_total"]) - int(char["xp_spent"]),
            "pending": pending, "spendable": max(0, int(char["xp_total"]) - int(char["xp_spent"]) - pending),
            "earned": earned, "nights": __import__("chargen.nights", fromlist=["x"]).nights_played(conn, char["id"]), "cap_on": cap_on, "cap": cap, "cap_left": max(0, cap - earned) if cap_on else None,
            "retirement_eligible_at": char.get("retirement_eligible_at")}


def ledger(conn, character_id: int, limit: int = 100) -> list[dict]:
    return conn.execute("SELECT * FROM ledger_entries WHERE character_id=? ORDER BY id DESC LIMIT ?",
                        (character_id, limit)).fetchall()


def adjust_xp(conn, character_id: int, amount: int, note: str, actor_id: str) -> dict:
    """Staff: grant (+) or remove (−) XP by hand; always written to the ledger."""
    note = (note or "").strip()
    if not amount:
        raise ValueError("Enter an amount.")
    if not note:
        raise ValueError("Say why — it goes in the ledger.")
    char = get_character(conn, character_id)
    if not char:
        raise ValueError("Character not found.")
    if amount < 0 and char["xp_total"] + amount < char["xp_spent"]:
        raise ValueError("That would take the character below the XP they've already spent.")
    now = _now()
    conn.execute("UPDATE characters SET xp_total = xp_total + ?, updated_at=? WHERE id=?", (amount, now, character_id))
    conn.execute("INSERT INTO ledger_entries (character_id, entry_type, xp_delta, reference_type, note, created_by, created_at) "
                 "VALUES (?, 'adjustment', ?, 'manual', ?, ?, ?)", (character_id, amount, note[:200], actor_id, now))
    write_audit(conn, actor_id, "adjust_xp", "character", character_id, after={"delta": amount, "note": note})
    return get_character(conn, character_id)


# ── Claims ───────────────────────────────────────────────────────────────────

def _claim(row):
    return _parse(row, "claimed_criteria", "rp_links")


def get_claim(conn, claim_id: int) -> dict | None:
    return _claim(conn.execute("SELECT * FROM xp_claims WHERE id=?", (claim_id,)).fetchone())


def list_claims(conn, *, character_id: int | None = None, status: str | None = None, limit: int = 100) -> list[dict]:
    where, args = ["1=1"], []
    if character_id:
        where.append("xc.character_id=?"); args.append(character_id)
    if status:
        where.append("xc.status=?"); args.append(status)
    rows = conn.execute(f"""SELECT xc.*, c.name AS character_name, pd.label AS period_label,
                                   COALESCE(pp.username, c.discord_id) AS player
                            FROM xp_claims xc JOIN characters c ON c.id=xc.character_id
                            LEFT JOIN play_periods pd ON pd.id=xc.play_period_id
                            LEFT JOIN player_profiles pp ON pp.discord_id=c.discord_id
                            WHERE {' AND '.join(where)} ORDER BY xc.id DESC LIMIT ?""", (*args, limit)).fetchall()
    return [_claim(r) for r in rows]


def _build_claim(conn, criteria_ids: list[int], rp_links: list[str], helper_note: str | None):
    """Check what a player is claiming and work out what it is worth. Returns (snapshot, xp, path, links)."""
    crits = {c["id"]: c for c in list_criteria(conn, active_only=True)}
    chosen = [crits[i] for i in dict.fromkeys(criteria_ids) if i in crits]
    if not chosen:
        raise ValueError("Pick at least one thing you're claiming for.")
    cats = {c["category"] for c in chosen}
    if "staff" in cats and "helper" in cats:
        raise ValueError("Staff activity and helper activity can't be claimed together.")
    links = [l.strip() for l in rp_links if l and l.strip()]
    bad = [l for l in links if not URL_RE.match(l)]
    if bad:
        raise ValueError("Links must start with http:// or https:// — check: " + bad[0][:60])
    if any(c["requires_rp_links"] for c in chosen) and not links:
        needing = ", ".join(c["label"] for c in chosen if c["requires_rp_links"])
        raise ValueError(f"Add a link to your scenes — needed for: {needing}.")
    if any(c["requires_text_note"] for c in chosen) and not (helper_note or "").strip():
        raise ValueError("Say what you did — a note is needed for " + ", ".join(c["label"] for c in chosen if c["requires_text_note"]) + ".")
    path = "staff" if "staff" in cats else "helper" if "helper" in cats else "none"
    snapshot = [{"id": c["id"], "label": c["label"], "xp": c["xp_value"]} for c in chosen]
    xp = sum(c["xp"] for c in snapshot)
    return snapshot, xp, path, links


def submit_claim(conn, char: dict, criteria_ids: list[int], rp_links: list[str], helper_note: str | None) -> dict:
    """A player claims XP for the active period. The server decides what each criterion is
    worth and enforces the one-claim-per-period and staff/helper rules."""
    from .legacy import active_xp_block
    if (_b := active_xp_block(char)):
        raise ValueError(_b)
    if not char.get("is_approved"):
        raise ValueError("Your character has to be approved before it can claim XP.")
    period = active_period(conn)
    if not period:
        raise ValueError("There's no open XP period right now.")
    from .clock import today_str
    now = _now()
    if not (period["opens_at"][:10] <= today_str() <= period["closes_at"][:10]):
        raise ValueError(f"{period['label']} isn't open for claims today.")
    if conn.execute("SELECT 1 FROM xp_claims WHERE character_id=? AND play_period_id=? AND status IN ('pending','approved')",
                    (char["id"], period["id"])).fetchone():
        raise ValueError("You've already claimed XP for this period.")
    snapshot, xp, path, links = _build_claim(conn, criteria_ids, rp_links, helper_note)
    cur = conn.execute("INSERT INTO xp_claims (character_id, play_period_id, claimed_criteria, rp_links, path, helper_note, "
                       "xp_claimed, status, submitted_at) VALUES (?,?,?,?,?,?,?, 'pending', ?)",
                       (char["id"], period["id"], _j(snapshot), _j(links), path, (helper_note or "").strip() or None, xp, now))
    return get_claim(conn, cur.lastrowid)


def amend_claim(conn, claim_id: int, char: dict, criteria_ids: list[int], rp_links: list[str], helper_note: str | None) -> dict:
    """The player fixes a claim staff haven't looked at yet (wrong box, missing link). Same checks as a new claim."""
    claim = get_claim(conn, claim_id)
    if not claim or claim["character_id"] != char["id"] or claim["status"] != "pending":
        raise ValueError("Only a claim that is still waiting for staff can be changed.")
    snapshot, xp, path, links = _build_claim(conn, criteria_ids, rp_links, helper_note)
    conn.execute("UPDATE xp_claims SET claimed_criteria=?, rp_links=?, path=?, helper_note=?, xp_claimed=?, amended_at=? WHERE id=?",
                 (_j(snapshot), _j(links), path, (helper_note or "").strip() or None, xp, _now(), claim_id))
    return get_claim(conn, claim_id)


def withdraw_claim(conn, claim_id: int, character_id: int) -> bool:
    cur = conn.execute("DELETE FROM xp_claims WHERE id=? AND character_id=? AND status='pending'", (claim_id, character_id))
    return cur.rowcount > 0


def approve_claim(conn, claim_id: int, reviewer_id: str, award: int | None = None) -> dict:
    claim = get_claim(conn, claim_id)
    if not claim or claim["status"] != "pending":
        raise ValueError("That claim isn't waiting for review.")
    char = get_character(conn, claim["character_id"])
    cap_on, cap = cap_settings(conn)
    amount = claim["xp_claimed"] if award is None else max(0, min(int(award), 100))
    if cap_on:   # creation XP is exempt; only earned XP counts toward the cap
        amount = min(amount, max(0, cap - (char["xp_total"] - int(char.get("creation_xp") or 0))))
    now = _now()
    conn.execute("UPDATE xp_claims SET status='approved', reviewed_by=?, reviewed_at=?, xp_awarded=? WHERE id=?",
                 (reviewer_id, now, amount, claim_id))
    if amount:
        total = char["xp_total"] + amount
        retire = char.get("retirement_eligible_at")
        if cap_on and total - int(char.get("creation_xp") or 0) >= cap and not retire:
            retire = now
            from . import alerts, notify
            alerts.add(conn, "xp_cap", f"{char['name']} reached the XP cap.", f"/staff/characters/{char['id']}")
            days = int((get_settings(conn) or {}).get("retirement_forced_days") or 0)
            if days:
                notify.tell_owner(conn, char["id"], f"{char['name']} reached the XP cap",
                                  f"They'll be retired automatically in {days} days. You can retire them sooner yourself.", f"/characters/{char['id']}")
        conn.execute("UPDATE characters SET xp_total=?, retirement_eligible_at=?, updated_at=? WHERE id=?",
                     (total, retire, now, char["id"]))
    conn.execute("INSERT INTO ledger_entries (character_id, entry_type, xp_delta, reference_id, reference_type, note, created_by, created_at) "
                 "VALUES (?, 'earn', ?, ?, 'claim', ?, ?, ?)",
                 (char["id"], amount, claim_id, f"Claim approved ({claim['xp_claimed']} claimed)", reviewer_id, now))
    write_audit(conn, reviewer_id, "approve_claim", "claim", claim_id, after={"awarded": amount})
    from . import notify
    notify.tell_owner(conn, char["id"], f"✅ XP claim approved for {char['name']}", f"+{amount} XP awarded.", f"/characters/{char['id']}/xp")
    return get_claim(conn, claim_id)


def reject_claim(conn, claim_id: int, reviewer_id: str, reason: str) -> dict:
    claim = get_claim(conn, claim_id)
    if not claim or claim["status"] != "pending":
        raise ValueError("That claim isn't waiting for review.")
    if not (reason or "").strip():
        raise ValueError("Say why — the player will see it.")
    conn.execute("UPDATE xp_claims SET status='rejected', reviewed_by=?, reviewed_at=?, rejection_reason=? WHERE id=?",
                 (reviewer_id, _now(), reason.strip()[:300], claim_id))
    write_audit(conn, reviewer_id, "reject_claim", "claim", claim_id, after={"reason": reason})
    from . import notify
    notify.tell_owner(conn, claim["character_id"], "📋 XP claim not approved", reason.strip()[:300], f"/characters/{claim['character_id']}/xp")
    return get_claim(conn, claim_id)


# ── Spends: building one from the sheet ──────────────────────────────────────

def _sheet(char: dict) -> dict:
    return char.get("sheet_json") if isinstance(char.get("sheet_json"), dict) else {}


def _inclan(char: dict, key: str) -> bool:
    sheet = _sheet(char)
    inclan = v.effective_clan_disciplines(char.get("clan") or "", v.trait_names(sheet),
                                          v.loresheet_access(sheet, char.get("clan") or ""))
    return bool(inclan) and key in inclan


def domitor_disciplines(char: dict) -> list[str]:
    """Disciplines a ghoul can learn powers in: those their domitor's clan has (Players Guide p.141).
    If we don't know the domitor's clan, fall back to Disciplines already on the sheet."""
    clan = v.clan_slug(char.get("domitor_clan") or "")
    if clan in v.CLAN_DISCIPLINES:
        return list(v.CLAN_DISCIPLINES[clan])
    sheet = _sheet(char)
    return [k for k, _ in v.V5_DISCIPLINES if k != "disc_thin_blood_alchemy" and int(sheet.get(k) or 0) > 0]


def disc_category(char: dict, key: str, ingrained: bool = False) -> str:
    """Which cost line a Discipline dot falls under — worked out from the character."""
    if ingrained:
        return "Ingrained Discipline"
    if char.get("character_type") == "ghoul":
        return "Ghoul Discipline"
    thin = (char.get("clan") or "") == "thin-blood" or char.get("character_tier") == "thinblood"
    if thin and key == "disc_thin_blood_alchemy":
        return "Clan Discipline"           # Players Guide p.124: thin-bloods learn Alchemy at the in-clan rate
    if thin:
        return "Other Discipline"          # Core p.184: a Discipline Affinity costs the same as an out-of-clan Discipline
    if (char.get("clan") or "") == "caitiff":
        return "Caitiff Discipline"
    return "Clan Discipline" if _inclan(char, key) else "Other Discipline"


def _find_catalog(items: list[dict], name: str) -> dict | None:
    n = (name or "").strip().lower()
    return next((i for i in items if i["name"].lower() == n), None)


def _bump(sheet: dict, key: str, new: int) -> None:
    sheet[key] = new


def apply_to_sheet(sheet: dict, spend: dict) -> dict:
    """Return the sheet after the spend is applied."""
    s = copy.deepcopy(sheet)
    kind, key, new = spend.get("kind"), spend.get("trait_key"), int(spend["new_dots"])
    name, detail = spend["trait_name"], (spend.get("detail") or "").strip()
    if kind in ("attribute", "skill", "discipline", "blood_potency", "humanity"):
        s[key] = new
        if kind == "discipline" and spend.get("power_name"):
            cat = next((p for p in v.DISCIPLINE_POWERS.get(key, []) if p["name"] == spend["power_name"]), None)
            if cat:
                s.setdefault("powers", []).append({"discipline": key, "name": cat["name"], "level": cat["level"],
                                                   **({"ingrained": True} if spend.get("category") == "Ingrained Discipline" else {})})
    elif kind == "specialty":
        s.setdefault("specialties", []).append({"skill": key, "name": detail})
    elif kind == "advantage":
        entry = _find_catalog(v.MERIT_CATALOG, name)
        lst = s.setdefault("backgrounds" if entry and entry.get("kind") == "background" else "merits", [])
        row = next((e for e in lst if isinstance(e, dict) and str(e.get("name", "")).lower() == name.lower()), None)
        if row:
            row["dots"] = new
            if detail and not row.get("detail"):
                row["detail"] = detail
        else:
            lst.append({"name": entry["name"] if entry else name, "dots": new, **({"detail": detail} if detail else {}), "src": "xp"})
    elif kind in ("ritual", "ceremony"):
        s.setdefault("rituals" if kind == "ritual" else "ceremonies", []).append({"name": name, "level": new})
    elif kind == "formula":
        s.setdefault("formulae", []).append({"name": name, "level": new})
    elif kind == "loresheet":
        s.setdefault("loresheets", []).append({"id": key, "name": name, "levels": [new], "src": "xp",
                                               **({"notes": detail} if detail else {})})
    s["xp_spent"] = int(s.get("xp_spent") or 0)   # creation-time figure; untouched
    return s


def is_thin_blood(char: dict) -> bool:
    return (char.get("clan") or "") == "thin-blood" or char.get("character_tier") == "thinblood"


def _formula_options(char: dict, settings: dict | None) -> list[dict]:
    """Level 1+ Thin-Blood Alchemy formulae a thin-blood could still learn (ghouls and revenants never can)."""
    if (char.get("character_type") or "kindred") != "kindred" or not is_thin_blood(char):
        return []
    known = {str(f.get("name", "")).lower() for f in _sheet(char).get("formulae") or [] if isinstance(f, dict)}
    return [{"name": p["name"], "level": p["level"]} for p in v.DISCIPLINE_POWERS.get("disc_thin_blood_alchemy", [])
            if p["name"].lower() not in known
            and not restrictions.blocked("formula", p["name"], restrictions.source_of(p), settings)]


def loresheet_options(char: dict, settings: dict | None) -> list[dict]:
    """Loresheets the character could buy an entry in: the ones they hold first, then new ones (unless the
    chronicle's loresheet limit is reached). Each entry says why it can't be bought, if it can't."""
    sheet = _sheet(char)
    clan = v.clan_slug(char.get("clan") or "")
    held: dict[str, set[int]] = {}
    for ls in sheet.get("loresheets") or []:
        if isinstance(ls, dict) and ls.get("id"):
            held.setdefault(str(ls["id"]), set()).update(int(x) for x in ls.get("levels") or [])
    cap = restrictions.loresheet_limit(settings)
    full = bool(cap) and len(held) >= cap
    out = []
    for ls in v.LORESHEET_CATALOG:
        owned = ls["id"] in held
        if restrictions.blocked("loresheet", ls["id"], restrictions.source_of(ls), settings):
            continue
        slugs = v._slugs(ls.get("clan_restriction"))
        entries = []
        for d in ls.get("dots", []):
            lv, why = int(d["dot"]), ""
            dslugs, xslugs = v._slugs(d.get("clan_restriction")), v._slugs(d.get("clan_exclude"))
            if lv in held.get(ls["id"], set()):
                why = "you have this"
            elif slugs and clan not in slugs:
                why = "not for your clan"
            elif dslugs and clan not in dslugs:
                why = "not for your clan"
            elif xslugs and clan in xslugs:
                why = "not for your clan"
            elif not owned and full:
                why = f"you already hold {cap} loresheets"
            choices = any(g.get("kind") in ("bundle_choice", "flaw_choice", "notes", "choice", "background_boost", "specialty", "free_ritual")
                          or (g.get("kind") == "discipline_access" and len(g.get("options") or []) != 1)
                          for g in d.get("grants") or [])
            entries.append({"dot": lv, "name": d["name"], "cost": lv * LORESHEET_DOT_XP, "blocked": why,
                            "choices": choices, "st": bool(d.get("st_flag"))})
        out.append({"id": ls["id"], "name": ls["name"], "owned": owned, "st_permission": bool(ls.get("requires_st_permission")),
                    "entries": entries})
    out.sort(key=lambda x: (not x["owned"], x["name"]))
    return out


def spend_options(char: dict, settings: dict | None = None) -> dict:
    """What this character can buy, for the spend form. Reads the live sheet and the chronicle's
    book/ban settings so nothing the character can't have is offered."""
    sheet = _sheet(char)
    ctype = char.get("character_type") or "kindred"
    opts = {
        "attributes": [{"key": k, "label": _LABELS[k], "dots": int(sheet.get(k) or 0)} for k in _ATTR_KEYS],
        "skills": [{"key": k, "label": _LABELS[k], "dots": int(sheet.get(k) or 0)} for k in _SKILL_KEYS],
        "disciplines": [], "advantages": [], "rituals": [], "ceremonies": [],
        "has_ingrained": bool(char.get("has_ingrained_flaw")), "ingrained_discipline": char.get("ingrained_discipline"),
        "formulas": _formula_options(char, settings), "loresheets": loresheet_options(char, settings), "can_bp": ctype == "kindred", "can_humanity": ctype in ("kindred", "ghoul", "mortal"),
        "blood_potency": int(sheet.get("blood_potency") or 0), "humanity": int(sheet.get("humanity") or 0),
        "conditions": HUMANITY_CONDITIONS,
    }
    if ctype in ("kindred", "ghoul"):
        allowed = set(domitor_disciplines(char)) if ctype == "ghoul" else None
        opts["disciplines"] = [{"key": k, "label": l, "dots": int(sheet.get(k) or 0),
                                "category": disc_category(char, k)} for k, l in v.V5_DISCIPLINES
                               if allowed is None or k in allowed]
    return opts


def preview_spend(conn, char: dict, req: dict) -> dict:
    """Validate and price a request without saving. Returns {ok, errors, cost, category, ...}.
    `req` keys: kind, trait, new_dots, detail, power_name, ingrained, conditions[]."""
    errors: list[str] = []
    sheet = _sheet(char)
    settings = get_settings(conn) or {}
    kind = (req.get("kind") or "").strip()
    trait = (req.get("trait") or "").strip()
    detail = (req.get("detail") or "").strip()
    power = (req.get("power_name") or "").strip() or None
    ctype = char.get("character_type") or "kindred"
    out = {"ok": False, "errors": errors, "cost": 0, "category": None, "current": 0, "new": 0, "label": trait,
           "kind": kind, "trait_key": None, "detail": detail or None, "power_name": power, "attention": None}
    if not char.get("is_approved"):
        errors.append("Your character has to be approved before it can spend XP.")
    if kind not in SPEND_KINDS:
        errors.append("Choose what you're buying.")
        return out
    try:
        new = int(req.get("new_dots") or 0)
    except (TypeError, ValueError):
        new = 0

    cat, key, label, current = None, None, trait, 0
    after = copy.deepcopy(sheet)
    if kind in ("attribute", "skill"):
        pool = _ATTR_KEYS if kind == "attribute" else _SKILL_KEYS
        key = trait if trait in pool else None
        if not key:
            errors.append("Pick a trait from the list.")
        else:
            label, current = _LABELS[key], int(sheet.get(key) or 0)
            cat = "Attribute" if kind == "attribute" else "Skill"
    elif kind == "discipline":
        key = trait if trait in _DISC_LABELS else None
        if ctype == "mortal":
            errors.append("Mortals have no Disciplines.")
        elif not key:
            errors.append("Pick a Discipline.")
        else:
            label, current = _DISC_LABELS[key], int(sheet.get(key) or 0)
            ingrained = bool(req.get("ingrained"))
            if ingrained and (not char.get("has_ingrained_flaw") or char.get("ingrained_discipline") != key):
                errors.append("That Discipline isn't your Ingrained one.")
                ingrained = False
            cat = disc_category(char, key, ingrained)
            if cat == "Other Discipline" and (char.get("clan") == "thin-blood" or char.get("character_tier") == "thinblood") \
                    and key != "disc_thin_blood_alchemy" and current < 1:
                errors.append(f"A thin-blood can only advance a Discipline they have an Affinity for — {label} isn't one.")
            if key in restrictions.banned_items(settings)["discipline"]:
                errors.append(f"{label} has been banned by staff.")
            if ctype == "ghoul":
                # Ghouls never buy dots: each purchase is one more level-1 power, 10 XP, in a Discipline
                # their domitor has. The Discipline stays at one dot (Players Guide p.141).
                if key not in domitor_disciplines(char):
                    errors.append(f"{label} isn't one of your domitor's Disciplines.")
                current = 0
    elif kind == "specialty":
        key = trait if trait in _SKILL_KEYS else None
        if not key:
            errors.append("Pick the skill the specialty is for.")
        elif int(sheet.get(key) or 0) < 1:
            errors.append(f"You need a dot of {_LABELS[key]} before you can specialise in it.")
        if not detail:
            errors.append("Name the specialty.")
        label, cat, current, new = f"{_LABELS.get(key, 'Skill')}: {detail or '…'}", "Specialty", 0, 1
        if key and detail and any(isinstance(s, dict) and s.get("skill") == key and str(s.get("name", "")).lower() == detail.lower()
                                  for s in sheet.get("specialties") or []):
            errors.append("You already have that specialty.")
    elif kind == "advantage":
        entry = _find_catalog(v.MERIT_CATALOG, trait)
        label, cat = (entry["name"] if entry else trait), "Advantage"
        if not entry:
            errors.append("Pick a Merit or Background from the list (Flaws can't be bought).")
        elif entry.get("category") == "Boons and Debts":
            errors.append("Boons and Debts can't be bought or bought off with XP. Record them on the Boons & Debts page.")
        else:
            lst = sheet.get("backgrounds" if entry.get("kind") == "background" else "merits") or []
            have = next((e for e in lst if isinstance(e, dict) and str(e.get("name", "")).lower() == entry["name"].lower()), None)
            current = int((have or {}).get("dots") or 0)
            if new and not (min(entry["costs"]) <= new <= max(entry["costs"])):
                errors.append(f"{entry['name']} comes in " + ", ".join(str(c) for c in entry["costs"]) + " dots.")
            if entry.get("needs_detail") and not (detail or (have or {}).get("detail")):
                errors.append(f"{entry['name']}: say which (who, what or where).")
    elif kind in ("ritual", "ceremony"):
        disc = "disc_blood_sorcery" if kind == "ritual" else "disc_oblivion"
        catalog = v.RITUAL_CATALOG if kind == "ritual" else v.CEREMONY_CATALOG
        entry = _find_catalog(catalog, trait)
        label, cat = (entry["name"] if entry else trait), ("Blood Sorcery Ritual" if kind == "ritual" else "Oblivion Ceremony")
        have_list = sheet.get("rituals" if kind == "ritual" else "ceremonies") or []
        if not entry:
            errors.append(f"Pick a {kind} from the list.")
        else:
            new = int(entry["level"])
            if ctype == "ghoul" and new > 1:
                errors.append("Ghouls can only learn level 1 Rituals and Ceremonies (Tattered Facade).")
            if int(sheet.get(disc) or 0) < new:
                errors.append(f"A level-{new} {kind} needs {_DISC_LABELS[disc]} {new}.")
            if any(isinstance(r, dict) and str(r.get("name", "")).lower() == entry["name"].lower() for r in have_list):
                errors.append(f"You already know {entry['name']}.")
        current = 0
    elif kind == "formula":
        entry = next((p for p in v.DISCIPLINE_POWERS.get("disc_thin_blood_alchemy", []) if p["name"].lower() == trait.lower()), None)
        label, cat, current = (entry["name"] if entry else trait), "Thin-Blood Alchemy Formula", 0
        key = "disc_thin_blood_alchemy"
        if ctype == "ghoul":
            errors.append("Ghouls and revenants cannot learn Thin-Blood Alchemy (Tattered Facade).")
        elif ctype != "kindred" or not is_thin_blood(char):
            errors.append("Only thin-bloods learn Thin-Blood Alchemy formulae.")
        elif not entry:
            errors.append("Pick a formula from the list.")
        else:
            new = int(entry["level"])
            why = restrictions.blocked("formula", entry["name"], restrictions.source_of(entry), settings)
            if why:
                errors.append(f"{entry['name']} {why}.")
            if int(sheet.get("disc_thin_blood_alchemy") or 0) < new:
                errors.append(f"A level-{new} formula needs Thin-Blood Alchemy {new}.")
            if any(isinstance(f, dict) and str(f.get("name", "")).lower() == entry["name"].lower() for f in sheet.get("formulae") or []):
                errors.append(f"You already know {entry['name']}.")
    elif kind == "loresheet":
        ls = v.get_loresheet(trait)
        entry = next((d for d in (ls or {}).get("dots", []) if int(d["dot"]) == new), None)
        label, cat, key, current = ((f"{ls['name']} — {entry['name']}" if ls and entry else trait), "Advantage", trait, 0)
        if not ls:
            errors.append("Pick a loresheet from the list.")
        elif not entry:
            errors.append("Pick which entry of the loresheet you're buying.")
        else:
            opt = next((o for o in loresheet_options(char, settings) if o["id"] == ls["id"]), None)
            row = next((e for e in (opt or {}).get("entries", []) if e["dot"] == new), None)
            if not opt:
                errors.append(f"{ls['name']} isn't available in this chronicle.")
            elif row and row["blocked"]:
                errors.append(f"{ls['name']} entry {new}: {row['blocked']}.")
            elif row and row["choices"] and not detail:
                errors.append(f"{ls['name']} entry {new} has choices to make — write them in the notes box for staff.")
    elif kind == "blood_potency":
        key, label, cat = "blood_potency", "Blood Potency", "Blood Potency"
        current = int(sheet.get("blood_potency") or 0)
        if ctype != "kindred":
            errors.append("Only Kindred have Blood Potency.")
    elif kind == "humanity":
        key, label, cat = "humanity", "Humanity", "Humanity"
        current = int(sheet.get("humanity") or 0)
        conds = [bool(x) for x in (req.get("conditions") or [])]
        ok, why = validate_humanity_conditions(conds + [False] * max(0, len(HUMANITY_CONDITIONS) - len(conds)))
        if not ok:
            errors.append(why or "Confirm all the Humanity conditions.")

    if kind == "discipline" and ctype == "ghoul":
        new = 1
    elif kind in ("attribute", "skill", "discipline", "blood_potency", "humanity") and not new:
        new = current + 1
    if kind == "advantage" and not new:
        new = current + 1
    out.update({"category": cat, "current": current, "new": new, "label": label, "trait_key": key})
    cost = 0
    if cat and not errors:
        cost, why = calculate_cost(cat, current, new)
        if why:
            errors.append(why)
        elif kind == "advantage" and entry:
            if new > max(entry["costs"]):
                errors.append(f"{entry['name']} tops out at {max(entry['costs'])}.")
        if kind in ("ritual", "ceremony") and not errors:
            if not (sheet.get("rituals" if kind == "ritual" else "ceremonies")) and new == 1:
                cost = 0       # the first level-1 ritual / ceremony comes with the Discipline
            out["attention"] = None
        if cat == "Humanity" and not errors:
            if new - current > RULES["Humanity"].get("max_increase", 1):
                errors.append("Humanity can only be bought one dot at a time.")
        if cat == "Ingrained Discipline" and not errors:
            used = int(char.get("ingrained_xp_used") or 0)
            if used + cost > INGRAINED_XP_CAP:
                errors.append(f"Ingrained Discipline: {INGRAINED_XP_CAP - used} XP left of {INGRAINED_XP_CAP}.")

    # Rule checks against the sheet as it would be after the purchase.
    if cat and not errors:
        spend = {"kind": kind, "trait_key": key, "trait_name": label if kind == "advantage" or kind in ("ritual", "ceremony") else label,
                 "new_dots": new, "detail": detail, "power_name": power, "category": cat}
        if kind in ("advantage", "ritual", "ceremony", "formula", "loresheet"):
            spend["trait_name"] = label
        after = apply_to_sheet(sheet, spend)
        clan = char.get("clan") or ""
        if kind == "advantage":
            errors += v.validate_merit_rules(after, clan) + v.validate_cult_traits(after)
        if kind == "discipline":
            power_cat = next((p for p in v.DISCIPLINE_POWERS.get(key, []) if p["name"] == power), None) if power else None
            if not power:
                errors.append("Pick the power your new dot gives you.")
            elif not power_cat:
                errors.append(f"{power} isn't a {label} power.")
            elif power_cat["level"] > new:
                errors.append(f"{power} is level {power_cat['level']} — " + ("ghouls only learn level 1 powers." if ctype == "ghoul" else f"your new dot is level {new}."))
            elif ctype == "ghoul" and sum(1 for p in sheet.get("powers") or [] if isinstance(p, dict) and p.get("discipline") == key) >= 5:
                errors.append("A ghoul can have at most 5 level 1 powers in one Discipline (Tattered Facade).")
            elif any(isinstance(p, dict) and str(p.get("name", "")).lower() == power.lower() for p in sheet.get("powers") or []):
                errors.append(f"You already have {power}.")
            elif ctype != "ghoul":      # a ghoul may hold several level-1 powers on one dot
                errors += [e for e in v.validate_powers(after) if e not in v.validate_powers(sheet)]
        errors += [e for e in restrictions.validate_restrictions(after, settings)
                   if e not in restrictions.validate_restrictions(sheet, settings)]
        errors += [e for e in v.validate_details(after) if e not in v.validate_details(sheet)]

    # Balance (pending spends already count against what's left)
    spendable = max(0, int(char["xp_total"]) - int(char["xp_spent"]) - pending_spend_total(conn, char["id"]))
    if cost > spendable and not errors:
        pend = pending_spend_total(conn, char["id"])
        errors.append(f"This costs {cost} XP but you have {spendable} to spend"
                      + (f" ({pend} more is already waiting on staff)." if pend else "."))
    flags = []
    if cat in ("Humanity", "Blood Potency", "Ingrained Discipline", "Ghoul Discipline"):
        flags.append(f"{cat} purchase — check the story supports it.")
    if kind == "advantage" and entry and entry.get("advanced"):
        flags.append("Advanced Merit — Storyteller approval.")
    if kind == "loresheet" and cat and not errors:
        ls = v.get_loresheet(trait)
        if ls.get("requires_st_permission"):
            flags.append("This loresheet needs Storyteller permission.")
        flags.append("Staff apply any choices this entry gives (see the notes).")
    out.update({"cost": cost, "attention": " ".join(flags) or None, "after_balance": spendable - cost, "spendable": spendable})
    out["ok"] = bool(cat) and not errors
    return out


def submit_spend(conn, char: dict, req: dict, note: str | None) -> dict:
    from .legacy import active_xp_block
    if (_b := active_xp_block(char)):
        raise ValueError(_b)
    p = preview_spend(conn, char, req)
    if not p["ok"]:
        raise ValueError(" ".join(p["errors"]) or "That purchase isn't allowed.")
    parent = None
    if p["trait_key"]:      # chain: buying Potence 2→3 while 1→2 is still waiting
        parent = conn.execute("SELECT id FROM spend_requests WHERE character_id=? AND trait_key=? AND status='pending' AND new_dots=? "
                              "ORDER BY id DESC LIMIT 1", (char["id"], p["trait_key"], p["current"])).fetchone()
    cur = conn.execute(
        "INSERT INTO spend_requests (character_id, category, trait_key, trait_name, current_dots, new_dots, verified_cost, detail, "
        "power_name, needs_attention, humanity_conditions, depends_on, note, submitted_at, kind) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (char["id"], p["category"], p["trait_key"], p["label"], p["current"], p["new"], p["cost"], p["detail"], p["power_name"],
         p["attention"], _j([True] * len(HUMANITY_CONDITIONS)) if p["category"] == "Humanity" else None,
         parent["id"] if parent else None, (note or "").strip()[:300] or None, _now(), p["kind"]))
    return get_spend(conn, cur.lastrowid)


def get_spend(conn, spend_id: int) -> dict | None:
    return _parse(conn.execute("SELECT * FROM spend_requests WHERE id=?", (spend_id,)).fetchone(), "humanity_conditions")


def list_spends(conn, *, character_id: int | None = None, status: str | None = None, limit: int = 100) -> list[dict]:
    where, args = ["1=1"], []
    if character_id:
        where.append("s.character_id=?"); args.append(character_id)
    if status:
        where.append("s.status=?"); args.append(status)
    return conn.execute(f"""SELECT s.*, c.name AS character_name, COALESCE(pp.username, c.discord_id) AS player
                            FROM spend_requests s JOIN characters c ON c.id=s.character_id
                            LEFT JOIN player_profiles pp ON pp.discord_id=c.discord_id
                            WHERE {' AND '.join(where)} ORDER BY s.id DESC LIMIT ?""", (*args, limit)).fetchall()


def cancel_spend(conn, spend_id: int, character_id: int) -> bool:
    cur = conn.execute("UPDATE spend_requests SET status='cancelled', reviewed_at=? WHERE id=? AND character_id=? AND status='pending'",
                       (_now(), spend_id, character_id))
    if cur.rowcount:       # anything chained behind it can't go ahead
        for r in conn.execute("SELECT id FROM spend_requests WHERE depends_on=? AND status='pending'", (spend_id,)).fetchall():
            cancel_spend(conn, r["id"], character_id)
    return cur.rowcount > 0


def approve_spend(conn, spend_id: int, reviewer_id: str) -> dict:
    """Staff approve one spend. Re-prices and re-validates against the sheet as it is *now*,
    so a stale request can't slip through after the character changed."""
    spend = get_spend(conn, spend_id)
    if not spend or spend["status"] != "pending":
        raise ValueError("That spend isn't waiting for review.")
    if spend["depends_on"]:
        parent = get_spend(conn, spend["depends_on"])
        if parent and parent["status"] != "approved":
            raise ValueError("Approve the earlier purchase it builds on first.")
    char = get_character(conn, spend["character_id"])
    sheet = _sheet(char)
    kind = spend["kind"] or ""
    cost, err = calculate_cost(spend["category"], spend["current_dots"], spend["new_dots"]) if spend["verified_cost"] else (0, None)
    if err:
        raise ValueError(err)
    if spend["verified_cost"] and cost != spend["verified_cost"]:
        raise ValueError(f"The cost has changed to {cost} XP (it was {spend['verified_cost']}) — reject it and ask the player to resubmit.")
    if char["xp_total"] - char["xp_spent"] < spend["verified_cost"]:
        raise ValueError("The character doesn't have that much XP any more.")
    if spend["trait_key"] and kind in ("attribute", "skill", "discipline", "blood_potency", "humanity") \
            and spend["category"] != "Ghoul Discipline" and int(sheet.get(spend["trait_key"]) or 0) != spend["current_dots"]:
        raise ValueError("The sheet has changed since this was submitted — reject it and ask the player to resubmit.")
    after = apply_to_sheet(sheet, {**spend, "kind": kind})
    now = _now()
    conn.execute("UPDATE spend_requests SET status='approved', reviewed_by=?, reviewed_at=? WHERE id=?", (reviewer_id, now, spend_id))
    conn.execute("UPDATE characters SET xp_spent = xp_spent + ?, sheet_json=?, updated_at=?, "
                 "ingrained_xp_used = ingrained_xp_used + ? WHERE id=?",
                 (spend["verified_cost"], _j(after), now, spend["verified_cost"] if spend["category"] == "Ingrained Discipline" else 0, char["id"]))
    conn.execute("INSERT INTO ledger_entries (character_id, entry_type, xp_delta, reference_id, reference_type, note, created_by, created_at) "
                 "VALUES (?, 'spend', ?, ?, 'spend', ?, ?, ?)",
                 (char["id"], -spend["verified_cost"], spend_id,
                  f"{spend['trait_name']} {spend['current_dots']}→{spend['new_dots']}", reviewer_id, now))
    write_audit(conn, reviewer_id, "approve_spend", "spend", spend_id, after={"cost": spend["verified_cost"], "trait": spend["trait_name"]})
    from . import notify
    notify.tell_owner(conn, char["id"], f"✅ Purchase approved: {spend['trait_name']}", f"{spend['verified_cost']} XP spent.", f"/characters/{char['id']}/xp")
    return get_spend(conn, spend_id)


def reject_spend(conn, spend_id: int, reviewer_id: str, reason: str) -> dict:
    spend = get_spend(conn, spend_id)
    if not spend or spend["status"] != "pending":
        raise ValueError("That spend isn't waiting for review.")
    if not (reason or "").strip():
        raise ValueError("Say why — the player will see it.")
    now = _now()
    conn.execute("UPDATE spend_requests SET status='rejected', reviewed_by=?, reviewed_at=?, rejection_reason=? WHERE id=?",
                 (reviewer_id, now, reason.strip()[:300], spend_id))
    for r in conn.execute("SELECT id FROM spend_requests WHERE depends_on=? AND status='pending'", (spend_id,)).fetchall():
        conn.execute("UPDATE spend_requests SET status='rejected', reviewed_by=?, reviewed_at=?, rejection_reason=? WHERE id=?",
                     (reviewer_id, now, f"The purchase it builds on (#{spend_id}) was rejected.", r["id"]))
    write_audit(conn, reviewer_id, "reject_spend", "spend", spend_id, after={"reason": reason})
    from . import notify
    notify.tell_owner(conn, spend["character_id"], f"📋 Purchase not approved: {spend['trait_name']}", reason.strip()[:300], f"/characters/{spend['character_id']}/xp")
    return get_spend(conn, spend_id)


# ── Wishlist ─────────────────────────────────────────────────────────────────
# A private, server-saved plan of future purchases. Items are priced live against the current
# sheet, so the price and "can't buy yet" reasons stay right as the character changes.

def _balance_only(errors: list[str]) -> bool:
    return bool(errors) and all(e.startswith("This costs ") for e in errors)


def wishlist(conn, char: dict) -> dict:
    items, running = [], 0
    spendable = max(0, int(char["xp_total"]) - int(char["xp_spent"]) - pending_spend_total(conn, char["id"]))
    for row in conn.execute("SELECT * FROM xp_wishlist WHERE character_id=? ORDER BY id", (char["id"],)).fetchall():
        req = json.loads(row["req"])
        p = preview_spend(conn, char, req)
        blockers = [] if _balance_only(p["errors"]) else list(p["errors"])
        cost = int(p["cost"] or 0)
        running += cost
        items.append({"id": row["id"], "label": p["label"], "category": p["category"], "current": p["current"], "new": p["new"],
                      "detail": req.get("detail") or None, "power_name": req.get("power_name") or None,
                      "cost": cost, "note": row["note"], "blockers": blockers,
                      "can_send_now": bool(p["category"]) and not blockers and cost <= spendable,
                      "short": max(0, cost - spendable), "running_total": running})
    return {"items": items, "total": running, "spendable": spendable, "short": max(0, running - spendable)}


def wishlist_add(conn, char: dict, req: dict, note: str | None) -> int:
    p = preview_spend(conn, char, req)
    if not p["category"]:
        raise ValueError(" ".join(p["errors"]) or "Choose what you'd like to buy.")
    if p["errors"] and not _balance_only(p["errors"]):
        raise ValueError(" ".join(p["errors"]))
    if conn.execute("SELECT COUNT(*) n FROM xp_wishlist WHERE character_id=?", (char["id"],)).fetchone()["n"] >= 40:
        raise ValueError("Your wishlist is full (40 items).")
    keep = {k: req.get(k) for k in ("kind", "trait", "new_dots", "detail", "power_name", "ingrained")}
    cur = conn.execute("INSERT INTO xp_wishlist (character_id, req, note, created_at) VALUES (?,?,?,?)",
                       (char["id"], json.dumps(keep), (note or "").strip()[:200] or None, _now()))
    return cur.lastrowid


def wishlist_remove(conn, char_id: int, item_id: int) -> bool:
    return conn.execute("DELETE FROM xp_wishlist WHERE id=? AND character_id=?", (item_id, char_id)).rowcount > 0


def wishlist_send(conn, char: dict, item_id: int, conditions: list[bool] | None = None) -> dict:
    """Turn a wishlist item into a real spend request (still needs staff approval)."""
    row = conn.execute("SELECT * FROM xp_wishlist WHERE id=? AND character_id=?", (item_id, char["id"])).fetchone()
    if not row:
        raise ValueError("That item isn't on your wishlist.")
    req = json.loads(row["req"])
    if conditions is not None:
        req["conditions"] = conditions
    s = submit_spend(conn, char, req, row["note"])
    conn.execute("DELETE FROM xp_wishlist WHERE id=?", (item_id,))
    return s
