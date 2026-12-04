"""Boons and Debts, tracked individually (Players Guide p.115; Corebook pp.314-315).

A boon is a favour one Kindred (or a coterie) owes another. Trivial boons aren't tracked. Only the holder can say a
boon is satisfied or excuse it. Boons and Debts can't be bought or bought off with XP; they come and go through play.
Either side can be a server character, a coterie (any member can act for it) or just a name (an NPC)."""
from __future__ import annotations

from .db import _now, get_character, write_audit

SIZES = {"minor": "Minor", "major": "Major", "life": "Life"}
TIERS = [("neonate", "Neonate"), ("ancilla", "Ancilla"), ("elder", "Elder"),
         ("council", "Primogen / Anarch council member"), ("prince", "Prince or Baron")]
_BOON = {"neonate": (1, 2), "ancilla": (1, 2), "elder": (2, 3), "council": (2, 3), "prince": (3, 4)}
_DEBT = {"neonate": (1, 1, 2), "ancilla": (1, 1, 2), "elder": (1, 2, 2), "council": (2, 2, 3), "prince": (2, 3, 3)}
LIVE = ("proposed", "active")


def dots(kind: str, size: str, tier: str) -> int | None:
    """What the sheet would show for it: a Merit (boon held) or Flaw (debt owed). A Life Boon costs three more dots
    than the equivalent Minor Boon."""
    if tier not in _BOON or size not in SIZES:
        return None
    if kind == "boon":
        mn, mj = _BOON[tier]
        return {"minor": mn, "major": mj, "life": mn + 3}[size]
    return _DEBT[tier][("minor", "major", "life").index(size)]


def _party(conn, kind: str, row: dict) -> dict:
    """Describe one side: {character, coterie, name, label}."""
    cid, coid, name = row.get(f"{kind}_character_id"), row.get(f"{kind}_coterie_id"), row.get(f"{kind}_name")
    label = name or ""
    if cid:
        ch = get_character(conn, cid)
        label = ch["name"] if ch else "(removed character)"
    elif coid:
        c = conn.execute("SELECT name FROM coteries WHERE id=?", (coid,)).fetchone()
        label = f"{c['name']} (coterie)" if c else "(removed coterie)"
    return {"character_id": cid, "coterie_id": coid, "label": label}


def _decorate(conn, row) -> dict:
    b = dict(row)
    b["creditor"], b["debtor"] = _party(conn, "creditor", b), _party(conn, "debtor", b)
    b["size_label"] = SIZES.get(b["size"], b["size"])
    b["boon_dots"], b["debt_dots"] = dots("boon", b["size"], b["other_tier"] or ""), dots("debt", b["size"], b["other_tier"] or "")
    return b


def _side_ids(conn, discord_id: str) -> tuple[set[int], set[int]]:
    """(character ids, coterie ids) a player acts through."""
    chars = {r["id"] for r in conn.execute("SELECT id FROM characters WHERE discord_id=?", (str(discord_id),))}
    cots = set()
    if chars:
        q = ",".join("?" * len(chars))
        cots = {r["coterie_id"] for r in conn.execute(
            f"SELECT m.coterie_id FROM coterie_members m JOIN coteries c ON c.id=m.coterie_id "
            f"WHERE m.character_id IN ({q}) AND c.status='active'", tuple(chars))}
    return chars, cots


def sides(conn, b: dict, discord_id: str) -> set[str]:
    chars, cots = _side_ids(conn, discord_id)
    out = set()
    for kind in ("creditor", "debtor"):
        if (b.get(f"{kind}_character_id") in chars) or (b.get(f"{kind}_coterie_id") in cots):
            out.add(kind)
    return out


def get(conn, boon_id: int) -> dict | None:
    r = conn.execute("SELECT * FROM boons WHERE id=?", (boon_id,)).fetchone()
    return _decorate(conn, r) if r else None


def for_player(conn, discord_id: str) -> dict:
    chars, cots = _side_ids(conn, discord_id)
    rows = conn.execute("SELECT * FROM boons ORDER BY created_at DESC, id DESC").fetchall()
    out = {"held": [], "owed": [], "proposed_to_me": [], "waiting": [], "closed": []}
    for r in rows:
        b = _decorate(conn, r)
        mine = sides(conn, b, discord_id)
        if not mine:
            continue
        if b["status"] == "proposed":
            (out["waiting"] if b["proposed_by"] in chars else out["proposed_to_me"]).append(b)
        elif b["status"] == "active":
            if "creditor" in mine:
                out["held"].append(b)
            if "debtor" in mine:
                out["owed"].append(b)
        elif b["status"] == "closed":
            out["closed"].append(b)
    out["closed"] = out["closed"][:15]
    return out


