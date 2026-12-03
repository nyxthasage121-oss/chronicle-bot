"""Coterie pages: players found and build coteries; staff sign off and manage them."""
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from .. import blanking
from .. import coterie as co
from .. import sites
from ..db import get_character, get_db, list_characters, list_player_characters, upsert_settings
from ..deps import csrf_protect, require_auth, require_permission, require_staff
from ..main import _ctx, templates

player_router = APIRouter(tags=["coterie"])
staff_router = APIRouter(prefix="/staff/coteries", tags=["coterie-staff"])


def _flash(request: Request, message: str, kind: str = "success") -> None:
    request.session["flash"] = [{"kind": kind, "message": message}]


def _int(v, default=0) -> int:
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def _mine(conn, coterie_id: int, user: dict) -> dict | None:
    """The user's own character that sits in this coterie (None if they have none there)."""
    for ch in list_player_characters(conn, user["id"]):
        if co.is_member(conn, coterie_id, ch["id"]):
            return ch
    return None


def _go(request, url, msg, kind="success"):
    _flash(request, msg, kind)
    return RedirectResponse(url=url, status_code=303)


# ── Player ───────────────────────────────────────────────────────────────────

@player_router.get("/coteries", response_class=HTMLResponse)
async def coteries_home(request: Request, user: dict = Depends(require_auth)):
    with get_db() as conn:
        mine = list_player_characters(conn, user["id"])
        free = [c for c in mine if c.get("is_approved") and co.free_to_join(conn, c["id"])]
        ctx = dict(coteries=co.list_for_player(conn, user["id"]), invites=co.invites_for_player(conn, user["id"]), founders=free,
                   site_options=sites.claimable(conn), site_warnings=sites.info_for_picker(conn))
    return templates.TemplateResponse(request, "player/coteries.html", _ctx(request, **ctx))


@player_router.post("/coteries")
async def coterie_create(request: Request, user: dict = Depends(require_auth), _: None = Depends(csrf_protect)):
    form = await request.form()
    with get_db() as conn:
        ch = get_character(conn, _int(form.get("character_id")))
        if not ch or ch["discord_id"] != user["id"]:
            raise HTTPException(status_code=404)
        try:
            site_id = _int(form.get("site_id")) or None
            c = co.create(conn, ch, form.get("name"), form.get("concept"), form.get("description"), form.get("acquainted") == "on", site_id)
            heads_up = sites.warnings_for(conn, site_id, c["id"]) if site_id else []
        except ValueError as e:
            return _go(request, "/coteries", str(e), "error")
    msg = "Coterie founded. Invite the other members next."
    if heads_up:
        msg += " Heads up: " + "; ".join(heads_up) + ". That doesn't mean they hold your site or you theirs. Staff sort it out at sign-off."
    return _go(request, f"/coteries/{c['id']}", msg)


@player_router.get("/coteries/{coterie_id}", response_class=HTMLResponse)
async def coterie_page(request: Request, coterie_id: int, user: dict = Depends(require_auth)):
    is_staff = bool(request.session.get("is_staff") or request.session.get("is_dev"))
    with get_db() as conn:
        c = co.get(conn, coterie_id)
        me = _mine(conn, coterie_id, user)
        if not c or c["status"] != "active" or (not me and not is_staff):
            raise HTTPException(status_code=404)
        candidates = [x for x in list_characters(conn, queue="approved") if co.free_to_join(conn, x["id"])
                      and x["discord_id"] != user["id"]] if me and co.is_leader(conn, coterie_id, me["id"]) else []
        ctx = dict(co=c, me=me, leader=bool(me and co.is_leader(conn, coterie_id, me["id"])), members=co.members(conn, coterie_id),
                   traits=co.traits(conn, coterie_id), sheet=co.sheet(conn, coterie_id), budget=co.budget(conn, coterie_id), avail=co.available(conn, coterie_id),
                   site=sites.get(conn, c["site_id"]) if c["site_id"] else None, site_options=sites.claimable(conn),
                   site_warnings=sites.warnings_for(conn, c["site_id"], coterie_id) if c["site_id"] else [],
                   invites=co.invites_for_coterie(conn, coterie_id), candidates=candidates, cap=co.max_members(conn), min_cap=co.min_members(conn),
                   shared_bgs=blanking.coterie_backgrounds(conn, coterie_id), advances=co.advances(conn, coterie_id), avail_all=co.available(conn, coterie_id), my_backgrounds=[b for b in ((me or {}).get("sheet_json") or {}).get("backgrounds", []) if isinstance(b, dict)])
    return templates.TemplateResponse(request, "player/coterie.html", _ctx(request, **ctx))


