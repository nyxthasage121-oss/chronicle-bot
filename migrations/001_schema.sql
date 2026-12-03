-- 001 chargen schema (extracted from Enoch's characters / settings / profile tables)
CREATE TABLE IF NOT EXISTS player_profiles (
    discord_id      TEXT PRIMARY KEY,
    username        TEXT NOT NULL,
    cubby_channel   TEXT,                           -- Discord channel ID for DMs
    created_at      TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at      TEXT NOT NULL DEFAULT (datetime('now'))
, staff_role TEXT, settings_admin INTEGER NOT NULL DEFAULT 0);

CREATE TABLE IF NOT EXISTS chronicle_settings (
    id                  INTEGER PRIMARY KEY CHECK (id = 1),
    server_start_date   TEXT    NOT NULL,          -- ISO-8601 date string
    xp_frequency        TEXT    NOT NULL DEFAULT 'weekly',  -- 'weekly' | 'biweekly'
    night_start_hour    INTEGER NOT NULL DEFAULT 18, -- local 24h hour dusk begins
    timeskip_interval   INTEGER NOT NULL DEFAULT 30, -- days between timeskips
    midnight_split      INTEGER NOT NULL DEFAULT 0,  -- 0|1 boolean
    updated_at          TEXT    NOT NULL DEFAULT (datetime('now'))
, require_sheet_on_create INTEGER NOT NULL DEFAULT 1, use_homebrew_rules        INTEGER NOT NULL DEFAULT 0, homebrew_starting_xp      INTEGER NOT NULL DEFAULT 75, homebrew_merit_budget     INTEGER NOT NULL DEFAULT 7, homebrew_advantage_budget INTEGER NOT NULL DEFAULT 2, revenants_enabled         INTEGER NOT NULL DEFAULT 0, revenant_families         TEXT    NOT NULL DEFAULT '[]', homebrew_background_budget INTEGER NOT NULL DEFAULT 5, homebrew_flaw_cap          INTEGER NOT NULL DEFAULT 2, active_ruleset       TEXT NOT NULL DEFAULT 'standard', homebrew_tier_budgets TEXT, unlocked_predator_types TEXT, auto_create_periods_enabled INTEGER NOT NULL DEFAULT 0, xp_cap_enabled INTEGER NOT NULL DEFAULT 1, xp_cap_amount INTEGER NOT NULL DEFAULT 350, max_chars_per_player INTEGER NOT NULL DEFAULT 2, rolls_per_timeskip INTEGER NOT NULL DEFAULT 8, in_memoriam_enabled INTEGER NOT NULL DEFAULT 0, creation_mode TEXT NOT NULL DEFAULT 'guided', project_mode TEXT NOT NULL DEFAULT 'nybn', coterie_max_members INTEGER NOT NULL DEFAULT 6, homebrew_launch_roll INTEGER NOT NULL DEFAULT 0, dice_roller_enabled INTEGER NOT NULL DEFAULT 1, resonance_mode TEXT NOT NULL DEFAULT 'standard', dice_channel_id TEXT, st_channel_id TEXT, staff_role_ids TEXT, announce_channel_id TEXT, backup_webhook_url TEXT, last_backup_at TEXT);

CREATE TABLE IF NOT EXISTS characters (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    discord_id      TEXT    NOT NULL REFERENCES player_profiles(discord_id),
    name            TEXT    NOT NULL,
    clan            TEXT    NOT NULL,               -- canonical clan slug e.g. 'tremere'
    predator_type   TEXT,
    concept         TEXT,
    sire            TEXT,
    covenant        TEXT,
    -- Sheet snapshot fields (stored as JSON for flexibility)
    sheet_json      TEXT    NOT NULL DEFAULT '{}',  -- full sheet snapshot
    -- XP tracking
    xp_total        INTEGER NOT NULL DEFAULT 0,     -- lifetime earned
    xp_spent        INTEGER NOT NULL DEFAULT 0,     -- lifetime spent
    xp_cap          INTEGER NOT NULL DEFAULT 350,   -- per MEMORY.md
    -- Status flags
    status          TEXT    NOT NULL DEFAULT 'active', -- 'active'|'retired'|'dead'|'pending'
    is_approved     INTEGER NOT NULL DEFAULT 0,     -- 0|1 boolean
    approved_by     TEXT,                           -- discord_id of approving staff
    approved_at     TEXT,
    retirement_eligible_at TEXT,                    -- ISO-8601, set when xp_total >= xp_cap
    -- Ingrained Discipline Flaw
    has_ingrained_flaw  INTEGER NOT NULL DEFAULT 0,
    ingrained_xp_used   INTEGER NOT NULL DEFAULT 0, -- max 15
    -- IC profile
    profile_image_url   TEXT,
    profile_blurb       TEXT,
    created_at      TEXT    NOT NULL DEFAULT (datetime('now')),
    updated_at      TEXT    NOT NULL DEFAULT (datetime('now'))
, rejection_reason TEXT, rejected_at TEXT, review_started_at TEXT, review_started_by TEXT, character_type   TEXT NOT NULL DEFAULT 'kindred', revenant_family  TEXT, ghoul_regnant    TEXT, is_draft           INTEGER NOT NULL DEFAULT 0, submission_notes   TEXT, character_tier        TEXT NOT NULL DEFAULT 'neonate', ancilla_mode          TEXT, im_generation         TEXT, im_discipline_spread  TEXT, in_memoriam           TEXT NOT NULL DEFAULT '{}', ambition       TEXT, desire         TEXT, profession     TEXT, true_age       INTEGER, apparent_age   INTEGER, pronouns       TEXT, backstory      TEXT, st_notes TEXT, profile_locked       INTEGER NOT NULL DEFAULT 0, ingrained_discipline TEXT, post_wizard INTEGER NOT NULL DEFAULT 0, creation_xp INTEGER NOT NULL DEFAULT 0, directory_hidden INTEGER NOT NULL DEFAULT 0);

CREATE TABLE IF NOT EXISTS chronicle_restrictions (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    component_type  TEXT NOT NULL,
    component_id    TEXT NOT NULL,
    mode            TEXT NOT NULL CHECK (mode IN ('banned', 'unlocked')),
    reason          TEXT,
    updated_by      TEXT,
    updated_at      TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE(component_type, component_id, mode)
);

CREATE TABLE IF NOT EXISTS audit_log (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    actor_id        TEXT    NOT NULL,   -- staff discord_id
    action          TEXT    NOT NULL,   -- e.g. 'approve_claim', 'reject_spend'
    target_type     TEXT    NOT NULL,   -- 'character'|'claim'|'spend'|'criteria'|'period'
    target_id       INTEGER,
    before_json     TEXT,               -- state before change
    after_json      TEXT,               -- state after change
    created_at      TEXT    NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS dev_members (
    discord_id TEXT PRIMARY KEY,
    label      TEXT,
    invited_by TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

INSERT OR IGNORE INTO chronicle_settings (id, server_start_date) VALUES (1, strftime('%Y-%m-%d','now'));

UPDATE chronicle_settings
SET revenant_families = json('[
  {
    "name": "Zantosa",
    "parent_clan": "Tzimisce",
    "disciplines": ["Auspex", "Presence", "Protean"],
    "bane": "Zantosa exemplify the old saying that art in the blood takes strange forms. They desire beauty so intensely that they suffer in its absence. While the character finds itself in less than beautiful surroundings, lose dice equal to Bane Severity from any Discipline dice pool.",
    "compulsion": "Obsession — enraptured by beauty, the Zantosa becomes temporarily obsessed with a singular gorgeous thing. Any actions not focused on it take a two-dice penalty until the scene ends or perception of the beloved object is lost."
  },
  {
    "name": "Bratovich",
    "parent_clan": "Tzimisce",
    "disciplines": ["Animalism", "Potence", "Protean"],
    "bane": "The Blood of the Bratovich simmers with barely contained rage. Subtract dice equal to Bane Severity from any roll to resist fury frenzy (cannot reduce pool below one die).",
    "compulsion": "Rebellion — the Bratovich takes a stand against the status quo. Two-dice penalty to all rolls until they go against orders or expectations, by force if necessary."
  },
  {
    "name": "Kairouan Brotherhood",
    "parent_clan": "Banu Haqim",
    "disciplines": ["Auspex", "Celerity", "Obfuscate"],
    "bane": "Their Blood has recoiled and aborted Blood Bond connections. They cannot be ghouled with a single dose of Vitae, binding requires additional drinks equal to Bane Severity.",
    "compulsion": "Perfectionism — anything less than exceptional performance instills failure. Two-dice penalty on all dice pools until a critical win on a Skill roll, or the scene ends (penalty reduces on repeated actions)."
  },
  {
    "name": "Ducheski",
    "parent_clan": "Tremere",
    "disciplines": ["Auspex", "Dominate", "Blood Sorcery"],
    "bane": "When a Ducheski uses a Discipline power, mortals nearby are spooked. Social interactions with them (apart from intimidation) suffer a dice penalty equal to Bane Severity. Vampires recognize the Ducheski as Supernatural without penalty.",
    "compulsion": "Delusion — extrasensory gifts run wild. Two-dice penalty to Dexterity, Manipulation, Composure, and Wits rolls as well as resisting terror frenzy, for one scene."
  },
  {
    "name": "D''habi",
    "parent_clan": "Nosferatu",
    "disciplines": ["Animalism", "Dominate", "Oblivion"],
    "bane": "Swarms of vermin follow the D''habi. Their havens are always infested, causing a penalty of two plus Bane Severity to concentration-requiring activities (anyone) and social tests at Storyteller discretion. In any enclosed location they occupy, the infestation imposes a Bane Severity penalty.",
    "compulsion": "Cryptophilia — the D''habi becomes consumed with a hunger for secrets. Two-dice penalty to actions not spent learning a secret, until they learn one big enough to matter."
  },
  {
    "name": "Rafastio",
    "parent_clan": "Hecata",
    "disciplines": ["Auspex", "Animalism", "Blood Sorcery"],
    "bane": "If they slumber in the same place more than once in seven nights, roll dice equal to Bane Severity. They take Aggravated damage equal to the number of 10s rolled. Resting places must be at least a mile apart. Rafastio cannot take the No Haven Flaw at character creation.",
    "compulsion": "Tempting Fate — the Rafastio is driven to court danger. Two-dice penalty to any solution that isn''t the most daring or dangerous, until the problem is solved or further attempts become impossible."
  },
  {
    "name": "Grimaldi",
    "parent_clan": "Lasombra",
    "disciplines": ["Celerity", "Dominate", "Fortitude"],
    "bane": "A Grimaldi suffers a Discipline dice pool penalty equal to Bane Severity when using powers on a vampire. They must spend Willpower equal to Bane Severity to directly attack a vampire.",
    "compulsion": "Arrogance — the Revenant stops at nothing to assume command. Two-dice penalty to actions not directly associated with leadership, until an order has been obeyed (not via Dominate)."
  },
  {
    "name": "Obertus",
    "parent_clan": "Tzimisce",
    "disciplines": ["Auspex", "Obfuscate", "Protean"],
    "bane": "All Obertus are cursed with at least one mental derangement. When suffering a Bestial Failure or Compulsion, take a penalty equal to Bane Severity to one category of dice pools (Physical, Social, or Mental) for the entire scene, in addition to any Compulsion penalties.",
    "compulsion": "Delusion — extrasensory gifts run wild. Two-dice penalty to Dexterity, Manipulation, Composure, and Wits rolls as well as resisting terror frenzy, for one scene."
  },
  {
    "name": "Marijava",
    "parent_clan": "Toreador",
    "disciplines": ["Celerity", "Presence", "Animalism"],
    "bane": "Marijava tend toward the inhuman. When making a Remorse roll, deduct dice equal to Bane Severity (cannot reduce pool below one die).",
    "compulsion": "Ruthlessness — the Marijava feels setbacks profoundly and escalates to ruthless methods. Next time they fail any action, take a two-dice penalty to all rolls until they succeed at the same action, or the scene ends. Future attempts at the triggering action are also affected."
  }
]')
WHERE id = 1
  AND (revenant_families IS NULL
       OR TRIM(revenant_families) = ''
       OR revenant_families = '[]');
