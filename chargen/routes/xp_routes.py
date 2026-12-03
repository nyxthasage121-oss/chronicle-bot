"""XP pages: a player's XP page (claims, spends, history) and the staff XP queue."""
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from .. import xp
from ..db import get_settings, get_character, get_character_for_player, get_db, list_characters, upsert_settings
from ..deps import csrf_protect, require_auth, require_permission, require_staff
from ..main import _ctx, templates
from ..xp_rules import HUMANITY_CONDITIONS

player_router = APIRouter(tags=["xp"])
staff_router = APIRouter(prefix="/staff/xp", tags=["xp-staff"])


def _flash(request: Request, message: str, kind: str = "success") -> None:
    request.session["flash"] = [{"kind": kind, "message": message}]


def _spend_req(form) -> dict:
    return {
        "kind": (form.get("kind") or "").strip(), "trait": (form.get("trait") or "").strip(),
        "new_dots": form.get("new_dots") or 0, "detail": form.get("detail") or "",
        "power_name": form.get("power_name") or "", "ingrained": form.get("ingrained") == "on",
        "conditions": [form.get(f"hc_{i}") == "on" for i in range(len(HUMANITY_CONDITIONS))],
    }


def _own(conn, character_id: int, user: dict) -> dict:
    char = get_character_for_player(conn, character_id, user["id"])
    if not char:
        raise HTTPException(status_code=404)
    return char


# ── Player ───────────────────────────────────────────────────────────────────

@player_router.get("/characters/{character_id}/xp", response_class=HTMLResponse)
async def xp_page(request: Request, character_id: int, user: dict = Depends(require_auth)):
    with get_db() as conn:
        char = _own(conn, character_id, user)
        ctx = dict(
            c=char, summary=xp.summary(conn, char), period=xp.active_period(conn),
            criteria=xp.list_criteria(conn, active_only=True),
            claims=xp.list_claims(conn, character_id=character_id, limit=20),
            spends=xp.list_spends(conn, character_id=character_id, limit=30),
            ledger=xp.ledger(conn, character_id, 40), options=xp.spend_options(char, get_settings(conn)), wish=xp.wishlist(conn, char),
            conditions=HUMANITY_CONDITIONS, reminders_off=__import__('chargen.reminders', fromlist=['x']).reminders_off(conn, user['id']))
    return templates.TemplateResponse(request, "player/xp.html", _ctx(request, **ctx))


@player_router.post("/characters/{character_id}/xp/claim")
async def xp_claim(request: Request, character_id: int, user: dict = Depends(require_auth), _: None = Depends(csrf_protect)):
    form = await request.form()
    ids = [int(x) for x in form.getlist("criteria") if str(x).isdigit()]
    links = [l for l in (form.get("rp_links") or "").replace(",", "\n").splitlines()]
    with get_db() as conn:
        char = _own(conn, character_id, user)
        try:
            claim = xp.submit_claim(conn, char, ids, links, form.get("helper_note"))
            _flash(request, f"Claim sent to staff for {claim['xp_claimed']} XP.")
        except ValueError as e:
            _flash(request, str(e), "error")
    return RedirectResponse(url=f"/characters/{character_id}/xp", status_code=303)


@player_router.post("/characters/{character_id}/xp/claim/{claim_id}/amend")
async def xp_claim_amend(request: Request, character_id: int, claim_id: int, user: dict = Depends(require_auth), _: None = Depends(csrf_protect)):
    form = await request.form()
    ids = [int(x) for x in form.getlist("criteria") if str(x).isdigit()]
    links = [l for l in (form.get("rp_links") or "").replace(",", "\n").splitlines()]
    with get_db() as conn:
        char = _own(conn, character_id, user)
        try:
            claim = xp.amend_claim(conn, claim_id, char, ids, links, form.get("helper_note"))
            _flash(request, f"Claim updated: {claim['xp_claimed']} XP, back in the queue.")
        except ValueError as e:
            _flash(request, str(e), "error")
    return RedirectResponse(url=f"/characters/{character_id}/xp", status_code=303)


@player_router.post("/characters/{character_id}/xp/claim/{claim_id}/withdraw")
async def xp_claim_withdraw(request: Request, character_id: int, claim_id: int, user: dict = Depends(require_auth),
                            _: None = Depends(csrf_protect)):
    with get_db() as conn:
        _own(conn, character_id, user)
        _flash(request, "Claim withdrawn." if xp.withdraw_claim(conn, claim_id, character_id) else "That claim can't be withdrawn.")
    return RedirectResponse(url=f"/characters/{character_id}/xp", status_code=303)


