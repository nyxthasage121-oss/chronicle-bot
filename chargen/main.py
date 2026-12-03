"""main.py — FastAPI entry point: landing, player dashboard, staff site, dev site."""
import hashlib
import asyncio
import sys
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware

from .config import settings
from .db import get_db, get_settings, run_migrations
from .deps import LoginRequired

log = logging.getLogger(__name__)
logging.basicConfig(level=logging.INFO, format="%(levelname)s  %(name)s  %(message)s")
BASE_DIR = Path(__file__).parent


@asynccontextmanager
async def lifespan(app: FastAPI):
    if settings.SESSION_SECRET == "dev-secret-change-in-production" and not settings.DEV_LOGIN and settings.HTTPS_ONLY:
        raise RuntimeError("SESSION_SECRET is still the built-in default. Set a long random value before going live.")
    run_migrations()
    tasks = [] if os.getenv("CHARGEN_NO_BACKUP_TASK") else [asyncio.create_task(_backup_loop()), asyncio.create_task(_maintenance_loop())]
    try:
        yield
    finally:
        for t in tasks:
            t.cancel()


async def _maintenance_loop():
    """Open the right play period and retire characters whose forced-retirement window has run out."""
    from . import alerts, legacy, nights, reminders, system
    from .db import get_db
    await asyncio.sleep(90)
    while True:
        try:
            def _go():
                with get_db() as conn:
                    nights.sync(conn)
                    legacy.sweep_forced(conn)
                    reminders.send_due(conn)
                    alerts.prune(conn)
                    system.prune(conn)
                    system.mark(conn, "maintenance", "ok")
            await asyncio.to_thread(_go)
        except Exception:                                        # noqa: BLE001
            log.exception("Maintenance sweep failed")
            try:
                with get_db() as conn:
                    system.mark(conn, "maintenance", "failed")
                system.record_error(sys.exc_info()[1], "background", "JOB")
            except Exception:                            # noqa: BLE001
                pass
        await asyncio.sleep(1800)


async def _backup_loop():
    """Take a backup when the last good one is older than BACKUP_EVERY_HOURS (default 24). Checks every 30 minutes."""
    from . import backup
    every = float(os.getenv("BACKUP_EVERY_HOURS") or 24)
    await asyncio.sleep(60)
    while True:
        try:
            h = await asyncio.to_thread(backup.health, every)
            if not h["ok"] or "failed" in h["text"]:
                await asyncio.to_thread(backup.run, "scheduled")
        except Exception:                                        # noqa: BLE001
            log.exception("Backup check failed")
        await asyncio.sleep(1800)


app = FastAPI(title="Chargen — character creation and XP", lifespan=lifespan,
              docs_url=None, redoc_url=None)
app.add_middleware(SessionMiddleware, secret_key=settings.SESSION_SECRET,
                   session_cookie="chargen_session", max_age=60 * 60 * 24 * 14,
                   same_site="lax", https_only=settings.HTTPS_ONLY)
@app.middleware("http")
async def privacy_headers(request: Request, call_next):
    """Nothing a signed-in player sees may be cached or framed; old public upload paths stay closed."""
    if request.url.path.startswith("/static/uploads"):
        return PlainTextResponse("Not found", status_code=404)
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    if not request.url.path.startswith("/static"):
        response.headers.setdefault("Cache-Control", "private, no-store")
    return response


app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")
templates = Jinja2Templates(directory=BASE_DIR / "templates")

_ASSET_HASHES: dict[tuple[str, float], str] = {}


def static_url(rel_path: str) -> str:
    """`/static/<path>` + content-hash cache-buster."""
    full = BASE_DIR / "static" / rel_path
    try:
        mtime = full.stat().st_mtime
    except OSError:
        return f"/static/{rel_path}"
    key = (rel_path, mtime)
    if key not in _ASSET_HASHES:
        _ASSET_HASHES[key] = hashlib.md5(full.read_bytes()).hexdigest()[:10]
    return f"/static/{rel_path}?v={_ASSET_HASHES[key]}"


def _ctx(request: Request, **extra) -> dict:
    """Base template context injected into every render."""
    try:
        with get_db() as conn:
            cs = dict(get_settings(conn) or {})
    except Exception:
        cs = {}
    s = request.session
    from .deps import staff_role, permissions_of
    va = s.get("view_as")
    role = staff_role(request) if s.get("user") and not va else None
    perms = permissions_of(request) if role else set()
    badges: dict = {}
    if s.get("user"):
        try:
            with get_db() as conn:
                if role:
                    from .staff_tools import nav_counts
                    badges = nav_counts(conn)
                uid = str((va or s.get("user") or {}).get("id") or "")
                if uid:
                    from . import boons as _boons
                    badges["my_boons"] = len(_boons.for_player(conn, uid)["proposed_to_me"])
                    badges["my_returned"] = conn.execute(
                        "SELECT COUNT(*) AS n FROM characters WHERE discord_id=? AND rejected_at IS NOT NULL AND is_approved=0 AND mawla_of_character_id IS NULL", (uid,)).fetchone()["n"]
        except Exception:
            badges = {}
    return {
        "badges": badges,
        "request": request,
        "current_user": ({"id": va["id"], "username": va["username"], "avatar_url": None} if va else s.get("user")),
        "view_as": va,
        "is_staff": role is not None,
        "staff_role": role,
        "perms": perms,
        "is_dev": bool(s.get("is_dev")),
        "is_owner": bool(s.get("is_owner")),
        "csrf_token": s.get("_csrf", ""),
        "flash_messages": s.pop("flash", []),
        "static_url": static_url,
        "chronicle": cs,
        "dev_login": settings.DEV_LOGIN,
        **extra,
    }


