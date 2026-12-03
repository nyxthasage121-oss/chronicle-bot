-- Belonging to more than one coterie is off unless staff turn it on (Players Guide p.170: extra coteries cost 1 dot / 3 XP).
ALTER TABLE chronicle_settings ADD COLUMN coterie_multi_allowed INTEGER NOT NULL DEFAULT 0;
