-- Hunting sites: where Kindred feed, with a difficulty for each hunting style, and which coterie holds the area.
CREATE TABLE IF NOT EXISTS hunting_sites (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    name             TEXT    NOT NULL,
    area             TEXT,                                   -- borough / neighbourhood, used for "someone else is in this area" warnings
    description      TEXT,
    site_type        TEXT    NOT NULL DEFAULT 'hunting',     -- hunting | rack
    dc_force         INTEGER NOT NULL DEFAULT 3,
    dc_stealth       INTEGER NOT NULL DEFAULT 3,
    dc_seduction     INTEGER NOT NULL DEFAULT 3,
    chasse_capacity  INTEGER NOT NULL DEFAULT 0,             -- pool mode: Chasse available to share (0 = no limit)
    owner_coterie_id INTEGER,                                -- single-owner mode
    contested        INTEGER NOT NULL DEFAULT 0,             -- Admin can flag by hand; also shown automatically when others are in the area
    tags             TEXT    NOT NULL DEFAULT '[]',          -- Domain Merit names found here
    active           INTEGER NOT NULL DEFAULT 1,
    created_at       TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);
CREATE TABLE IF NOT EXISTS predator_styles (
    predator_type TEXT PRIMARY KEY,
    style         TEXT NOT NULL                              -- force | stealth | seduction
);
INSERT OR IGNORE INTO predator_styles (predator_type, style) VALUES
 ('Alleycat','force'),('Extortionist','force'),('Montero','force'),('Pursuer','force'),('Trapdoor','force'),('Farmer','force'),
 ('Blood Leech','force'),('Tithe Collector','force'),
 ('Bagger','stealth'),('Sandman','stealth'),('Graverobber','stealth'),('Grim Reaper','stealth'),
 ('Cleaver','seduction'),('Consensualist','seduction'),('Scene Queen','seduction'),('Siren','seduction'),
 ('Roadside Killer','seduction'),('Osiris','seduction');
ALTER TABLE coteries ADD COLUMN site_id INTEGER;
ALTER TABLE chronicle_settings ADD COLUMN site_mode TEXT NOT NULL DEFAULT 'single';   -- single (one owner, others contest) | pool (shared Chasse)
ALTER TABLE chronicle_settings ADD COLUMN rack_enabled INTEGER NOT NULL DEFAULT 0;
