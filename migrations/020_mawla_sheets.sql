-- A Mawla (or each member of a Mawlai group) is built as a full character through the wizard.
ALTER TABLE characters ADD COLUMN mawla_of_character_id INTEGER REFERENCES characters(id) ON DELETE SET NULL;
ALTER TABLE companions ADD COLUMN sheet_character_id INTEGER REFERENCES characters(id) ON DELETE SET NULL;
