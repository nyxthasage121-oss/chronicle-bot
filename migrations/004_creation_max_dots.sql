-- Highest dot rating a player may take in any trait at character creation
-- (staff-adjustable; 4 means nothing at 5 dots out of chargen).
ALTER TABLE chronicle_settings ADD COLUMN creation_max_dots INTEGER NOT NULL DEFAULT 4;
