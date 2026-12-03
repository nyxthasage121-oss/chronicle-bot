CREATE TABLE IF NOT EXISTS backup_runs (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    kind       TEXT NOT NULL,                 -- scheduled | manual | before-reset
    status     TEXT NOT NULL,                 -- ok | failed
    filename   TEXT,
    bytes      INTEGER,
    rows_total INTEGER,
    error      TEXT,
    offsite    TEXT,                          -- sent | failed | (empty = not configured)
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);
