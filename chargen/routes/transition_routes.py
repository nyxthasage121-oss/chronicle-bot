"""Ask the Storyteller to turn a mortal into a ghoul, or a mortal/ghoul into Kindred (the Embrace)."""
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from .. import transitions as tr
from ..db import get_character_for_player, get_db, list_characters
from ..deps import csrf_protect, require_auth, require_staff
from ..main import _ctx, templates

player_router = APIRouter(tags=["transition"])
staff_router = APIRouter(prefix="/staff/transitions", tags=["transition-staff"])


def _int(v, d=None):
    try:
        return int(v)
    except (TypeError, ValueError):
        return d


def _flash(request, msg, kind="success"):
    request.session["flash"] = [{"kind": kind, "message": msg}]


def _plan(conn, char, form):
    kind = (form.get("kind") or "").strip()
    return kind, tr.plan(conn, char, kind, sire_id=_int(form.get("sire_id")), sire_name=form.get("sire_name") or "",
                         sire_clan=form.get("sire_clan") or "", sire_generation=_int(form.get("sire_generation")),
                         domitor=form.get("domitor") or "")


def _own(conn, cid, user):
    c = get_character_for_player(conn, cid, user["id"])
    if not c:
        raise HTTPException(status_code=404)
    return c


@player_router.get("/characters/{cid}/transition", response_class=HTMLResponse)
async def page(request: Request, cid: int, user: dict = Depends(require_auth)):
    with get_db() as conn:
        c = _own(conn, cid, user)
        kindred = [k for k in list_characters(conn, queue="approved")
                   if (k.get("character_type") or "kindred") == "kindred" and k["discord_id"] != user["id"]]
        ctx = dict(c=c, kindred=kindred, history=tr.list_requests(conn, character_id=cid))
    return templates.TemplateResponse(request, "player/transition.html", _ctx(request, **ctx))


@player_router.post("/characters/{cid}/transition/preview")
async def preview(request: Request, cid: int, user: dict = Depends(require_auth), _: None = Depends(csrf_protect)):
    form = await request.form()
    with get_db() as conn:
        c = _own(conn, cid, user)
        _, p = _plan(conn, c, form)
    return JSONResponse({k: p.get(k) for k in ("errors", "notes", "new_clan", "new_generation", "new_blood_potency",
                                               "new_humanity", "dropped", "refund_xp", "sire_name", "domitor")})


@player_router.post("/characters/{cid}/transition")
async def submit(request: Request, cid: int, user: dict = Depends(require_auth), _: None = Depends(csrf_protect)):
    form = await request.form()
    with get_db() as conn:
        c = _own(conn, cid, user)
        kind, p = _plan(conn, c, form)
        try:
            tr.request(conn, c, kind, p, form.get("note") or "")
            _flash(request, "Sent to the Storyteller.")
        except ValueError as e:
            _flash(request, str(e), "error")
    return RedirectResponse(url=f"/characters/{cid}/transition", status_code=303)


@player_router.post("/characters/{cid}/transition/{rid}/cancel")
async def cancel(request: Request, cid: int, rid: int, user: dict = Depends(require_auth), _: None = Depends(csrf_protect)):
    with get_db() as conn:
        _own(conn, cid, user)
        tr.cancel(conn, rid, cid)
    return RedirectResponse(url=f"/characters/{cid}/transition", status_code=303)


@staff_router.get("", response_class=HTMLResponse)
async def staff_page(request: Request, user: dict = Depends(require_staff)):
    with get_db() as conn:
        ctx = dict(pending=tr.list_requests(conn, "pending"), recent=[r for r in tr.list_requests(conn) if r["status"] != "pending"][:20])
    return templates.TemplateResponse(request, "staff/transitions.html", _ctx(request, **ctx))


@staff_router.post("/{rid}/approve")
async def staff_approve(request: Request, rid: int, user: dict = Depends(require_staff), _: None = Depends(csrf_protect)):
    form = await request.form()
    edits = {"new_clan": (form.get("new_clan") or "").strip() or None, "new_generation": _int(form.get("new_generation")),
             "new_blood_potency": _int(form.get("new_blood_potency")), "new_humanity": _int(form.get("new_humanity")),
             "refund_xp": _int(form.get("refund_xp")), "keep_ghoul_traits": form.get("keep_ghoul_traits") == "on"}
    with get_db() as conn:
        try:
            s = tr.approve(conn, rid, str(user["id"]), edits)
            _flash(request, "Approved and applied: " + ", ".join(f"{k} {v}" for k, v in s.items() if v not in (None, [], "")))
        except ValueError as e:
            _flash(request, str(e), "error")
    return RedirectResponse(url="/staff/transitions", status_code=303)


@staff_router.post("/{rid}/reject")
async def staff_reject(request: Request, rid: int, user: dict = Depends(require_staff), _: None = Depends(csrf_protect)):
    form = await request.form()
    with get_db() as conn:
        try:
            tr.reject(conn, rid, str(user["id"]), form.get("reason") or "")
            _flash(request, "Rejected.")
        except ValueError as e:
            _flash(request, str(e), "error")
    return RedirectResponse(url="/staff/transitions", status_code=303)
