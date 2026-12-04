"""Admin: import an existing roster and XP history from CSV (check first, then import)."""
from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from .. import importer
from ..db import get_db
from ..deps import csrf_protect, require_permission
from ..main import _ctx, templates

router = APIRouter(prefix="/staff/import", tags=["import"])
MAX_BYTES = 300_000


def _page(request, **kw):
    kw.setdefault("chars", [])
    return templates.TemplateResponse(request, "staff/import.html", _ctx(request, roster_cols=importer.ROSTER_COLUMNS, ledger_cols=importer.LEDGER_COLUMNS, **kw))


@router.get("", response_class=HTMLResponse)
async def import_page(request: Request, user: dict = Depends(require_permission("import_data"))):
    with get_db() as conn:
        chars = importer.importable_characters(conn)
    return _page(request, preview=None, chars=chars)


@router.post("/{kind}", response_class=HTMLResponse)
async def import_run(request: Request, kind: str, user: dict = Depends(require_permission("import_data")), _: None = Depends(csrf_protect)):
    if kind not in ("roster", "ledger", "sheet"):
        return RedirectResponse(url="/staff/import", status_code=303)
    form = await request.form()
    text = form.get("csv_text") or ""
    up = form.get("csv_file")
    if up is not None and hasattr(up, "read"):
        raw = await up.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            request.session["flash"] = [{"kind": "error", "message": "That file is too big."}]
            return RedirectResponse(url="/staff/import", status_code=303)
        if raw:
            text = raw.decode("utf-8-sig", errors="replace")
    if kind == "sheet":
        return _sheet(request, form, text, user)
    try:
        rows = importer.parse(text)
    except ValueError as e:
        request.session["flash"] = [{"kind": "error", "message": str(e)}]
        return RedirectResponse(url="/staff/import", status_code=303)
    with get_db() as conn:
        if form.get("commit") == "1":
            res = importer.commit_roster(conn, str(user["id"]), rows) if kind == "roster" else importer.commit_ledger(conn, str(user["id"]), rows)
            msg = (f"Imported {res['created']} character(s); {res['skipped']} skipped, {res['errors']} with problems." if kind == "roster"
                   else f"Imported {res['entries']} XP entries.")
            request.session["flash"] = [{"kind": "success", "message": msg}]
            return RedirectResponse(url="/staff/import", status_code=303)
        items = importer.check_roster(conn, rows) if kind == "roster" else importer.check_ledger(conn, rows)
    return _page(request, preview={"kind": kind, "items": items, "csv": text, "ok": sum(1 for i in items if i["state"] == "ok")})


def _sheet(request, form, text, user):
    try:
        cid = int(form.get("character_id") or 0)
    except ValueError:
        cid = 0
    with get_db() as conn:
        try:
            if form.get("commit") == "1":
                res = importer.commit_sheet(conn, str(user["id"]), cid, text)
                request.session["flash"] = [{"kind": "success", "message": f"Sheet imported for {res['char']['name']}." + (f" {len(res['problems'])} rules problem(s) to look at under Checks." if res["problems"] else "")}]
                return RedirectResponse(url="/staff/import", status_code=303)
            res = importer.check_sheet(conn, cid, text)
        except ValueError as e:
            request.session["flash"] = [{"kind": "error", "message": str(e)}]
            return RedirectResponse(url="/staff/import", status_code=303)
        chars = importer.importable_characters(conn)
    return _page(request, preview={"kind": "sheet", "res": res, "csv": text, "cid": cid, "items": [], "ok": 1}, chars=chars)
