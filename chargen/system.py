"""system.py — keeping an eye on the site itself.

* Unhandled errors are written to `app_errors` (one row per kind of error, with a count) so staff can see them.
* If ERROR_WEBHOOK_URL is set, a Discord message goes out when the same error repeats (every ERROR_ALERT_EVERY
  occurrences, default 3), so a one-off blip stays quiet and an ongoing problem doesn't.
* The bot and the background jobs leave "last seen" markers so one page can say whether everything is running.
* Nothing here may ever raise into the request that caused it.
"""
from __future__ import annotations

import json
import logging
import os
import threading
import traceback
import urllib.request
from datetime import datetime, timedelta, timezone

log = logging.getLogger("chargen.system")

_DB_DOWN_HINTS = ("hrana", "stream", "timed out", "timeout", "unreachable", "connection", "database is locked", "disk i/o", "unable to open database", "bad gateway", "temporarily")


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def is_db_unavailable(exc: BaseException) -> bool:
    """A database that can't be reached right now, as opposed to a bug in our own SQL."""
    import sqlite3
    cur = exc
    for _ in range(4):
        if cur is None:
            break
        name = type(cur).__name__.lower()
        msg = str(cur).lower()
        if isinstance(cur, sqlite3.OperationalError) and any(h in msg for h in _DB_DOWN_HINTS):
            return True
        if ("libsql" in type(cur).__module__.lower() or "hrana" in name or "turso" in name) and any(h in msg for h in _DB_DOWN_HINTS):
            return True
        cur = cur.__cause__ or cur.__context__
    return False


# ── Markers ──────────────────────────────────────────────────────────────────

def mark(conn, key: str, value: str = "ok") -> None:
    try:
        conn.execute("INSERT INTO system_status (key, value, updated_at) VALUES (?,?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
                     (key, value[:300], _now()))
    except Exception:                                   # noqa: BLE001
        log.exception("Could not write system marker %s", key)


def marker(conn, key: str) -> dict | None:
    r = conn.execute("SELECT value, updated_at FROM system_status WHERE key=?", (key,)).fetchone()
    return dict(r) if r else None


