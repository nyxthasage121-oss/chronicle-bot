ALTER TABLE companions ADD COLUMN group_name TEXT;      -- Mawlai: members of one group share this name
ALTER TABLE companions ADD COLUMN blanked_on TEXT;      -- date (America/New_York) this person is blanked for
ALTER TABLE chronicle_settings ADD COLUMN mawlai_group_size INTEGER NOT NULL DEFAULT 0;   -- 0 = one sheet per dot
