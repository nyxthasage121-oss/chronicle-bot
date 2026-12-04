"""activity.py — what happened on the chronicle and what staff got through.

Numbers for a date range: per play period (claims, players, XP awarded), per staff member (reviews done and how
fast), and totals. Everything comes from the claims, spends and audit tables; nothing here changes data.
"""
from __future__ import annotations

import csv
import io
from datetime import datetime, timedelta, timezone

RANGES = {"7": "Last 7 days", "30": "Last 30 days", "90": "Last 90 days", "all": "All time"}
_REVIEW_ACTIONS = ("approve_claim", "reject_claim", "approve_spend", "reject_spend", "approve_character", "reject_character")


def _since(rng: str) -> str:
    if rng == "all":
        return "0000-00-00"
    days = int(rng) if rng in RANGES else 30
    return (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%d")   # day granularity: stored stamps use two formats


def _hours(a: str | None, b: str | None) -> float | None:
    try:
        fmt = lambda s: datetime.fromisoformat(s.replace("Z", "+00:00").replace(" ", "T")).replace(tzinfo=None)
        return max(0.0, (fmt(b) - fmt(a)).total_seconds() / 3600)
    except (TypeError, ValueError, AttributeError):
        return None


def _median(xs: list[float]) -> float | None:
    xs = sorted(xs)
    if not xs:
        return None
    mid = len(xs) // 2
    return xs[mid] if len(xs) % 2 else (xs[mid - 1] + xs[mid]) / 2


def report(conn, rng: str = "30") -> dict:
    rng = rng if rng in RANGES else "30"
    since = _since(rng)
    periods = []
    for p in conn.execute("""SELECT p.id, p.label, p.opens_at,
            COUNT(c.id) AS claims,
            SUM(CASE WHEN c.status='approved' THEN 1 ELSE 0 END) AS approved,
            SUM(CASE WHEN c.status='rejected' THEN 1 ELSE 0 END) AS rejected,
            SUM(CASE WHEN c.status='pending' THEN 1 ELSE 0 END) AS pending,
            COUNT(DISTINCT ch.discord_id) AS players,
            COALESCE(SUM(c.xp_awarded),0) AS xp
          FROM play_periods p LEFT JOIN xp_claims c ON c.play_period_id=p.id LEFT JOIN characters ch ON ch.id=c.character_id
          WHERE p.opens_at >= ? GROUP BY p.id ORDER BY p.opens_at DESC LIMIT 60""", (since[:10],)):
        periods.append(dict(p))
    names = {r["discord_id"]: r["username"] for r in conn.execute("SELECT discord_id, username FROM player_profiles")}
    staff: dict[str, dict] = {}

    def row(actor: str) -> dict:
        return staff.setdefault(actor, {"actor": actor, "name": names.get(actor) or ("System" if actor == "system" else actor),
                                        "claims": 0, "spends": 0, "characters": 0, "rejected": 0, "hours": []})
    for r in conn.execute("SELECT actor_id, action FROM audit_log WHERE created_at>=? AND action IN (%s)" % ",".join("?" * len(_REVIEW_ACTIONS)), (since, *_REVIEW_ACTIONS)):
        s = row(r["actor_id"])
        kind = "claims" if "claim" in r["action"] else "spends" if "spend" in r["action"] else "characters"
        s[kind] += 1
        if r["action"].startswith("reject"):
            s["rejected"] += 1
    for t in ("xp_claims", "spend_requests"):
        for r in conn.execute(f"SELECT reviewed_by, submitted_at, reviewed_at FROM {t} WHERE reviewed_at>=? AND reviewed_by IS NOT NULL", (since,)):
            h = _hours(r["submitted_at"], r["reviewed_at"])
            if h is not None:
                row(r["reviewed_by"])["hours"].append(h)
    people = []
    for s in sorted(staff.values(), key=lambda x: -(x["claims"] + x["spends"] + x["characters"])):
        s["total"] = s["claims"] + s["spends"] + s["characters"]
        m = _median(s.pop("hours"))
        s["median_hours"] = round(m, 1) if m is not None else None
        people.append(s)
    one = lambda q, *a: conn.execute(q, a).fetchone()["n"]
    totals = {
        "claims": one("SELECT COUNT(*) AS n FROM xp_claims WHERE submitted_at>=?", since),
        "xp_awarded": one("SELECT COALESCE(SUM(xp_awarded),0) AS n FROM xp_claims WHERE reviewed_at>=? AND status='approved'", since),
        "xp_spent": one("SELECT COALESCE(SUM(verified_cost),0) AS n FROM spend_requests WHERE reviewed_at>=? AND status='approved'", since),
        "characters_approved": one("SELECT COUNT(*) AS n FROM audit_log WHERE created_at>=? AND action='approve_character'", since),
        "characters_new": one("SELECT COUNT(*) AS n FROM characters WHERE created_at>=?", since),
        "retired": one("SELECT COUNT(*) AS n FROM characters WHERE retired_at>=?", since),
        "waiting_claims": one("SELECT COUNT(*) AS n FROM xp_claims WHERE status='pending'"),
        "waiting_spends": one("SELECT COUNT(*) AS n FROM spend_requests WHERE status='pending'"),
    }
    return {"range": rng, "ranges": RANGES, "periods": periods, "staff": people, "totals": totals}


def to_csv(data: dict) -> str:
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["Play period", "Claims", "Approved", "Rejected", "Pending", "Players", "XP awarded"])
    for p in data["periods"]:
        w.writerow([p["label"], p["claims"], p["approved"] or 0, p["rejected"] or 0, p["pending"] or 0, p["players"], p["xp"]])
    w.writerow([])
    w.writerow(["Staff", "Claims reviewed", "Spends reviewed", "Characters reviewed", "Declined", "Median hours to review"])
    for s in data["staff"]:
        w.writerow([s["name"], s["claims"], s["spends"], s["characters"], s["rejected"], s["median_hours"] if s["median_hours"] is not None else ""])
    return out.getvalue()
