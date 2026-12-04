"""character_admin.py — staff notes, status (active / retired / dead), transfer and delete."""
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse

from ..db import get_character, get_db, purge_character, update_character, write_audit
from ..deps import csrf_protect, require_permission

router = APIRouter(prefix="/staff/characters/{character_id}", tags=["character-admin"])
STATUSES = ("active", "retired", "dead")


def _back(request: Request, character_id: int, msg: str, kind: str = "success", url: str | None = None):
    request.session["flash"] = [{"kind": kind, "message": msg}]
    return RedirectResponse(url=url or f"/staff/characters/{character_id}", status_code=303)


def _get(conn, character_id: int) -> dict:
    c = get_character(conn, character_id)
    if not c:
        raise HTTPException(status_code=404)
    return c


@router.post("/notes")
async def notes(request: Request, character_id: int, user: dict = Depends(require_permission("staff_notes")), _: None = Depends(csrf_protect)):
    form = await request.form()
    text = (form.get("st_notes") or "")[:4000]
    with get_db() as conn:
        c = _get(conn, character_id)
        update_character(conn, character_id, st_notes=text)
        write_audit(conn, str(user["id"]), "staff_notes_edited", "character", character_id, before={"len": len(c.get("st_notes") or "")}, after={"len": len(text)})
    return _back(request, character_id, "Staff notes saved.")


@router.post("/status")
async def status(request: Request, character_id: int, user: dict = Depends(require_permission("character_status")), _: None = Depends(csrf_protect)):
    form = await request.form()
    new = form.get("status") or ""
    if new not in STATUSES:
        return _back(request, character_id, "Pick active, retired or dead.", "error")
    with get_db() as conn:
        c = _get(conn, character_id)
        if not c.get("is_approved"):
            return _back(request, character_id, "Only approved characters can change status.", "error")
        from .. import legacy
        note = (form.get("note") or "")[:300]
        try:
            if new in ("retired", "dead") and c.get("status") == "active":
                bonus = legacy.end_career(conn, c, new, str(user["id"]), note)
                if bonus:
                    return _back(request, character_id, f"{c['name']} is now {new}. A {bonus['amount']} XP retirement bonus is waiting for the player.")
            elif new == "active" and c.get("status") in ("retired", "dead"):
                legacy.reactivate(conn, c, str(user["id"]))
            else:
                update_character(conn, character_id, status=new)
                write_audit(conn, str(user["id"]), "character_status_set", "character", character_id,
                            before={"status": c.get("status")}, after={"status": new, "note": note})
        except ValueError as e:
            return _back(request, character_id, str(e), "error")
    return _back(request, character_id, f"{c['name']} is now {new}.")


@router.post("/transfer")
async def transfer(request: Request, character_id: int, user: dict = Depends(require_permission("character_status")), _: None = Depends(csrf_protect)):
    form = await request.form()
    target = (form.get("discord_id") or "").strip()
    with get_db() as conn:
        c = _get(conn, character_id)
        if not conn.execute("SELECT 1 FROM player_profiles WHERE discord_id=?", (target,)).fetchone():
            return _back(request, character_id, "That player hasn't signed in yet, so they can't be given a character.", "error")
        conn.execute("UPDATE characters SET discord_id=? WHERE id=?", (target, character_id))
        conn.execute("UPDATE characters SET discord_id=? WHERE mawla_of_character_id=?", (target, character_id))
        write_audit(conn, str(user["id"]), "character_transferred", "character", character_id,
                    before={"discord_id": c["discord_id"]}, after={"discord_id": target})
    return _back(request, character_id, "Character moved to the new player.")


@router.post("/delete")
async def delete(request: Request, character_id: int, user: dict = Depends(require_permission("character_status")), _: None = Depends(csrf_protect)):
    form = await request.form()
    with get_db() as conn:
        c = _get(conn, character_id)
        if (form.get("confirm") or "").strip() != (c.get("name") or "").strip():
            return _back(request, character_id, "Type the character's exact name to delete. Nothing was deleted.", "error")
        purge_character(conn, character_id)
        write_audit(conn, str(user["id"]), "character_deleted", "character", character_id,
                    before={"name": c.get("name"), "discord_id": c.get("discord_id"), "sheet": c.get("sheet_json")})
    return _back(request, character_id, f"{c['name']} was deleted. The sheet is kept in the audit trail.", url="/staff/characters?queue=all")


# ── View as player (read-only) ───────────────────────────────────────────────
view_router = APIRouter(prefix="/staff/view-as", tags=["view-as"])


@view_router.post("")
async def view_as(request: Request, user: dict = Depends(require_permission("view_as")), _: None = Depends(csrf_protect)):
    form = await request.form()
    target = (form.get("discord_id") or "").strip()
    if target == str(user["id"]):
        return _back(request, 0, "That's you.", "error", "/staff")
    with get_db() as conn:
        p = conn.execute("SELECT discord_id, username FROM player_profiles WHERE discord_id=?", (target,)).fetchone()
        if not p:
            return _back(request, 0, "No player with that ID has signed in.", "error", "/staff")
        write_audit(conn, str(user["id"]), "view_as_started", "player", None, after={"discord_id": target})
    request.session["view_as"] = {"id": p["discord_id"], "username": p["username"]}
    return RedirectResponse(url="/characters", status_code=303)


@view_router.post("/exit")
async def exit_view(request: Request, _: None = Depends(csrf_protect)):
    request.session.pop("view_as", None)
    return RedirectResponse(url="/staff", status_code=303)