def _member_action(fn):
    """Decorator-free helper: run fn(conn, c, me, form) for a member, flash result, redirect back."""
    async def handler(request: Request, coterie_id: int, user: dict = Depends(require_auth), _: None = Depends(csrf_protect)):
        form = await request.form()
        with get_db() as conn:
            me = _mine(conn, coterie_id, user)
            if not me:
                raise HTTPException(status_code=404)
            try:
                msg = fn(conn, coterie_id, me, form, user)
                return _go(request, f"/coteries/{coterie_id}", msg or "Done.")
            except ValueError as e:
                return _go(request, f"/coteries/{coterie_id}", str(e), "error")
    return handler


def _need_leader(conn, cid, me):
    if not co.is_leader(conn, cid, me["id"]):
        raise ValueError("Only the coterie's leader can do that.")


def _a_dots(conn, cid, me, f, u):
    co.add_free_dots(conn, cid, me["id"], f.get("kind") or "", f.get("name"), _int(f.get("dots"), 1)); return "Dots added."
def _a_personal(conn, cid, me, f, u):
    co.add_personal_dots(conn, cid, me["id"], _int(f.get("dots"), 1)); return "Donated to the pool. Staff will confirm they were spare dots."
def _a_site(conn, cid, me, f, u):
    _need_leader(conn, cid, me)
    co._forming(conn, cid)
    sites.set_claim(conn, cid, _int(f.get("site_id")) or None, u["id"])
    warn = sites.warnings_for(conn, _int(f.get("site_id")), cid)
    return "Site saved." + (" Heads up: " + "; ".join(warn) + "." if warn else "")
def _a_agree(conn, cid, me, f, u):
    co.agree(conn, cid, me["id"]); return "You've agreed to the sheet."
def _a_flaw(conn, cid, me, f, u):
    co.add_flaw(conn, cid, f.get("name"), _int(f.get("dots"), 1)); return "Flaw added."
def _a_remove(conn, cid, me, f, u):
    co.remove_trait(conn, cid, _int(f.get("trait_id"))); return "Removed."
def _a_submit(conn, cid, me, f, u):
    co.submit(conn, cid, u["id"]); return "Sent to staff for sign-off."
def _a_invite(conn, cid, me, f, u):
    _need_leader(conn, cid, me); co.invite(conn, cid, _int(f.get("character_id")), u["id"]); return "Invitation sent."
def _a_cancel(conn, cid, me, f, u):
    _need_leader(conn, cid, me); co.cancel_invite(conn, _int(f.get("invite_id")), cid); return "Invitation cancelled."
def _a_details(conn, cid, me, f, u):
    _need_leader(conn, cid, me); co.update_details(conn, cid, f.get("name"), f.get("concept"), f.get("description")); return "Saved."
def _a_leave(conn, cid, me, f, u):
    co.leave(conn, cid, me["id"], u["id"]); return "You left the coterie."
def _a_donate(conn, cid, me, f, u):
    co.request_donation(conn, cid, me["id"], f.get("background") or "", _int(f.get("dots"), 1)); return "Sent to staff to approve."


def _a_blank(conn, cid, me, f, u):
    return blanking.blank_coterie(conn, cid, f.get("name") or "", _int(f.get("dots"), 1), u["id"])


def _a_advance(conn, cid, me, f, u):
    co.request_advance(conn, cid, me["id"], f.get("kind") or "", f.get("name"), f.get("project") or "")
    return "Sent to staff. Staff confirm the project was completed before the dot is added."
def _a_cancel_adv(conn, cid, me, f, u):
    co.cancel_advance(conn, _int(f.get("advance_id")), me["id"]); return "Request cancelled."


for _path, _fn in {"blank": _a_blank, "site": _a_site, "advance": _a_advance, "cancel-advance": _a_cancel_adv, "dots": _a_dots, "flaw": _a_flaw, "personal": _a_personal, "agree": _a_agree, "remove": _a_remove, "submit": _a_submit, "invite": _a_invite,
                   "cancel-invite": _a_cancel, "details": _a_details, "leave": _a_leave, "donate": _a_donate}.items():
    player_router.post(f"/coteries/{{coterie_id}}/{_path}")(_member_action(_fn))


@player_router.post("/coteries/invites/{invite_id}/{answer}")
async def invite_answer(request: Request, invite_id: int, answer: str, user: dict = Depends(require_auth),
                        _: None = Depends(csrf_protect)):
    if answer not in ("accept", "decline"):
        raise HTTPException(status_code=404)
    with get_db() as conn:
        try:
            r = co.respond_invite(conn, invite_id, user["id"], answer == "accept")
        except ValueError as e:
            return _go(request, "/coteries", str(e), "error")
    return _go(request, "/coteries", {"joined": "You joined the coterie.", "declined": "Invitation declined.",
                                      "awaiting_staff": "Accepted. Staff will confirm because this coterie is already active."}[r])


# ── Staff ────────────────────────────────────────────────────────────────────

