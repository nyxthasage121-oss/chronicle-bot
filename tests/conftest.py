import os
import tempfile

_db = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
os.environ["DATABASE_URL"] = _db.name
os.environ["CHARGEN_DEV_LOGIN"] = "1"
os.environ["CHARGEN_ALLOW_RESET"] = "1"
os.environ["CHARGEN_OWNER_IDS"] = "444444444444444444"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from chargen.main import app  # noqa: E402


@pytest.fixture(scope="session")
def client_factory():
    with TestClient(app):          # runs lifespan → migrations
        pass
    # Tests share one DB and two dev players; lift the per-player cap (it has its own test).
    from chargen.db import get_db, upsert_settings
    with get_db() as conn:
        upsert_settings(conn, max_chars_per_player=0)

    def make(who: str | None = None) -> TestClient:
        c = TestClient(app)
        if who:
            c.get(f"/_dev/as/{who}")
        return c
    return make


def csrf(client: TestClient) -> str:
    """The session CSRF token, read from a rendered page's meta tag."""
    import re
    html = client.get("/characters").text
    return re.search(r'name="csrf-token" content="([^"]+)"', html).group(1)


@pytest.fixture(autouse=True)
def _clean_up_after_each_test(client_factory):
    """Tests share one database. Remove whatever a test added (rows with a newer id), and put the small
    configuration tables (settings, roles, profiles…) back as they were, so one test can't break the next."""
    from chargen.db import get_db
    marks, snaps = {}, {}
    with get_db() as conn:
        for t in [r["name"] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' AND name!='_migrations'")]:
            cols = conn.execute(f"PRAGMA table_info({t})").fetchall()
            pks = [c for c in cols if c["pk"]]
            if t != "chronicle_settings" and len(pks) == 1 and pks[0]["name"] == "id" and "INT" in (pks[0]["type"] or "").upper():
                marks[t] = conn.execute(f"SELECT COALESCE(MAX(id),0) AS m FROM {t}").fetchone()["m"]
            else:
                snaps[t] = [dict(r) for r in conn.execute(f"SELECT * FROM {t}")]
    yield
    with get_db() as conn:
        for t, m in marks.items():
            conn.execute(f"DELETE FROM {t} WHERE id>?", (m,))
        for t, rows in snaps.items():
            conn.execute(f"DELETE FROM {t}")
            for r in rows:
                names = list(r)
                conn.execute(f"INSERT INTO {t} ({','.join(names)}) VALUES ({','.join('?' * len(names))})", [r[n] for n in names])
