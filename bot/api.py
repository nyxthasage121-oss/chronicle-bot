"""The bot's only way to reach the site: a small token-guarded API. The bot never touches the database."""
import os

import httpx


def _base() -> str:
    return (os.getenv("WEB_BASE_URL") or "http://localhost:8000").rstrip("/")


def _headers() -> dict:
    return {"Authorization": f"Bearer {os.getenv('BOT_API_TOKEN', '')}"}


def enabled() -> bool:
    return bool(os.getenv("BOT_API_TOKEN"))


async def remember_channel(discord_id: int, channel_id: int, guild_id: int | None) -> None:
    async with httpx.AsyncClient(timeout=10) as c:
        await c.post(f"{_base()}/api/bot/channel", headers=_headers(),
                     json={"discord_id": str(discord_id), "channel_id": str(channel_id), "guild_id": str(guild_id) if guild_id else None})


async def pending() -> list[dict]:
    async with httpx.AsyncClient(timeout=10) as c:
        r = await c.get(f"{_base()}/api/bot/outbox", headers=_headers())
        r.raise_for_status()
        return r.json().get("items", [])


async def ack(outbox_id: int, ok: bool, error: str = "", drop_channel: bool = False) -> None:
    async with httpx.AsyncClient(timeout=10) as c:
        await c.post(f"{_base()}/api/bot/outbox/{outbox_id}/ack", headers=_headers(),
                     json={"ok": ok, "error": error, "drop_channel": drop_channel})
