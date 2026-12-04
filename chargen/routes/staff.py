"""staff.py — staff site: dashboard, review queue, character review, creation toggles."""
from .. import restrictions as _restrictions
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from ..db import (
    apply_predator_unlocks, low_clans_from_form, approve_character, chargen_stats, predator_locks, get_character, get_db, get_settings,
    list_characters, reject_character, start_review, tier_budget, upsert_settings,
)
from ..deps import csrf_protect, require_permission, require_staff
from ..review_warnings import review_warnings
from ..main import _ctx, templates
from .player import STATE_LABELS, char_state
from .player import _V5_DISCIPLINES as _v5_disciplines_list


def _v5_disciplines():
    return _v5_disciplines_list

router = APIRouter(prefix="/staff", tags=["staff"])

TIERS = ("mortal", "ghoul", "fledgling", "thinblood", "neonate", "ancilla")


def _flash(request: Request, message: str, kind: str = "success") -> None:
    request.session["flash"] = [{"kind": kind, "message": message}]


@router.get("", response_class=HTMLResponse)
async def dashboard(request: Request, user: dict = Depends(require_staff)):
    with get_db() as conn:
        stats = chargen_stats(conn)
        cs = dict(get_settings(conn) or {})
        pending = list_characters(conn, queue="pending")[:8]
        from .. import staff_tools as _stt
        n_todo = len(_stt.queue(conn)); n_out = len(_stt.readiness(conn))
        n_reports = len(_stt.reports(conn, "open"))
    return templates.TemplateResponse(request, "staff/dashboard.html", _ctx(
        request, stats=stats, pending=pending, n_todo=n_todo, n_out=n_out, n_reports=n_reports,
        backup_health=__import__('chargen.backup', fromlist=['health']).health(), cs=cs))


@router.get("/settings", response_class=HTMLResponse)
async def settings_page(request: Request, user: dict = Depends(require_permission("manage_settings"))):
    """Everything staff may change about how the chronicle runs. Technical controls stay on the dev site."""
    with get_db() as conn:
        cs = dict(get_settings(conn) or {})
        locks = predator_locks(conn)
        budgets = {t: tier_budget(cs, t) for t in TIERS}
    return templates.TemplateResponse(request, "staff/settings.html", _ctx(
        request, cs=cs, predator_locks=locks, budgets=budgets, tiers=TIERS, legacy_modes=__import__('chargen.legacy', fromlist=['x']).MODES))


@router.post("/notifications")
async def save_notifications(request: Request, user: dict = Depends(require_permission("manage_settings")), _: None = Depends(csrf_protect)):
    form = await request.form()
    with get_db() as conn:
        upsert_settings(conn, actor_id=str(user["id"]), notify_enabled=1 if form.get("notify_enabled") == "on" else 0,
                        notify_dm=1 if form.get("notify_dm") == "on" else 0,
                        claim_reminder_hours=max(0, min(168, int(form.get("claim_reminder_hours") or 0) if str(form.get("claim_reminder_hours") or "0").isdigit() else 0)))
    _flash(request, "Notification settings saved.")
    return RedirectResponse(url="/staff/settings#notifications", status_code=303)


@router.post("/settings")
async def save_settings(request: Request, user: dict = Depends(require_permission("manage_settings")),
                        _: None = Depends(csrf_protect)):
    """Staff-level creation toggles: In Memoriam, creation mode, character cap.
    (Ruleset, sheet requirement and budgets live on the dev site.)"""
    form = await request.form()
    try:
        cap = max(0, min(20, int(form.get("max_chars_per_player") or 0)))
    except ValueError:
        cap = 2
    with get_db() as conn:
        upsert_settings(conn, actor_id=str(user["id"]),
                        in_memoriam_enabled=1 if form.get("in_memoriam_enabled") == "on" else 0,
                        creation_mode=form.get("creation_mode") or "guided",
                        max_chars_per_player=cap,
                        optional_occult_rules=1 if form.get("optional_occult_rules") == "on" else 0,
                        creation_max_dots=max(1, min(5, int(form.get("creation_max_dots") or 4))),
                        creation_max_disc=max(1, min(5, int(form.get("creation_max_disc") or 4))),
                        **_restrictions.form_values(form),
                        **({"low_clans": _lc} if (_lc := low_clans_from_form(form)) is not None else {}))
        apply_predator_unlocks(conn, form, str(user["id"]))
    _flash(request, "Chronicle settings saved.")
    return RedirectResponse(url="/staff/settings", status_code=303)


@router.get("/roster", response_class=HTMLResponse)
async def roster(request: Request, user: dict = Depends(require_staff)):
    """Every approved character: active ones sortable/searchable, retired and dead collapsed.
    (Ported from Enoch's staff roster.) Pending and draft sheets live in the Review Queue."""
    with get_db() as conn:
        chars = [c for c in list_characters(conn, queue="approved")]
    active = [c for c in chars if c["status"] == "active"]
    retired = [c for c in chars if c["status"] == "retired"]
    dead = [c for c in chars if c["status"] == "dead"]
    return templates.TemplateResponse(request, "staff/roster.html", _ctx(
        request, active=active, retired=retired, dead=dead))


@router.get("/characters", response_class=HTMLResponse)
async def character_queue(request: Request, queue: str = "pending",
                          user: dict = Depends(require_staff)):
    if queue not in ("pending", "drafts", "approved", "all"):
        queue = "pending"
    with get_db() as conn:
        chars = list_characters(conn, queue=None if queue == "all" else queue)
    return templates.TemplateResponse(request, "staff/characters.html", _ctx(
        request, chars=chars, queue=queue))


