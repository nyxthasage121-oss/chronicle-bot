-- Donating leftover Advantage dots is separate from the free dot per player: no limit unless staff set one.
UPDATE chronicle_settings SET coterie_donation_cap = 0;
-- Coterie growth after sign-off: a finished project, and one member pays the XP.
CREATE TABLE IF NOT EXISTS coterie_advances (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    coterie_id     INTEGER NOT NULL REFERENCES coteries(id),
    character_id   INTEGER NOT NULL REFERENCES characters(id),   -- the member who pays
    kind           TEXT    NOT NULL,                             -- chasse | lien | portillon | merit | background
    name           TEXT,
    current_dots   INTEGER NOT NULL,
    new_dots       INTEGER NOT NULL,
    cost           INTEGER NOT NULL,
    project        TEXT    NOT NULL,                             -- the project that earned it (what the coterie did)
    status         TEXT    NOT NULL DEFAULT 'pending',           -- pending | approved | rejected | cancelled
    reviewed_by    TEXT,
    reviewed_at    TEXT,
    reason         TEXT,
    created_at     TEXT    NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_coterie_adv_status ON coterie_advances(status);
-- A ghoul's domitor clan decides which Disciplines they can learn; a new Fledgling picks a Predator Type after a delay.
ALTER TABLE characters ADD COLUMN domitor_clan TEXT;
ALTER TABLE characters ADD COLUMN predator_available_at TEXT;
ALTER TABLE chronicle_settings ADD COLUMN predator_delay_days INTEGER NOT NULL DEFAULT 60;
