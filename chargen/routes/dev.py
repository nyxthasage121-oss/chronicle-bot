"""dev.py — the dev site: full settings, wizard preview, dev-member invites,
seed data and reset. Owner + owner-invited members only."""
import json

from .. import restrictions as _restrictions
from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from ..db import (
    add_dev_member, apply_predator_unlocks, low_clans_from_form, approve_character, predator_locks, chargen_stats, create_character, get_db, get_settings,
    list_audit, list_dev_members, remove_dev_member, tier_budget, update_character,
    upsert_player, upsert_settings,
)
from ..deps import csrf_protect, require_dev, require_owner
from ..main import _ctx, templates

router = APIRouter(prefix="/dev", tags=["dev"])
TIERS = ("mortal", "ghoul", "fledgling", "thinblood", "neonate", "ancilla")
SEED_PLAYERS = [("900000000000000001", "SeedPlayer1"), ("900000000000000002", "SeedPlayer2")]


def _flash(request: Request, message: str, kind: str = "success") -> None:
    request.session["flash"] = [{"kind": kind, "message": message}]


@router.get("", response_class=HTMLResponse)
async def dev_dashboard(request: Request, user: dict = Depends(require_dev)):
    with get_db() as conn:
        cs = dict(get_settings(conn) or {})
        locks = predator_locks(conn)
        stats = chargen_stats(conn)
        members = list_dev_members(conn)
        audit = list_audit(conn, 15)
        budgets = {t: tier_budget(cs, t) for t in TIERS}
    return templates.TemplateResponse(request, "dev/dashboard.html", _ctx(
        request, backup_health=__import__('chargen.backup', fromlist=['health']).health(), cs=cs, stats=stats, members=members, audit=audit, budgets=budgets, tiers=TIERS, predator_locks=locks, allow_reset=__import__('chargen.config',fromlist=['settings']).settings.ALLOW_RESET,
        tier_overrides_json=json.dumps(cs.get("homebrew_tier_budgets") or {}, indent=2)))


@router.post("/settings")
async def dev_settings(request: Request, user: dict = Depends(require_dev),
                       _: None = Depends(csrf_protect)):
    form = await request.form()
    try:
        overrides = json.loads(form.get("homebrew_tier_budgets") or "{}")
        if not isinstance(overrides, dict):
            raise ValueError
    except ValueError:
        _flash(request, "Homebrew tier budgets must be a JSON object. Nothing saved.", "error")
        return RedirectResponse(url="/dev", status_code=303)
    try:
        cap = max(0, min(20, int(form.get("max_chars_per_player") or 0)))
        with get_db() as conn:
            upsert_settings(
                conn, actor_id=str(user["id"]),
                in_memoriam_enabled=1 if form.get("in_memoriam_enabled") == "on" else 0,
                creation_mode=form.get("creation_mode") or "guided",
                active_ruleset=form.get("active_ruleset") or "standard",
                require_sheet_on_create=1 if form.get("require_sheet_on_create") == "on" else 0,
                max_chars_per_player=cap, homebrew_tier_budgets=overrides,
                optional_occult_rules=1 if form.get("optional_occult_rules") == "on" else 0,
                        creation_max_dots=max(1, min(5, int(form.get("creation_max_dots") or 4))),
                        creation_max_disc=max(1, min(5, int(form.get("creation_max_disc") or 4))),
                        **_restrictions.form_values(form),
                        **({"low_clans": _lc} if (_lc := low_clans_from_form(form)) is not None else {}))
            apply_predator_unlocks(conn, form, str(user["id"]))
    except ValueError as exc:
        _flash(request, str(exc), "error")
        return RedirectResponse(url="/dev", status_code=303)
    _flash(request, "Settings saved.")
    return RedirectResponse(url="/dev", status_code=303)


@router.post("/members/add")
async def member_add(request: Request, user: dict = Depends(require_owner),
                     _: None = Depends(csrf_protect)):
    form = await request.form()
    try:
        with get_db() as conn:
            add_dev_member(conn, form.get("discord_id") or "", form.get("label"), str(user["id"]))
        _flash(request, "Invited. They get dev access next time they sign in.")
    except ValueError as exc:
        _flash(request, str(exc), "error")
    return RedirectResponse(url="/dev#members", status_code=303)


@router.post("/members/remove")
async def member_remove(request: Request, user: dict = Depends(require_owner),
                        _: None = Depends(csrf_protect)):
    form = await request.form()
    with get_db() as conn:
        remove_dev_member(conn, form.get("discord_id") or "", str(user["id"]))
    _flash(request, "Dev access removed — effective immediately.", "info")
    return RedirectResponse(url="/dev#members", status_code=303)


