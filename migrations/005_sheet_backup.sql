-- Raw text of a sheet that could not be parsed, kept when a save would overwrite it.
ALTER TABLE characters ADD COLUMN sheet_backup TEXT;
