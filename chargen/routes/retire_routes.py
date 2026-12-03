"""retire_routes.py — player Retire button, staff bonus adjustments, Admin retirement/legacy settings."""
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse

from .. import legacy
from ..db import get_character, get_db, get_character_for_player, upsert_settings
from ..deps import csrf_protect, require_auth, require_permission

player_router = APIRouter(tags=["retire"])
staff_router = APIRouter(prefix="/staff", tags=["retire-staff"])


def _flash(request: Request, msg: str, kind: str = "success"):
    request.session["flash"] = [{"kind": kind, "message": msg}]


@player_router.post("/characters/{character_id}/retire")
async def retire(request: Request, character_id: int, user: dict = Depends(require_auth), _: None = Depends(csrf_protect)):
    with get_db() as conn:
        c = get_character_for_player(conn, character_id, user["id"])
        if not c or not c.get("is_approved") or c.get("mawla_of_character_id"):
            raise HTTPException(status_code=404)
        if c.get("status") != "active":
            _flash(request, f"{c['name']} is already {c['status']}.", "error")
            return RedirectResponse(url=f"/characters/{character_id}", status_code=303)
        b = legacy.end_career(conn, c, "retired", str(user["id"]), "Retired by the player")
    _flash(request, f"{c['name']} is retired." + (f" You have a {b['amount']} XP retirement bonus for your next character." if b else "") +
           " Staff can bring them back if you change your mind (until a bonus is used).")
    return RedirectResponse(url=f"/characters/{character_id}", status_code=303)


@staff_router.post("/legacy/{bonus_id}")
async def adjust_bonus(request: Request, bonus_id: int, user: dict = Depends(require_permission("character_status")), _: None = Depends(csrf_protect)):
    f = await request.form()
    try:
        with get_db() as conn:
            legacy.staff_adjust(conn, bonus_id, str(user["id"]), int(f.get("amount") or 0), f.get("action") == "void", f.get("note") or "")
    except (ValueError, TypeError) as e:
        _flash(request, str(e) or "Check the amount.", "error")
    else:
        _flash(request, "Bonus updated.")
    return RedirectResponse(url=request.headers.get("referer") or "/staff", status_code=303)


@staff_router.post("/settings/retirement")
async def save_retirement(request: Request, user: dict = Depends(require_permission("manage_settings")), _: None = Depends(csrf_protect)):
    f = await request.form()

    def n(k, hi):
        try:
            return max(0, min(hi, int(f.get(k) or 0)))
        except ValueError:
            return 0
    mode = f.get("legacy_mode") if f.get("legacy_mode") in legacy.MODES else "off"
    with get_db() as conn:
        upsert_settings(conn, actor_id=str(user["id"]), retirement_forced_days=n("retirement_forced_days", 3650) or None, legacy_mode=mode,
                        legacy_amount=n("legacy_amount", 500), legacy_percent=n("legacy_percent", 100), legacy_nights=n("legacy_nights", 500),
                        legacy_max=n("legacy_max", 500), legacy_per_night=n("legacy_per_night", 50), legacy_night_cap=n("legacy_night_cap", 500))
    _flash(request, "Retirement settings saved.")
    return RedirectResponse(url="/staff/settings#retirement", status_code=303)
