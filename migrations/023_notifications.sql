-- Where to tell a player things: the channel they used /character new in. The bot posts from this outbox.
CREATE TABLE IF NOT EXISTS player_channels (
    discord_id TEXT PRIMARY KEY,
    channel_id TEXT NOT NULL,
    guild_id   TEXT,
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);
CREATE TABLE IF NOT EXISTS bot_outbox (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    discord_id TEXT NOT NULL,
    channel_id TEXT,                           -- NULL = send a DM (only when staff allow it)
    title      TEXT NOT NULL,
    body       TEXT NOT NULL DEFAULT '',
    path       TEXT,                           -- page on the site to link to
    status     TEXT NOT NULL DEFAULT 'pending',  -- pending | sent | failed
    error      TEXT,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    sent_at    TEXT
);
CREATE INDEX IF NOT EXISTS idx_bot_outbox_status ON bot_outbox(status, id);
ALTER TABLE chronicle_settings ADD COLUMN notify_enabled INTEGER NOT NULL DEFAULT 1;
ALTER TABLE chronicle_settings ADD COLUMN notify_dm INTEGER NOT NULL DEFAULT 0;
