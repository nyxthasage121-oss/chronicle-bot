"""The few things the Discord bot may ask the site: remember a player's channel, fetch and confirm notifications.
Guarded by a shared secret (BOT_API_TOKEN); with no token set the whole API is off."""
import hmac
import os

from fastapi import APIRouter, Depends, HTTPException, Request

from .. import notify
from ..db import get_db

router = APIRouter(prefix="/api/bot", tags=["bot"])


def bot_only(request: Request) -> None:
    token = os.getenv("BOT_API_TOKEN") or ""
    given = (request.headers.get("authorization") or "").removeprefix("Bearer ").strip()
    if not token or not hmac.compare_digest(token.encode(), given.encode()):
        raise HTTPException(status_code=404)


@router.post("/channel")
async def set_channel(request: Request, _: None = Depends(bot_only)):
    body = await request.json()
    did, ch = str(body.get("discord_id") or ""), str(body.get("channel_id") or "")
    if not did.isdigit() or not ch.isdigit():
        raise HTTPException(status_code=400)
    with get_db() as conn:
        notify.set_channel(conn, did, ch, body.get("guild_id"))
    return {"ok": True}


@router.get("/outbox")
async def outbox(_: None = Depends(bot_only)):
    from .. import system
    with get_db() as conn:
        system.mark(conn, "bot_seen")      # the bot asks for its messages regularly: that is its heartbeat
        return {"items": notify.pending(conn)}


@router.post("/outbox/{outbox_id}/ack")
async def ack(outbox_id: int, request: Request, _: None = Depends(bot_only)):
    body = await request.json()
    with get_db() as conn:
        notify.ack(conn, outbox_id, bool(body.get("ok")), str(body.get("error") or "")[:300], bool(body.get("drop_channel")))
    return {"ok": True}
