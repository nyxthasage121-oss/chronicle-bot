"""Coteries: formation, creation dots, membership, staff sign-off.

Ported from Enoch and rebuilt around the V5 Corebook (p.195-196) and Players Guide (ch.5):
  * The coterie pool starts at ONE free dot per player character (settings can allow 2 for
    groups of 3 or fewer, add a "strong coterie" bonus, or let members add their own
    Advantage dots). Coterie Flaws add pool dots 1:1.
  * Dots buy Domain traits (Chasse, Lien, Portillon), coterie Backgrounds, Merits and Domain
    Merits, all from the books' lists. Clan Coterie Merits need a member of that clan.
  * Every member has to agree to the sheet before it can be submitted ("every player must agree").
  * Invitations need the invited player to accept; new members of an active coterie need staff.
  * A member may donate Background dots later (default 1 dot each, staff approve).
Creation dots only open while the coterie is `forming`.
"""
from __future__ import annotations

import json
from pathlib import Path

from . import v5_traits as v
from .db import _now, get_character, get_settings, write_audit

_CAT = json.loads((Path(__file__).parent.parent / "packages" / "rules" / "coterie.json").read_text(encoding="utf-8"))
BACKGROUNDS = {b["name"].lower(): b for b in _CAT["backgrounds"]}
BG_FLAWS = {b["name"].lower(): b for b in _CAT["background_flaws"]}
MERITS = {m["name"].lower(): m for m in _CAT["merits"] + _CAT["domain_merits"] + _CAT["clan_merits"]}
FLAWS = {f["name"].lower(): f for f in _CAT["flaws"]}
DOMAIN = ("chasse", "lien", "portillon")
DOMAIN_CAP = 5
NAMED_CAP = 5


def catalog() -> dict:
    return _CAT


def setting(conn, key: str, default: int) -> int:
    try:
        return int((get_settings(conn) or {}).get(key, default))
    except (TypeError, ValueError):
        return default


def min_members(conn) -> int:
    try:
        n = int((get_settings(conn) or {}).get("coterie_min_members") or 3)
    except (TypeError, ValueError):
        n = 3
    return max(1, min(n, max_members(conn)))


def max_members(conn) -> int:
    try:
        n = int((get_settings(conn) or {}).get("coterie_max_members") or 6)
    except (TypeError, ValueError):
        n = 6
    return n if n > 0 else 6


def get(conn, coterie_id: int) -> dict | None:
    return conn.execute("SELECT * FROM coteries WHERE id=?", (coterie_id,)).fetchone()


def for_character(conn, character_id: int) -> dict | None:
    return conn.execute("""SELECT co.* FROM coteries co JOIN coterie_members m ON m.coterie_id=co.id
                           WHERE m.character_id=? AND co.status='active' ORDER BY co.id LIMIT 1""", (character_id,)).fetchone()


def members(conn, coterie_id: int) -> list[dict]:
    return conn.execute("""SELECT m.*, c.name AS character_name, c.clan, c.discord_id,
                                  COALESCE(pp.username, c.discord_id) AS player
                           FROM coterie_members m JOIN characters c ON c.id=m.character_id
                           LEFT JOIN player_profiles pp ON pp.discord_id=c.discord_id
                           WHERE m.coterie_id=? ORDER BY m.role DESC, c.name""", (coterie_id,)).fetchall()


def is_member(conn, coterie_id: int, character_id: int) -> bool:
    return bool(conn.execute("SELECT 1 FROM coterie_members WHERE coterie_id=? AND character_id=?",
                             (coterie_id, character_id)).fetchone())


def is_leader(conn, coterie_id: int, character_id: int) -> bool:
    return bool(conn.execute("SELECT 1 FROM coterie_members WHERE coterie_id=? AND character_id=? AND role='leader'",
                             (coterie_id, character_id)).fetchone())


def list_for_player(conn, discord_id: str) -> list[dict]:
    return conn.execute("""SELECT DISTINCT co.*, c.id AS my_character_id, c.name AS my_character
                           FROM coteries co JOIN coterie_members m ON m.coterie_id=co.id
                           JOIN characters c ON c.id=m.character_id
                           WHERE c.discord_id=? AND co.status='active' ORDER BY co.name""", (discord_id,)).fetchall()


def list_all(conn, state: str | None = None) -> list[dict]:
    q = ("SELECT co.*, (SELECT COUNT(*) FROM coterie_members m WHERE m.coterie_id=co.id) AS member_count "
         "FROM coteries co WHERE co.status='active'")
    args: tuple = ()
    if state:
        q += " AND co.creation_state=?"; args = (state,)
    return conn.execute(q + " ORDER BY co.name", args).fetchall()


# ── Traits ───────────────────────────────────────────────────────────────────

def traits(conn, coterie_id: int, include_pending: bool = True) -> list[dict]:
    statuses = "('active','suspended','pending')" if include_pending else "('active','suspended')"
    return conn.execute(f"""SELECT t.*, c.name AS character_name FROM coterie_traits t
                            LEFT JOIN characters c ON c.id=t.character_id
                            WHERE t.coterie_id=? AND t.status IN {statuses} ORDER BY t.kind, t.name, t.id""",
                        (coterie_id,)).fetchall()


