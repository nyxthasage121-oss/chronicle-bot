-- A player's private plan of future XP purchases (staff never see it unless it is sent as a spend).
CREATE TABLE IF NOT EXISTS xp_wishlist (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    character_id INTEGER NOT NULL REFERENCES characters(id),
    req          TEXT    NOT NULL,          -- JSON spend request (kind, trait, new_dots, detail, power_name, ...)
    note         TEXT,
    created_at   TEXT    NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_wishlist_char ON xp_wishlist(character_id);
