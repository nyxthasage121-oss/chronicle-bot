# Operations

## Is it running?
- **`/health`** answers `ok` only when the database is reachable and every migration has run (otherwise 503). Point an uptime monitor at it.
- **Admin → System Status** shows the database, last good backup, when the bot last checked in and how many notifications are waiting, when the background jobs last ran, and open errors.
- **Checks → Errors** lists unhandled errors (one row per kind, with a count and the traceback). Mark them fixed when dealt with.
- Set **`ERROR_WEBHOOK_URL`** to a Discord webhook to get a message when the same error repeats (every `ERROR_ALERT_EVERY` times, default 3). One-off blips stay quiet.
- If the database can't be reached (for example Turso is down) people see a "Back in a moment" page (503, retry in 30 seconds) and the bot gets a 503 it can retry. That is not logged as a bug.

## Before a release
1. CI is green (`.github/workflows/ci.yml`: compile check, undefined names, full tests).
2. `python -m pytest -q tests` passes locally.
3. A fresh backup exists (Dev site → Backups) and **Admin → System Status** shows backups green.
4. New migrations are numbered after the last one (`migrations/NNN_*.sql`). They run on start; never edit one that has shipped.
5. Any new setting that needs an environment variable is in `.env.example`.

## After a release
1. `/health` returns `ok`.
2. System Status: everything green; the bot checks in within a minute or two.
3. Open one page of each kind as a player and as staff (the nav changes by role).
4. Check Errors after an hour of use.

## Time zone
`CHRONICLE_TZ` (default `America/New_York`) sets when a night ends for claim reminders and background-job dates.

## Things that look scary but aren't
- A red "Background jobs" row right after a restart: they first run about 90 seconds after start-up, then every 30 minutes.
- A failed notification: the bot may lack permission in that channel. The row stays in the outbox with the error.