def _domain_merit_boost(conn, coterie_id: int, kind: str) -> int:
    n = 0
    for r in conn.execute("SELECT name, dots FROM coterie_traits WHERE coterie_id=? AND kind='merit' AND status='active'", (coterie_id,)).fetchall():
        m = MERITS.get((r["name"] or "").lower())
        if m and m.get("boosts") == kind:
            n += int(r["dots"])
    return n


def rating(conn, coterie_id: int, kind: str, name: str | None = None) -> int:
    q = "SELECT COALESCE(SUM(dots),0) n FROM coterie_traits WHERE coterie_id=? AND kind=? AND status='active'"
    args: list = [coterie_id, kind]
    if name is not None:
        q += " AND LOWER(name)=LOWER(?)"; args.append(name)
    n = int(conn.execute(q, args).fetchone()["n"])
    if kind in DOMAIN:
        n = min(DOMAIN_CAP, n + _domain_merit_boost(conn, coterie_id, kind))
    return n


def sheet(conn, coterie_id: int) -> dict:
    """The coterie as it stands: Domain ratings and the named traits (summed by name)."""
    out = {"domain": {k: rating(conn, coterie_id, k) for k in DOMAIN}, "merits": {}, "backgrounds": {}, "flaws": {}}
    for t in traits(conn, coterie_id, include_pending=False):
        if t["status"] != "active" or t["kind"] in DOMAIN or t["kind"] == "pool":
            continue
        bucket = out[{"merit": "merits", "background": "backgrounds", "flaw": "flaws"}[t["kind"]]]
        bucket[t["name"]] = bucket.get(t["name"], 0) + t["dots"]
    return out


def pool_rules(conn, n_members: int) -> dict:
    per = max(0, setting(conn, "coterie_free_dots_per_member", 1))
    if setting(conn, "coterie_small_group_bonus", 0) and 0 < n_members <= 3:
        per = max(per, 2)
    return {"per_member": per, "bonus_pool": max(0, setting(conn, "coterie_bonus_pool", 0)),
            "flaw_cap": max(0, setting(conn, "coterie_flaw_cap", 0)),
            "domain_cap": max(1, min(DOMAIN_CAP, setting(conn, "coterie_domain_creation_cap", 5))),
            "donation_cap": max(0, setting(conn, "coterie_donation_cap", 0)),
            "multi": bool(setting(conn, "coterie_multi_allowed", 0))}


def budget(conn, coterie_id: int) -> dict:
    n = len(members(conn, coterie_id))
    rules = pool_rules(conn, n)
    base = rules["per_member"] * n + rules["bonus_pool"]
    flaw_dots = rating(conn, coterie_id, "flaw")
    bonus = min(rules["flaw_cap"], flaw_dots) if rules["flaw_cap"] else flaw_dots
    personal = int(conn.execute("SELECT COALESCE(SUM(dots),0) n FROM coterie_traits WHERE coterie_id=? AND source='personal' "
                                "AND status='active'", (coterie_id,)).fetchone()["n"])
    used = int(conn.execute("SELECT COALESCE(SUM(dots),0) n FROM coterie_traits WHERE coterie_id=? "
                            "AND source='creation_free' AND status='active'", (coterie_id,)).fetchone()["n"])
    total = base + bonus + personal
    return {"members": n, "base": base, "bonus": bonus, "personal": personal, "total": total, "used": used,
            "left": max(0, total - used), "flaw_dots": flaw_dots, "rules": rules,
            "flaw_left": (max(0, rules["flaw_cap"] - flaw_dots) if rules["flaw_cap"] else None)}


def _forming(conn, coterie_id: int) -> dict:
    co = get(conn, coterie_id)
    if not co or co["status"] != "active":
        raise ValueError("Coterie not found.")
    if co["creation_state"] != "forming":
        raise ValueError("The coterie sheet is only open while it is forming.")
    return co


def _changed(conn, coterie_id: int) -> None:
    """The sheet changed, so everyone has to agree to it again."""
    conn.execute("UPDATE coterie_members SET agreed=0 WHERE coterie_id=?", (coterie_id,))
    conn.execute("UPDATE coteries SET updated_at=? WHERE id=?", (_now(), coterie_id))


def _clans(conn, coterie_id: int) -> set[str]:
    return {v.clan_slug(m["clan"]) for m in members(conn, coterie_id)}


def available(conn, coterie_id: int) -> dict:
    """What this coterie can pick from: Backgrounds, Merits (incl. Domain and clan Merits for clans present) and Flaws."""
    clans = _clans(conn, coterie_id)
    merits = [m for m in _CAT["merits"] + _CAT["domain_merits"]] + [m for m in _CAT["clan_merits"] if m["clan"] in clans]
    return {"backgrounds": _CAT["backgrounds"], "merits": merits, "flaws": _CAT["flaws"] + _CAT["background_flaws"]}


def _pick(table: dict, name: str, label: str) -> dict:
    entry = table.get((name or "").strip().lower())
    if not entry:
        raise ValueError(f"Pick a {label} from the list.")
    return entry


