"""Backups: a full, verified copy of every table, kept on disk (and optionally sent off-site), plus a tested restore.

    python -m chargen.backup now                 # take a backup
    python -m chargen.backup verify FILE         # check a file is complete
    python -m chargen.backup restore FILE --yes  # put it back (replaces what's there)

A backup is a gzipped JSON file with every table's rows. It holds everyone's characters, so treat it as private."""
from __future__ import annotations

import base64
import gzip
import json
import logging
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from .db import get_db, run_migrations

log = logging.getLogger(__name__)
FORMAT = 1
SKIP_ON_RESTORE = {"_migrations", "backup_runs"}      # bookkeeping, not data


def backup_dir() -> Path:
    p = Path(os.getenv("BACKUP_DIR") or "backups")
    p.mkdir(parents=True, exist_ok=True)
    return p


def _tables(conn) -> list[str]:
    return [r["name"] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]


def _enc(v):
    return {"$b64": base64.b64encode(bytes(v)).decode()} if isinstance(v, (bytes, bytearray, memoryview)) else v


def _dec(v):
    return base64.b64decode(v["$b64"]) if isinstance(v, dict) and "$b64" in v else v


def dump(conn) -> dict:
    tables = {}
    for t in _tables(conn):
        tables[t] = [{k: _enc(v) for k, v in dict(r).items()} for r in conn.execute(f'SELECT * FROM "{t}"')]
    return {"format": FORMAT, "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "counts": {t: len(r) for t, r in tables.items()}, "tables": tables}


def verify(data: dict) -> list[str]:
    """Problems with a backup (an empty list means it's complete and readable)."""
    errs = []
    if data.get("format") != FORMAT:
        errs.append("Unknown backup format.")
    for t, n in (data.get("counts") or {}).items():
        have = len((data.get("tables") or {}).get(t) or [])
        if have != n:
            errs.append(f"{t}: expected {n} rows, found {have}.")
    if not (data.get("tables") or {}).get("characters") and "characters" not in (data.get("tables") or {}):
        errs.append("No characters table in this file.")
    return errs


def read(path: Path) -> dict:
    with gzip.open(path, "rt", encoding="utf-8") as f:
        return json.load(f)


def _stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-%f")


def _log(conn, **k):
    conn.execute("INSERT INTO backup_runs (kind, status, filename, bytes, rows_total, error, offsite) VALUES (?,?,?,?,?,?,?)",
                 (k.get("kind"), k.get("status"), k.get("filename"), k.get("bytes"), k.get("rows_total"), k.get("error"), k.get("offsite")))


def run(kind: str = "manual", keep: int | None = None) -> dict:
    """Take, check and record a backup. Never raises: a failure is recorded so staff can see it."""
    keep = keep or int(os.getenv("BACKUP_KEEP") or 14)
    try:
        with get_db() as conn:
            data = dump(conn)
        path = backup_dir() / f"chargen-{_stamp()}-{kind}.json.gz"
        tmp = path.with_suffix(".tmp")
        with gzip.open(tmp, "wt", encoding="utf-8") as f:
            json.dump(data, f, separators=(",", ":"))
        problems = verify(read(tmp))                       # read it back before trusting it
        if problems:
            tmp.unlink(missing_ok=True)
            raise RuntimeError("; ".join(problems))
        tmp.replace(path)
        offsite = _send_offsite(path)
        _prune(keep)
        res = {"kind": kind, "status": "ok", "filename": path.name, "bytes": path.stat().st_size,
               "rows_total": sum(data["counts"].values()), "offsite": offsite}
    except Exception as exc:                               # noqa: BLE001
        log.exception("Backup failed")
        res = {"kind": kind, "status": "failed", "error": str(exc)[:500]}
    try:
        with get_db() as conn:
            _log(conn, **res)
    except Exception:                                      # noqa: BLE001
        log.exception("Could not record the backup result")
    return res


def _prune(keep: int) -> None:
    files = sorted(backup_dir().glob("chargen-*.json.gz"))
    for old in files[:-keep] if keep > 0 else []:
        old.unlink(missing_ok=True)


def _send_offsite(path: Path) -> str:
    url = os.getenv("BACKUP_WEBHOOK_URL")
    if not url:
        return ""
    try:
        import httpx
        with path.open("rb") as f:
            r = httpx.post(url, files={"file": (path.name, f, "application/gzip")}, data={"content": "Chronicle backup"}, timeout=60)
        return "sent" if r.status_code < 300 else "failed"
    except Exception:                                      # noqa: BLE001
        return "failed"


def history(limit: int = 15) -> list[dict]:
    with get_db() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM backup_runs ORDER BY id DESC LIMIT ?", (limit,))]


def health(max_age_hours: int = 36) -> dict:
    """{'ok': bool, 'text': str} — whether a good backup exists and is recent."""
    with get_db() as conn:
        last = conn.execute("SELECT * FROM backup_runs WHERE status='ok' ORDER BY id DESC LIMIT 1").fetchone()
        bad = conn.execute("SELECT * FROM backup_runs ORDER BY id DESC LIMIT 1").fetchone()
    if not last:
        return {"ok": False, "text": "No backup has ever succeeded."}
    when = datetime.fromisoformat(last["created_at"].replace("Z", "+00:00"))
    age = (datetime.now(timezone.utc) - when).total_seconds() / 3600
    if bad and bad["status"] == "failed":
        return {"ok": False, "text": f"The latest backup failed: {bad['error']}"}
    if age > max_age_hours:
        return {"ok": False, "text": f"The last good backup is {int(age)} hours old."}
    return {"ok": True, "text": f"Last good backup {int(age)} hours ago ({last['filename']})."}


def restore(conn, data: dict) -> dict:
    """Replace every table in the backup with the backup's rows. Runs inside the caller's transaction."""
    problems = verify(data)
    if problems:
        raise ValueError("This backup is incomplete: " + "; ".join(problems))
    have = set(_tables(conn))
    restored = {}
    for t, rows in data["tables"].items():
        if t in SKIP_ON_RESTORE or t not in have:
            continue
        cols = {r["name"] for r in conn.execute(f'PRAGMA table_info("{t}")')}
        conn.execute(f'DELETE FROM "{t}"')
        for row in rows:
            row = {k: _dec(v) for k, v in row.items() if k in cols}
            if row:
                conn.execute(f'INSERT INTO "{t}" ({",".join(chr(34) + k + chr(34) for k in row)}) VALUES ({",".join("?" * len(row))})', list(row.values()))
        restored[t] = len(rows)
    return restored


def _cli(argv: list[str]) -> int:
    cmd = argv[0] if argv else ""
    if cmd == "now":
        run_migrations()
        res = run("manual")
        print(res)
        return 0 if res["status"] == "ok" else 1
    if cmd == "verify" and len(argv) > 1:
        problems = verify(read(Path(argv[1])))
        print("OK" if not problems else "\n".join(problems))
        return 1 if problems else 0
    if cmd == "restore" and len(argv) > 2 and argv[2] == "--yes":
        data = read(Path(argv[1]))
        run_migrations()
        run("before-restore")                               # keep what's there now, just in case
        with get_db() as conn:
            print(restore(conn, data))
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    raise SystemExit(_cli(sys.argv[1:]))
