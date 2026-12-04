-- Optional occult rules (Courts of the Damned p.166): Protean Sorcerer /
-- Oblivion's Corruption choice on the Disciplines step. Off by default.
ALTER TABLE chronicle_settings ADD COLUMN optional_occult_rules INTEGER NOT NULL DEFAULT 0;