def add_free_dots(conn, coterie_id: int, character_id: int, kind: str, name: str | None, dots: int) -> None:
    _forming(conn, coterie_id)
    if not is_member(conn, coterie_id, character_id):
        raise ValueError("That character isn't in this coterie.")
    if kind not in DOMAIN + ("merit", "background"):
        raise ValueError("Pool dots go to Chasse, Lien, Portillon, a Merit or a Background.")
    if dots < 1:
        raise ValueError("Put in at least 1 dot.")
    entry = None
    if kind in DOMAIN:
        name = None
    elif kind == "background":
        entry = _pick(BACKGROUNDS, name, "Background"); name = entry["name"]
    else:
        entry = _pick(MERITS, name, "Merit"); name = entry["name"]
        if entry.get("clan") and entry["clan"] not in _clans(conn, coterie_id):
            raise ValueError(f"{name} needs a coterie member of that clan.")
        if dots not in entry["dots"] and len(entry["dots"]) == 1:
            dots = entry["dots"][0]          # fixed-cost Merit: it costs what it costs
    b = budget(conn, coterie_id)
    if dots > b["left"]:
        raise ValueError(f"Only {b['left']} pool dot(s) left ({b['base']} from members + {b['bonus']} from Flaws"
                         + (f" + {b['personal']} personal" if b["personal"] else "") + ").")
    cur = rating(conn, coterie_id, kind, name)
    cap = b["rules"]["domain_cap"] if kind in DOMAIN else (max(entry["dots"]) if entry else NAMED_CAP)
    if cur + dots > cap:
        raise ValueError(f"{(name or kind).title()} is capped at {cap} dots.")
    if entry and entry.get("boosts"):
        if rating(conn, coterie_id, entry["boosts"]) + dots > b["rules"]["domain_cap"]:
            raise ValueError(f"That would push {entry['boosts'].title()} past {b['rules']['domain_cap']}.")
    conn.execute("INSERT INTO coterie_traits (coterie_id, character_id, kind, name, dots, source, note, created_at) "
                 "VALUES (?,?,?,?,?,'creation_free','Pool dots',?)", (coterie_id, character_id, kind, name, dots, _now()))
    _changed(conn, coterie_id)


def _donated(conn, coterie_id: int, character_id: int) -> int:
    return int(conn.execute("SELECT COALESCE(SUM(dots),0) n FROM coterie_traits WHERE coterie_id=? AND character_id=? "
                            "AND source IN ('donated','personal') AND status IN ('active','pending')",
                            (coterie_id, character_id)).fetchone()["n"])


def add_personal_dots(conn, coterie_id: int, character_id: int, dots: int) -> None:
    """At creation a member donates leftover Advantage dots to the pool (Corebook p.195). One donation limit
    covers this and later Background donations; staff confirm the dots really are spare."""
    _forming(conn, coterie_id)
    if not is_member(conn, coterie_id, character_id):
        raise ValueError("That character isn't in this coterie.")
    cap = pool_rules(conn, 0)["donation_cap"]
    given = _donated(conn, coterie_id, character_id)
    if dots < 1 or (cap and given + dots > cap):
        raise ValueError(f"Each member can donate {cap} Advantage dot(s) to the coterie ({max(0, cap - given)} left)." if cap
                         else "Donate at least 1 dot.")
    conn.execute("INSERT INTO coterie_traits (coterie_id, character_id, kind, name, dots, source, note, created_at) "
                 "VALUES (?,?,'pool','Donated Advantage dots',?,'personal','Staff: confirm these were spare Advantage dots',?)",
                 (coterie_id, character_id, dots, _now()))
    _changed(conn, coterie_id)


def add_flaw(conn, coterie_id: int, name: str, dots: int) -> None:
    _forming(conn, coterie_id)
    entry = FLAWS.get((name or "").strip().lower()) or BG_FLAWS.get((name or "").strip().lower())
    if not entry:
        raise ValueError("Pick a Flaw from the list.")
    if dots not in entry["dots"]:
        dots = entry["dots"][0] if len(entry["dots"]) == 1 else dots
    if dots not in entry["dots"]:
        raise ValueError(f"{entry['name']} can be {', '.join(map(str, entry['dots']))} dot(s).")
    b = budget(conn, coterie_id)
    if b["flaw_left"] is not None and dots > b["flaw_left"]:
        raise ValueError(f"This chronicle limits coterie Flaws to {b['rules']['flaw_cap']} dot(s) at creation ({b['flaw_left']} left).")
    conn.execute("INSERT INTO coterie_traits (coterie_id, character_id, kind, name, dots, source, note, created_at) "
                 "VALUES (?,NULL,'flaw',?,?,'flaw_bonus','Creation Flaw',?)", (coterie_id, entry["name"], dots, _now()))
    _changed(conn, coterie_id)


