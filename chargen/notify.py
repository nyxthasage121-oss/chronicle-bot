"""Tell players what happened — in the channel they used `/character new` in. Never a DM unless staff turn that on.

Everything here only queues a row in `bot_outbox`; the bot picks rows up over the bot API and posts them. If the player has
no channel on file (or notifications are off) nothing is queued and they simply see the update on the site."""
from __future__ import annotations

import logging

log = logging.getLogger(__name__)


def set_channel(conn, discord_id: str, channel_id: str, guild_id: str | None = None) -> None:
    conn.execute("INSERT INTO player_channels (discord_id, channel_id, guild_id) VALUES (?,?,?) "
                 "ON CONFLICT(discord_id) DO UPDATE SET channel_id=excluded.channel_id, guild_id=excluded.guild_id, "
                 "updated_at=strftime('%Y-%m-%dT%H:%M:%SZ','now')", (str(discord_id), str(channel_id), guild_id and str(guild_id)))


def forget_channel(conn, discord_id: str) -> None:
    conn.execute("DELETE FROM player_channels WHERE discord_id=?", (str(discord_id),))


def send(conn, discord_id: str | None, title: str, body: str = "", path: str | None = None) -> int | None:
    """Queue a notification. Never raises — a notification must not break the action that caused it."""
    if not discord_id:
        return None
    try:
        s = conn.execute("SELECT notify_enabled, notify_dm FROM chronicle_settings WHERE id=1").fetchone()
        if s and not s["notify_enabled"]:
            return None
        ch = conn.execute("SELECT channel_id FROM player_channels WHERE discord_id=?", (str(discord_id),)).fetchone()
        if not ch and not (s and s["notify_dm"]):
            return None
        return conn.execute("INSERT INTO bot_outbox (discord_id, channel_id, title, body, path) VALUES (?,?,?,?,?)",
                            (str(discord_id), ch["channel_id"] if ch else None, title[:200], (body or "")[:1500], path)).lastrowid
    except Exception:                                   # noqa: BLE001
        log.exception("Could not queue a notification")
        return None


def owner_of(conn, character_id: int):
    r = conn.execute("SELECT discord_id, name, mawla_of_character_id FROM characters WHERE id=?", (character_id,)).fetchone()
    return r


def tell_owner(conn, character_id: int, title: str, body: str = "", path: str | None = None) -> None:
    r = owner_of(conn, character_id)
    if r:
        send(conn, r["discord_id"], title, body, path)


def tell_coterie(conn, coterie_id: int, title: str, body: str = "", path: str | None = None, skip: str | None = None) -> None:
    seen = set()
    for r in conn.execute("SELECT DISTINCT c.discord_id FROM coterie_members m JOIN characters c ON c.id=m.character_id WHERE m.coterie_id=?", (coterie_id,)):
        if r["discord_id"] not in seen and r["discord_id"] != skip:
            seen.add(r["discord_id"])
            send(conn, r["discord_id"], title, body, path)


def pending(conn, limit: int = 10) -> list[dict]:
    return [dict(r) for r in conn.execute("SELECT * FROM bot_outbox WHERE status='pending' ORDER BY id LIMIT ?", (limit,))]


def ack(conn, outbox_id: int, ok: bool, error: str = "", drop_channel: bool = False) -> None:
    row = conn.execute("SELECT discord_id FROM bot_outbox WHERE id=?", (outbox_id,)).fetchone()
    conn.execute("UPDATE bot_outbox SET status=?, error=?, sent_at=strftime('%Y-%m-%dT%H:%M:%SZ','now') WHERE id=?",
                 ("sent" if ok else "failed", (error or None), outbox_id))
    if drop_channel and row:
        forget_channel(conn, row["discord_id"])          # the ticket was closed or deleted
    conn.execute("DELETE FROM bot_outbox WHERE status!='pending' AND created_at < datetime('now','-14 days')")