def list_all(conn, status: str | None = None) -> list[dict]:
    q, a = "SELECT * FROM boons", ()
    if status:
        q, a = q + " WHERE status=?", (status,)
    return [_decorate(conn, r) for r in conn.execute(q + " ORDER BY created_at DESC, id DESC LIMIT 300", a)]


def _check_party(conn, discord_id: str | None, char_id, coterie_id, name: str, label: str) -> tuple[int | None, int | None, str | None]:
    """Resolve one side of a boon. A server character or coterie wins over a typed name."""
    if char_id:
        ch = get_character(conn, char_id)
        if not ch or not ch.get("is_approved") or ch.get("status") != "active" or ch.get("mawla_of_character_id"):
            raise ValueError(f"The {label} has to be an approved, active character.")
        return ch["id"], None, None
    if coterie_id:
        c = conn.execute("SELECT id FROM coteries WHERE id=? AND status='active' AND creation_state='active'", (coterie_id,)).fetchone()
        if not c:
            raise ValueError(f"The {label} has to be an active coterie.")
        return None, c["id"], None
    name = (name or "").strip()[:80]
    if not name:
        raise ValueError(f"Say who the {label} is.")
    return None, None, name


def propose(conn, discord_id: str, my_side: str, my_character_id: int | None, my_coterie_id: int | None, other: dict,
            size: str, tier: str, description: str) -> int:
    """`my_side` is 'creditor' (I hold the boon) or 'debtor' (I owe it). `other` = {character_id, coterie_id, name}."""
    if my_side not in ("creditor", "debtor"):
        raise ValueError("Say whether you hold the boon or owe it.")
    if size not in SIZES:
        raise ValueError("Pick Minor, Major or Life. Trivial boons aren't tracked.")
    if tier not in dict(TIERS):
        raise ValueError("Pick the other party's standing.")
    description = (description or "").strip()
    if len(description) < 5:
        raise ValueError("Say what the boon is for.")
    chars, cots = _side_ids(conn, discord_id)
    if my_character_id:
        if my_character_id not in chars:
            raise ValueError("That isn't your character.")
        me_c, me_k, me_n = my_character_id, None, None
    elif my_coterie_id:
        if my_coterie_id not in cots:
            raise ValueError("You're not in that coterie.")
        me_c, me_k, me_n = None, my_coterie_id, None
    else:
        raise ValueError("Pick which of your characters (or your coterie) is party to it.")
    o_c, o_k, o_n = _check_party(conn, discord_id, other.get("character_id"), other.get("coterie_id"), other.get("name", ""), "other party")
    if (o_c and o_c == me_c) or (o_k and o_k == me_k):
        raise ValueError("A boon needs two different parties.")
    if o_c and o_c in chars and me_c:
        raise ValueError("Boons between your own characters aren't tracked.")
    mine = {"character": me_c, "coterie": me_k, "name": me_n}
    theirs = {"character": o_c, "coterie": o_k, "name": o_n}
    cred, debt = (mine, theirs) if my_side == "creditor" else (theirs, mine)
    npc = bool(o_n)
    cur = conn.execute(
        "INSERT INTO boons (size, creditor_character_id, creditor_coterie_id, creditor_name, debtor_character_id, debtor_coterie_id, "
        "debtor_name, other_tier, description, status, proposed_by) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (size, cred["character"], cred["coterie"], cred["name"], debt["character"], debt["coterie"], debt["name"], tier, description,
         "active" if npc else "proposed", me_c or next(iter(chars), None)))
    if not npc:
        _tell_side(conn, cur.lastrowid, "debtor" if my_side == "creditor" else "creditor", "🤝 A boon is waiting for you",
                   f"{description[:200]} — confirm or decline it on the Boons & Debts page.")
    return cur.lastrowid


def _tell_side(conn, boon_id: int, side: str, title: str, body: str) -> None:
    """Tell whoever is on one side of a boon (a character's player, or every member of a coterie)."""
    from . import notify
    r = conn.execute("SELECT * FROM boons WHERE id=?", (boon_id,)).fetchone()
    if not r:
        return
    if r[f"{side}_character_id"]:
        notify.tell_owner(conn, r[f"{side}_character_id"], title, body, "/boons")
    elif r[f"{side}_coterie_id"]:
        notify.tell_coterie(conn, r[f"{side}_coterie_id"], title, body, "/boons")