def _trim_overspend(conn, coterie_id: int) -> None:
    b = budget(conn, coterie_id)
    extra = b["used"] - b["total"]
    for r in conn.execute("SELECT id, dots FROM coterie_traits WHERE coterie_id=? AND source='creation_free' "
                          "AND status='active' ORDER BY id DESC", (coterie_id,)).fetchall():
        if extra <= 0:
            break
        conn.execute("UPDATE coterie_traits SET status='removed' WHERE id=?", (r["id"],))
        extra -= r["dots"]


def remove_trait(conn, coterie_id: int, trait_id: int) -> None:
    """While forming, anyone in the coterie can take a creation entry back out."""
    _forming(conn, coterie_id)
    t = conn.execute("SELECT * FROM coterie_traits WHERE id=? AND coterie_id=?", (trait_id, coterie_id)).fetchone()
    if not t or t["source"] not in ("creation_free", "flaw_bonus", "personal"):
        raise ValueError("That entry can't be removed here.")
    conn.execute("UPDATE coterie_traits SET status='removed' WHERE id=?", (trait_id,))
    _trim_overspend(conn, coterie_id)      # taking a Flaw out can leave dots overspent
    _changed(conn, coterie_id)


def agree(conn, coterie_id: int, character_id: int) -> None:
    _forming(conn, coterie_id)
    conn.execute("UPDATE coterie_members SET agreed=1 WHERE coterie_id=? AND character_id=?", (coterie_id, character_id))


# ── Formation and membership ────────────────────────────────────────────────

def in_any(conn, character_id: int) -> bool:
    return for_character(conn, character_id) is not None


def free_to_join(conn, character_id: int) -> bool:
    return not _busy(conn, character_id)


def _busy(conn, character_id: int) -> bool:
    """Blocks joining/founding when the character already has a coterie — unless staff allow several."""
    return in_any(conn, character_id) and not pool_rules(conn, 0)["multi"]


def _name_taken(conn, name: str, exclude_id: int = 0) -> bool:
    return bool(conn.execute("SELECT 1 FROM coteries WHERE status='active' AND id!=? AND LOWER(name)=LOWER(?)", (exclude_id, name)).fetchone())


def create(conn, founder: dict, name: str, concept: str, description: str, acquainted: bool, site_id: int | None = None) -> dict:
    name = (name or "").strip()[:80]
    if not name:
        raise ValueError("Give the coterie a name.")
    if _name_taken(conn, name):
        raise ValueError(f"There is already a coterie called {name}. Pick a different name.")
    if not founder.get("is_approved"):
        raise ValueError("Your character has to be approved before it can found a coterie.")
    if _busy(conn, founder["id"]):
        raise ValueError(f"{founder['name']} is already in a coterie.")
    if not acquainted:
        raise ValueError("Confirm that the characters know each other before founding a coterie.")
    from . import sites
    if site_id or sites.claimable(conn):
        s = sites.get(conn, site_id) if site_id else None
        if not s or not s["active"] or s["site_type"] != "hunting":
            raise ValueError("Pick the hunting site your coterie is claiming.")
    now = _now()
    cur = conn.execute("INSERT INTO coteries (name, concept, description, members_acquainted, created_by, created_at, updated_at) "
                       "VALUES (?,?,?,1,?,?,?)", (name, (concept or "").strip()[:200], (description or "").strip()[:2000],
                                                  founder["discord_id"], now, now))
    conn.execute("INSERT INTO coterie_members (coterie_id, character_id, role, joined_at) VALUES (?,?,'leader',?)",
                 (cur.lastrowid, founder["id"], now))
    if site_id:
        conn.execute("UPDATE coteries SET site_id=? WHERE id=?", (site_id, cur.lastrowid))
    write_audit(conn, founder["discord_id"], "create_coterie", "coterie", cur.lastrowid, after={"name": name, "site_id": site_id})
    return get(conn, cur.lastrowid)


def update_details(conn, coterie_id: int, name: str, concept: str, description: str) -> None:
    name = (name or "").strip()[:80]
    if not name:
        raise ValueError("Give the coterie a name.")
    if _name_taken(conn, name, coterie_id):
        raise ValueError(f"There is already a coterie called {name}. Pick a different name.")
    conn.execute("UPDATE coteries SET name=?, concept=?, description=?, updated_at=? WHERE id=?",
                 (name, (concept or "").strip()[:200], (description or "").strip()[:2000], _now(), coterie_id))


def invite(conn, coterie_id: int, character_id: int, invited_by: str) -> int:
    co = get(conn, coterie_id)
    if not co or co["status"] != "active":
        raise ValueError("Coterie not found.")
    ch = get_character(conn, character_id)
    if not ch or not ch.get("is_approved"):
        raise ValueError("Only approved characters can be invited.")
    if is_member(conn, coterie_id, character_id):
        raise ValueError(f"{ch['name']} is already a member.")
    if _busy(conn, character_id):
        raise ValueError(f"{ch['name']} is already in another coterie.")
    if conn.execute("SELECT 1 FROM coterie_invites WHERE coterie_id=? AND character_id=? AND status IN ('invited','pending_staff')",
                    (coterie_id, character_id)).fetchone():
        raise ValueError(f"{ch['name']} already has an invitation waiting.")
    if len(members(conn, coterie_id)) >= max_members(conn):
        raise ValueError(f"The coterie is full ({max_members(conn)} members).")
    clash = conn.execute("""SELECT 1 FROM coterie_members m JOIN characters c ON c.id=m.character_id
                            WHERE m.coterie_id=? AND c.discord_id=?""", (coterie_id, ch["discord_id"])).fetchone()
    if clash:
        raise ValueError("That player already has a character in this coterie — one character per player.")
    return conn.execute("INSERT INTO coterie_invites (coterie_id, character_id, invited_by, created_at) VALUES (?,?,?,?)",
                        (coterie_id, character_id, invited_by, _now())).lastrowid


