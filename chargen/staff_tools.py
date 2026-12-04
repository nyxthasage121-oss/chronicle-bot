"""Staff views: the audit trail, the 'still to check' list, and the rules check across every character."""
from __future__ import annotations

from datetime import datetime, timezone

from . import companions as cp
from . import restrictions as rs
from . import v5_traits as v
from .db import get_settings

STALE_DAYS = 7


# ── Audit ────────────────────────────────────────────────────────────────────

def audit(conn, *, actor: str = "", action: str = "", target: str = "", q: str = "", limit: int = 50, page: int = 1) -> dict:
    where, args = [], []
    if actor:
        where.append("a.actor_id=?"); args.append(actor)
    if action:
        where.append("a.action=?"); args.append(action)
    if target:
        where.append("a.target_type=?"); args.append(target)
    if q:
        where.append("(a.action LIKE ? OR a.after_json LIKE ? OR COALESCE(c.name,'') LIKE ?)"); args += [f"%{q}%"] * 3
    w = (" WHERE " + " AND ".join(where)) if where else ""
    base = ("FROM audit_log a LEFT JOIN player_profiles p ON p.discord_id=a.actor_id "
            "LEFT JOIN characters c ON a.target_type IN ('character','transition') AND c.id=a.target_id" + w)
    total = conn.execute(f"SELECT COUNT(*) n {base}", args).fetchone()["n"]
    rows = [dict(r) for r in conn.execute(
        f"SELECT a.*, p.username AS actor_name, c.name AS character_name {base} ORDER BY a.id DESC LIMIT ? OFFSET ?",
        (*args, limit, (max(page, 1) - 1) * limit))]
    return {"rows": rows, "total": total, "page": max(page, 1), "pages": max(1, -(-total // limit)),
            "actions": [r["action"] for r in conn.execute("SELECT DISTINCT action FROM audit_log ORDER BY action")],
            "targets": [r["target_type"] for r in conn.execute("SELECT DISTINCT target_type FROM audit_log ORDER BY target_type")],
            "actors": [dict(r) for r in conn.execute("SELECT DISTINCT a.actor_id, p.username FROM audit_log a LEFT JOIN player_profiles p "
                                                     "ON p.discord_id=a.actor_id ORDER BY p.username")]}


# ── Still to check ───────────────────────────────────────────────────────────

def _age_days(ts: str | None) -> int:
    try:
        return (datetime.now(timezone.utc) - datetime.fromisoformat((ts or "").replace("Z", "+00:00").replace(" ", "T") + ("" if ("+" in (ts or "") or "Z" in (ts or "")) else "+00:00"))).days
    except ValueError:
        return 0


def nav_counts(conn) -> dict:
    """Small numbers for the sidebar badges (cheap COUNTs, no row loading)."""
    def n(sql):
        return int(conn.execute(sql.replace("COUNT(*)", "COUNT(*) AS n", 1)).fetchone()["n"])
    return {
        "review": n("SELECT COUNT(*) FROM characters WHERE COALESCE(is_draft,0)=0 AND is_approved=0 AND rejected_at IS NULL"),
        "xp": n("SELECT COUNT(*) FROM xp_claims WHERE status='pending'") + n("SELECT COUNT(*) FROM spend_requests WHERE status='pending'"),
        "transitions": n("SELECT COUNT(*) FROM transition_requests WHERE status='pending'"),
        "coteries": n("SELECT COUNT(*) FROM coteries WHERE status='active' AND creation_state='submitted'"),
        "reports": n("SELECT COUNT(*) FROM rules_reports WHERE status='open'"),
        "alerts": n("SELECT COUNT(*) FROM staff_alerts WHERE dismissed_at IS NULL"),
    }


def queue(conn) -> list[dict]:
    """Everything waiting on staff, oldest first: [{kind, text, link, age}]."""
    out = []
    for r in conn.execute("SELECT id, name, updated_at, rejected_at FROM characters WHERE COALESCE(is_draft,0)=0 AND is_approved=0 ORDER BY updated_at"):
        out.append({"kind": "Character review", "text": r["name"], "link": f"/staff/characters/{r['id']}", "age": _age_days(r["updated_at"])})
    for r in conn.execute("SELECT x.id, x.submitted_at AS created_at, c.name FROM xp_claims x JOIN characters c ON c.id=x.character_id WHERE x.status='pending' ORDER BY x.id"):
        out.append({"kind": "XP claim", "text": r["name"], "link": "/staff/xp", "age": _age_days(r["created_at"])})
    for r in conn.execute("SELECT s.id, s.submitted_at AS created_at, s.trait_name, c.name FROM spend_requests s JOIN characters c ON c.id=s.character_id WHERE s.status='pending' ORDER BY s.id"):
        out.append({"kind": "XP spend", "text": f"{r['name']}: {r['trait_name']}", "link": "/staff/xp", "age": _age_days(r["created_at"])})
    for r in conn.execute("SELECT t.id, t.kind, t.created_at, c.name FROM transition_requests t JOIN characters c ON c.id=t.character_id WHERE t.status='pending' ORDER BY t.id"):
        out.append({"kind": "Embrace / ghouling / Predator Type", "text": f"{r['name']} ({r['kind']})", "link": "/staff/transitions", "age": _age_days(r["created_at"])})
    for r in conn.execute("SELECT id, name, updated_at FROM coteries WHERE status='active' AND creation_state='submitted'"):
        out.append({"kind": "Coterie sign-off", "text": r["name"], "link": "/staff/coteries", "age": _age_days(r["updated_at"])})
    return sorted(out, key=lambda x: -x["age"])


def outstanding(conn, char: dict) -> list[dict]:
    """What still has to happen for one approved character before they're properly ready to play."""
    items = []
    for t in cp.to_build(conn, char):
        items.append({"level": "todo", "text": t})
    if char.get("character_type") == "kindred" and char.get("predator_available_at") and not char.get("predator_type"):
        items.append({"level": "todo", "text": f"Newly Embraced: Predator Type to pick (opens {char['predator_available_at']})"})
    sheet = char.get("sheet_json") if isinstance(char.get("sheet_json"), dict) else {}
    for b in sheet.get("backgrounds") or []:
        if isinstance(b, dict) and str(b.get("name", "")).strip().lower() == "mawla" and int(b.get("dots") or 0) >= 3:
            items.append({"level": "check", "text": f"Mawla {'●' * int(b['dots'])}: Elder creation isn't built yet — agree how it's handled"})
    if char.get("character_type") == "ghoul" and not (char.get("ghoul_regnant") or "").strip():
        items.append({"level": "todo", "text": "Ghoul has no domitor named"})
    if not sheet.get("humanity") and char.get("character_type") == "kindred":
        items.append({"level": "check", "text": "No Humanity on the sheet"})
    return items


def readiness(conn) -> list[dict]:
    """Every active character with anything outstanding."""
    from .db import get_character
    rows = []
    for r in conn.execute("SELECT id FROM characters WHERE is_approved=1 AND status='active' AND mawla_of_character_id IS NULL ORDER BY name"):
        ch = get_character(conn, r["id"])
        items = outstanding(conn, ch)
        if items:
            rows.append({"char": ch, "todo": items})
    return rows


# ── Rules check ──────────────────────────────────────────────────────────────

def check_character(conn, char: dict, settings: dict | None = None) -> list[str]:
    """Problems with an approved sheet against the rules as they stand now. Creation-only spreads aren't checked here,
    because XP changes them on purpose."""
    problems: list[str] = []
    sheet = char.get("sheet_json") if isinstance(char.get("sheet_json"), dict) else {}
    clan = char.get("clan") or ""
    settings = settings if settings is not None else dict(get_settings(conn) or {})
    kind = char.get("character_type")
    if kind == "kindred":
        problems += v.validate_powers(sheet)
        problems += v.validate_merit_rules(sheet, clan)
        problems += rs.validate_restrictions(sheet, settings, clan)
        for k in v._ATTR_KEYS:
            if not 1 <= int(sheet.get(k) or 0) <= 5:
                problems.append(f"{k.replace('attr_', '').title()} is {int(sheet.get(k) or 0)} (Attributes run 1–5).")
        bp, hum = int(sheet.get("blood_potency") or 0), int(sheet.get("humanity") or 0)
        if not 0 <= bp <= 10:
            problems.append(f"Blood Potency {bp} is out of range.")
        if sheet.get("humanity") is not None and not 0 <= hum <= 10:
            problems.append(f"Humanity {hum} is out of range.")
    # XP books: what the character has should equal what the ledger says.
    led = conn.execute("SELECT COALESCE(SUM(xp_delta),0) n FROM ledger_entries WHERE character_id=?", (char["id"],)).fetchone()["n"]
    have = int(char.get("xp_total") or 0) - int(char.get("xp_spent") or 0)
    base = int(char.get("creation_xp") or 0)
    if conn.execute("SELECT 1 FROM ledger_entries WHERE character_id=? LIMIT 1", (char["id"],)).fetchone() and led + base != have:
        problems.append(f"XP doesn't add up: the ledger plus creation XP is {led + base}, but the character shows {have} unspent.")
    if int(char.get("xp_spent") or 0) > int(char.get("xp_total") or 0):
        problems.append("More XP spent than earned.")
    return problems


def rules_check(conn) -> list[dict]:
    from .db import get_character
    settings = dict(get_settings(conn) or {})
    out = []
    for r in conn.execute("SELECT id FROM characters WHERE is_approved=1 AND status='active' ORDER BY name"):
        ch = get_character(conn, r["id"])
        problems = check_character(conn, ch, settings)
        if problems:
            out.append({"char": ch, "problems": problems})
    return out


def report(conn, user_id: str, page: str, book_ref: str, body: str) -> int:
    body = (body or "").strip()
    if len(body) < 10:
        raise ValueError("Say what looks wrong (a sentence or two).")
    return conn.execute("INSERT INTO rules_reports (reported_by, page, book_ref, body) VALUES (?,?,?,?)",
                        (str(user_id), (page or "")[:200], (book_ref or "")[:120], body[:2000])).lastrowid


def reports(conn, status: str | None = "open") -> list[dict]:
    q = "SELECT r.*, p.username FROM rules_reports r LEFT JOIN player_profiles p ON p.discord_id=r.reported_by"
    a = ()
    if status:
        q, a = q + " WHERE r.status=?", (status,)
    return [dict(r) for r in conn.execute(q + " ORDER BY r.id DESC LIMIT 100", a)]


def resolve_report(conn, report_id: int, staff_id: str, status: str, note: str) -> None:
    if status not in ("fixed", "not-a-bug"):
        raise ValueError("Pick fixed or not a bug.")
    conn.execute("UPDATE rules_reports SET status=?, resolved_by=?, resolution=?, resolved_at=strftime('%Y-%m-%dT%H:%M:%SZ','now') WHERE id=?",
                 (status, staff_id, (note or "")[:500], report_id))