@staff_router.get("", response_class=HTMLResponse)
async def staff_coteries(request: Request, user: dict = Depends(require_permission("manage_coteries"))):
    with get_db() as conn:
        allc = co.list_all(conn)
        for c in allc:
            c["sheet"] = co.sheet(conn, c["id"]); c["traits"] = co.traits(conn, c["id"]); c["members"] = co.members(conn, c["id"])
            c["site"] = sites.get(conn, c["site_id"]) if c["site_id"] else None
            c["site_warnings"] = sites.warnings_for(conn, c["site_id"], c["id"]) if c["site_id"] else []
        ctx = dict(coteries=allc, signoff=[c for c in allc if c["creation_state"] == "submitted"],
                   requests=co.pending_member_requests(conn), site_options=sites.claimable(conn), pending_advances=co.advances(conn, None, "pending"), donations=co.pending_donations(conn), cap=co.max_members(conn), min_cap=co.min_members(conn),
                   rules=co.pool_rules(conn, 4), small_group=bool(co.setting(conn, "coterie_small_group_bonus", 0)))
    return templates.TemplateResponse(request, "staff/coteries.html", _ctx(request, **ctx))


def _staff_action(fn):
    async def handler(request: Request, user: dict = Depends(require_permission("manage_coteries")), _: None = Depends(csrf_protect)):
        form = await request.form()
        with get_db() as conn:
            try:
                msg = fn(conn, form, str(user["id"]))
                return _go(request, "/staff/coteries", msg or "Done.")
            except ValueError as e:
                return _go(request, "/staff/coteries", str(e), "error")
    return handler


_S = {
    "approve": lambda c, f, u: (co.approve(c, _int(f.get("coterie_id")), u), "Coterie signed off.")[1],
    "return": lambda c, f, u: (co.send_back(c, _int(f.get("coterie_id")), u, f.get("reason") or ""), "Sent back to the members.")[1],
    "request": lambda c, f, u: (co.decide_member_request(c, _int(f.get("invite_id")), u, f.get("decision") == "approve", f.get("reason") or "", f.get("charge_xp") == "on"), "Done.")[1],
    "donation": lambda c, f, u: (co.decide_donation(c, _int(f.get("trait_id")), u, f.get("decision") == "approve"), "Done.")[1],
    "trait": lambda c, f, u: (co.staff_set_trait_status(c, _int(f.get("trait_id")), f.get("status") or "", u), "Updated.")[1],
    "grant": lambda c, f, u: (co.staff_grant(c, _int(f.get("coterie_id")), f.get("kind") or "", f.get("name"), _int(f.get("dots"), 1), u, f.get("note") or ""), "Granted.")[1],
    "remove-member": lambda c, f, u: (co.leave(c, _int(f.get("coterie_id")), _int(f.get("character_id")), u), "Member removed.")[1],
    "rename": lambda c, f, u: (co.update_details(c, _int(f.get("coterie_id")), f.get("name"), f.get("concept"), f.get("description")), "Coterie updated.")[1],
    "move": lambda c, f, u: (sites.assign(c, u, _int(f.get("site_id")), _int(f.get("coterie_id"))), "Coterie moved.")[1],
    "disband": lambda c, f, u: (co.disband(c, _int(f.get("coterie_id")), u), "Coterie disbanded.")[1],
    "advance": lambda c, f, u: (co.decide_advance(c, _int(f.get("advance_id")), u, f.get("decision") == "approve",
                                                  f.get("project_done") == "on", f.get("reason") or ""), "Done.")[1],
    "rules": lambda c, f, u: (upsert_settings(c, actor_id=u,
        coterie_free_dots_per_member=max(0, min(5, _int(f.get("per_member"), 1))), coterie_small_group_bonus=1 if f.get("small_group") == "on" else 0,
        coterie_bonus_pool=max(0, min(10, _int(f.get("bonus_pool")))), coterie_flaw_cap=max(0, min(20, _int(f.get("flaw_cap")))),
        coterie_domain_creation_cap=max(1, min(5, _int(f.get("domain_cap"), 5))), coterie_multi_allowed=1 if f.get("multi") == "on" else 0,
        coterie_donation_cap=max(0, min(10, _int(f.get("donation_cap"), 0)))), "Coterie rules saved.")[1],
    "min": lambda c, f, u: (upsert_settings(c, actor_id=u, coterie_min_members=max(1, min(20, _int(f.get("coterie_min_members"), 3)))), "Minimum saved.")[1],
    "cap": lambda c, f, u: (upsert_settings(c, actor_id=u, coterie_max_members=max(2, min(20, _int(f.get("coterie_max_members"), 6)))), "Member limit saved.")[1],
}
for _path, _fn in _S.items():
    staff_router.post(f"/{_path}")(_staff_action(_fn))


@staff_router.post("/restore-blanks")
async def restore_blanks(request: Request, user: dict = Depends(require_permission("manage_coteries")), _: None = Depends(csrf_protect)):
    form = await request.form()
    with get_db() as conn:
        n = blanking.restore(conn, str(user["id"]), coterie_id=_int(form.get("coterie_id")) or None)
    return _go(request, "/staff/coteries", f"Restored {n} blanked Background entr{'y' if n == 1 else 'ies'}.")
