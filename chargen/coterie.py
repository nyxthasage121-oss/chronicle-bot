"""Coteries: formation, creation dots, membership, staff sign-off.

Ported from Enoch and simplified (no hunting sites or coterie projects). Differences:
  * Invitations need the invited character's player to accept before anyone is added.
  * The founder confirms the characters already know each other.
  * A member can donate a Background from their sheet; staff approve it.
  * The member cap is a setting (default 6).
Rules: 2 free dots per member, plus 1 per Flaw dot (Flaws capped at 4 dots) to spend on the
Domain traits Chasse, Lien and Portillon (max 3 each at creation) and on Merits/Backgrounds
(max 3 each). Creation dots only open while the coterie is `forming`.
"""
from __future__ import annotations

from .db import _now, get_character, get_settings, write_audit

FREE_DOTS_PER_MEMBER = 2
FLAW_BONUS_CAP = 4
DOMAIN_CREATION_CAP = 3
NAMED_CAP = 3
DOMAIN_CAP = 5
DOMAIN = ("chasse", "lien", "portillon")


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
                           WHERE m.character_id=? AND co.status='active' LIMIT 1""", (character_id,)).fetchone()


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


def rating(conn, coterie_id: int, kind: str, name: str | None = None) -> int:
    q = "SELECT COALESCE(SUM(dots),0) n FROM coterie_traits WHERE coterie_id=? AND kind=? AND status='active'"
    args: list = [coterie_id, kind]
    if name is not None:
        q += " AND LOWER(name)=LOWER(?)"; args.append(name)
    n = int(conn.execute(q, args).fetchone()["n"])
    return min(DOMAIN_CAP, n) if kind in DOMAIN else n


def sheet(conn, coterie_id: int) -> dict:
    """The coterie as it stands: Domain ratings and the named traits (summed by name)."""
    out = {"domain": {k: rating(conn, coterie_id, k) for k in DOMAIN}, "merits": {}, "backgrounds": {}, "flaws": {}}
    for t in traits(conn, coterie_id, include_pending=False):
        if t["status"] != "active" or t["kind"] in DOMAIN:
            continue
        bucket = out[{"merit": "merits", "background": "backgrounds", "flaw": "flaws"}[t["kind"]]]
        bucket[t["name"]] = bucket.get(t["name"], 0) + t["dots"]
    return out


def budget(conn, coterie_id: int) -> dict:
    n = len(members(conn, coterie_id))
    base = FREE_DOTS_PER_MEMBER * n
    flaw_dots = rating(conn, coterie_id, "flaw")
    bonus = min(FLAW_BONUS_CAP, flaw_dots)
    used = int(conn.execute("SELECT COALESCE(SUM(dots),0) n FROM coterie_traits WHERE coterie_id=? "
                            "AND source='creation_free' AND status='active'", (coterie_id,)).fetchone()["n"])
    return {"members": n, "base": base, "bonus": bonus, "total": base + bonus, "used": used,
            "left": max(0, base + bonus - used), "flaw_dots": flaw_dots, "flaw_left": max(0, FLAW_BONUS_CAP - flaw_dots)}


def _forming(conn, coterie_id: int) -> dict:
    co = get(conn, coterie_id)
    if not co or co["status"] != "active":
        raise ValueError("Coterie not found.")
    if co["creation_state"] != "forming":
        raise ValueError("The coterie sheet is only open while it is forming.")
    return co


def add_free_dots(conn, coterie_id: int, character_id: int, kind: str, name: str | None, dots: int) -> None:
    _forming(conn, coterie_id)
    if not is_member(conn, coterie_id, character_id):
        raise ValueError("That character isn't in this coterie.")
    if kind not in DOMAIN + ("merit", "background"):
        raise ValueError("Free dots go to Chasse, Lien, Portillon, a Merit or a Background.")
    if dots < 1:
        raise ValueError("Put in at least 1 dot.")
    name = (name or "").strip()[:60] or None
    if kind in ("merit", "background") and not name:
        raise ValueError("Name the Merit or Background.")
    if kind in DOMAIN:
        name = None
    b = budget(conn, coterie_id)
    if dots > b["left"]:
        raise ValueError(f"Only {b['left']} creation dot(s) left ({b['base']} from members + {b['bonus']} from Flaws).")
    cur = rating(conn, coterie_id, kind, name)
    cap = DOMAIN_CREATION_CAP if kind in DOMAIN else NAMED_CAP
    if cur + dots > cap:
        raise ValueError(f"{(name or kind).title()} is capped at {cap} dots at creation.")
    conn.execute("INSERT INTO coterie_traits (coterie_id, character_id, kind, name, dots, source, note, created_at) "
                 "VALUES (?,?,?,?,?,'creation_free','Free creation dots',?)",
                 (coterie_id, character_id, kind, name, dots, _now()))


def add_flaw(conn, coterie_id: int, name: str, dots: int) -> None:
    _forming(conn, coterie_id)
    name = (name or "").strip()[:60]
    if not name:
        raise ValueError("Name the Flaw.")
    if dots < 1:
        raise ValueError("A Flaw is at least 1 dot.")
    b = budget(conn, coterie_id)
    if dots > b["flaw_left"]:
        raise ValueError(f"A coterie can take at most {FLAW_BONUS_CAP} Flaw dots at creation ({b['flaw_left']} left).")
    conn.execute("INSERT INTO coterie_traits (coterie_id, character_id, kind, name, dots, source, note, created_at) "
                 "VALUES (?,NULL,'flaw',?,?,'flaw_bonus','Creation Flaw',?)", (coterie_id, name, dots, _now()))


def remove_trait(conn, coterie_id: int, trait_id: int) -> None:
    """While forming, anyone in the coterie can take a creation entry back out."""
    _forming(conn, coterie_id)
    t = conn.execute("SELECT * FROM coterie_traits WHERE id=? AND coterie_id=?", (trait_id, coterie_id)).fetchone()
    if not t or t["source"] not in ("creation_free", "flaw_bonus"):
        raise ValueError("That entry can't be removed here.")
    conn.execute("UPDATE coterie_traits SET status='removed' WHERE id=?", (trait_id,))
    # Taking a Flaw out can leave more free dots spent than the pool allows.
    b = budget(conn, coterie_id)
    if b["used"] > b["total"]:
        extra = b["used"] - b["total"]
        for r in conn.execute("SELECT id, dots FROM coterie_traits WHERE coterie_id=? AND source='creation_free' "
                              "AND status='active' ORDER BY id DESC", (coterie_id,)).fetchall():
            if extra <= 0:
                break
            conn.execute("UPDATE coterie_traits SET status='removed' WHERE id=?", (r["id"],))
            extra -= r["dots"]


# ── Formation and membership ────────────────────────────────────────────────

def _busy(conn, character_id: int) -> bool:
    return for_character(conn, character_id) is not None


def create(conn, founder: dict, name: str, concept: str, description: str, acquainted: bool) -> dict:
    name = (name or "").strip()[:80]
    if not name:
        raise ValueError("Give the coterie a name.")
    if not founder.get("is_approved"):
        raise ValueError("Your character has to be approved before it can found a coterie.")
    if _busy(conn, founder["id"]):
        raise ValueError(f"{founder['name']} is already in a coterie.")
    if not acquainted:
        raise ValueError("Confirm that the characters know each other before founding a coterie.")
    now = _now()
    cur = conn.execute("INSERT INTO coteries (name, concept, description, members_acquainted, created_by, created_at, updated_at) "
                       "VALUES (?,?,?,1,?,?,?)", (name, (concept or "").strip()[:200], (description or "").strip()[:2000],
                                                  founder["discord_id"], now, now))
    conn.execute("INSERT INTO coterie_members (coterie_id, character_id, role, joined_at) VALUES (?,?,'leader',?)",
                 (cur.lastrowid, founder["id"], now))
    write_audit(conn, founder["discord_id"], "create_coterie", "coterie", cur.lastrowid, after={"name": name})
    return get(conn, cur.lastrowid)


def update_details(conn, coterie_id: int, name: str, concept: str, description: str) -> None:
    name = (name or "").strip()[:80]
    if not name:
        raise ValueError("Give the coterie a name.")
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
    if co["creation_state"] == "active":      # an established coterie: staff approve new members
        conn.execute("UPDATE coterie_invites SET status='pending_staff' WHERE id=?", (invite_id,))
        return "awaiting_staff"
    _add_member(conn, row["coterie_id"], row["character_id"])
    conn.execute("UPDATE coterie_invites SET status='accepted', reviewed_at=? WHERE id=?", (_now(), invite_id))
    return "joined"


def cancel_invite(conn, invite_id: int, coterie_id: int) -> None:
    conn.execute("UPDATE coterie_invites SET status='cancelled', reviewed_at=? WHERE id=? AND coterie_id=? "
                 "AND status IN ('invited','pending_staff')", (_now(), invite_id, coterie_id))


def pending_member_requests(conn) -> list[dict]:
    return conn.execute("""SELECT i.*, co.name AS coterie_name, c.name AS character_name FROM coterie_invites i
                           JOIN coteries co ON co.id=i.coterie_id JOIN characters c ON c.id=i.character_id
                           WHERE i.status='pending_staff' ORDER BY i.id""").fetchall()


def decide_member_request(conn, invite_id: int, reviewer: str, approve: bool, reason: str = "") -> None:
    row = conn.execute("SELECT * FROM coterie_invites WHERE id=? AND status='pending_staff'", (invite_id,)).fetchone()
    if not row:
        raise ValueError("That request isn't waiting.")
    if approve:
        _add_member(conn, row["coterie_id"], row["character_id"])
    conn.execute("UPDATE coterie_invites SET status=?, reviewed_by=?, reviewed_at=?, reason=? WHERE id=?",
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
    b = budget(conn, coterie_id)      # fewer members → a smaller pool; trim anything now over it
    if get(conn, coterie_id)["creation_state"] == "forming" and b["used"] > b["total"]:
        extra = b["used"] - b["total"]
        for r in conn.execute("SELECT id, dots FROM coterie_traits WHERE coterie_id=? AND source='creation_free' AND status='active' "
                              "ORDER BY id DESC", (coterie_id,)).fetchall():
            if extra <= 0:
                break
            conn.execute("UPDATE coterie_traits SET status='removed' WHERE id=?", (r["id"],))
            extra -= r["dots"]
    write_audit(conn, actor or "system", "leave_coterie", "coterie", coterie_id, after={"character_id": character_id})


# ── Sign-off ─────────────────────────────────────────────────────────────────

def submit(conn, coterie_id: int, actor: str) -> None:
    co = _forming(conn, coterie_id)
    n = len(members(conn, coterie_id))
    if n < 2:
        raise ValueError("A coterie needs at least two members before it can be submitted.")
    conn.execute("UPDATE coteries SET creation_state='submitted', return_reason=NULL, updated_at=? WHERE id=?", (_now(), coterie_id))
    write_audit(conn, actor, "submit_coterie", "coterie", coterie_id)


def approve(conn, coterie_id: int, reviewer: str) -> None:
    co = get(conn, coterie_id)
    if not co or co["creation_state"] != "submitted":
        raise ValueError("That coterie isn't waiting for sign-off.")
    conn.execute("UPDATE coteries SET creation_state='active', return_reason=NULL, updated_at=? WHERE id=?", (_now(), coterie_id))
    write_audit(conn, reviewer, "approve_coterie", "coterie", coterie_id)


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


def disband(conn, coterie_id: int, actor: str) -> None:
    conn.execute("UPDATE coteries SET status='disbanded', updated_at=? WHERE id=?", (_now(), coterie_id))
    conn.execute("UPDATE coterie_invites SET status='cancelled' WHERE coterie_id=? AND status IN ('invited','pending_staff')", (coterie_id,))
    write_audit(conn, actor, "disband_coterie", "coterie", coterie_id)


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
