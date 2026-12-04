-- XP tracking: play periods, earn criteria, claims, spend requests, ledger.
-- Ported from Enoch and generalised (criteria are neutral defaults staff can edit; no XP cap by default).
CREATE TABLE IF NOT EXISTS play_periods (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    label       TEXT    NOT NULL,
    opens_at    TEXT    NOT NULL,
    closes_at   TEXT    NOT NULL,
    is_active   INTEGER NOT NULL DEFAULT 0,
    created_by  TEXT    NOT NULL,
    created_at  TEXT    NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS criteria (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    label              TEXT    NOT NULL,
    description        TEXT    NOT NULL DEFAULT '',
    xp_value           INTEGER NOT NULL,
    category           TEXT    NOT NULL DEFAULT 'player',   -- base | player | staff | helper
    requires_rp_links  INTEGER NOT NULL DEFAULT 1,
    requires_text_note INTEGER NOT NULL DEFAULT 0,
    active             INTEGER NOT NULL DEFAULT 1,
    sort_order         INTEGER NOT NULL DEFAULT 0
);
INSERT INTO criteria (label, description, xp_value, category, requires_rp_links, requires_text_note, active, sort_order)
SELECT * FROM (
  SELECT 'Participation' AS label, 'Took part in the period''s story.' AS description, 3 AS xp_value, 'base' AS category, 1 AS a, 0 AS b, 1 AS c, 1 AS d UNION ALL
  SELECT 'Character moment', 'A scene that showed who your character is.', 1, 'player', 1, 0, 1, 2 UNION ALL
  SELECT 'Combat or danger', 'Took real risk in a fight or chase.', 1, 'player', 1, 0, 1, 3 UNION ALL
  SELECT 'Event', 'Joined a chronicle event or story conclusion.', 1, 'player', 1, 0, 1, 4 UNION ALL
  SELECT 'Writing prompt', 'Answered a prompt.', 1, 'player', 1, 0, 1, 5 UNION ALL
  SELECT 'Staff activity', 'Ran or supported staff duties.', 1, 'staff', 0, 0, 1, 6 UNION ALL
  SELECT 'Helper activity', 'Helped run the game (say how).', 1, 'helper', 0, 1, 1, 7
) WHERE NOT EXISTS (SELECT 1 FROM criteria);

CREATE TABLE IF NOT EXISTS xp_claims (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    character_id     INTEGER NOT NULL REFERENCES characters(id),
    play_period_id   INTEGER NOT NULL REFERENCES play_periods(id),
    claimed_criteria TEXT    NOT NULL DEFAULT '[]',   -- JSON [{id, label, xp}]
    rp_links         TEXT    NOT NULL DEFAULT '[]',
    path             TEXT    NOT NULL DEFAULT 'none', -- none | staff | helper
    helper_note      TEXT,
    xp_claimed       INTEGER NOT NULL DEFAULT 0,
    status           TEXT    NOT NULL DEFAULT 'pending',   -- pending | approved | rejected
    reviewed_by      TEXT,
    reviewed_at      TEXT,
    rejection_reason TEXT,
    xp_awarded       INTEGER,
    submitted_at     TEXT    NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_xp_claims_char ON xp_claims(character_id);
CREATE INDEX IF NOT EXISTS idx_xp_claims_status ON xp_claims(status);

CREATE TABLE IF NOT EXISTS spend_requests (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    character_id        INTEGER NOT NULL REFERENCES characters(id),
    category            TEXT    NOT NULL,       -- key into xp_costs.json
    kind                TEXT,                   -- attribute | skill | discipline | specialty | advantage | ritual | ceremony | blood_potency | humanity
    trait_key           TEXT,                   -- sheet key (attr_/skill_/disc_) when the trait has one
    trait_name          TEXT    NOT NULL,
    current_dots        INTEGER NOT NULL DEFAULT 0,
    new_dots            INTEGER NOT NULL,
    verified_cost       INTEGER NOT NULL,
    detail              TEXT,                   -- specialty name / merit detail
    power_name          TEXT,                   -- Discipline power chosen with the new dot
    needs_attention     TEXT,                   -- why staff should look closely
    humanity_conditions TEXT,
    depends_on          INTEGER REFERENCES spend_requests(id),
    status              TEXT    NOT NULL DEFAULT 'pending',   -- pending | approved | rejected | cancelled
    reviewed_by         TEXT,
    reviewed_at         TEXT,
    rejection_reason    TEXT,
    note                TEXT,
    submitted_at        TEXT    NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_spend_char ON spend_requests(character_id);
CREATE INDEX IF NOT EXISTS idx_spend_status ON spend_requests(status);

CREATE TABLE IF NOT EXISTS ledger_entries (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    character_id   INTEGER NOT NULL REFERENCES characters(id),
    entry_type     TEXT    NOT NULL,     -- earn | spend | adjustment | reversal
    xp_delta       INTEGER NOT NULL,
    reference_id   INTEGER,
    reference_type TEXT,
    note           TEXT,
    created_by     TEXT    NOT NULL,
    created_at     TEXT    NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_ledger_char ON ledger_entries(character_id);

-- No XP cap unless staff turns it on.
UPDATE chronicle_settings SET xp_cap_enabled = 0;
