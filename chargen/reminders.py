"""reminders.py — claim reminders and the calendar feed.

Admin sets how many hours before a play period closes players are reminded (0 = never). A player with an approved,
active character that hasn't claimed yet gets one message per period. Players can turn reminders off for themselves.
The calendar feed (.ics) lists every play period so players can subscribe in their own calendar app.
"""
from __future__ import annotations

import os
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from . import notify
from .db import get_settings

TZ = ZoneInfo(os.getenv("CHRONICLE_TZ") or "America/New_York")


def _deadline(period: dict) -> datetime:
    """Claims are open through the whole of the closing day (local time)."""
    d = date.fromisoformat(str(period["closes_at"])[:10])
    return datetime(d.year, d.month, d.day, 23, 59, tzinfo=TZ)


def send_due(conn, now: datetime | None = None) -> int:
    hours = int((get_settings(conn) or {}).get("claim_reminder_hours") or 0)
    if hours <= 0:
        return 0
    p = conn.execute("SELECT * FROM play_periods WHERE is_active=1 ORDER BY id DESC LIMIT 1").fetchone()
    if not p:
        return 0
    now = now or datetime.now(TZ)
    end = _deadline(p)
    if not (end - timedelta(hours=hours) <= now <= end) or str(p["opens_at"])[:10] > now.date().isoformat():
        return 0
    rows = conn.execute("""SELECT c.discord_id, c.name FROM characters c JOIN player_profiles pp ON pp.discord_id=c.discord_id
        WHERE c.is_approved=1 AND c.status='active' AND c.mawla_of_character_id IS NULL AND pp.reminders_off=0
          AND NOT EXISTS (SELECT 1 FROM xp_claims x WHERE x.character_id=c.id AND x.play_period_id=? AND x.status IN ('pending','approved'))""", (p["id"],)).fetchall()
    by_player: dict[str, list[str]] = {}
    for r in rows:
        by_player.setdefault(r["discord_id"], []).append(r["name"])
    sent = 0
    for did, names in by_player.items():
        if conn.execute("SELECT 1 FROM period_reminders WHERE period_id=? AND discord_id=?", (p["id"], did)).fetchone():
            continue
        conn.execute("INSERT INTO period_reminders (period_id, discord_id) VALUES (?,?)", (p["id"], did))
        notify.send(conn, did, f"XP claim closes soon: {p['label']}", "Not claimed yet: " + ", ".join(names) + ". Turn these reminders off on your XP page.", "/characters")
        sent += 1
    return sent


def set_player_pref(conn, discord_id: str, off: bool) -> None:
    conn.execute("UPDATE player_profiles SET reminders_off=? WHERE discord_id=?", (1 if off else 0, str(discord_id)))


def reminders_off(conn, discord_id: str) -> bool:
    r = conn.execute("SELECT reminders_off FROM player_profiles WHERE discord_id=?", (str(discord_id),)).fetchone()
    return bool(r and r["reminders_off"])


def _esc(s: str) -> str:
    bs = chr(92)
    return str(s).replace(bs, bs * 2).replace(";", bs + ";").replace(",", bs + ",").replace(chr(10), bs + "n")


def calendar_ics(conn, name: str = "Chronicle XP periods") -> str:
    now = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//chargen//XP periods//EN", "CALSCALE:GREGORIAN", f"X-WR-CALNAME:{_esc(name)}"]
    for p in conn.execute("SELECT * FROM play_periods ORDER BY opens_at DESC LIMIT 120"):
        try:
            a, b = date.fromisoformat(str(p["opens_at"])[:10]), date.fromisoformat(str(p["closes_at"])[:10])
        except ValueError:
            continue
        lines += ["BEGIN:VEVENT", f"UID:period-{p['id']}@chargen", f"DTSTAMP:{now}", f"DTSTART;VALUE=DATE:{a:%Y%m%d}",
                  f"DTEND;VALUE=DATE:{(b + timedelta(days=1)):%Y%m%d}", f"SUMMARY:{_esc(p['label'])} (XP claims open)",
                  f"DESCRIPTION:{_esc('Send your XP claim before the night ends.')}", "END:VEVENT"]
    lines.append("END:VCALENDAR")
    return "\r\n".join(lines) + "\r\n"