def _need(conn, boon_id: int, discord_id: str, side: str | None, statuses=LIVE) -> dict:
    b = get(conn, boon_id)
    if not b or b["status"] not in statuses:
        raise ValueError("That boon isn't open.")
    if side and side not in sides(conn, b, discord_id):
        raise ValueError(f"Only the {'holder' if side == 'creditor' else 'debtor'} can do that.")
    return b


def respond(conn, boon_id: int, discord_id: str, accept: bool) -> str:
    b = get(conn, boon_id)
    if not b or b["status"] != "proposed":
        raise ValueError("That proposal isn't waiting.")
    chars, _ = _side_ids(conn, discord_id)
    mine = sides(conn, b, discord_id)
    if not mine or b["proposed_by"] in chars:
        raise ValueError("Only the other party can answer a proposal.")
    conn.execute("UPDATE boons SET status=? WHERE id=?", ("active" if accept else "rejected", boon_id))
    answered = "debtor" if "debtor" in mine else "creditor"
    _tell_side(conn, boon_id, "creditor" if answered == "debtor" else "debtor",
               "🤝 Boon confirmed" if accept else "🤝 Boon declined", (b["description"] or "")[:200])
    return "Recorded." if accept else "Declined."


def withdraw(conn, boon_id: int, discord_id: str) -> None:
    b = _need(conn, boon_id, discord_id, None, ("proposed",))
    chars, _ = _side_ids(conn, discord_id)
    if b["proposed_by"] not in chars:
        raise ValueError("Only whoever proposed it can withdraw it.")
    conn.execute("UPDATE boons SET status='cancelled', resolution='cancelled', resolved_at=? WHERE id=?", (_now(), boon_id))


def call_in(conn, boon_id: int, discord_id: str, note: str = "") -> None:
    _need(conn, boon_id, discord_id, "creditor", ("active",))
    conn.execute("UPDATE boons SET called_at=?, called_note=? WHERE id=?", (_now(), (note or "").strip()[:300] or None, boon_id))


def close(conn, boon_id: int, discord_id: str, how: str, note: str = "") -> None:
    """The holder says it's satisfied ('discharged') or excuses it ('forgiven') — nobody else can."""
    if how not in ("discharged", "forgiven"):
        raise ValueError("Choose satisfied or forgiven.")
    _need(conn, boon_id, discord_id, "creditor", ("active",))
    conn.execute("UPDATE boons SET status='closed', resolution=?, resolution_note=?, resolved_by=?, resolved_at=? WHERE id=?",
                 (how, (note or "").strip()[:300] or None, f"player:{discord_id}", _now(), boon_id))


# ── Staff ─────────────────────────────────────────────────────────────────────

def staff_close(conn, boon_id: int, reviewer: str, how: str, note: str = "") -> None:
    if how not in ("discharged", "forgiven", "cancelled"):
        raise ValueError("Choose how it ended.")
    b = get(conn, boon_id)
    if not b or b["status"] not in LIVE:
        raise ValueError("That boon isn't open.")
    conn.execute("UPDATE boons SET status=?, resolution=?, resolution_note=?, resolved_by=?, resolved_at=? WHERE id=?",
                 ("cancelled" if how == "cancelled" else "closed", how, (note or "").strip()[:300] or None, reviewer, _now(), boon_id))
    write_audit(conn, reviewer, "close_boon", "boon", boon_id, after={"how": how})


def staff_add(conn, reviewer: str, creditor: dict, debtor: dict, size: str, tier: str, description: str) -> int:
    """Staff record a boon straight away (no acceptance needed)."""
    if size not in SIZES or tier not in dict(TIERS) or len((description or "").strip()) < 5:
        raise ValueError("Size, standing and a description are needed.")
    c = _check_party(conn, None, creditor.get("character_id"), creditor.get("coterie_id"), creditor.get("name", ""), "holder")
    d = _check_party(conn, None, debtor.get("character_id"), debtor.get("coterie_id"), debtor.get("name", ""), "debtor")
    cur = conn.execute(
        "INSERT INTO boons (size, creditor_character_id, creditor_coterie_id, creditor_name, debtor_character_id, debtor_coterie_id, "
        "debtor_name, other_tier, description, status) VALUES (?,?,?,?,?,?,?,?,?, 'active')", (size, *c, *d, tier, description.strip()))
    write_audit(conn, reviewer, "add_boon", "boon", cur.lastrowid, after={"size": size})
    return cur.lastrowid
