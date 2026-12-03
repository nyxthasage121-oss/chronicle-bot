"""Staff: audit trail, what's still to check, the rules check; and the 'report a rules problem' form for everyone."""
from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from .. import staff_tools as st
from ..db import get_db
from ..deps import csrf_protect, require_auth, require_permission, require_staff
from ..main import _ctx, templates

staff_router = APIRouter(prefix="/staff", tags=["staff-tools"])
player_router = APIRouter(tags=["rules-report"])


def _go(request, url, msg, kind="success"):
    request.session["flash"] = [{"kind": kind, "message": msg}]
    return RedirectResponse(url=url, status_code=303)


@staff_router.get("/audit", response_class=HTMLResponse)
async def audit_page(request: Request, actor: str = "", action: str = "", target: str = "", q: str = "", page: int = 1,
                     user: dict = Depends(require_permission("view_audit"))):
    with get_db() as conn:
        data = st.audit(conn, actor=actor, action=action, target=target, q=q.strip()[:80], page=page)
    return templates.TemplateResponse(request, "staff/audit.html", _ctx(request, a=data, f=dict(actor=actor, action=action, target=target, q=q)))


@staff_router.get("/activity", response_class=HTMLResponse)
async def activity_page(request: Request, range: str = "30", user: dict = Depends(require_permission("rules_reports"))):
    from .. import activity
    with get_db() as conn:
        data = activity.report(conn, range)
    return templates.TemplateResponse(request, "staff/activity.html", _ctx(request, d=data))


@staff_router.get("/activity.csv")
async def activity_csv(range: str = "30", user: dict = Depends(require_permission("export_data"))):
    from fastapi.responses import Response
    from .. import activity
    with get_db() as conn:
        body = activity.to_csv(activity.report(conn, range))
    return Response(body, media_type="text/csv", headers={"Content-Disposition": 'attachment; filename="activity.csv"'})


@staff_router.get("/checklist", response_class=HTMLResponse)
async def checklist_page(request: Request, user: dict = Depends(require_permission("rules_reports"))):
    with get_db() as conn:
        queue, ready = st.queue(conn), st.readiness(conn)
    return templates.TemplateResponse(request, "staff/checklist.html", _ctx(request, queue=queue, ready=ready, stale=st.STALE_DAYS))


@staff_router.get("/rules-check", response_class=HTMLResponse)
async def rules_check_page(request: Request, user: dict = Depends(require_permission("rules_reports"))):
    with get_db() as conn:
        found, reports = st.rules_check(conn), st.reports(conn, "open")
        done = st.reports(conn, None)[:15]
    return templates.TemplateResponse(request, "staff/rules_check.html", _ctx(request, found=found, reports=reports, done=[d for d in done if d["status"] != "open"]))


@staff_router.post("/rules-check/report/{report_id}")
async def resolve(request: Request, report_id: int, user: dict = Depends(require_permission("rules_reports")), _: None = Depends(csrf_protect)):
    form = await request.form()
    with get_db() as conn:
        try:
            st.resolve_report(conn, report_id, str(user["id"]), form.get("status") or "", form.get("note") or "")
        except ValueError as e:
            return _go(request, "/staff/rules-check", str(e), "error")
    return _go(request, "/staff/rules-check", "Saved.")


@player_router.get("/report", response_class=HTMLResponse)
async def report_form(request: Request, page: str = "", user: dict = Depends(require_auth)):
    return templates.TemplateResponse(request, "player/report.html", _ctx(request, page=page[:200]))


@player_router.post("/report")
async def report_send(request: Request, user: dict = Depends(require_auth), _: None = Depends(csrf_protect)):
    form = await request.form()
    with get_db() as conn:
        try:
            st.report(conn, str(user["id"]), form.get("page") or "", form.get("book_ref") or "", form.get("body") or "")
        except ValueError as e:
            return _go(request, "/report", str(e), "error")
    return _go(request, "/characters", "Thank you — staff will look at it.")
