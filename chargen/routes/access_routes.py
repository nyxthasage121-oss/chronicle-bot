"""access_routes.py — Staff Access: who is staff, their role, and what each role may do (Admin only)."""
from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from .. import permissions as P
from ..db import get_db
from ..deps import csrf_protect, require_permission
from ..main import _ctx, templates

router = APIRouter(prefix="/staff/access", tags=["staff-access"])


def _go(request: Request, msg: str, kind: str = "success"):
    request.session["flash"] = [{"kind": kind, "message": msg}]
    return RedirectResponse(url="/staff/access", status_code=303)


@router.get("", response_class=HTMLResponse)
async def page(request: Request, user: dict = Depends(require_permission("manage_staff"))):
    with get_db() as conn:
        people = P.list_staff(conn)
        grid = {r: P.role_perms(conn, r) for r in P.ROLES}
    return templates.TemplateResponse(request, "staff/access.html", _ctx(
        request, people=people, grid=grid, all_perms=P.PERMISSIONS, roles=P.ROLES, role_labels=P.ROLE_LABELS, admin_only=P.ADMIN_ONLY))


@router.post("/set")
async def set_role(request: Request, user: dict = Depends(require_permission("manage_staff")), _: None = Depends(csrf_protect)):
    form = await request.form()
    did = (form.get("discord_id") or "").strip()
    if did == str(user["id"]):
        return _go(request, "You can't change your own role. Ask another Admin.", "error")
    try:
        with get_db() as conn:
            P.set_role(conn, str(user["id"]), did, form.get("role") or "", form.get("label") or "")
    except ValueError as e:
        return _go(request, str(e), "error")
    return _go(request, "Saved. It takes effect on their next page load.")


@router.post("/remove")
async def remove(request: Request, user: dict = Depends(require_permission("manage_staff")), _: None = Depends(csrf_protect)):
    form = await request.form()
    did = (form.get("discord_id") or "").strip()
    if did == str(user["id"]):
        return _go(request, "You can't remove yourself.", "error")
    with get_db() as conn:
        P.remove_role(conn, str(user["id"]), did)
    return _go(request, "Removed from staff roles.")


@router.post("/matrix")
async def matrix(request: Request, user: dict = Depends(require_permission("manage_staff")), _: None = Depends(csrf_protect)):
    form = await request.form()
    grid = {r: set(form.getlist(f"perm_{r}")) for r in ("helper", "staff")}
    with get_db() as conn:
        P.save_matrix(conn, str(user["id"]), grid)
    return _go(request, "What each role can do has been updated.")
