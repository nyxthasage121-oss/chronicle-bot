"""auth.py — Discord OAuth + the three access tiers (player / staff / dev).

Access is resolved at login and refreshed from the DB on every request that
needs it (dev membership), so removing someone from the dev site takes effect
immediately instead of at their next login."""
import logging
import secrets
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from ..config import settings
from ..db import get_db, is_dev_member, upsert_player

log = logging.getLogger(__name__)
router = APIRouter(prefix="/auth", tags=["auth"])

_API, _CDN = "https://discord.com/api/v10", "https://cdn.discordapp.com"


def _flash(request: Request, message: str, kind: str = "info") -> None:
    request.session.setdefault("flash", []).append({"message": message, "kind": kind})


def _avatar_url(user_id: str, avatar_hash: str | None) -> str:
    if avatar_hash:
        ext = "gif" if avatar_hash.startswith("a_") else "webp"
        return f"{_CDN}/avatars/{user_id}/{avatar_hash}.{ext}?size=128"
    return f"{_CDN}/embed/avatars/{(int(user_id) >> 22) % 6}.png"


async def _get(path: str, token: str):
    try:
        async with httpx.AsyncClient(timeout=10) as c:
            r = await c.get(f"{_API}{path}", headers={"Authorization": f"Bearer {token}"})
        return r
    except httpx.HTTPError as exc:
        log.error("Discord request failed: %s", exc)
        return None


def resolve_access(user_id: str, member_roles: set[int] | None = None) -> dict:
    """Return {is_owner, is_dev, is_staff} for a Discord user id."""
    uid = str(user_id)
    is_owner = uid in settings.OWNER_IDS
    with get_db() as conn:
        is_dev = is_owner or is_dev_member(conn, uid)
    staff_base = uid in settings.STAFF_IDS or bool(
        member_roles and member_roles & settings.STAFF_ROLE_IDS)
    return {"is_owner": is_owner, "is_dev": is_dev, "staff_base": staff_base,
            "is_staff": staff_base or is_dev}


def start_session(request: Request, user: dict, access: dict) -> None:
    request.session["user"] = user
    request.session["is_owner"] = access["is_owner"]
    request.session["is_dev"] = access["is_dev"]
    request.session["is_staff"] = access["is_staff"]
    request.session["staff_base"] = access.get("staff_base", access["is_staff"] and not access["is_dev"])
    request.session["_csrf"] = secrets.token_urlsafe(32)


@router.get("/login")
async def login(request: Request):
    if not settings.DISCORD_CLIENT_ID or not settings.DISCORD_CLIENT_SECRET:
        if settings.DEV_LOGIN:
            return RedirectResponse(url="/_dev/login")
        _flash(request, "Discord sign-in is not configured on this server.", "error")
        return RedirectResponse(url="/", status_code=303)
    state = secrets.token_urlsafe(32)
    request.session["oauth_state"] = state
    qs = urlencode({"client_id": settings.DISCORD_CLIENT_ID,
                    "redirect_uri": settings.DISCORD_REDIRECT_URI,
                    "response_type": "code", "scope": "identify guilds.members.read",
                    "state": state, "prompt": "none"})
    return RedirectResponse(url=f"https://discord.com/oauth2/authorize?{qs}")


