-- "This looks wrong": any signed-in player or staff member can flag a rules problem; staff resolve it.
CREATE TABLE IF NOT EXISTS rules_reports (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    reported_by  TEXT NOT NULL,
    page         TEXT,
    book_ref     TEXT,
    body         TEXT NOT NULL,
    status       TEXT NOT NULL DEFAULT 'open',      -- open | fixed | not-a-bug
    resolved_by  TEXT,
    resolution   TEXT,
    created_at   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    resolved_at  TEXT
);
