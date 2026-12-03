-- Staff-controlled content limits: books switched off (JSON list of book slugs) and
-- individually banned items (JSON object: kind -> list of keys). NULL = nothing restricted.
ALTER TABLE chronicle_settings ADD COLUMN disabled_books TEXT;
ALTER TABLE chronicle_settings ADD COLUMN banned_items TEXT;
