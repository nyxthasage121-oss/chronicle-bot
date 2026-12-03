-- Operations: unhandled errors staff can see, and "last seen" markers for the bot and background jobs.
CREATE TABLE IF NOT EXISTS app_errors (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    dedupe_key   TEXT NOT NULL,
    kind         TEXT NOT NULL,
    message      TEXT,
    trace        TEXT,
    path         TEXT,
    method       TEXT,
    count        INTEGER NOT NULL DEFAULT 1,
    first_seen   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    last_seen    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    resolved_at  TEXT,
    resolved_by  TEXT
);
CREATE INDEX IF NOT EXISTS idx_app_errors_open ON app_errors(resolved_at, last_seen);
CREATE INDEX IF NOT EXISTS idx_app_errors_key ON app_errors(dedupe_key);
CREATE TABLE IF NOT EXISTS system_status (
    key        TEXT PRIMARY KEY,
    value      TEXT,
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);
