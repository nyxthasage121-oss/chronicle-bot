-- Changing what a character is after creation: Mortal -> Ghoul, Mortal -> Kindred, Ghoul -> Kindred (Embrace).
CREATE TABLE IF NOT EXISTS transition_requests (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    character_id       INTEGER NOT NULL REFERENCES characters(id),
    kind               TEXT    NOT NULL,                 -- ghoul | embrace
    from_type          TEXT    NOT NULL,                 -- mortal | ghoul
    domitor_name       TEXT,                             -- ghoul: who sustains them
    sire_character_id  INTEGER REFERENCES characters(id),-- embrace: the Kindred on the server who Embraced them
    sire_name          TEXT,
    plan               TEXT    NOT NULL DEFAULT '{}',    -- JSON: clan, generation, blood potency, humanity, dropped traits, refund (ST may edit)
    note               TEXT,
    status             TEXT    NOT NULL DEFAULT 'pending', -- pending | approved | rejected | cancelled
    reviewed_by        TEXT,
    reviewed_at        TEXT,
    rejection_reason   TEXT,
    created_at         TEXT    NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_transition_status ON transition_requests(status);
CREATE INDEX IF NOT EXISTS idx_transition_char ON transition_requests(character_id);
