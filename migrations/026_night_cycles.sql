-- Night cycles: a schedule that opens each play period automatically.
CREATE TABLE IF NOT EXISTS period_schedules (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    name          TEXT NOT NULL,
    label_pattern TEXT NOT NULL DEFAULT 'Night {n}',     -- {n} counter, {date} opening date
    cadence_days  INTEGER NOT NULL DEFAULT 14,
    anchor_date   TEXT NOT NULL,                         -- YYYY-MM-DD of the first night
    open_days     INTEGER NOT NULL DEFAULT 14,           -- how long each period stays open
    enabled       INTEGER NOT NULL DEFAULT 1,
    created_by    TEXT,
    created_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);
ALTER TABLE play_periods ADD COLUMN schedule_id INTEGER;
ALTER TABLE play_periods ADD COLUMN seq INTEGER;
CREATE UNIQUE INDEX IF NOT EXISTS idx_period_sched_seq ON play_periods(schedule_id, seq) WHERE schedule_id IS NOT NULL;
