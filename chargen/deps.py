"""deps.py — auth guards. Three tiers: player < staff < dev (owner ⊇ dev)."""
import secrets

from fastapi import Depends, HTTPException, Request


class LoginRequired(Exception):
    def __init__(self, next_url: str = "/"):
        self.next_url = next_url


def require_auth(request: Request) -> dict:
    user = request.session.get("user")
    if not user:
        raise LoginRequired(next_url=str(request.url.path))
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


def require_staff(request: Request, user: dict = Depends(require_auth)) -> dict:
    """Staff site. Dev-site members are staff too (they work from the same data)."""
    _refresh_dev(request)
    if not (request.session.get("is_staff") or request.session.get("is_dev")):
        raise HTTPException(status_code=403, detail="Staff access required")
    return user


def require_dev(request: Request, user: dict = Depends(require_auth)) -> dict:
    """Dev site — the owner and anyone the owner has invited."""
    _refresh_dev(request)
    if not request.session.get("is_dev"):
        raise HTTPException(status_code=403, detail="Dev access required")
    return user


def require_owner(request: Request, user: dict = Depends(require_auth)) -> dict:
    if not request.session.get("is_owner"):
        raise HTTPException(status_code=403, detail="Owner access required")
    return user


async def csrf_protect(request: Request) -> None:
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return
    expected = request.session.get("_csrf")
    if not expected:
        raise HTTPException(status_code=403, detail="No CSRF token in session")
    token = request.headers.get("X-CSRF-Token") or request.query_params.get("_csrf", "")
    if not token and "form" in request.headers.get("content-type", ""):
        form = await request.form()
        token = form.get("_csrf", "")
    if not secrets.compare_digest(str(token).encode(), expected.encode()):
        raise HTTPException(status_code=403, detail="CSRF token mismatch")