def _add_member(conn, coterie_id: int, character_id: int, role: str = "member") -> None:
    if len(members(conn, coterie_id)) >= max_members(conn):
        raise ValueError(f"The coterie is full ({max_members(conn)} members).")
    if _busy(conn, character_id):
        raise ValueError("That character is already in a coterie.")
    conn.execute("INSERT OR IGNORE INTO coterie_members (coterie_id, character_id, role, joined_at) VALUES (?,?,?,?)",
                 (coterie_id, character_id, role, _now()))
    conn.execute("UPDATE coteries SET updated_at=? WHERE id=?", (_now(), coterie_id))


def invites_for_player(conn, discord_id: str) -> list[dict]:
    return conn.execute("""SELECT i.*, co.name AS coterie_name, c.name AS character_name FROM coterie_invites i
                           JOIN coteries co ON co.id=i.coterie_id JOIN characters c ON c.id=i.character_id
                           WHERE c.discord_id=? AND i.status='invited' AND co.status='active' ORDER BY i.id DESC""",
                        (discord_id,)).fetchall()


def invites_for_coterie(conn, coterie_id: int) -> list[dict]:
    return conn.execute("""SELECT i.*, c.name AS character_name FROM coterie_invites i JOIN characters c ON c.id=i.character_id
                           WHERE i.coterie_id=? AND i.status IN ('invited','pending_staff') ORDER BY i.id""", (coterie_id,)).fetchall()


def respond_invite(conn, invite_id: int, discord_id: str, accept: bool) -> str:
    """The invited character's player answers. Returns 'joined', 'awaiting_staff' or 'declined'."""
    row = conn.execute("""SELECT i.*, c.discord_id AS owner FROM coterie_invites i JOIN characters c ON c.id=i.character_id
                          WHERE i.id=?""", (invite_id,)).fetchone()
    if not row or row["owner"] != discord_id or row["status"] != "invited":
        raise ValueError("That invitation isn't open.")
    if not accept:
        conn.execute("UPDATE coterie_invites SET status='declined', reviewed_at=? WHERE id=?", (_now(), invite_id))
        return "declined"
    co = get(conn, row["coterie_id"])
    if not co or co["status"] != "active":
        raise ValueError("That coterie no longer exists.")
    extra = in_any(conn, row["character_id"])
    if co["creation_state"] == "active" or extra:      # established coterie, or a character's extra coterie: staff decide
        conn.execute("UPDATE coterie_invites SET status='pending_staff', reason=? WHERE id=?",
                     ("Additional coterie: costs 1 dot (3 XP) or a Flaw" if extra else None, invite_id))
        return "awaiting_staff"
    _add_member(conn, row["coterie_id"], row["character_id"])
    _changed(conn, row["coterie_id"])
    conn.execute("UPDATE coterie_invites SET status='accepted', reviewed_at=? WHERE id=?", (_now(), invite_id))
    return "joined"


def cancel_invite(conn, invite_id: int, coterie_id: int) -> None:
    conn.execute("UPDATE coterie_invites SET status='cancelled', reviewed_at=? WHERE id=? AND coterie_id=? "
                 "AND status IN ('invited','pending_staff')", (_now(), invite_id, coterie_id))


def pending_member_requests(conn) -> list[dict]:
    return conn.execute("""SELECT i.*, co.name AS coterie_name, c.name AS character_name FROM coterie_invites i
                           JOIN coteries co ON co.id=i.coterie_id JOIN characters c ON c.id=i.character_id
                           WHERE i.status='pending_staff' ORDER BY i.id""").fetchall()


def decide_member_request(conn, invite_id: int, reviewer: str, approve: bool, reason: str = "", charge_xp: bool = False) -> None:
    row = conn.execute("SELECT * FROM coterie_invites WHERE id=? AND status='pending_staff'", (invite_id,)).fetchone()
    if not row:
        raise ValueError("That request isn't waiting.")
    if approve:
        _add_member(conn, row["coterie_id"], row["character_id"])
        if charge_xp:      # the 3 XP for an additional coterie, written to the ledger
            from . import xp
            xp.adjust_xp(conn, row["character_id"], -3, "Joined an additional coterie", reviewer)
    conn.execute("UPDATE coterie_invites SET status=?, reviewed_by=?, reviewed_at=?, reason=COALESCE(?, reason) WHERE id=?",
                 ("accepted" if approve else "rejected", reviewer, _now(), (reason or "").strip()[:300] or None, invite_id))
    write_audit(conn, reviewer, "approve_coterie_member" if approve else "reject_coterie_member", "coterie", row["coterie_id"],
                after={"character_id": row["character_id"]})


