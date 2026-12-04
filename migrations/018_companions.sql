-- Retainers, Mawla/Mawlai and Famuli attached to a player character.
CREATE TABLE IF NOT EXISTS companions (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    parent_character_id INTEGER NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
    kind                TEXT NOT NULL,                 -- retainer | mawla
    name                TEXT NOT NULL,
    dots                INTEGER NOT NULL DEFAULT 1,    -- background dots it uses
    template            TEXT,                          -- retainer: weak | average | gifted
    is_ghoul            INTEGER NOT NULL DEFAULT 0,
    tier                TEXT,                          -- mawla: neonate | ancilla
    is_group            INTEGER NOT NULL DEFAULT 0,    -- mawla: Mawlai (a group; costs one dot more)
    clan                TEXT,
    concept             TEXT,
    description         TEXT,
    sheet_json          TEXT NOT NULL DEFAULT '{}',
    created_at          TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    updated_at          TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);
CREATE INDEX IF NOT EXISTS idx_companions_parent ON companions(parent_character_id);

CREATE TABLE IF NOT EXISTS familiars (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL,
    description TEXT,
    physical    INTEGER NOT NULL DEFAULT 1,
    social      INTEGER NOT NULL DEFAULT 1,
    mental      INTEGER NOT NULL DEFAULT 1,
    health      INTEGER NOT NULL DEFAULT 1,
    willpower   INTEGER NOT NULL DEFAULT 1,
    exceptional TEXT NOT NULL DEFAULT '{}',
    special     TEXT,
    is_standard INTEGER NOT NULL DEFAULT 0,            -- 1 = Corebook p.373 animal
    sort_order  INTEGER NOT NULL DEFAULT 0,
    created_by  TEXT NOT NULL DEFAULT '',
    created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);
CREATE TABLE IF NOT EXISTS character_familiars (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    character_id INTEGER NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
    familiar_id  INTEGER REFERENCES familiars(id) ON DELETE SET NULL,
    animal_name  TEXT NOT NULL DEFAULT '',
    name         TEXT NOT NULL,
    notes        TEXT,
    created_at   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);
CREATE INDEX IF NOT EXISTS idx_character_familiars_char ON character_familiars(character_id);

ALTER TABLE chronicle_settings ADD COLUMN homebrew_animals_enabled INTEGER NOT NULL DEFAULT 0;

INSERT INTO familiars (name, description, physical, social, mental, health, willpower, exceptional, special, is_standard, sort_order, created_by) VALUES
  ('Bat (Large)', 'Far from a predator, but benefits hugely from an impressive sonar ability.', 3, 1, 1, 2, 1, '{"Awareness":7,"Stealth":5}', NULL, 1, 1, 'system'),
  ('Bear', 'Impressive in size, lethality, and speed — a surprisingly dextrous creature capable of ripping flesh to ribbons.', 7, 1, 1, 8, 3, '{"Awareness":3,"Intimidation":6}', 'Add +2 to damage done by bear attacks.', 1, 2, 'system'),
  ('Bird of Prey', 'Hawk, eagle, vulture and owl are among the more likely to keep company with a vampire.', 4, 1, 1, 3, 2, '{"Awareness":6,"Brawl":5,"Stealth":6}', NULL, 1, 3, 'system'),
  ('Guard Dog', 'Vicious yet obedient hounds to guard properties or set loose on intruders.', 5, 1, 1, 5, 2, '{"Awareness":4,"Brawl":6,"Intimidation":4,"Stealth":4}', 'Add +1 to damage done by guard dog bites.', 1, 4, 'system'),
  ('Horse', 'For quick, unexpected escape or as a stock of copious, if unpleasant, blood.', 6, 1, 1, 7, 2, '{"Awareness":4}', 'Horses do +2 damage when trampling prone opponents.', 1, 5, 'system'),
  ('Rat', 'The Nosferatu''s favored creature — ideal messengers or spies via Animalism.', 3, 1, 1, 1, 1, '{"Awareness":5,"Brawl":4,"Stealth":7}', 'When utilizing a swarm, add 3 to Health and all physical-based rolls.', 1, 6, 'system'),
  ('Wolf', 'For the vampire who wants to make a statement. Wolves often respect vampires as pack alphas.', 6, 1, 1, 6, 3, '{"Awareness":3,"Intimidation":5,"Stealth":5}', 'Add +1 to damage done by wolf attacks.', 1, 7, 'system');
