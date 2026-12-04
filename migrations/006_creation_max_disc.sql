-- Highest Discipline rating at creation, separate from the cap on everything else.
ALTER TABLE chronicle_settings ADD COLUMN creation_max_disc INTEGER NOT NULL DEFAULT 4;
