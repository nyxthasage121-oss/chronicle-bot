-- Staff alerts, claim reminders and calendar feed, edits to pending claims, forced-retirement warnings.
CREATE TABLE IF NOT EXISTS staff_alerts (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    kind         TEXT NOT NULL,
    message      TEXT NOT NULL,
    path         TEXT,
    created_at   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    dismissed_by TEXT,
    dismissed_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_staff_alerts_open ON staff_alerts(dismissed_at);
ALTER TABLE characters ADD COLUMN retirement_warned_at TEXT;
ALTER TABLE xp_claims ADD COLUMN amended_at TEXT;
ALTER TABLE player_profiles ADD COLUMN reminders_off INTEGER NOT NULL DEFAULT 0;
ALTER TABLE chronicle_settings ADD COLUMN claim_reminder_hours INTEGER NOT NULL DEFAULT 0;   -- 0 = no reminders
CREATE TABLE IF NOT EXISTS period_reminders (
    period_id  INTEGER NOT NULL,
    discord_id TEXT    NOT NULL,
    sent_at    TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    PRIMARY KEY (period_id, discord_id)
);
