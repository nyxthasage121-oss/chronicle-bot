"""alerts.py — things staff should know happened (not things they have to approve).

A character hit the XP cap, was retired, a coterie is claiming a busy area. Open alerts show a number in the
sidebar; any staff member can dismiss one or all.
"""
from __future__ import annotations

from datetime import datetime, timezone


def add(conn, kind: str, message: str, path: str | None = None) -> None:
    try:
        conn.execute("INSERT INTO staff_alerts (kind, message, path) VALUES (?,?,?)", (kind, message[:300], path))
    except Exception:                                   # noqa: BLE001  — an alert must never break the action that caused it
        pass


def open_alerts(conn, limit: int = 100) -> list[dict]:
    return [dict(r) for r in conn.execute("SELECT * FROM staff_alerts WHERE dismissed_at IS NULL ORDER BY id DESC LIMIT ?", (limit,))]


def count(conn) -> int:
    return int(conn.execute("SELECT COUNT(*) AS n FROM staff_alerts WHERE dismissed_at IS NULL").fetchone()["n"])


def dismiss(conn, actor: str, alert_id: int | None = None) -> int:
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    if alert_id:
        cur = conn.execute("UPDATE staff_alerts SET dismissed_by=?, dismissed_at=? WHERE id=? AND dismissed_at IS NULL", (actor, now, alert_id))
    else:
        cur = conn.execute("UPDATE staff_alerts SET dismissed_by=?, dismissed_at=? WHERE dismissed_at IS NULL", (actor, now))
    return cur.rowcount


def prune(conn, days: int = 60) -> None:
    conn.execute("DELETE FROM staff_alerts WHERE dismissed_at IS NOT NULL AND dismissed_at < date('now', ?)", (f"-{days} days",))