def leave(conn, coterie_id: int, character_id: int, actor: str = "") -> None:
    """Leave (or be removed). Their dots come off the sheet. A leader leaving hands leadership on."""
    if not is_member(conn, coterie_id, character_id):
        raise ValueError("That character isn't in this coterie.")
    was_leader = is_leader(conn, coterie_id, character_id)
    conn.execute("DELETE FROM coterie_members WHERE coterie_id=? AND character_id=?", (coterie_id, character_id))
    conn.execute("UPDATE coterie_traits SET status='removed', note=COALESCE(note,'')||' (member left)' "
                 "WHERE coterie_id=? AND character_id=? AND status IN ('active','suspended','pending')", (coterie_id, character_id))
    rest = members(conn, coterie_id)
    if not rest:
        conn.execute("UPDATE coteries SET status='disbanded', updated_at=? WHERE id=?", (_now(), coterie_id))
    elif was_leader:
        conn.execute("UPDATE coterie_members SET role='leader' WHERE id=?", (rest[0]["id"],))
    if get(conn, coterie_id)["creation_state"] == "forming":
        _trim_overspend(conn, coterie_id)      # fewer members → a smaller pool
        _changed(conn, coterie_id)
    write_audit(conn, actor or "system", "leave_coterie", "coterie", coterie_id, after={"character_id": character_id})


# ── Sign-off ─────────────────────────────────────────────────────────────────

def submit(conn, coterie_id: int, actor: str) -> None:
    co = _forming(conn, coterie_id)
    ms = members(conn, coterie_id)
    need = min_members(conn)
    if len(ms) < need:
        raise ValueError(f"A coterie needs at least {need} characters before it can be submitted. You have {len(ms)}. Invite more members first.")
    waiting = [m["character_name"] for m in ms if not m["agreed"]]
    if waiting:
        raise ValueError("Every member has to agree to the sheet first. Still waiting on: " + ", ".join(waiting) + ".")
    from . import sites
    if not co["site_id"] and sites.claimable(conn):
        raise ValueError("Choose the hunting site your coterie is claiming before you submit.")
    conn.execute("UPDATE coteries SET creation_state='submitted', return_reason=NULL, updated_at=? WHERE id=?", (_now(), coterie_id))
    write_audit(conn, actor, "submit_coterie", "coterie", coterie_id)
    if co["site_id"]:
        from . import alerts
        others = sites.warnings_for(conn, co["site_id"], coterie_id)
        if others:
            alerts.add(conn, "site_overlap", f"{co['name']} is claiming a busy area: " + "; ".join(others), "/staff/sites")


def approve(conn, coterie_id: int, reviewer: str) -> None:
    co = get(conn, coterie_id)
    if not co or co["creation_state"] != "submitted":
        raise ValueError("That coterie isn't waiting for sign-off.")
    conn.execute("UPDATE coteries SET creation_state='active', return_reason=NULL, updated_at=? WHERE id=?", (_now(), coterie_id))
    write_audit(conn, reviewer, "approve_coterie", "coterie", coterie_id)
    from . import sites
    sites.on_approved(conn, coterie_id)
    from . import notify
    notify.tell_coterie(conn, coterie_id, f"✅ {co['name']} signed off", "Staff approved your coterie.", f"/coteries/{coterie_id}")


def send_back(conn, coterie_id: int, reviewer: str, reason: str) -> None:
    co = get(conn, coterie_id)
    if not co or co["creation_state"] != "submitted":
        raise ValueError("That coterie isn't waiting for sign-off.")
    reason = (reason or "").strip()
    if not reason:
        raise ValueError("Say what needs changing.")
    conn.execute("UPDATE coteries SET creation_state='forming', return_reason=?, updated_at=? WHERE id=?",
                 (reason[:500], _now(), coterie_id))
    write_audit(conn, reviewer, "return_coterie", "coterie", coterie_id, after={"reason": reason})
    from . import notify
    notify.tell_coterie(conn, coterie_id, f"📋 {co['name']} sent back", reason[:300], f"/coteries/{coterie_id}")


def disband(conn, coterie_id: int, actor: str) -> None:
    conn.execute("UPDATE coteries SET status='disbanded', updated_at=? WHERE id=?", (_now(), coterie_id))
    conn.execute("UPDATE coterie_invites SET status='cancelled' WHERE coterie_id=? AND status IN ('invited','pending_staff')", (coterie_id,))
    write_audit(conn, actor, "disband_coterie", "coterie", coterie_id)
    from . import sites
    sites.on_disbanded(conn, coterie_id)


# ── Donating a Background ───────────────────────────────────────────────────

