"""Admin: is everything running (System Status), and staff: what went wrong (error log)."""
from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from .. import system
from ..db import get_db
from ..deps import csrf_protect, require_permission
from ..main import _ctx, templates

router = APIRouter(prefix="/staff", tags=["system"])


@router.get("/system", response_class=HTMLResponse)
async def system_page(request: Request, user: dict = Depends(require_permission("manage_settings"))):
    with get_db() as conn:
        rep = system.report(conn)
    return templates.TemplateResponse(request, "staff/system.html", _ctx(request, rep=rep))


@router.get("/errors", response_class=HTMLResponse)
async def errors_page(request: Request, user: dict = Depends(require_permission("manage_settings"))):
    with get_db() as conn:
        ctx = dict(open_errors=system.open_errors(conn), done=system.resolved_errors(conn))
    return templates.TemplateResponse(request, "staff/errors.html", _ctx(request, **ctx))


@router.post("/errors/resolve")
async def errors_resolve(request: Request, user: dict = Depends(require_permission("manage_settings")), _: None = Depends(csrf_protect)):
    form = await request.form()
    try:
        eid = int(form.get("error_id") or 0) or None
    except ValueError:
        eid = None
    with get_db() as conn:
        system.resolve(conn, str(user["id"]), eid)
    return RedirectResponse(url="/staff/errors", status_code=303)
