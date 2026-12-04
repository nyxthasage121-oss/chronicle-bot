-- Optional cap on how many different loresheets one character may hold (off by default).
ALTER TABLE chronicle_settings ADD COLUMN loresheet_limit_enabled INTEGER NOT NULL DEFAULT 0;
ALTER TABLE chronicle_settings ADD COLUMN loresheet_limit INTEGER NOT NULL DEFAULT 3;