def request_donation(conn, coterie_id: int, character_id: int, background: str, dots: int) -> None:
    """A member of an active coterie offers some dots of a Background from their own sheet."""
    co = get(conn, coterie_id)
    if not co or co["creation_state"] != "active":
        raise ValueError("Donations open once the coterie is signed off.")
    if not is_member(conn, coterie_id, character_id):
        raise ValueError("Only members can donate.")
    ch = get_character(conn, character_id)
    have = next((int(b.get("dots") or 0) for b in (ch["sheet_json"].get("backgrounds") or [])
                 if isinstance(b, dict) and str(b.get("name", "")).lower() == (background or "").strip().lower()), 0)
    if dots < 1 or dots > have:
        raise ValueError(f"You only have {have} dot(s) of that Background on your sheet.")
    already = int(conn.execute("SELECT COALESCE(SUM(dots),0) n FROM coterie_traits WHERE coterie_id=? AND character_id=? "
                               "AND kind='background' AND source='donated' AND LOWER(name)=LOWER(?) AND status IN ('active','pending')",
                               (coterie_id, character_id, background.strip())).fetchone()["n"])
    if already + dots > have:
        raise ValueError("You've already offered those dots.")
    cap = pool_rules(conn, 0)["donation_cap"]
    given = _donated(conn, coterie_id, character_id)
    if cap and given + dots > cap:
        raise ValueError(f"Each member can donate {cap} Advantage dot(s) to a coterie ({max(0, cap - given)} left).")
    conn.execute("INSERT INTO coterie_traits (coterie_id, character_id, kind, name, dots, source, status, note, created_at) "
                 "VALUES (?,?,'background',?,?,'donated','pending','Donation awaiting staff',?)",
                 (coterie_id, character_id, background.strip(), dots, _now()))


def pending_donations(conn) -> list[dict]:
    return conn.execute("""SELECT t.*, co.name AS coterie_name, c.name AS character_name FROM coterie_traits t
                           JOIN coteries co ON co.id=t.coterie_id JOIN characters c ON c.id=t.character_id
                           WHERE t.status='pending' AND t.source='donated' ORDER BY t.id""").fetchall()


def decide_donation(conn, trait_id: int, reviewer: str, approve: bool) -> None:
    t = conn.execute("SELECT * FROM coterie_traits WHERE id=? AND status='pending' AND source='donated'", (trait_id,)).fetchone()
    if not t:
        raise ValueError("That donation isn't waiting.")
    conn.execute("UPDATE coterie_traits SET status=?, note=? WHERE id=?",
                 ("active" if approve else "removed", "Donated" if approve else "Donation declined", trait_id))
    write_audit(conn, reviewer, "approve_donation" if approve else "reject_donation", "coterie", t["coterie_id"])


# ── Staff edits ──────────────────────────────────────────────────────────────

def staff_set_trait_status(conn, trait_id: int, status: str, actor: str) -> None:
    if status not in ("active", "suspended", "removed"):
        raise ValueError("Unknown status.")
    conn.execute("UPDATE coterie_traits SET status=? WHERE id=?", (status, trait_id))
    write_audit(conn, actor, "coterie_trait_" + status, "coterie_trait", trait_id)


def staff_grant(conn, coterie_id: int, kind: str, name: str | None, dots: int, actor: str, note: str = "") -> None:
    if kind not in DOMAIN + ("merit", "background", "flaw"):
        raise ValueError("Unknown trait kind.")
    if dots < 1 or dots > 5:
        raise ValueError("Dots must be 1–5.")
    name = (name or "").strip()[:60] or None
    if kind not in DOMAIN and not name:
        raise ValueError("Name the trait.")
    conn.execute("INSERT INTO coterie_traits (coterie_id, kind, name, dots, source, note, created_at) VALUES (?,?,?,?, 'staff_grant', ?, ?)",
                 (coterie_id, kind, None if kind in DOMAIN else name, dots, (note or "Staff grant")[:200], _now()))
    write_audit(conn, actor, "coterie_grant", "coterie", coterie_id, after={"kind": kind, "name": name, "dots": dots})


# ── Growing a signed-off coterie ────────────────────────────────────────────
# After sign-off a coterie only grows when it has finished a project. One member pays the XP
# (3 per dot, the Advantage rate); staff confirm the project was really completed before the dot lands.

ADVANCE_XP_PER_DOT = 3


def advances(conn, coterie_id: int | None = None, status: str | None = None) -> list[dict]:
    where, args = ["1=1"], []
    if coterie_id:
        where.append("a.coterie_id=?"); args.append(coterie_id)
    if status:
        where.append("a.status=?"); args.append(status)
    return conn.execute(f"""SELECT a.*, co.name AS coterie_name, c.name AS payer FROM coterie_advances a
                            JOIN coteries co ON co.id=a.coterie_id JOIN characters c ON c.id=a.character_id
                            WHERE {' AND '.join(where)} ORDER BY a.id DESC LIMIT 60""", args).fetchall()


def _spendable(conn, char: dict) -> int:
    pending = int(conn.execute("SELECT COALESCE(SUM(verified_cost),0) n FROM spend_requests WHERE character_id=? AND status='pending'",
                               (char["id"],)).fetchone()["n"])
    pending += int(conn.execute("SELECT COALESCE(SUM(cost),0) n FROM coterie_advances WHERE character_id=? AND status='pending'",
                                (char["id"],)).fetchone()["n"])
    return max(0, int(char["xp_total"]) - int(char["xp_spent"]) - pending)


