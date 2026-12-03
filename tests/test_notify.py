import pytest

from chargen import boons as bn
from chargen import notify
from chargen.db import approve_character, get_db, reject_character
from tests.conftest import csrf
from tests.test_xp import conn, make_char  # noqa: F401


def outbox(conn):
    return [dict(r) for r in conn.execute("SELECT * FROM bot_outbox ORDER BY id")]


def test_nothing_is_queued_without_a_channel_or_when_off(conn):
    conn.execute("DELETE FROM bot_outbox"); conn.execute("DELETE FROM player_channels")
    ch = make_char(conn, approved=0)
    approve_character(conn, ch["id"], "staff")
    assert outbox(conn) == []                                   # no channel on file and DMs are off
    notify.set_channel(conn, "u1", "777")
    approve_character(conn, ch["id"], "staff")
    row = outbox(conn)[0]
    assert row["channel_id"] == "777" and "approved" in row["title"] and row["path"] == f"/characters/{ch['id']}"
    conn.execute("UPDATE chronicle_settings SET notify_enabled=0")
    n = len(outbox(conn)); approve_character(conn, ch["id"], "staff")
    assert len(outbox(conn)) == n
    conn.execute("UPDATE chronicle_settings SET notify_enabled=1")


def test_dm_only_when_staff_allow_it(conn):
    conn.execute("DELETE FROM bot_outbox"); conn.execute("DELETE FROM player_channels")
    ch = make_char(conn, approved=0)
    reject_character(conn, ch["id"], "staff", "Fix your Skills")
    assert outbox(conn) == []
    conn.execute("UPDATE chronicle_settings SET notify_dm=1")
    reject_character(conn, ch["id"], "staff", "Fix your Skills")
    row = outbox(conn)[0]
    assert row["channel_id"] is None and "Fix your Skills" in row["body"]
    conn.execute("UPDATE chronicle_settings SET notify_dm=0")


def test_boon_proposal_pings_the_other_player(conn):
    conn.execute("DELETE FROM bot_outbox"); conn.execute("DELETE FROM player_channels")
    from chargen.db import upsert_player, create_character, update_character
    upsert_player(conn, "u2", "two")
    other = create_character(conn, discord_id="u2", name="Other", clan="brujah")
    update_character(conn, other["id"], is_approved=1, status="active")
    notify.set_channel(conn, "u2", "888")
    mine = make_char(conn)
    bn.propose(conn, "u1", "creditor", mine["id"], None, {"character_id": other["id"]}, "minor", "ancilla", "Covered for me at Elysium")
    row = outbox(conn)[-1]
    assert row["discord_id"] == "u2" and row["channel_id"] == "888" and "boon" in row["title"].lower()


def test_bot_api_needs_the_token(client_factory, monkeypatch):
    c = client_factory()
    monkeypatch.delenv("BOT_API_TOKEN", raising=False)
    assert c.get("/api/bot/outbox").status_code == 404
    monkeypatch.setenv("BOT_API_TOKEN", "s3cret")
    assert c.get("/api/bot/outbox").status_code == 404
    assert c.get("/api/bot/outbox", headers={"Authorization": "Bearer nope"}).status_code == 404
    h = {"Authorization": "Bearer s3cret"}
    assert c.post("/api/bot/channel", json={"discord_id": "123", "channel_id": "456"}, headers=h).status_code == 200
    assert c.post("/api/bot/channel", json={"discord_id": "x", "channel_id": "456"}, headers=h).status_code == 400
    with get_db() as conn:
        assert conn.execute("SELECT channel_id FROM player_channels WHERE discord_id='123'").fetchone()["channel_id"] == "456"
        oid = notify.send(conn, "123", "Hello", "world", "/characters")
    items = c.get("/api/bot/outbox", headers=h).json()["items"]
    assert any(i["id"] == oid and i["channel_id"] == "456" for i in items)
    c.post(f"/api/bot/outbox/{oid}/ack", json={"ok": False, "error": "Missing Access", "drop_channel": True}, headers=h)
    with get_db() as conn:
        assert conn.execute("SELECT status FROM bot_outbox WHERE id=?", (oid,)).fetchone()["status"] == "failed"
        assert conn.execute("SELECT 1 FROM player_channels WHERE discord_id='123'").fetchone() is None     # closed ticket forgotten


def test_bot_delivers_and_reports(monkeypatch):
    import asyncio
    import discord
    from bot import main as botmain

    acks = []

    async def fake_ack(i, ok, error="", drop_channel=False):
        acks.append((i, ok, error, drop_channel))
    monkeypatch.setattr(botmain.api, "ack", fake_ack)
    monkeypatch.setenv("WEB_BASE_URL", "https://site.example")

    class Chan:
        def __init__(self, exc=None):
            self.sent, self.exc = [], exc

        async def send(self, **k):
            if self.exc:
                raise self.exc
            self.sent.append(k)

    class Client:
        def __init__(self, ch):
            self.ch = ch

        def get_channel(self, _):
            return self.ch

    item = {"id": 5, "discord_id": "42", "channel_id": "9", "title": "✅ Approved", "body": "yes", "path": "/characters/1"}
    ch = Chan()
    asyncio.run(botmain.deliver(Client(ch), item))
    assert ch.sent[0]["content"] == "<@42>" and ch.sent[0]["embed"].url == "https://site.example/characters/1" and acks == [(5, True, "", False)]
    resp = type("R", (), {"status": 404, "reason": "x"})()
    asyncio.run(botmain.deliver(Client(Chan(discord.NotFound(resp, "gone"))), {**item, "id": 6}))
    assert acks[-1] == (6, False, "channel gone", True)