def minutes_ago(stamp: str | None) -> int | None:
    try:
        return max(0, int((datetime.now(timezone.utc) - datetime.strptime(stamp[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)).total_seconds() // 60))
    except (TypeError, ValueError):
        return None


# ── Errors ───────────────────────────────────────────────────────────────────

def record_error(exc: BaseException, path: str = "", method: str = "") -> None:
    """Remember an unhandled error and alert if it keeps happening. Safe to call from an exception handler."""
    try:
        from .db import get_db
        tb = traceback.extract_tb(exc.__traceback__)
        where = f"{tb[-1].filename.split('chargen/')[-1]}:{tb[-1].lineno}" if tb else "?"
        key = f"{type(exc).__name__}@{where}"
        trace = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))[-3000:]
        with get_db() as conn:
            row = conn.execute("SELECT id, count FROM app_errors WHERE dedupe_key=? AND resolved_at IS NULL", (key,)).fetchone()
            if row:
                n = row["count"] + 1
                conn.execute("UPDATE app_errors SET count=?, last_seen=?, message=?, path=?, method=?, trace=? WHERE id=?", (n, _now(), str(exc)[:300], path[:200], method, trace, row["id"]))
            else:
                n = 1
                conn.execute("INSERT INTO app_errors (dedupe_key, kind, message, trace, path, method) VALUES (?,?,?,?,?,?)", (key, type(exc).__name__, str(exc)[:300], trace, path[:200], method))
        every = max(1, int(os.getenv("ERROR_ALERT_EVERY") or 3))
        if n % every == 0:
            alert(f"⚠️ Chargen error repeating ({n}×): `{type(exc).__name__}` at `{where}` on `{method} {path[:80]}`")
    except Exception:                                   # noqa: BLE001
        log.exception("Could not record an error")


def alert(text: str) -> None:
    """Post to the Discord webhook, in the background, and never fail."""
    url = os.getenv("ERROR_WEBHOOK_URL") or ""
    if not url.startswith("https://"):
        return

    def _send():
        try:
            req = urllib.request.Request(url, data=json.dumps({"content": text[:1800]}).encode(), headers={"Content-Type": "application/json", "User-Agent": "chargen-alert"})
            urllib.request.urlopen(req, timeout=8).read()
        except Exception:                               # noqa: BLE001
            log.warning("Alert webhook failed")
    threading.Thread(target=_send, daemon=True).start()


def open_errors(conn, limit: int = 100) -> list[dict]:
    return [dict(r) for r in conn.execute("SELECT * FROM app_errors WHERE resolved_at IS NULL ORDER BY last_seen DESC LIMIT ?", (limit,))]


def resolved_errors(conn, limit: int = 20) -> list[dict]:
    return [dict(r) for r in conn.execute("SELECT * FROM app_errors WHERE resolved_at IS NOT NULL ORDER BY resolved_at DESC LIMIT ?", (limit,))]


def resolve(conn, actor: str, error_id: int | None = None) -> int:
    q = "UPDATE app_errors SET resolved_at=?, resolved_by=? WHERE resolved_at IS NULL" + (" AND id=?" if error_id else "")
    return conn.execute(q, (_now(), actor, *([error_id] if error_id else []))).rowcount


def prune(conn, days: int = 60) -> None:
    conn.execute("DELETE FROM app_errors WHERE resolved_at IS NOT NULL AND resolved_at < ?", ((datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ"),))


# ── The status page ──────────────────────────────────────────────────────────

def report(conn) -> dict:
    from . import backup
    from .db import MIGRATIONS_DIR
    items = []

    def item(name, ok, detail, hint=""):
        items.append({"name": name, "ok": ok, "detail": detail, "hint": hint})

    try:
        total = len(list(MIGRATIONS_DIR.glob("*.sql")))
        done = conn.execute("SELECT COUNT(*) AS n FROM _migrations").fetchone()["n"] if _has_table(conn, "_migrations") else None
    except Exception:                                   # noqa: BLE001
        total, done = None, None
    item("Database", True, "Reachable" + (f"; {done} of {total} updates applied" if done is not None and total else ""))
    if done is not None and total and done < total:
        items[-1].update(ok=False, hint="Some database updates haven't run. Restart the site.")
    bh = backup.health()
    item("Backups", bool(bh.get("ok", True)), bh.get("text") or "See the backups page", "Run a backup from the dev site's Backups page." if not bh.get("ok", True) else "")

    token = bool(os.getenv("BOT_API_TOKEN"))
    seen = marker(conn, "bot_seen")
    age = minutes_ago(seen["updated_at"]) if seen else None
    pending = conn.execute("SELECT COUNT(*) AS n FROM bot_outbox WHERE status='pending'").fetchone()["n"]
    failed = conn.execute("SELECT COUNT(*) AS n FROM bot_outbox WHERE status='failed' AND created_at >= ?", ((datetime.now(timezone.utc) - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ"),)).fetchone()["n"]
    if not token:
        item("Discord bot", True, "Notifications are switched off (no BOT_API_TOKEN set).")
    elif age is None:
        item("Discord bot", False, "The bot hasn't checked in yet.", "Start the bot, and make sure it has the same BOT_API_TOKEN as the site.")
    else:
        item("Discord bot", age <= 15, f"Last checked in {_ago(age)}; {pending} notification(s) waiting, {failed} failed in the last day.",
             "" if age <= 15 else "The bot may be down. It normally checks in every minute or so.")

    m = marker(conn, "maintenance")
    mage = minutes_ago(m["updated_at"]) if m else None
    if os.getenv("CHARGEN_NO_BACKUP_TASK"):
        item("Background jobs", True, "Switched off (CHARGEN_NO_BACKUP_TASK).")
    else:
        item("Background jobs", mage is not None and mage <= 90 and (m["value"] == "ok"),
             "Night cycles, forced retirement and reminders: " + ("haven't run yet." if mage is None else f"last ran {_ago(mage)} ({m['value']})."),
             "" if mage is not None and mage <= 90 else "They run every 30 minutes. If this stays red, restart the site and check the error log.")
    since = (datetime.now(timezone.utc) - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    openn = conn.execute("SELECT COUNT(*) AS n FROM app_errors WHERE resolved_at IS NULL").fetchone()["n"]
    recent = conn.execute("SELECT COALESCE(SUM(count),0) AS n FROM app_errors WHERE last_seen >= ? AND resolved_at IS NULL", (since,)).fetchone()["n"]
    item("Errors", openn == 0, f"{openn} open ({recent} occurrence(s) in the last day).", "Open the error log under Checks." if openn else "")
    item("Error alerts", True, "Discord alerts are on." if (os.getenv("ERROR_WEBHOOK_URL") or "").startswith("https://") else "Not set up (ERROR_WEBHOOK_URL). Errors are still recorded here.")
    return {"items": items, "all_ok": all(i["ok"] for i in items)}


def _has_table(conn, name: str) -> bool:
    return bool(conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone())


def _ago(mins: int) -> str:
    return "just now" if mins < 2 else f"{mins} minutes ago" if mins < 120 else f"{mins // 60} hours ago"