@router.get("/characters/{character_id}", response_class=HTMLResponse)
async def review(request: Request, character_id: int, user: dict = Depends(require_staff)):
    with get_db() as conn:
        c = get_character(conn, character_id)
        if not c:
            raise HTTPException(status_code=404)
        owner = conn.execute("SELECT username FROM player_profiles WHERE discord_id=?",
                             (c["discord_id"],)).fetchone()
        if not c.get("is_approved") and not c.get("is_draft"):
            start_review(conn, character_id, str(user["id"]))
            c = get_character(conn, character_id)
        warnings = review_warnings(c, c.get("sheet_json") or {}, dict(get_settings(conn) or {}))
        from .. import companions as _cp
        warnings += [{"level": "check", "text": f"Still to build: {t}"} for t in _cp.to_build(conn, c)]
    return templates.TemplateResponse(request, "staff/review.html", _ctx(
        request, c=c, owner=(owner or {}).get("username"), state=char_state(c),
        sheet=c.get("sheet_json") or {}, v5_disciplines=_v5_disciplines(), warnings=warnings))


@router.post("/characters/{character_id}/approve")
async def approve(request: Request, character_id: int, user: dict = Depends(require_permission("review_characters")),
                  _: None = Depends(csrf_protect)):
    with get_db() as conn:
        c = approve_character(conn, character_id, str(user["id"]))
    _flash(request, f"{c['name']} approved.")
    return RedirectResponse(url="/staff/characters?queue=pending", status_code=303)


@router.post("/characters/{character_id}/reject")
async def reject(request: Request, character_id: int, user: dict = Depends(require_permission("review_characters")),
                 _: None = Depends(csrf_protect)):
    form = await request.form()
    reason = (form.get("reason") or "").strip()
    sections = [x.strip()[:40] for x in form.getlist("sections") if x.strip()][:12]
    if not reason:
        _flash(request, "Give the player a reason when returning a character.", "error")
        return RedirectResponse(url=f"/staff/characters/{character_id}", status_code=303)
    if sections:
        reason = f"{reason}\n\nPlease revisit: {', '.join(sections)}."
    with get_db() as conn:
        c = reject_character(conn, character_id, str(user["id"]), reason)
    _flash(request, f"{c['name']} returned to the player.", "info")
    return RedirectResponse(url="/staff/characters?queue=pending", status_code=303)


@router.get("/characters/{character_id}/print", response_class=HTMLResponse)
async def staff_print(request: Request, character_id: int, user: dict = Depends(require_staff)):
    from .player import _V5_ATTRIBUTES, _V5_DISCIPLINES, _V5_SKILLS
    with get_db() as conn:
        char = get_character(conn, character_id)
    if not char:
        raise HTTPException(status_code=404)
    return templates.TemplateResponse(request, "player/character_print.html", _ctx(
        request, char=char, v5_attributes=_V5_ATTRIBUTES, v5_skills=_V5_SKILLS,
        v5_disciplines=_V5_DISCIPLINES, back_url=f"/staff/characters/{character_id}"))


@router.get("/characters/{character_id}/export/{kind}.json")
async def staff_export(character_id: int, kind: str, user: dict = Depends(require_staff)):
    from .player import export_response
    if kind not in ("inconnu", "foundry"):
        raise HTTPException(status_code=404)
    with get_db() as conn:
        char = get_character(conn, character_id)
    if not char:
        raise HTTPException(status_code=404)
    return export_response(char, kind)


@router.get("/characters/{character_id}/sheet.pdf")
async def staff_sheet_pdf(character_id: int, user: dict = Depends(require_staff)):
    from .player import pdf_response
    with get_db() as conn:
        char = get_character(conn, character_id)
    if not char:
        raise HTTPException(status_code=404)
    return pdf_response(char)


@router.post("/characters/{character_id}/set-ingrained")
async def set_ingrained(request: Request, character_id: int, user: dict = Depends(require_permission("review_characters")),
                        _: None = Depends(csrf_protect)):
    """Staff grant or clear the Ingrained Discipline Flaw and name its Discipline.
    The flaw lets the player buy up to three ranks of extra powers in that Discipline from their normal XP
    (no sheet slot); it is spent through XP spends, not at creation."""
    from ..db import update_character, write_audit
    from ..v5_traits import V5_DISCIPLINES
    form = await request.form()
    raw = (form.get("discipline") or "").strip()
    valid = {k for k, _l in V5_DISCIPLINES}
    if raw and raw not in valid:
        raise HTTPException(status_code=400, detail="Unknown Discipline")
    with get_db() as conn:
        c = get_character(conn, character_id)
        if not c:
            raise HTTPException(status_code=404)
        update_character(conn, character_id, has_ingrained_flaw=1 if raw else 0,
                         ingrained_discipline=raw or None)
        write_audit(conn, str(user["id"]), "set_ingrained_discipline", "character", character_id,
                    before={"ingrained_discipline": c.get("ingrained_discipline")},
                    after={"ingrained_discipline": raw or None})
    _flash(request, "Ingrained Discipline Flaw set." if raw else "Ingrained Discipline Flaw cleared.")
    return RedirectResponse(url=f"/staff/characters/{character_id}", status_code=303)
