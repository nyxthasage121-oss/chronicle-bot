-- Retirement and Legacy XP.
ALTER TABLE chronicle_settings ADD COLUMN retirement_forced_days INTEGER;             -- NULL/0 = retirement is never forced
ALTER TABLE chronicle_settings ADD COLUMN legacy_mode TEXT NOT NULL DEFAULT 'off';    -- off | percent | flat | flat_at_cap | flat_after_nights
ALTER TABLE chronicle_settings ADD COLUMN legacy_amount INTEGER NOT NULL DEFAULT 0;
ALTER TABLE chronicle_settings ADD COLUMN legacy_percent INTEGER NOT NULL DEFAULT 0;
ALTER TABLE chronicle_settings ADD COLUMN legacy_nights INTEGER NOT NULL DEFAULT 0;
ALTER TABLE chronicle_settings ADD COLUMN legacy_max INTEGER NOT NULL DEFAULT 0;      -- 0 = no maximum
ALTER TABLE characters ADD COLUMN retired_at TEXT;

CREATE TABLE IF NOT EXISTS legacy_bonuses (
    id                      INTEGER PRIMARY KEY AUTOINCREMENT,
    discord_id              TEXT NOT NULL,
    source_character_id     INTEGER,
    source_name             TEXT,
    amount                  INTEGER NOT NULL,
    status                  TEXT NOT NULL DEFAULT 'available',   -- available | reserved | used | void
    reserved_for_character_id INTEGER,
    note                    TEXT,
    created_at              TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    used_at                 TEXT
);
CREATE INDEX IF NOT EXISTS idx_legacy_player ON legacy_bonuses(discord_id, status);
