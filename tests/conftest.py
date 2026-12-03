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
