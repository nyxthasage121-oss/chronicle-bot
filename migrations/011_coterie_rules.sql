-- Coterie rule toggles. Defaults follow the V5 Corebook / Players Guide; staff can loosen them.
ALTER TABLE chronicle_settings ADD COLUMN coterie_free_dots_per_member INTEGER NOT NULL DEFAULT 1;  -- Corebook p.195: one free dot per player character
ALTER TABLE chronicle_settings ADD COLUMN coterie_small_group_bonus     INTEGER NOT NULL DEFAULT 0;  -- ST option: groups of 3 or fewer get 2 per character
ALTER TABLE chronicle_settings ADD COLUMN coterie_bonus_pool            INTEGER NOT NULL DEFAULT 0;  -- "Strong coteries" optional rule: +2 or +3 dots
ALTER TABLE chronicle_settings ADD COLUMN coterie_flaw_cap              INTEGER NOT NULL DEFAULT 0;  -- 0 = the books set no limit
ALTER TABLE chronicle_settings ADD COLUMN coterie_domain_creation_cap   INTEGER NOT NULL DEFAULT 5;  -- Domain traits max 5 (Corebook); some chronicles use 3
ALTER TABLE chronicle_settings ADD COLUMN coterie_personal_dots_cap     INTEGER NOT NULL DEFAULT 0;  -- own Advantage dots a member may add to the pool (0 = off)
ALTER TABLE chronicle_settings ADD COLUMN coterie_donation_cap          INTEGER NOT NULL DEFAULT 1;  -- Background dots one member may donate later (0 = no limit)
ALTER TABLE coterie_members ADD COLUMN agreed INTEGER NOT NULL DEFAULT 0;                           -- "every player must agree" before sign-off
