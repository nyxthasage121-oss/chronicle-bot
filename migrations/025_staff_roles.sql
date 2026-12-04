-- Staff roles and which permissions each role holds. Admins can edit both from the Staff Access page.
CREATE TABLE IF NOT EXISTS staff_roles (
    discord_id TEXT PRIMARY KEY,
    role       TEXT NOT NULL CHECK (role IN ('helper','staff','admin')),
    label      TEXT,
    added_by   TEXT,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);
CREATE TABLE IF NOT EXISTS role_permissions (
    role       TEXT NOT NULL,
    permission TEXT NOT NULL,
    PRIMARY KEY (role, permission)
);
INSERT OR IGNORE INTO role_permissions (role, permission) VALUES
 ('helper','approve_xp'),('helper','rules_reports'),
 ('staff','review_characters'),('staff','approve_xp'),('staff','adjust_xp'),('staff','xp_setup'),
 ('staff','manage_coteries'),('staff','manage_boons'),('staff','manage_companions'),('staff','manage_transitions'),
 ('staff','predator_delay'),('staff','character_status'),('staff','staff_notes'),('staff','view_audit'),
 ('staff','rules_reports'),('staff','view_as'),('staff','export_data');