def seed(conn) -> int:
    """One character in each pipeline state, across IM / non-IM tiers."""
    for pid, name in SEED_PLAYERS:
        upsert_player(conn, pid, name)
    rows = [
        (0, "Seed Draft",        "brujah",   "neonate",  None,        dict(is_draft=1)),
        (0, "Seed Submitted",    "ventrue",  "neonate",  None,        dict(is_draft=0)),
        (1, "Seed Ancilla",      "toreador", "ancilla",  "standard",  dict(is_draft=0)),
        (1, "Seed Memoriam",     "tremere",  "ancilla",  "in_memoriam", dict(is_draft=0, im_generation="9th-8th")),
        (0, "Seed Returned",     "nosferatu","fledgling",None,        dict(is_draft=0, rejection_reason="Seed: needs a second touchstone.", rejected_at="2026-01-01T00:00:00Z")),
        (1, "Seed Approved",     "gangrel",  "neonate",  None,        dict(is_draft=0)),
    ]
    for owner, name, clan, tier, mode, extra in rows:
        pid = SEED_PLAYERS[owner][0]
        if conn.execute("SELECT 1 FROM characters WHERE discord_id=? AND name=?", (pid, name)).fetchone():
            continue
        ch = create_character(conn, discord_id=pid, name=name, clan=clan,
                              predator_type="Alleycat", sheet_json={"humanity": 7, "blood_potency": 1})
        update_character(conn, ch["id"], character_tier=tier, ancilla_mode=mode, **extra)
        if name == "Seed Approved":
            approve_character(conn, ch["id"], "dev-seed")
    return len(rows)


@router.post("/seed")
async def dev_seed(request: Request, user: dict = Depends(require_dev),
                   _: None = Depends(csrf_protect)):
    with get_db() as conn:
        n = seed(conn)
    _flash(request, f"Seeded sample characters ({n} checked).")
    return RedirectResponse(url="/dev", status_code=303)


@router.post("/reset")
async def dev_reset(request: Request, user: dict = Depends(require_dev),
                    _: None = Depends(csrf_protect)):
    """Delete ALL characters. Settings and dev members are kept. Needs RESET typed."""
    from ..config import settings
    if not settings.ALLOW_RESET:
        _flash(request, "Reset is disabled on this deployment (set CHARGEN_ALLOW_RESET=1).", "error")
        return RedirectResponse(url="/dev", status_code=303)
    form = await request.form()
    if (form.get("confirm") or "").strip() != "RESET":
        _flash(request, "Type RESET to confirm. Nothing was deleted.", "error")
        return RedirectResponse(url="/dev", status_code=303)
    from .. import backup
    saved = backup.run("before-reset")
    if saved["status"] != "ok":
        _flash(request, "Couldn't take a backup first, so nothing was deleted: " + (saved.get("error") or ""), "error")
        return RedirectResponse(url="/dev", status_code=303)
    with get_db() as conn:
        n = conn.execute("SELECT COUNT(*) AS n FROM characters").fetchone()["n"]
        conn.execute("DELETE FROM characters")
        from ..db import write_audit
        write_audit(conn, str(user["id"]), "dev_reset", "character", None, after={"deleted": n})
    _flash(request, f"Deleted {n} character(s).", "info")
    return RedirectResponse(url="/dev", status_code=303)


# ── Backups ──────────────────────────────────────────────────────────────────

@router.get("/backups", response_class=HTMLResponse)
async def backups_page(request: Request, user: dict = Depends(require_dev)):
    from .. import backup
    return templates.TemplateResponse(request, "dev/backups.html", _ctx(
        request, runs=backup.history(), health=backup.health(),
        files=sorted((f.name for f in backup.backup_dir().glob("chargen-*.json.gz")), reverse=True),
        offsite=bool(__import__("os").getenv("BACKUP_WEBHOOK_URL"))))


@router.post("/backups/now")
async def backups_now(request: Request, user: dict = Depends(require_dev), _: None = Depends(csrf_protect)):
    import asyncio
    from .. import backup
    res = await asyncio.to_thread(backup.run, "manual")
    _flash(request, "Backup taken and checked." if res["status"] == "ok" else "Backup FAILED: " + (res.get("error") or ""),
           "success" if res["status"] == "ok" else "error")
    return RedirectResponse(url="/dev/backups", status_code=303)


@router.get("/backups/{name}")
async def backups_download(name: str, user: dict = Depends(require_owner)):
    """Only the owner can download one — it holds every player's characters."""
    from fastapi import HTTPException
    from fastapi.responses import FileResponse
    from .. import backup
    path = backup.backup_dir() / name
    if not name.startswith("chargen-") or not name.endswith(".json.gz") or "/" in name or not path.is_file():
        raise HTTPException(status_code=404)
    return FileResponse(path, media_type="application/gzip", filename=name)
