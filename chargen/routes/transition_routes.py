"""Ask the Storyteller to turn a mortal into a ghoul, or a mortal/ghoul into Kindred (the Embrace)."""
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from .. import transitions as tr
from .. import predator
from .. import v5_traits as v5
from ..db import get_character_for_player, get_db, get_settings, list_characters, upsert_settings
from ..deps import csrf_protect, require_auth, require_permission, require_staff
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


def _creation(form):
    import json
    try:
        d = json.loads(form.get("creation") or "{}")
        return d if isinstance(d, dict) else {}
    except ValueError:
        return {}


def _plan(conn, char, form):
    kind = (form.get("kind") or "").strip()
    return kind, tr.plan(conn, char, kind, sire_id=_int(form.get("sire_id")), sire_name=form.get("sire_name") or "",
                         sire_clan=form.get("sire_clan") or "", sire_generation=_int(form.get("sire_generation")),
                         domitor=form.get("domitor") or "", domitor_clan=form.get("domitor_clan") or "",
                         discipline=form.get("discipline") or "", power=form.get("power") or "",
                         outcome=form.get("outcome") or "clan", bane_choice=form.get("bane_choice") or "standard",
                         creation=_creation(form))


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
        ctx = dict(c=c, kindred=kindred, clan_discs={k: [{"key": d, "label": dict(v5.V5_DISCIPLINES)[d]} for d in ds] for k, ds in v5.CLAN_DISCIPLINES.items()},
                   lvl1={d: [x["name"] for x in ps if x["level"] == 1] for d, ps in v5.DISCIPLINE_POWERS.items()},
                   clans=[(k, k.replace("-", " ").title()) for k in v5.CLAN_DISCIPLINES], history=tr.list_requests(conn, character_id=cid))
    return templates.TemplateResponse(request, "player/transition.html", _ctx(request, **ctx))


@player_router.post("/characters/{cid}/transition/preview")
async def preview(request: Request, cid: int, user: dict = Depends(require_auth), _: None = Depends(csrf_protect)):
    form = await request.form()
    with get_db() as conn:
        c = _own(conn, cid, user)
        _, p = _plan(conn, c, form)
    return JSONResponse({k: p.get(k) for k in ("errors", "notes", "new_clan", "new_generation", "new_blood_potency",
                                               "new_humanity", "dropped", "refund_xp", "sire_name", "domitor", "domitor_clan", "bane_options", "bane_choice", "creation_options")})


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
async def staff_page(request: Request, user: dict = Depends(require_permission("manage_transitions"))):
    with get_db() as conn:
        ctx = dict(restricted_predators=list(v5.V5_RESTRICTED_PREDATOR_TYPES), delay=int((get_settings(conn) or {}).get("predator_delay_days") or 60), pending=tr.list_requests(conn, "pending"), recent=[r for r in tr.list_requests(conn) if r["status"] != "pending"][:20])
    return templates.TemplateResponse(request, "staff/transitions.html", _ctx(request, **ctx))


@staff_router.post("/{rid}/approve")
async def staff_approve(request: Request, rid: int, user: dict = Depends(require_permission("manage_transitions")), _: None = Depends(csrf_protect)):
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
async def staff_reject(request: Request, rid: int, user: dict = Depends(require_permission("manage_transitions")), _: None = Depends(csrf_protect)):
    form = await request.form()
    with get_db() as conn:
        try:
            tr.reject(conn, rid, str(user["id"]), form.get("reason") or "")
            _flash(request, "Rejected.")
        except ValueError as e:
            _flash(request, str(e), "error")
    return RedirectResponse(url="/staff/transitions", status_code=303)


@staff_router.post("/delay")
async def staff_delay(request: Request, user: dict = Depends(require_permission("predator_delay")), _: None = Depends(csrf_protect)):
    form = await request.form()
    days = max(0, min(730, _int(form.get("predator_delay_days"), 60)))
    with get_db() as conn:
        upsert_settings(conn, actor_id=str(user["id"]), predator_delay_days=days)
    _flash(request, f"Newly Embraced characters can pick a Predator Type {days} days after the Embrace.")
    return RedirectResponse(url="/staff/transitions", status_code=303)


# ── Predator Type pick (after the Embrace delay) ──────────────────────────────

@player_router.get("/characters/{cid}/predator", response_class=HTMLResponse)
async def predator_page(request: Request, cid: int, user: dict = Depends(require_auth)):
    with get_db() as conn:
        c = _own(conn, cid, user)
        types = predator.available_types(conn)
        ctx = dict(c=c, st=predator.status(conn, c), thin=predator._thin(c), types=types,
                   info={t: v5.V5_PREDATOR_INFO[t] for t in types},
                   disc_labels=dict(v5.V5_DISCIPLINES), skill_labels={k: l for _, ts in v5.V5_SKILLS for k, l in ts},
                   history=[r for r in tr.list_requests(conn, character_id=cid) if r["kind"] == "predator"])
        ctx["disc_opts"] = {t: [v5.predator_grant_options(list(g["options"]), v5.clan_slug(c.get("clan") or ""), None, restrict=g.get("restrict"))
                                if g["kind"] == "discipline" else None for g in ctx["info"][t]["grants"]] for t in types}
    return templates.TemplateResponse(request, "player/predator.html", _ctx(request, **ctx))


def _choices(form):
    import json
    try:
        d = json.loads(form.get("choices") or "{}")
        return d if isinstance(d, dict) else {}
    except ValueError:
        return {}


@player_router.post("/characters/{cid}/predator/preview")
async def predator_preview(request: Request, cid: int, user: dict = Depends(require_auth), _: None = Depends(csrf_protect)):
    form = await request.form()
    with get_db() as conn:
        c = _own(conn, cid, user)
        p = predator.plan(conn, c, form.get("predator_type") or "", _choices(form))
    return JSONResponse({k: p.get(k) for k in ("errors", "benefits", "restricted")})


@player_router.post("/characters/{cid}/predator")
async def predator_submit(request: Request, cid: int, user: dict = Depends(require_auth), _: None = Depends(csrf_protect)):
    form = await request.form()
    with get_db() as conn:
        c = _own(conn, cid, user)
        try:
            predator.request(conn, c, form.get("predator_type") or "", _choices(form), form.get("note") or "")
            _flash(request, "Sent to the Storyteller.")
        except ValueError as e:
            _flash(request, str(e), "error")
    return RedirectResponse(url=f"/characters/{cid}/predator", status_code=303)