@app.exception_handler(LoginRequired)
async def handle_login_required(request: Request, exc: LoginRequired):
    from fastapi.responses import Response
    request.session["login_next"] = exc.next_url
    if request.headers.get("HX-Request"):
        return Response(status_code=200, headers={"HX-Redirect": "/auth/login"})
    return RedirectResponse(url="/auth/login", status_code=303)


@app.exception_handler(403)
async def forbidden(request: Request, exc):
    return templates.TemplateResponse(request, "errors/403.html", _ctx(request), status_code=403)


@app.exception_handler(404)
async def not_found(request: Request, exc):
    return templates.TemplateResponse(request, "errors/404.html", _ctx(request), status_code=404)


@app.exception_handler(500)
@app.exception_handler(Exception)
async def server_error(request: Request, exc):
    from fastapi.responses import Response
    from . import system
    if system.is_db_unavailable(exc):
        # The database can't be reached right now: a polite 503 that clients (and the bot) can retry, not a bug report.
        log.warning("Database unavailable: %s", exc)
        if request.url.path.startswith("/api/"):
            return Response("database unavailable", status_code=503, headers={"Retry-After": "30"})
        return templates.TemplateResponse(request, "errors/503.html", {"request": request}, status_code=503, headers={"Retry-After": "30"})
    log.exception("Unhandled server error")
    system.record_error(exc, request.url.path, request.method)
    try:
        return templates.TemplateResponse(request, "errors/500.html", _ctx(request), status_code=500)
    except Exception:                                   # noqa: BLE001
        return Response("Something went wrong.", status_code=500)


@app.get("/health", response_class=PlainTextResponse)
async def health():
    """200 "ok" only if the database answers and every update has run; 503 otherwise (for uptime monitors)."""
    from fastapi.responses import Response
    from .db import MIGRATIONS_DIR, get_db
    try:
        with get_db() as conn:
            done = {r["filename"] for r in conn.execute("SELECT filename FROM _migrations")}
        missing = [p.name for p in MIGRATIONS_DIR.glob("*.sql") if p.name not in done]
    except Exception:                                   # noqa: BLE001
        return Response("database unavailable", status_code=503, media_type="text/plain", headers={"Retry-After": "30"})
    if missing:
        return Response("updates pending", status_code=503, media_type="text/plain")
    return "ok"


@app.get("/", response_class=HTMLResponse)
async def landing(request: Request):
    """Landing page — the URL the Discord bot hands out. Signed-in users go
    straight to their dashboard."""
    if request.session.get("user"):
        return RedirectResponse(url="/characters", status_code=303)
    return templates.TemplateResponse(request, "landing.html", _ctx(request))


from .routes import system_routes, import_routes, alert_routes, site_routes, retire_routes, nights_routes, access_routes, auth, character_admin, staff_data, bot_api, boon_routes, companion_routes, coterie_routes, staff_tools_routes, dev, player, staff, transition_routes, xp_routes  # noqa: E402

app.include_router(auth.router)
app.include_router(bot_api.router)
app.include_router(player.router)
app.include_router(staff.router)
app.include_router(xp_routes.staff_router)
app.include_router(boon_routes.staff_router)
app.include_router(companion_routes.staff_router)
app.include_router(staff_tools_routes.staff_router)
app.include_router(staff_tools_routes.player_router)
app.include_router(coterie_routes.staff_router)
app.include_router(coterie_routes.player_router)
app.include_router(boon_routes.player_router)
app.include_router(companion_routes.player_router)
app.include_router(transition_routes.staff_router)
app.include_router(transition_routes.player_router)
app.include_router(xp_routes.player_router)
app.include_router(access_routes.router)
app.include_router(nights_routes.router)
app.include_router(system_routes.router)
app.include_router(import_routes.router)
app.include_router(alert_routes.staff_router)
app.include_router(alert_routes.public_router)
app.include_router(site_routes.player_router)
app.include_router(site_routes.staff_router)
app.include_router(retire_routes.player_router)
app.include_router(retire_routes.staff_router)
app.include_router(character_admin.router)
app.include_router(staff_data.router)
app.include_router(character_admin.view_router)
app.include_router(dev.router)

if settings.DEV_LOGIN:
    auth.register_dev_login(app)
    log.warning("CHARGEN_DEV_LOGIN=1 — login bypass active. Never use in production.")
