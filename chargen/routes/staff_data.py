"""staff_data.py — per-character XP history for staff, and CSV exports."""
import csv
import io

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, Response

from .. import xp
from ..db import get_character, get_db, write_audit
from ..deps import require_permission
from ..main import _ctx, templates

router = APIRouter(prefix="/staff", tags=["staff-data"])


@router.get("/characters/{character_id}/xp", response_class=HTMLResponse)
async def xp_history(request: Request, character_id: int, user: dict = Depends(require_permission("approve_xp"))):
    with get_db() as conn:
        c = get_character(conn, character_id)
        if not c:
            raise HTTPException(status_code=404)
        rows = xp.ledger(conn, character_id, 500)
        summ = xp.summary(conn, c)
    return templates.TemplateResponse(request, "staff/char_xp.html", _ctx(request, c=c, rows=rows, s=summ))


def _csv(name: str, header: list[str], rows) -> Response:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(header)
    for r in rows:
        # A cell starting with = + - @ can run as a formula in a spreadsheet; prefix it so it stays text.
        w.writerow([("'" + v) if isinstance(v, str) and v[:1] in "=+-@" else v for v in r])
    return Response(buf.getvalue(), media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.get("/export/roster.csv")
async def roster_csv(user: dict = Depends(require_permission("export_data"))):
    with get_db() as conn:
        rows = conn.execute(
            "SELECT c.id, c.name, COALESCE(p.username, c.discord_id) AS player, c.character_type, c.character_tier, c.clan, "
            "c.predator_type, c.status, c.is_approved, c.xp_total, c.xp_spent FROM characters c "
            "LEFT JOIN player_profiles p ON p.discord_id=c.discord_id WHERE c.mawla_of_character_id IS NULL ORDER BY c.name").fetchall()
        write_audit(conn, str(user["id"]), "export_roster", "export", None)
    return _csv("roster.csv", ["id", "name", "player", "type", "tier", "clan", "predator", "status", "approved", "xp_total", "xp_spent"],
                [[r["id"], r["name"], r["player"], r["character_type"], r["character_tier"], r["clan"], r["predator_type"], r["status"], r["is_approved"], r["xp_total"], r["xp_spent"]] for r in rows])


@router.get("/export/xp-ledger.csv")
async def ledger_csv(user: dict = Depends(require_permission("export_data"))):
    with get_db() as conn:
        rows = conn.execute(
            "SELECT l.created_at, c.name, l.entry_type, l.xp_delta, l.note, l.created_by FROM ledger_entries l "
            "JOIN characters c ON c.id=l.character_id ORDER BY l.id").fetchall()
        write_audit(conn, str(user["id"]), "export_xp_ledger", "export", None)
    return _csv("xp-ledger.csv", ["when", "character", "type", "xp", "note", "by"],
                [[r["created_at"], r["name"], r["entry_type"], r["xp_delta"], r["note"], r["created_by"]] for r in rows])
