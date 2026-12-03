"""Retainers, Mawla / Mawlai and famuli on a character, plus the staff animal catalog."""
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from .. import companions as cp
from .. import v5_traits as v
from ..db import get_character_for_player, get_db, get_settings, upsert_settings
from ..deps import csrf_protect, require_auth, require_permission, require_staff
from ..main import _ctx, templates

player_router = APIRouter(tags=["companions"])
staff_router = APIRouter(prefix="/staff/familiars", tags=["companions-staff"])


def _go(request, url, msg, kind="success"):
    request.session["flash"] = [{"kind": kind, "message": msg}]
    return RedirectResponse(url=url, status_code=303)


def _own(conn, character_id, user):
    char = get_character_for_player(conn, character_id, user["id"])
    if not char:
        raise HTTPException(status_code=404)
    return char


def _page(request, conn, char, edit=None, form=None):
    from .player import _CLANS
    clans = [(c, n) for c, n in _CLANS if c in v.CLAN_DISCIPLINES]
    return templates.TemplateResponse(request, "player/companions.html", _ctx(
        request, c=char, companions=cp.list_for(conn, char["id"]), allowance=cp.allowance(conn, char), edit=edit, form=form or {},
        to_build=cp.to_build(conn, char), group_sizes={d: cp.group_size(conn, d) for d in (2, 3)}, today=cp.today(),
        attrs=v.V5_ATTRIBUTES, skills=v.V5_SKILLS, discs=v.V5_DISCIPLINES, templates_=v.MORTAL_TEMPLATES,
        tiers=cp.MAWLA_TIERS, clans=clans, elder_note=cp.ELDER_NOTE, mawla_spreads=v.V5_DISCIPLINE_SPREADS,
        attr_spread=v.V5_ATTRIBUTE_SPREAD, skill_spreads=v.V5_SKILL_SPREADS))


@player_router.get("/characters/{character_id}/companions", response_class=HTMLResponse)
async def companions_page(request: Request, character_id: int, edit: int = 0, user: dict = Depends(require_auth)):
    with get_db() as conn:
        char = _own(conn, character_id, user)
        comp = cp.get(conn, edit, user["id"]) if edit else None
        return _page(request, conn, char, edit=comp if comp and comp["parent_character_id"] == character_id else None)


@player_router.post("/characters/{character_id}/companions")
async def companion_create(request: Request, character_id: int, user: dict = Depends(require_auth), _: None = Depends(csrf_protect)):
    form = await request.form()
    with get_db() as conn:
        char = _own(conn, character_id, user)
        try:
            cp.save(conn, char, form)
        except ValueError as e:
            request.session["flash"] = [{"kind": "error", "message": str(e)}]
            return _page(request, conn, char, form=dict(form))
    return _go(request, f"/characters/{character_id}/companions", "Added.")


@player_router.post("/characters/{character_id}/mawla/start")
async def mawla_start(request: Request, character_id: int, user: dict = Depends(require_auth), _: None = Depends(csrf_protect)):
    form = await request.form()
    with get_db() as conn:
        char = _own(conn, character_id, user)
        try:
            sheet_id = cp.start_mawla(conn, char, form.get("tier") or "", form.get("group_name") or "")
        except ValueError as e:
            return _go(request, f"/characters/{character_id}/companions", str(e), "error")
    return RedirectResponse(url=f"/characters/{sheet_id}/resume-draft", status_code=303)


@player_router.post("/companions/{companion_id}/edit")
async def companion_edit(request: Request, companion_id: int, user: dict = Depends(require_auth), _: None = Depends(csrf_protect)):
    form = await request.form()
    with get_db() as conn:
        comp = cp.get(conn, companion_id, user["id"])
        if not comp:
            raise HTTPException(status_code=404)
        char = _own(conn, comp["parent_character_id"], user)
        try:
            cp.save(conn, char, form, companion_id)
        except ValueError as e:
            request.session["flash"] = [{"kind": "error", "message": str(e)}]
            return _page(request, conn, char, edit=comp, form=dict(form))
    return _go(request, f"/characters/{char['id']}/companions", "Saved.")


@player_router.post("/companions/{companion_id}/delete")
async def companion_delete(request: Request, companion_id: int, user: dict = Depends(require_auth), _: None = Depends(csrf_protect)):
    with get_db() as conn:
        comp = cp.get(conn, companion_id, user["id"])
        if not comp:
            raise HTTPException(status_code=404)
        cp.delete(conn, companion_id)
    return _go(request, f"/characters/{comp['parent_character_id']}/companions", "Removed.")