@player_router.post("/characters/{character_id}/xp/preview")
async def xp_preview(request: Request, character_id: int, user: dict = Depends(require_auth), _: None = Depends(csrf_protect)):
    form = await request.form()
    with get_db() as conn:
        char = _own(conn, character_id, user)
        out = xp.preview_spend(conn, char, _spend_req(form))
    return JSONResponse({k: out[k] for k in ("ok", "errors", "cost", "category", "current", "new", "label",
                                             "attention", "spendable", "after_balance") if k in out})


@player_router.post("/characters/{character_id}/xp/spend")
async def xp_spend(request: Request, character_id: int, user: dict = Depends(require_auth), _: None = Depends(csrf_protect)):
    form = await request.form()
    with get_db() as conn:
        char = _own(conn, character_id, user)
        try:
            s = xp.submit_spend(conn, char, _spend_req(form), form.get("note"))
            _flash(request, f"Sent to staff: {s['trait_name']} {s['current_dots']}→{s['new_dots']} for {s['verified_cost']} XP.")
        except ValueError as e:
            _flash(request, str(e), "error")
    return RedirectResponse(url=f"/characters/{character_id}/xp", status_code=303)


@player_router.post("/characters/{character_id}/xp/spend/{spend_id}/cancel")
async def xp_spend_cancel(request: Request, character_id: int, spend_id: int, user: dict = Depends(require_auth),
                          _: None = Depends(csrf_protect)):
    with get_db() as conn:
        _own(conn, character_id, user)
        _flash(request, "Request cancelled." if xp.cancel_spend(conn, spend_id, character_id) else "That request can't be cancelled.")
    return RedirectResponse(url=f"/characters/{character_id}/xp", status_code=303)


@player_router.post("/characters/{character_id}/xp/wishlist")
async def wish_add(request: Request, character_id: int, user: dict = Depends(require_auth), _: None = Depends(csrf_protect)):
    form = await request.form()
    with get_db() as conn:
        char = _own(conn, character_id, user)
        try:
            xp.wishlist_add(conn, char, _spend_req(form), form.get("note"))
            _flash(request, "Added to your wishlist.")
        except ValueError as e:
            _flash(request, str(e), "error")
    return RedirectResponse(url=f"/characters/{character_id}/xp#wishlist", status_code=303)


@player_router.post("/characters/{character_id}/xp/wishlist/{item_id}/remove")
async def wish_remove(request: Request, character_id: int, item_id: int, user: dict = Depends(require_auth),
                      _: None = Depends(csrf_protect)):
    with get_db() as conn:
        _own(conn, character_id, user)
        xp.wishlist_remove(conn, character_id, item_id)
    return RedirectResponse(url=f"/characters/{character_id}/xp#wishlist", status_code=303)


@player_router.post("/characters/{character_id}/xp/wishlist/{item_id}/send")
async def wish_send(request: Request, character_id: int, item_id: int, user: dict = Depends(require_auth),
                    _: None = Depends(csrf_protect)):
    form = await request.form()
    conds = [form.get(f"hc_{i}") == "on" for i in range(len(HUMANITY_CONDITIONS))]
    with get_db() as conn:
        char = _own(conn, character_id, user)
        try:
            s = xp.wishlist_send(conn, char, item_id, conds)
            _flash(request, f"Sent to staff: {s['trait_name']} {s['current_dots']}→{s['new_dots']} for {s['verified_cost']} XP.")
        except ValueError as e:
            _flash(request, str(e), "error")
    return RedirectResponse(url=f"/characters/{character_id}/xp", status_code=303)


# ── Staff ────────────────────────────────────────────────────────────────────

