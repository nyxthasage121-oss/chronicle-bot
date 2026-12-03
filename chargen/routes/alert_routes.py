"""Staff alerts page, the claim-reminder switch for players, and the public calendar feed."""
from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from .. import alerts, reminders
from ..db import get_db
from ..deps import csrf_protect, require_auth, require_staff
from ..main import _ctx, templates

staff_router = APIRouter(prefix="/staff/alerts", tags=["alerts"])
public_router = APIRouter(tags=["calendar"])


@staff_router.get("", response_class=HTMLResponse)
async def alerts_page(request: Request, user: dict = Depends(require_staff)):
    with get_db() as conn:
        rows = alerts.open_alerts(conn)
    return templates.TemplateResponse(request, "staff/alerts.html", _ctx(request, alerts=rows))


@staff_router.post("/dismiss")
async def dismiss(request: Request, user: dict = Depends(require_staff), _: None = Depends(csrf_protect)):
    form = await request.form()
    try:
        aid = int(form.get("alert_id") or 0) or None
    except ValueError:
        aid = None
    with get_db() as conn:
        alerts.dismiss(conn, str(user["id"]), aid)
    return RedirectResponse(url="/staff/alerts", status_code=303)


@public_router.post("/account/reminders")
async def reminders_toggle(request: Request, user: dict = Depends(require_auth), _: None = Depends(csrf_protect)):
    form = await request.form()
    with get_db() as conn:
        reminders.set_player_pref(conn, user["id"], form.get("off") == "1")
    request.session["flash"] = [{"kind": "success", "message": "Claim reminders turned off." if form.get("off") == "1" else "Claim reminders turned on."}]
    return RedirectResponse(url=request.headers.get("referer") or "/characters", status_code=303)


@public_router.get("/calendar.ics")
async def calendar(request: Request):
    with get_db() as conn:
        body = reminders.calendar_ics(conn)
    return Response(body, media_type="text/calendar", headers={"Content-Disposition": 'inline; filename="xp-periods.ics"'})
