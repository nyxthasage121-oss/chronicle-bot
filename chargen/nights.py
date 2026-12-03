"""nights.py — night cycles: schedules that open each play period automatically, and nights-played counts."""
from __future__ import annotations

import time
from datetime import date, datetime, timedelta, timezone

from .db import write_audit

_last_sync = 0.0


def today() -> date:
    from .clock import today as _t
    return _t()


def list_schedules(conn) -> list[dict]:
    return [dict(r) for r in conn.execute("SELECT * FROM period_schedules ORDER BY id")]


def save_schedule(conn, actor: str, *, name: str, label_pattern: str, cadence_days: int, anchor_date: str, open_days: int,
                  schedule_id: int | None = None, enabled: bool = True) -> int:
    name = (name or "").strip()[:60]
    if not name:
        raise ValueError("Give the schedule a name.")
    try:
        date.fromisoformat(anchor_date)
    except (TypeError, ValueError):
        raise ValueError("Pick the date of the first night.")
    cadence_days = max(1, min(120, int(cadence_days or 14)))
    open_days = max(1, min(120, int(open_days or cadence_days)))
    pattern = (label_pattern or "Night {n}").strip()[:60] or "Night {n}"
    if schedule_id:
        conn.execute("UPDATE period_schedules SET name=?, label_pattern=?, cadence_days=?, anchor_date=?, open_days=?, enabled=? WHERE id=?",
                     (name, pattern, cadence_days, anchor_date, open_days, int(enabled), schedule_id))
        sid = schedule_id
    else:
        sid = conn.execute("INSERT INTO period_schedules (name, label_pattern, cadence_days, anchor_date, open_days, enabled, created_by) VALUES (?,?,?,?,?,?,?)",
                           (name, pattern, cadence_days, anchor_date, open_days, int(enabled), actor)).lastrowid
    write_audit(conn, actor, "night_schedule_saved", "schedule", sid, after={"name": name, "cadence": cadence_days, "open_days": open_days})
    sync(conn)
    return sid


def delete_schedule(conn, actor: str, schedule_id: int) -> None:
    conn.execute("DELETE FROM period_schedules WHERE id=?", (schedule_id,))
    conn.execute("UPDATE play_periods SET schedule_id=NULL WHERE schedule_id=?", (schedule_id,))
    write_audit(conn, actor, "night_schedule_deleted", "schedule", schedule_id)


def sync(conn, on: date | None = None) -> int:
    """Create the current period for every enabled schedule and keep the right one open. Safe to call often."""
    on = on or today()
    made = 0
    for s in conn.execute("SELECT * FROM period_schedules WHERE enabled=1"):
        anchor = date.fromisoformat(s["anchor_date"])
        if on < anchor:
            continue
        k = (on - anchor).days // s["cadence_days"]
        opens = anchor + timedelta(days=k * s["cadence_days"])
        closes = opens + timedelta(days=s["open_days"] - 1)
        if on > closes:
            # between windows: close any schedule period that is still open
            conn.execute("UPDATE play_periods SET is_active=0 WHERE schedule_id=? AND is_active=1 AND closes_at < ?", (s["id"], on.isoformat()))
            continue
        row = conn.execute("SELECT id FROM play_periods WHERE schedule_id=? AND seq=?", (s["id"], k + 1)).fetchone()
        if not row:
            label = s["label_pattern"].replace("{n}", str(k + 1)).replace("{date}", opens.isoformat())
            cur = conn.execute("INSERT INTO play_periods (label, opens_at, closes_at, is_active, created_by, schedule_id, seq) VALUES (?,?,?,0,?,?,?)",
                               (label, opens.isoformat(), closes.isoformat(), "schedule", s["id"], k + 1))
            row = {"id": cur.lastrowid}
            made += 1
        cur_active = conn.execute("SELECT id FROM play_periods WHERE is_active=1").fetchall()
        if not (len(cur_active) == 1 and cur_active[0]["id"] == row["id"]):
            conn.execute("UPDATE play_periods SET is_active=0")
            conn.execute("UPDATE play_periods SET is_active=1 WHERE id=?", (row["id"],))
    return made


def sync_throttled(conn) -> None:
    """Called wherever the open period is read; does real work at most once a minute."""
    global _last_sync
    if time.monotonic() - _last_sync < 60:
        return
    _last_sync = time.monotonic()
    try:
        sync(conn)
    except Exception:                                    # noqa: BLE001 — never break a page over this
        pass


def nights_played(conn, character_id: int) -> int:
    """Distinct play periods in which this character has an approved XP claim."""
    return int(conn.execute("SELECT COUNT(DISTINCT play_period_id) AS n FROM xp_claims WHERE character_id=? AND status='approved'",
                            (character_id,)).fetchone()["n"])