@player_router.post("/companions/{companion_id}/blank")
async def companion_blank(request: Request, companion_id: int, user: dict = Depends(require_auth), _: None = Depends(csrf_protect)):
    with get_db() as conn:
        comp = cp.get(conn, companion_id, user["id"])
        if not comp:
            raise HTTPException(status_code=404)
        msg = cp.blank(conn, companion_id)
    return _go(request, f"/characters/{comp['parent_character_id']}", msg)


@player_router.get("/characters/{character_id}/familiars", response_class=HTMLResponse)
async def familiars_page(request: Request, character_id: int, user: dict = Depends(require_auth)):
    with get_db() as conn:
        char = _own(conn, character_id, user)
        return templates.TemplateResponse(request, "player/familiars.html", _ctx(
            request, c=char, catalog=cp.catalog(conn, player=True), bonded=cp.bonded(conn, character_id),
            can_bond=char.get("character_type") == "kindred" and cp.animalism(char) >= 1))


@player_router.post("/characters/{character_id}/familiars/bond")
async def familiar_bond(request: Request, character_id: int, user: dict = Depends(require_auth), _: None = Depends(csrf_protect)):
    form = await request.form()
    with get_db() as conn:
        char = _own(conn, character_id, user)
        try:
            cp.bond(conn, char, int(form.get("familiar_id") or 0), form.get("name") or "", form.get("notes") or "")
        except ValueError as e:
            return _go(request, f"/characters/{character_id}/familiars", str(e), "error")
    return _go(request, f"/characters/{character_id}/familiars", "Bonded.")


@player_router.post("/familiars/bonds/{bond_id}/unbond")
async def familiar_unbond(request: Request, bond_id: int, user: dict = Depends(require_auth), _: None = Depends(csrf_protect)):
    with get_db() as conn:
        cid = cp.unbond(conn, bond_id, user["id"])
    if not cid:
        raise HTTPException(status_code=404)
    return _go(request, f"/characters/{cid}/familiars", "Released.")


@staff_router.get("", response_class=HTMLResponse)
async def staff_animals(request: Request, edit: int = 0, user: dict = Depends(require_permission("manage_companions"))):
    with get_db() as conn:
        return templates.TemplateResponse(request, "staff/familiars.html", _ctx(
            request, catalog=cp.catalog(conn), homebrew=cp.homebrew_enabled(conn), group_size=int((get_settings(conn) or {}).get('mawlai_group_size') or 0), edit=cp.get_animal(conn, edit) if edit else None))


@staff_router.post("/toggle")
async def staff_toggle(request: Request, user: dict = Depends(require_permission("manage_settings")), _: None = Depends(csrf_protect)):
    form = await request.form()
    with get_db() as conn:
        upsert_settings(conn, actor_id=str(user["id"]), homebrew_animals_enabled=1 if form.get("homebrew_animals_enabled") == "on" else 0)
    return _go(request, "/staff/familiars", "Saved.")


@staff_router.post("/mawlai")
async def staff_mawlai(request: Request, user: dict = Depends(require_permission("manage_settings")), _: None = Depends(csrf_protect)):
    form = await request.form()
    try:
        n = max(0, min(12, int(form.get("mawlai_group_size") or 0)))
    except ValueError:
        n = 0
    with get_db() as conn:
        upsert_settings(conn, actor_id=str(user["id"]), mawlai_group_size=n)
    return _go(request, "/staff/familiars", "Saved.")


@staff_router.post("/save")
async def staff_save(request: Request, user: dict = Depends(require_permission("manage_companions")), _: None = Depends(csrf_protect)):
    form = await request.form()
    try:
        fid = int(form.get("id") or 0) or None
    except ValueError:
        fid = None
    with get_db() as conn:
        try:
            cp.save_animal(conn, form, str(user["id"]), fid)
        except ValueError as e:
            return _go(request, "/staff/familiars", str(e), "error")
    return _go(request, "/staff/familiars", "Saved.")


@staff_router.post("/{familiar_id}/delete")
async def staff_delete(request: Request, familiar_id: int, user: dict = Depends(require_permission("manage_companions")), _: None = Depends(csrf_protect)):
    with get_db() as conn:
        ok = cp.delete_animal(conn, familiar_id)
    return _go(request, "/staff/familiars", "Removed." if ok else "Corebook animals can't be removed.", "success" if ok else "error")