def _stale(conn, spends) -> dict:
    """Live re-check of pending spends: if the rules or the sheet moved, say so (id -> reason)."""
    stale = {}
    for s in spends:
        ch = get_character(conn, s["character_id"])
        from ..xp_rules import calculate_cost
        cost, err = calculate_cost(s["category"], s["current_dots"], s["new_dots"]) if s["verified_cost"] else (0, None)
        sheet_now = (ch.get("sheet_json") or {}).get(s["trait_key"]) if s["trait_key"] else None
        if err or (s["verified_cost"] and cost != s["verified_cost"]):
            stale[s["id"]] = f"Rules now price this at {cost} XP"
        elif s["trait_key"] and s["kind"] in ("attribute", "skill", "discipline", "blood_potency", "humanity") \
                and s["category"] != "Ghoul Discipline" and int(sheet_now or 0) != s["current_dots"]:
            stale[s["id"]] = f"Sheet now shows {int(sheet_now or 0)} dots"
    return stale


@staff_router.get("", response_class=HTMLResponse)
async def staff_xp(request: Request, user: dict = Depends(require_permission("approve_xp"))):
    with get_db() as conn:
        ctx = dict(claims=xp.list_claims(conn, status="pending"), spends=xp.list_spends(conn, status="pending"),
                   periods=xp.list_periods(conn, 12), criteria=xp.list_criteria(conn), period=xp.active_period(conn),
                   recent_claims=[c for c in xp.list_claims(conn, limit=15) if c["status"] != "pending"],
                   recent_spends=[s for s in xp.list_spends(conn, limit=15) if s["status"] != "pending"],
                   characters=[c for c in list_characters(conn, queue="approved")], cap=dict(zip(("enabled", "amount"), xp.cap_settings(conn))),
                   ls_limit={"enabled": int((get_settings(conn) or {}).get("loresheet_limit_enabled") or 0), "amount": int((get_settings(conn) or {}).get("loresheet_limit") or 3)})
        stale = _stale(conn, ctx["spends"])
        ctx["stale"] = stale
    return templates.TemplateResponse(request, "staff/xp.html", _ctx(request, **ctx))


def _back(request: Request, msg: str, kind: str = "success"):
    _flash(request, msg, kind)
    return RedirectResponse(url="/staff/xp", status_code=303)


@staff_router.post("/bulk-claims")
async def bulk_claims(request: Request, user: dict = Depends(require_permission("approve_xp")), _: None = Depends(csrf_protect)):
    """Approve every waiting claim at the amount the player claimed. Anything that fails (cap, etc.) is skipped and reported."""
    done, skipped = 0, []
    with get_db() as conn:
        for cl in xp.list_claims(conn, status="pending"):
            try:
                xp.approve_claim(conn, cl["id"], str(user["id"]), None)
                done += 1
            except ValueError as e:
                skipped.append(f"{cl['character_name']}: {e}")
    return _back(request, f"Approved {done} claim(s)." + (f" Skipped {len(skipped)}: " + "; ".join(skipped[:3]) if skipped else ""), "success" if not skipped else "info")


@staff_router.post("/bulk-spends")
async def bulk_spends(request: Request, user: dict = Depends(require_permission("approve_xp")), _: None = Depends(csrf_protect)):
    """Approve every waiting spend that isn't flagged as out of date; flagged ones stay for a person to look at."""
    done, left = 0, 0
    with get_db() as conn:
        pending = xp.list_spends(conn, status="pending")
        stale = _stale(conn, pending)
        for sp in pending:
            if sp["id"] in stale:
                left += 1
                continue
            try:
                xp.approve_spend(conn, sp["id"], str(user["id"]))
                done += 1
            except ValueError:
                left += 1
    return _back(request, f"Approved {done} spend(s)." + (f" {left} left for you to check." if left else ""), "success" if not left else "info")


@staff_router.post("/claims/{claim_id}/approve")
async def claim_approve(request: Request, claim_id: int, user: dict = Depends(require_permission("approve_xp")), _: None = Depends(csrf_protect)):
    form = await request.form()
    award = form.get("award")
    with get_db() as conn:
        try:
            c = xp.approve_claim(conn, claim_id, str(user["id"]), int(award) if award not in (None, "") else None)
            return _back(request, f"Approved — {c['xp_awarded']} XP awarded.")
        except ValueError as e:
            return _back(request, str(e), "error")


@staff_router.post("/claims/{claim_id}/reject")
async def claim_reject(request: Request, claim_id: int, user: dict = Depends(require_permission("approve_xp")), _: None = Depends(csrf_protect)):
    form = await request.form()
    with get_db() as conn:
        try:
            xp.reject_claim(conn, claim_id, str(user["id"]), form.get("reason") or "")
            return _back(request, "Claim rejected.")
        except ValueError as e:
            return _back(request, str(e), "error")


