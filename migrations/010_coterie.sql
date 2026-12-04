-- Coteries: formed by players, signed off by staff, tracked dot by dot.
CREATE TABLE IF NOT EXISTS coteries (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    name                TEXT    NOT NULL,
    concept             TEXT,
    description         TEXT,
    creation_state      TEXT    NOT NULL DEFAULT 'forming',   -- forming | submitted | active
    status              TEXT    NOT NULL DEFAULT 'active',    -- active | disbanded
    members_acquainted  INTEGER NOT NULL DEFAULT 0,           -- founder confirms the characters know each other
    return_reason       TEXT,
    created_by          TEXT,
    created_at          TEXT    NOT NULL DEFAULT (datetime('now')),
    updated_at          TEXT    NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS coterie_members (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    coterie_id   INTEGER NOT NULL REFERENCES coteries(id),
    character_id INTEGER NOT NULL REFERENCES characters(id),
    role         TEXT    NOT NULL DEFAULT 'member',            -- leader | member
    joined_at    TEXT    NOT NULL DEFAULT (datetime('now')),
    UNIQUE (coterie_id, character_id)
);
CREATE INDEX IF NOT EXISTS idx_coterie_members_char ON coterie_members(character_id);
-- Every dot on the coterie sheet with who put it there and why (so a leaver's dots can come off).
CREATE TABLE IF NOT EXISTS coterie_traits (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    coterie_id   INTEGER NOT NULL REFERENCES coteries(id),
    character_id INTEGER REFERENCES characters(id),            -- NULL for flaws and staff grants
    kind         TEXT    NOT NULL,                             -- chasse | lien | portillon | merit | background | flaw
    name         TEXT,                                         -- NULL for the three Domain traits
    dots         INTEGER NOT NULL,
    source       TEXT    NOT NULL,                             -- creation_free | flaw_bonus | donated | staff_grant
    status       TEXT    NOT NULL DEFAULT 'active',            -- pending | active | suspended | removed
    note         TEXT,
    created_at   TEXT    NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_coterie_traits_co ON coterie_traits(coterie_id, status);
-- Invitations (player-consented) and, for an already-active coterie, staff approval of the new member.
CREATE TABLE IF NOT EXISTS coterie_invites (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    coterie_id   INTEGER NOT NULL REFERENCES coteries(id),
    character_id INTEGER NOT NULL REFERENCES characters(id),
    invited_by   TEXT    NOT NULL,
    status       TEXT    NOT NULL DEFAULT 'invited',           -- invited | pending_staff | accepted | declined | rejected | cancelled
    reason       TEXT,
    created_at   TEXT    NOT NULL DEFAULT (datetime('now')),
    reviewed_by  TEXT,
    reviewed_at  TEXT
);
