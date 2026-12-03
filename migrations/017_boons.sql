-- Boons and Debts, tracked one by one (Players Guide p.115; Corebook pp.314-315).
CREATE TABLE IF NOT EXISTS boons (
    id                      INTEGER PRIMARY KEY AUTOINCREMENT,
    size                    TEXT    NOT NULL,                 -- minor | major | life
    creditor_character_id   INTEGER REFERENCES characters(id), -- who holds the boon (a character, a coterie, or a name)
    creditor_coterie_id     INTEGER REFERENCES coteries(id),
    creditor_name           TEXT,
    debtor_character_id     INTEGER REFERENCES characters(id), -- who owes it
    debtor_coterie_id       INTEGER REFERENCES coteries(id),
    debtor_name             TEXT,
    other_tier              TEXT,                              -- standing of the other party: neonate | ancilla | elder | council | prince
    description             TEXT    NOT NULL,
    status                  TEXT    NOT NULL DEFAULT 'active', -- proposed | active | closed | rejected | cancelled
    proposed_by             INTEGER REFERENCES characters(id),
    called_at               TEXT,                              -- the holder has called it in (still owed until they say it's satisfied)
    called_note             TEXT,
    resolution              TEXT,                              -- discharged | forgiven | cancelled (by staff)
    resolution_note         TEXT,
    resolved_by             TEXT,
    resolved_at             TEXT,
    created_at              TEXT    NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_boons_status ON boons(status);
CREATE INDEX IF NOT EXISTS idx_boons_creditor ON boons(creditor_character_id, creditor_coterie_id);
CREATE INDEX IF NOT EXISTS idx_boons_debtor ON boons(debtor_character_id, debtor_coterie_id);