def _check_advance(conn, coterie_id: int, kind: str, name: str | None) -> tuple[str | None, int, int, int]:
    """Validate one more dot. Returns (name, current, new, cost); raises ValueError."""
    if kind not in DOMAIN + ("merit", "background"):
        raise ValueError("Pick a Domain trait, a Background or a Merit.")
    entry = None
    if kind in DOMAIN:
        name = None
    elif kind == "background":
        entry = _pick(BACKGROUNDS, name, "Background"); name = entry["name"]
    else:
        entry = _pick(MERITS, name, "Merit"); name = entry["name"]
        if entry.get("clan") and entry["clan"] not in _clans(conn, coterie_id):
            raise ValueError(f"{name} needs a coterie member of that clan.")
    cur = rating(conn, coterie_id, kind, name)
    cap = DOMAIN_CAP if kind in DOMAIN else max(entry["dots"])
    if cur + 1 > cap:
        raise ValueError(f"{(name or kind).title()} is already at its limit of {cap}.")
    if entry and entry["dots"] and len(entry["dots"]) == 1 and cur >= 1:
        raise ValueError(f"{name} is a fixed-cost Merit; it can't grow.")
    return name, cur, cur + 1, ADVANCE_XP_PER_DOT


def request_advance(conn, coterie_id: int, character_id: int, kind: str, name: str | None, project: str) -> int:
    co = get(conn, coterie_id)
    if not co or co["creation_state"] != "active":
        raise ValueError("A coterie can grow once it has been signed off.")
    if not is_member(conn, coterie_id, character_id):
        raise ValueError("Only members can ask for this.")
    project = (project or "").strip()
    if len(project) < 10:
        raise ValueError("Describe the project the coterie completed (what they did, and where it played out).")
    name, cur, new, cost = _check_advance(conn, coterie_id, kind, name)
    ch = get_character(conn, character_id)
    if cost > _spendable(conn, ch):
        raise ValueError(f"This costs {cost} XP and you have {_spendable(conn, ch)} to spend.")
    if conn.execute("SELECT 1 FROM coterie_advances WHERE coterie_id=? AND kind=? AND COALESCE(name,'')=COALESCE(?,'') AND status='pending'",
                    (coterie_id, kind, name)).fetchone():
        raise ValueError("There is already a request waiting for that.")
    return conn.execute("INSERT INTO coterie_advances (coterie_id, character_id, kind, name, current_dots, new_dots, cost, project, created_at) "
                        "VALUES (?,?,?,?,?,?,?,?,?)", (coterie_id, character_id, kind, name, cur, new, cost, project[:600], _now())).lastrowid


def cancel_advance(conn, advance_id: int, character_id: int) -> None:
    conn.execute("UPDATE coterie_advances SET status='cancelled', reviewed_at=? WHERE id=? AND character_id=? AND status='pending'",
                 (_now(), advance_id, character_id))


def decide_advance(conn, advance_id: int, reviewer: str, approve: bool, project_done: bool = False, reason: str = "") -> None:
    a = conn.execute("SELECT * FROM coterie_advances WHERE id=? AND status='pending'", (advance_id,)).fetchone()
    if not a:
        raise ValueError("That request isn't waiting.")
    now = _now()
    if not approve:
        conn.execute("UPDATE coterie_advances SET status='rejected', reviewed_by=?, reviewed_at=?, reason=? WHERE id=?",
                     (reviewer, now, (reason or "").strip()[:300] or None, advance_id))
        return
    if not project_done:
        raise ValueError("Confirm the project was completed before approving.")
    ch = get_character(conn, a["character_id"])
    if not is_member(conn, a["coterie_id"], a["character_id"]):
        raise ValueError("The paying member has left the coterie.")
    name, cur, new, cost = _check_advance(conn, a["coterie_id"], a["kind"], a["name"])
    if cost > max(0, int(ch["xp_total"]) - int(ch["xp_spent"])):
        raise ValueError(f"{ch['name']} no longer has {cost} XP free.")
    conn.execute("UPDATE characters SET xp_spent = xp_spent + ?, updated_at=? WHERE id=?", (cost, now, ch["id"]))
    conn.execute("INSERT INTO ledger_entries (character_id, entry_type, xp_delta, reference_type, reference_id, note, created_by, created_at) "
                 "VALUES (?, 'spend', ?, 'coterie_advance', ?, ?, ?, ?)",
                 (ch["id"], -cost, advance_id, f"Coterie: {name or a['kind'].title()} {cur}→{new}", reviewer, now))
    conn.execute("INSERT INTO coterie_traits (coterie_id, character_id, kind, name, dots, source, note, created_at) "
                 "VALUES (?,?,?,?,1,'paid_xp','Paid with XP after a completed project',?)", (a["coterie_id"], ch["id"], a["kind"], name, now))
    conn.execute("UPDATE coterie_advances SET status='approved', reviewed_by=?, reviewed_at=? WHERE id=?", (reviewer, now, advance_id))
    write_audit(conn, reviewer, "approve_coterie_advance", "coterie", a["coterie_id"], after={"kind": a["kind"], "name": name, "new": new, "cost": cost})
