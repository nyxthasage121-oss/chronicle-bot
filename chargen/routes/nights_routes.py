"""nights_routes.py — Admin page for night cycles (automatic play periods)."""
from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from .. import nights
from ..db import get_db
from ..deps import csrf_protect, require_permission
from ..main import _ctx, templates

router = APIRouter(prefix="/staff/nights", tags=["nights"])


def _go(request: Request, msg: str, kind: str = "success"):
    request.session["flash"] = [{"kind": kind, "message": msg}]
    return RedirectResponse(url="/staff/nights", status_code=303)


def _i(v, d=0):
    try:
        return int(v)
    except (TypeError, ValueError):
        return d


@router.get("", response_class=HTMLResponse)
async def page(request: Request, user: dict = Depends(require_permission("manage_settings"))):
    with get_db() as conn:
        nights.sync(conn)
        sched = nights.list_schedules(conn)
        periods = [dict(r) for r in conn.execute("SELECT * FROM play_periods ORDER BY opens_at DESC, id DESC LIMIT 12")]
    return templates.TemplateResponse(request, "staff/nights.html", _ctx(request, schedules=sched, periods=periods, today=nights.today().isoformat()))


@router.post("/save")
async def save(request: Request, user: dict = Depends(require_permission("manage_settings")), _: None = Depends(csrf_protect)):
    f = await request.form()
    try:
        with get_db() as conn:
            nights.save_schedule(conn, str(user["id"]), name=f.get("name") or "", label_pattern=f.get("label_pattern") or "",
                                 cadence_days=_i(f.get("cadence_days"), 14), anchor_date=f.get("anchor_date") or "",
                                 open_days=_i(f.get("open_days"), 0), schedule_id=_i(f.get("id")) or None, enabled=f.get("enabled") == "on")
    except ValueError as e:
        return _go(request, str(e), "error")
    return _go(request, "Schedule saved. The current period is open.")


@router.post("/{schedule_id}/delete")
async def delete(request: Request, schedule_id: int, user: dict = Depends(require_permission("manage_settings")), _: None = Depends(csrf_protect)):
    with get_db() as conn:
        nights.delete_schedule(conn, str(user["id"]), schedule_id)
    return _go(request, "Schedule removed. Periods it already made are kept.")
