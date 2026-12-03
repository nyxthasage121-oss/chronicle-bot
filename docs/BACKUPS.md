# Backups

**What is backed up:** every table — characters, sheets, XP, coteries, boons, companions, settings, audit log, profile pictures.

**When:** automatically every 24 hours (`BACKUP_EVERY_HOURS`), whenever staff press *Back up now* on `/dev/backups`, and just before a dev "reset". Each file is read back and checked before it counts. The newest 14 are kept (`BACKUP_KEEP`). Files go in `BACKUP_DIR` (default `./backups`).

**Where to look:** the staff dashboard shows a red notice if there's no good backup in the last 36 hours or the latest one failed; `/dev/backups` lists every run.

**Off-site copy:** set `BACKUP_WEBHOOK_URL` to a private Discord channel webhook and each backup is also posted there. Backups contain every player's characters — keep that channel private. If your host has no persistent disk, the local folder disappears on redeploy: use the webhook or download from `/dev/backups` (owner only) regularly. Turso also keeps its own point-in-time history; check your plan.

**Restore** (do this on the server, with the app stopped if you can):

```bash
python -m chargen.backup verify path/to/chargen-….json.gz     # prints OK
python -m chargen.backup restore path/to/chargen-….json.gz --yes
```

Restore takes a fresh backup of what's there first, then replaces every table with the file's rows. The backup history itself is not rolled back. Test a restore on a copy (`DATABASE_URL=copy.db`) before you ever need one — `tests/test_backup.py` does a full backup → wipe → restore → compare on every run.
