-- Legacy XP "per night" rule: N XP per night played up to a ceiling, plus a milestone bonus (legacy_amount) at legacy_nights nights.
ALTER TABLE chronicle_settings ADD COLUMN legacy_per_night INTEGER NOT NULL DEFAULT 1;
ALTER TABLE chronicle_settings ADD COLUMN legacy_night_cap INTEGER NOT NULL DEFAULT 0;   -- 0 = no ceiling on the per-night part
