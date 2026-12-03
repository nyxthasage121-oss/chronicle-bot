"""Boons and Debts pages: players track them one by one; staff can see and settle all of them."""
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from .. import boons as bn
from .. import coterie as co
from ..db import get_db, list_characters, list_player_characters
from ..deps import csrf_protect, require_auth, require_permission, require_staff
from ..main import _ctx, templates

player_router = APIRouter(tags=["boons"])
staff_router = APIRouter(prefix="/staff/boons", tags=["boons-staff"])


def _int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def _go(request, url, msg, kind="success"):
    request.session["flash"] = [{"kind": kind, "message": msg}]
    return RedirectResponse(url=url, status_code=303)


def _other(form) -> dict:
    return {"character_id": _int(form.get("other_character_id")), "coterie_id": _int(form.get("other_coterie_id")),
            "name": form.get("other_name") or ""}


@player_router.get("/boons", response_class=HTMLResponse)
async def boons_page(request: Request, user: dict = Depends(require_auth)):
    with get_db() as conn:
        mine = [c for c in list_player_characters(conn, user["id"]) if c.get("is_approved") and c.get("status") == "active"]
        cots = []
        for c in mine:
            k = co.for_character(conn, c["id"])
            if k and k["id"] not in [x["id"] for x in cots]:
                cots.append(k)
        others = [c for c in list_characters(conn, queue="approved") if c["discord_id"] != user["id"] and not c.get("mawla_of_character_id")]
        all_coteries = [k for k in co.list_all(conn, "active")]
        ctx = dict(book=bn.for_player(conn, user["id"]), mine=mine, my_coteries=cots, others=others, coteries=all_coteries,
                   tiers=bn.TIERS, tier_names=dict(bn.TIERS), sizes=bn.SIZES, dot_table={t: {s: [bn.dots("boon", s, t), bn.dots("debt", s, t)] for s in bn.SIZES} for t, _ in bn.TIERS})
    return templates.TemplateResponse(request, "player/boons.html", _ctx(request, **ctx))


@player_router.post("/boons")
async def propose(request: Request, user: dict = Depends(require_auth), _: None = Depends(csrf_protect)):
    form = await request.form()
    me = (form.get("me") or "").split(":")           # "c:<character id>" or "k:<coterie id>"
    with get_db() as conn:
        try:
            bn.propose(conn, user["id"], form.get("side") or "", _int(me[1]) if me[0] == "c" and len(me) > 1 else None,
                       _int(me[1]) if me[0] == "k" and len(me) > 1 else None, _other(form), form.get("size") or "",
                       form.get("tier") or "", form.get("description") or "")
            return _go(request, "/boons", "Recorded. If the other party is on the server they'll be asked to confirm it.")
        except ValueError as e:
            return _go(request, "/boons", str(e), "error")


def _act(fn):
    async def handler(request: Request, boon_id: int, user: dict = Depends(require_auth), _: None = Depends(csrf_protect)):
        form = await request.form()
        with get_db() as conn:
            try:
                return _go(request, "/boons", fn(conn, boon_id, user["id"], form) or "Done.")
            except ValueError as e:
                return _go(request, "/boons", str(e), "error")
    return handler


player_router.post("/boons/{boon_id}/accept")(_act(lambda c, i, u, f: bn.respond(c, i, u, True)))
player_router.post("/boons/{boon_id}/decline")(_act(lambda c, i, u, f: bn.respond(c, i, u, False)))
player_router.post("/boons/{boon_id}/withdraw")(_act(lambda c, i, u, f: (bn.withdraw(c, i, u), "Withdrawn.")[1]))
player_router.post("/boons/{boon_id}/call")(_act(lambda c, i, u, f: (bn.call_in(c, i, u, f.get("note") or ""), "Marked as called in.")[1]))
player_router.post("/boons/{boon_id}/satisfied")(_act(lambda c, i, u, f: (bn.close(c, i, u, "discharged", f.get("note") or ""), "Closed — satisfied.")[1]))
player_router.post("/boons/{boon_id}/forgive")(_act(lambda c, i, u, f: (bn.close(c, i, u, "forgiven", f.get("note") or ""), "Closed — excused.")[1]))


@staff_router.get("", response_class=HTMLResponse)
async def staff_page(request: Request, user: dict = Depends(require_permission("manage_boons"))):
    with get_db() as conn:
        ctx = dict(live=[b for b in bn.list_all(conn) if b["status"] in bn.LIVE], recent=[b for b in bn.list_all(conn) if b["status"] not in bn.LIVE][:20],
                   characters=list_characters(conn, queue="approved"), coteries=co.list_all(conn, "active"), tiers=bn.TIERS, sizes=bn.SIZES)
    return templates.TemplateResponse(request, "staff/boons.html", _ctx(request, **ctx))


@staff_router.post("/add")
async def staff_add(request: Request, user: dict = Depends(require_permission("manage_boons")), _: None = Depends(csrf_protect)):
    f = await request.form()
    with get_db() as conn:
        try:
            bn.staff_add(conn, str(user["id"]),
                         {"character_id": _int(f.get("creditor_character_id")), "coterie_id": _int(f.get("creditor_coterie_id")), "name": f.get("creditor_name") or ""},
                         {"character_id": _int(f.get("debtor_character_id")), "coterie_id": _int(f.get("debtor_coterie_id")), "name": f.get("debtor_name") or ""},
                         f.get("size") or "", f.get("tier") or "", f.get("description") or "")
            return _go(request, "/staff/boons", "Boon recorded.")
        except ValueError as e:
            return _go(request, "/staff/boons", str(e), "error")


@staff_router.post("/{boon_id}/close")
async def staff_close(request: Request, boon_id: int, user: dict = Depends(require_permission("manage_boons")), _: None = Depends(csrf_protect)):
    f = await request.form()
    with get_db() as conn:
        try:
            bn.staff_close(conn, boon_id, str(user["id"]), f.get("how") or "", f.get("note") or "")
            return _go(request, "/staff/boons", "Closed.")
        except ValueError as e:
            return _go(request, "/staff/boons", str(e), "error")