@staff_router.post("/spends/{spend_id}/approve")
async def spend_approve(request: Request, spend_id: int, user: dict = Depends(require_permission("approve_xp")), _: None = Depends(csrf_protect)):
    with get_db() as conn:
        try:
            s = xp.approve_spend(conn, spend_id, str(user["id"]))
            return _back(request, f"Approved — {s['trait_name']} is now {s['new_dots']}.")
        except ValueError as e:
            return _back(request, str(e), "error")


@staff_router.post("/spends/{spend_id}/reject")
async def spend_reject(request: Request, spend_id: int, user: dict = Depends(require_permission("approve_xp")), _: None = Depends(csrf_protect)):
    form = await request.form()
    with get_db() as conn:
        try:
            xp.reject_spend(conn, spend_id, str(user["id"]), form.get("reason") or "")
            return _back(request, "Spend rejected.")
        except ValueError as e:
            return _back(request, str(e), "error")


@staff_router.post("/periods")
async def period_create(request: Request, user: dict = Depends(require_permission("xp_setup")), _: None = Depends(csrf_protect)):
    form = await request.form()
    with get_db() as conn:
        try:
            xp.create_period(conn, form.get("label") or "", form.get("opens_at") or "", form.get("closes_at") or "", str(user["id"]))
            return _back(request, "Period opened.")
        except ValueError as e:
            return _back(request, str(e), "error")


@staff_router.post("/periods/{period_id}/activate")
async def period_activate(request: Request, period_id: int, user: dict = Depends(require_permission("xp_setup")), _: None = Depends(csrf_protect)):
    with get_db() as conn:
        xp.set_active_period(conn, period_id, str(user["id"]))
    return _back(request, "Period is now the open one.")


@staff_router.post("/criteria")
async def criterion_save(request: Request, user: dict = Depends(require_permission("xp_setup")), _: None = Depends(csrf_protect)):
    form = await request.form()
    cid = form.get("id")
    with get_db() as conn:
        try:
            xp.save_criterion(conn, str(user["id"]), criterion_id=int(cid) if cid and str(cid).isdigit() else None,
                              label=form.get("label") or "", xp_value=int(form.get("xp_value") or 0),
                              category=form.get("category") or "player", description=form.get("description") or "",
                              requires_rp_links=form.get("requires_rp_links") == "on",
                              requires_text_note=form.get("requires_text_note") == "on", active=form.get("active") == "on")
            return _back(request, "Saved.")
        except ValueError as e:
            return _back(request, str(e), "error")


@staff_router.post("/adjust")
async def adjust(request: Request, user: dict = Depends(require_permission("adjust_xp")), _: None = Depends(csrf_protect)):
    form = await request.form()
    with get_db() as conn:
        try:
            ch = xp.adjust_xp(conn, int(form.get("character_id") or 0), int(form.get("amount") or 0),
                              form.get("note") or "", str(user["id"]))
            return _back(request, f"{ch['name']} now has {ch['xp_total']} XP in total.")
        except (ValueError, TypeError) as e:
            return _back(request, str(e) or "Check the amount.", "error")


@staff_router.post("/cap")
async def cap(request: Request, user: dict = Depends(require_permission("manage_settings")), _: None = Depends(csrf_protect)):
    form = await request.form()
    try:
        amount = max(1, min(5000, int(form.get("xp_cap_amount") or 350)))
    except ValueError:
        amount = 350
    with get_db() as conn:
        upsert_settings(conn, actor_id=str(user["id"]), xp_cap_enabled=1 if form.get("xp_cap_enabled") == "on" else 0,
                        xp_cap_amount=amount)
    return _back(request, "XP cap settings saved.")


@staff_router.post("/loresheet-limit")
async def loresheet_limit(request: Request, user: dict = Depends(require_permission("manage_settings")), _: None = Depends(csrf_protect)):
    form = await request.form()
    try:
        amount = max(1, min(50, int(form.get("loresheet_limit") or 3)))
    except ValueError:
        amount = 3
    with get_db() as conn:
        upsert_settings(conn, actor_id=str(user["id"]), loresheet_limit_enabled=1 if form.get("loresheet_limit_enabled") == "on" else 0,
                        loresheet_limit=amount)
    return _back(request, "Loresheet limit saved.")
