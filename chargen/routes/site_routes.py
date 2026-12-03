"""Hunting sites: everyone can read them, Admin manages them."""
from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from .. import coterie as co
from .. import sites
from ..db import get_db, list_player_characters, upsert_settings
from ..deps import csrf_protect, require_auth, require_permission
from ..main import _ctx, templates

player_router = APIRouter(tags=["sites"])
staff_router = APIRouter(prefix="/staff/sites", tags=["sites-staff"])


def _int(v, default=0) -> int:
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


@player_router.get("/sites", response_class=HTMLResponse)
async def sites_page(request: Request, user: dict = Depends(require_auth)):
    with get_db() as conn:
        mine = [c for c in list_player_characters(conn, user["id"]) if c.get("is_approved")]
        rows = sites.list_view(conn)
        for s in rows:
            s["mine"] = sites.my_dcs(conn, s, mine)
        styles = sites.style_map(conn)
        groups: dict[str, list] = {}
        for pred, st in sorted(styles.items()):
            groups.setdefault(st, []).append(pred)
        ctx = dict(sites=rows, mode=sites.mode(conn), style_groups=groups, labels=sites.STYLE_LABELS, my_styles=[(c["name"], c.get("predator_type"), styles.get(c.get("predator_type") or "")) for c in mine if c.get("predator_type")])
    return templates.TemplateResponse(request, "player/sites.html", _ctx(request, **ctx))


@staff_router.get("", response_class=HTMLResponse)
async def sites_admin(request: Request, user: dict = Depends(require_permission("manage_sites"))):
    with get_db() as conn:
        rows = sites.list_view(conn, include_inactive=True)
        rack_off = [dict(r) for r in conn.execute("SELECT * FROM hunting_sites WHERE site_type='rack'")] if not sites.rack_enabled(conn) else []
        coteries = [dict(c) for c in co.list_all(conn)]
        ctx = dict(sites=rows, mode=sites.mode(conn), modes=sites.MODES, rack=sites.rack_enabled(conn), rack_hidden=rack_off, coteries=coteries,
                   styles=sorted(sites.style_map(conn).items()), labels=sites.STYLE_LABELS, merits=sites.DOMAIN_MERITS, edit_id=_int(request.query_params.get("edit")))
    return templates.TemplateResponse(request, "staff/sites.html", _ctx(request, **ctx))


def _go(request: Request, msg: str, kind: str = "success", anchor: str = ""):
    request.session["flash"] = [{"kind": kind, "message": msg}]
    return RedirectResponse(url="/staff/sites" + anchor, status_code=303)


def _action(fn):
    async def handler(request: Request, user: dict = Depends(require_permission("manage_sites")), _: None = Depends(csrf_protect)):
        form = await request.form()
        with get_db() as conn:
            try:
                return _go(request, fn(conn, str(user["id"]), form) or "Saved.")
            except ValueError as e:
                return _go(request, str(e), "error")
    return handler


def _save(conn, actor, f):
    sid = sites.save_site(conn, actor, _int(f.get("site_id")) or None, f)
    return f"Saved {f.get('name')}."


def _settings(conn, actor, f):
    upsert_settings(conn, actor_id=actor, site_mode=f.get("site_mode") if f.get("site_mode") in sites.MODES else "single", rack_enabled=1 if f.get("rack_enabled") == "on" else 0)
    return "Site settings saved."


_A = {
    "save": _save,
    "delete": lambda c, a, f: (sites.delete_site(c, a, _int(f.get("site_id"))), "Site deleted.")[1],
    "owner": lambda c, a, f: (sites.set_owner(c, a, _int(f.get("site_id")), _int(f.get("coterie_id")) or None), "Owner updated.")[1],
    "assign": lambda c, a, f: (sites.assign(c, a, _int(f.get("site_id")), _int(f.get("coterie_id"))), "Coterie moved.")[1],
    "styles": lambda c, a, f: (sites.save_styles(c, a, f), "Hunting styles saved.")[1],
    "settings": _settings,
}
for _p, _f in _A.items():
    staff_router.post(f"/{_p}")(_action(_f))