@router.get("/callback")
async def callback(request: Request, code: str | None = None, state: str | None = None,
                   error: str | None = None):
    if error or not code:
        _flash(request, "Discord sign-in was cancelled or failed.", "warning")
        return RedirectResponse(url="/", status_code=303)
    stored = request.session.pop("oauth_state", None)
    if not stored or not secrets.compare_digest((state or "").encode(), stored.encode()):
        _flash(request, "Invalid sign-in state. Please try again.", "error")
        return RedirectResponse(url="/", status_code=303)
    try:
        async with httpx.AsyncClient(timeout=10) as c:
            tok = await c.post(f"{_API}/oauth2/token", data={
                "client_id": settings.DISCORD_CLIENT_ID, "client_secret": settings.DISCORD_CLIENT_SECRET,
                "grant_type": "authorization_code", "code": code,
                "redirect_uri": settings.DISCORD_REDIRECT_URI})
        token = tok.json().get("access_token") if tok.status_code == 200 else None
    except httpx.HTTPError:
        token = None
    if not token:
        _flash(request, "Could not authenticate with Discord.", "error")
        return RedirectResponse(url="/", status_code=303)
    ur = await _get("/users/@me", token)
    if ur is None or ur.status_code != 200:
        _flash(request, "Could not read your Discord profile.", "error")
        return RedirectResponse(url="/", status_code=303)
    du = ur.json()
    uid, name = du["id"], du.get("global_name") or du.get("username", "")
    roles: set[int] = set()
    if settings.DISCORD_GUILD_ID:
        mr = await _get(f"/users/@me/guilds/{settings.DISCORD_GUILD_ID}/member", token)
        if mr is None or mr.status_code != 200:
            _flash(request, "You must be a member of this chronicle's Discord server to sign in.", "error")
            return RedirectResponse(url="/", status_code=303)
        m = mr.json()
        name = m.get("nick") or name
        roles = {int(r) for r in m.get("roles", [])}
    with get_db() as conn:
        upsert_player(conn, uid, name)
    start_session(request, {"id": uid, "username": name,
                            "avatar_url": _avatar_url(uid, du.get("avatar"))},
                  resolve_access(uid, roles))
    nxt = request.session.pop("login_next", "/")
    return RedirectResponse(url=nxt if nxt.startswith("/") and not nxt.startswith("//") else "/",
                            status_code=303)


@router.get("/logout")
async def logout(request: Request):
    request.session.clear()
    return RedirectResponse(url="/", status_code=303)


# ── Local-only login chooser (CHARGEN_DEV_LOGIN=1) ───────────────────────────

_DEV_USERS = {
    "player": ("111111111111111111", "TestPlayer", {"is_owner": False, "is_dev": False, "is_staff": False}, "/characters"),
    "player2": ("222222222222222222", "TestPlayer2", {"is_owner": False, "is_dev": False, "is_staff": False}, "/characters"),
    "staff": ("333333333333333333", "TestStaff", {"is_owner": False, "is_dev": False, "is_staff": True}, "/staff"),
    "admin": ("555555555555555555", "TestAdmin", {"is_owner": False, "is_dev": False, "is_staff": True, "staff_base": True}, "/staff"),
    "helper": ("666666666666666666", "TestHelper", {"is_owner": False, "is_dev": False, "is_staff": True, "staff_base": True}, "/staff"),
    "dev": ("444444444444444444", "TestDev", {"is_owner": True, "is_dev": True, "is_staff": True}, "/dev"),
}


@router.get("/_dev", include_in_schema=False)
async def _dev_alias():
    return RedirectResponse(url="/_dev/login")


def register_dev_login(app) -> None:
    """Mounted only when CHARGEN_DEV_LOGIN=1 — never in production."""
    @app.get("/_dev/login", response_class=HTMLResponse)
    async def dev_login_page(request: Request):
        from ..main import _ctx, templates
        return templates.TemplateResponse(request, "dev/login.html", _ctx(request))

    @app.get("/_dev/as/{who}")
    async def dev_login_as(request: Request, who: str):
        if who not in _DEV_USERS:
            return RedirectResponse(url="/_dev/login")
        uid, name, access, dest = _DEV_USERS[who]
        with get_db() as conn:
            upsert_player(conn, uid, name)
            if who == "admin":
                from ..config import settings as _s
                _s.ADMIN_IDS.add(uid)
            if who == "helper":
                from ..permissions import set_role
                set_role(conn, "dev-login", uid, "helper", name)
        start_session(request, {"id": uid, "username": name, "avatar_url": None}, access)
        return RedirectResponse(url=dest, status_code=303)
