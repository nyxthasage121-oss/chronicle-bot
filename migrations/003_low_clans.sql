-- Which clans count as "Low" in this domain (JSON list of clan slugs).
-- NULL = the default list (see chargen/db.py DEFAULT_LOW_CLANS).
ALTER TABLE chronicle_settings ADD COLUMN low_clans TEXT;
