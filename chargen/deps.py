"""deps.py — auth guards. Three tiers: player < staff < dev (owner ⊇ dev)."""
import secrets

from fastapi import Depends, HTTPException, Request


class LoginRequired(Exception):
    def __init__(self, next_url: str = "/"):
        self.next_url = next_url


def require_real_auth(request: Request) -> dict:
    """The signed-in person themselves, ignoring any 'view as player' preview. Staff guards use this."""
    user = request.session.get("user")
    if not user:
        raise LoginRequired(next_url=str(request.url.path))
    return user


def require_auth(request: Request) -> dict:
    """The signed-in person, or the player staff are previewing (read-only) when 'view as' is on."""
    user = require_real_auth(request)
    va = request.session.get("view_as")
    if va:
        return {"id": va["id"], "username": va["username"], "avatar_url": None}
    return user


def _refresh_dev(request: Request) -> None:
    """Dev-site membership is re-checked against the DB on every guarded request,
    so removing someone takes effect immediately, not at their next login."""
    s = request.session
    if s.get("is_dev") and not s.get("is_owner"):
        from .db import get_db, is_dev_member
        uid = str((s.get("user") or {}).get("id", ""))
        with get_db() as conn:
            ok = is_dev_member(conn, uid)
        if not ok:
            s["is_dev"] = False
            s["is_staff"] = bool(s.get("staff_base"))


def staff_role(request: Request) -> str | None:
    """helper | staff | admin | None. Owner and dev count as admin. A role set on the Staff Access page
    wins; otherwise Discord-role/ID staff are 'staff' (or 'admin' if listed in CHARGEN_ADMIN_IDS).
    Looked up on every request so a change takes effect immediately."""
    cached = getattr(request.state, "_role", "unset")
    if cached != "unset":
        return cached
    _refresh_dev(request)
    s = request.session
    uid = str((s.get("user") or {}).get("id", ""))
    role = None
    if s.get("is_owner") or s.get("is_dev"):
        role = "admin"
    elif uid:
        from .config import settings
        from .db import get_db
        from .permissions import db_role
        with get_db() as conn:
            role = db_role(conn, uid)
        if role is None and s.get("staff_base"):
            role = "admin" if uid in settings.ADMIN_IDS else "staff"
    request.state._role = role
    return role


def permissions_of(request: Request) -> set[str]:
    cached = getattr(request.state, "_perms", None)
    if cached is not None:
        return cached
    role = staff_role(request)
    if role is None:
        perms: set[str] = set()
    else:
        from .db import get_db
        from .permissions import role_perms
        with get_db() as conn:
            perms = role_perms(conn, role)
    request.state._perms = perms
    return perms


def require_staff(request: Request, user: dict = Depends(require_real_auth)) -> dict:
    """Any staff member (helper, staff, admin). Dev-site members count as admin."""
    if staff_role(request) is None:
        raise HTTPException(status_code=403, detail="Staff access required")
    return user


def require_permission(permission: str):
    """403 unless the viewer's role holds this permission. Implies require_staff."""
    def _check(request: Request, user: dict = Depends(require_staff)) -> dict:
        if permission not in permissions_of(request):
            raise HTTPException(status_code=403, detail="Your staff role doesn't include this. Ask an Admin.")
        return user
    return _check


def require_dev(request: Request, user: dict = Depends(require_real_auth)) -> dict:
    """Dev site — the owner and anyone the owner has invited."""
    _refresh_dev(request)
    if not request.session.get("is_dev"):
        raise HTTPException(status_code=403, detail="Dev access required")
    return user


def require_owner(request: Request, user: dict = Depends(require_real_auth)) -> dict:
    if not request.session.get("is_owner"):
        raise HTTPException(status_code=403, detail="Owner access required")
    return user


async def csrf_protect(request: Request) -> None:
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return
    if request.session.get("view_as") and not request.url.path.startswith("/staff/view-as"):
        raise HTTPException(status_code=403, detail="You're viewing as a player. This is read-only. Exit the preview first.")
    expected = request.session.get("_csrf")
    if not expected:
        raise HTTPException(status_code=403, detail="No CSRF token in session")
    token = request.headers.get("X-CSRF-Token") or request.query_params.get("_csrf", "")
    if not token and "form" in request.headers.get("content-type", ""):
        form = await request.form()
        token = form.get("_csrf", "")
    if not secrets.compare_digest(str(token).encode(), expected.encode()):
        raise HTTPException(status_code=403, detail="CSRF token mismatch")
