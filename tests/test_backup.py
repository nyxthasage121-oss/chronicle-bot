import gzip
import json

import pytest

from chargen import backup
from chargen.db import create_character, get_db, upsert_player
from tests.conftest import csrf


@pytest.fixture()
def bdir(tmp_path, monkeypatch, client_factory):
    monkeypatch.setenv("BACKUP_DIR", str(tmp_path))
    return tmp_path


def _make_data():
    with get_db() as conn:
        upsert_player(conn, "555", "backup-test")
        ch = create_character(conn, discord_id="555", name="Backed Up", clan="brujah", sheet_json={"humanity": 7, "merits": [{"name": "Résumé ✓", "dots": 2}]})
        conn.execute("INSERT OR REPLACE INTO character_images (character_id, content_type, data) VALUES (?,?,?)", (ch["id"], "image/png", b"\x89PNG\r\n\x1a\n\x00\xff"))
    return ch["id"]


def test_backup_roundtrip_restores_everything(bdir):
    cid = _make_data()
    res = backup.run("manual")
    assert res["status"] == "ok", res
    path = bdir / res["filename"]
    assert backup.verify(backup.read(path)) == []
    with get_db() as conn:
        before = {t: conn.execute(f'SELECT COUNT(*) n FROM "{t}"').fetchone()["n"] for t in backup._tables(conn) if t not in backup.SKIP_ON_RESTORE}
        conn.execute("DELETE FROM characters WHERE id=?", (cid,))
        conn.execute("DELETE FROM character_images")
    with get_db() as conn:
        backup.restore(conn, backup.read(path))
    with get_db() as conn:
        after = {t: conn.execute(f'SELECT COUNT(*) n FROM "{t}"').fetchone()["n"] for t in before}
        row = conn.execute("SELECT name, sheet_json FROM characters WHERE id=?", (cid,)).fetchone()
        img = conn.execute("SELECT data FROM character_images WHERE character_id=?", (cid,)).fetchone()
    assert after == before
    assert row["name"] == "Backed Up" and "Résumé ✓" in row["sheet_json"]
    assert bytes(img["data"]) == b"\x89PNG\r\n\x1a\n\x00\xff"


def test_a_damaged_backup_is_refused(bdir):
    _make_data()
    res = backup.run("manual")
    data = backup.read(bdir / res["filename"])
    data["tables"]["characters"] = data["tables"]["characters"][:-1]
    assert backup.verify(data)
    with get_db() as conn, pytest.raises(ValueError, match="incomplete"):
        backup.restore(conn, data)


def test_failure_is_recorded_and_flagged(bdir, monkeypatch):
    monkeypatch.setattr(backup, "dump", lambda conn: (_ for _ in ()).throw(RuntimeError("disk on fire")))
    res = backup.run("scheduled")
    assert res["status"] == "failed"
    h = backup.health()
    assert not h["ok"] and "disk on fire" in h["text"]


def test_retention_keeps_only_the_newest(bdir):
    for i in range(4):
        (bdir / f"chargen-2020010{i}-000000-manual.json.gz").write_bytes(b"x")
    backup._prune(2)
    assert len(list(bdir.glob("chargen-*.json.gz"))) == 2


def test_backup_pages_and_download_are_protected(client_factory, bdir):
    _make_data()
    backup.run("manual")
    name = sorted(f.name for f in bdir.glob("chargen-*.json.gz"))[-1]
    assert client_factory("player").get("/dev/backups", follow_redirects=False).status_code in (302, 303, 307, 403)
    assert client_factory("player").get(f"/dev/backups/{name}", follow_redirects=False).status_code in (302, 303, 307, 403)
    dev = client_factory("dev")
    assert dev.get("/dev/backups").status_code == 200
    assert dev.get("/dev/backups/../../etc/passwd").status_code == 404
    assert client_factory("staff").get("/staff").status_code == 200
