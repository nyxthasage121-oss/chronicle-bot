-- Background blanking: a Background (or a coterie's shared one) is knocked out for the night and restores the next day.
CREATE TABLE IF NOT EXISTS background_blanks (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    character_id INTEGER REFERENCES characters(id),     -- set for a character's own Background
    coterie_id   INTEGER REFERENCES coteries(id),       -- set for a coterie's shared Background
    name         TEXT    NOT NULL,                      -- lower-cased Background name
    dots         INTEGER NOT NULL,
    blank_date   TEXT    NOT NULL,                      -- the night it was blanked (America/New_York date)
    blanked_by   TEXT,
    created_at   TEXT    NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_blanks_char ON background_blanks(character_id, blank_date);
CREATE INDEX IF NOT EXISTS idx_blanks_cot ON background_blanks(coterie_id, blank_date);
