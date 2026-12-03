"""legacy.py — retirement, and the Legacy XP a retired (or dead) character leaves for the player's next one.

* Admin picks the rule: off, a percentage of earned XP, a flat amount, a flat amount once the character hit the XP cap,
  or a flat amount if they played at least N nights. Nights come from approved XP claims, one per play period.
* Each retired character leaves one bonus. A new character uses one bonus at a time; it is reserved while the new
  character is a draft and used up the moment that character is approved. After that the retired character can't come back.
* Staff can change or void any bonus.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from .db import get_character, get_settings, update_character, write_audit


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


WARN_DAYS = 14
MODES = {
    "off": "No bonus",
    "percent": "A percentage of the XP they earned",
    "flat": "A flat amount",
    "flat_at_cap": "A flat amount once they reached the XP cap",
    "flat_after_nights": "A flat amount if they played enough nights",
    "per_night": "XP for every night played (up to a limit), plus a bonus for reaching a number of nights",
}


def compute(conn, char: dict) -> int:
    from .nights import nights_played
    from .xp import cap_settings
    s = get_settings(conn) or {}
    mode = s.get("legacy_mode") or "off"
    earned = max(0, int(char.get("xp_total") or 0) - int(char.get("creation_xp") or 0))
    flat = int(s.get("legacy_amount") or 0)
    if mode == "percent":
        amount = earned * max(0, int(s.get("legacy_percent") or 0)) // 100
    elif mode == "flat":
        amount = flat
    elif mode == "flat_at_cap":
        amount = flat if earned >= cap_settings(conn)[1] else 0
    elif mode == "flat_after_nights":
        amount = flat if nights_played(conn, char["id"]) >= int(s.get("legacy_nights") or 0) else 0
    elif mode == "per_night":
        nights = nights_played(conn, char["id"])
        part = nights * max(0, int(s.get("legacy_per_night") or 0))
        ceiling = int(s.get("legacy_night_cap") or 0)
        amount = min(part, ceiling) if ceiling else part
        milestone = int(s.get("legacy_nights") or 0)
        if milestone and nights >= milestone:
            amount += flat
    else:
        amount = 0
    cap = int(s.get("legacy_max") or 0)
    return min(amount, cap) if cap else amount


def end_career(conn, char: dict, new_status: str, actor: str, note: str = "") -> dict | None:
    """Mark a character retired or dead and leave a Legacy bonus if the rule gives one. Returns the bonus row, if any."""
    assert new_status in ("retired", "dead")
    update_character(conn, char["id"], status=new_status, retired_at=_now())
    write_audit(conn, actor, f"character_{new_status}", "character", char["id"], before={"status": char.get("status")}, after={"status": new_status, "note": note[:300]})
    from . import coterie as _co
    left = []
    for m in conn.execute("SELECT coterie_id FROM coterie_members WHERE character_id=?", (char["id"],)).fetchall():
        _co.leave(conn, m["coterie_id"], char["id"], str(actor))      # a retired or dead character can't stay in a coterie
        left.append(_co.get(conn, m["coterie_id"])["name"])
    from . import notify
    existing = conn.execute("SELECT 1 FROM legacy_bonuses WHERE source_character_id=? AND status IN ('available','reserved','used')", (char["id"],)).fetchone()
    amount = 0 if existing else compute(conn, char)
    if str(actor) != str(char.get("discord_id")):   # the player did it themselves: no need to tell them
        extra = f" They left a {amount} XP retirement bonus for your next character." if amount > 0 else ""
        notify.tell_owner(conn, char["id"], f"{char['name']} is now {new_status}", (note or "A staff member updated their status.")[:200] + extra, f"/characters/{char['id']}")
    from . import alerts
    alerts.add(conn, new_status, f"{char['name']} is now {new_status}" + (f" (bonus {amount} XP)" if amount > 0 else "") + (f" — left {', '.join(left)}" if left else "") + (" — by the system" if actor == "system" else ""), f"/staff/characters/{char['id']}")
    if amount <= 0:
        return None
    bid = conn.execute("INSERT INTO legacy_bonuses (discord_id, source_character_id, source_name, amount) VALUES (?,?,?,?)",
                       (char["discord_id"], char["id"], char["name"], amount)).lastrowid
    write_audit(conn, actor, "legacy_bonus_created", "legacy", bid, after={"amount": amount, "from": char["name"]})
    return dict(conn.execute("SELECT * FROM legacy_bonuses WHERE id=?", (bid,)).fetchone())


def reactivate(conn, char: dict, actor: str) -> None:
    """Staff only. Blocked once the bonus is reserved or used; an unclaimed bonus is voided."""
    b = conn.execute("SELECT * FROM legacy_bonuses WHERE source_character_id=? AND status IN ('reserved','used')", (char["id"],)).fetchone()
    if b:
        raise ValueError("This character's retirement bonus is already " + ("in use by a new character" if b["status"] == "reserved" else "claimed") +
                         ", so they can't come back. Void or adjust the bonus first if you really need to.")
    conn.execute("UPDATE legacy_bonuses SET status='void', note='Character was reactivated' WHERE source_character_id=? AND status='available'", (char["id"],))
    update_character(conn, char["id"], status="active", retired_at=None)
    write_audit(conn, actor, "character_reactivated", "character", char["id"], before={"status": char.get("status")}, after={"status": "active"})


def available_for(conn, discord_id: str, for_character_id: int = 0) -> list[dict]:
    """Bonuses this player may attach to a new character: unused ones, plus the one already reserved for this draft."""
    return [dict(r) for r in conn.execute(
        "SELECT * FROM legacy_bonuses WHERE discord_id=? AND (status='available' OR (status='reserved' AND reserved_for_character_id=?)) ORDER BY id",
        (str(discord_id), for_character_id or -1))]


def for_character(conn, character_id: int) -> dict | None:
    r = conn.execute("SELECT * FROM legacy_bonuses WHERE reserved_for_character_id=? AND status IN ('reserved','used')", (character_id,)).fetchone()
    return dict(r) if r else None


def find_for_draft(conn, discord_id: str, bonus_id: int, character_id: int = 0) -> dict | None:
    for b in available_for(conn, discord_id, character_id):
        if b["id"] == bonus_id:
            return b
    return None


def set_reservation(conn, discord_id: str, character_id: int, bonus_id: int) -> None:
    """Attach (or with bonus_id 0, detach) the one bonus a draft is using."""
    conn.execute("UPDATE legacy_bonuses SET status='available', reserved_for_character_id=NULL WHERE reserved_for_character_id=? AND status='reserved'", (character_id,))
    if bonus_id:
        conn.execute("UPDATE legacy_bonuses SET status='reserved', reserved_for_character_id=? WHERE id=? AND discord_id=? AND status='available'",
                     (character_id, bonus_id, str(discord_id)))


def consume(conn, character_id: int, actor: str) -> None:
    """The new character was approved: the bonus is spent for good."""
    b = conn.execute("SELECT * FROM legacy_bonuses WHERE reserved_for_character_id=? AND status='reserved'", (character_id,)).fetchone()
    if b:
        conn.execute("UPDATE legacy_bonuses SET status='used', used_at=? WHERE id=?", (_now(), b["id"]))
        write_audit(conn, actor, "legacy_bonus_used", "legacy", b["id"], after={"character_id": character_id, "amount": b["amount"]})


def staff_adjust(conn, bonus_id: int, actor: str, amount: int | None, void: bool, note: str) -> None:
    b = conn.execute("SELECT * FROM legacy_bonuses WHERE id=?", (bonus_id,)).fetchone()
    if not b:
        raise ValueError("No such bonus.")
    if void:
        conn.execute("UPDATE legacy_bonuses SET status='void', reserved_for_character_id=NULL, note=? WHERE id=?", (note[:200], bonus_id))
    else:
        conn.execute("UPDATE legacy_bonuses SET amount=?, note=? WHERE id=?", (max(0, min(int(amount or 0), 500)), note[:200], bonus_id))
    write_audit(conn, actor, "legacy_bonus_changed", "legacy", bonus_id, before={"amount": b["amount"], "status": b["status"]},
                after={"amount": amount, "void": void, "note": note[:200]})


def sweep_forced(conn) -> list[str]:
    """Retire characters whose forced-retirement window (after hitting the XP cap) has run out."""
    s = get_settings(conn) or {}
    days = int(s.get("retirement_forced_days") or 0)
    if days <= 0:
        return []
    now = datetime.now(timezone.utc)
    cutoff = (now - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    out = []
    # a fortnight's warning (or straight away if the whole window is shorter than that)
    from . import notify
    warn_cut = (now - timedelta(days=max(0, days - WARN_DAYS))).strftime("%Y-%m-%dT%H:%M:%SZ")
    for r in conn.execute("SELECT id FROM characters WHERE status='active' AND is_approved=1 AND retirement_warned_at IS NULL AND retirement_eligible_at IS NOT NULL "
                          "AND retirement_eligible_at <= ? AND retirement_eligible_at > ?", (warn_cut, cutoff)).fetchall():
        c = get_character(conn, r["id"])
        left = max(1, days - (now - datetime.strptime(c["retirement_eligible_at"][:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)).days)
        notify.tell_owner(conn, c["id"], f"{c['name']} retires in about {left} days", "They reached the XP cap and the retirement window is running out. You can retire them yourself, or talk to staff.", f"/characters/{c['id']}")
        update_character(conn, c["id"], retirement_warned_at=_now())
    for r in conn.execute("SELECT id FROM characters WHERE status='active' AND is_approved=1 AND retirement_eligible_at IS NOT NULL AND retirement_eligible_at <= ?", (cutoff,)).fetchall():
        c = get_character(conn, r["id"])
        end_career(conn, c, "retired", "system", "Retirement window after the XP cap ran out")
        out.append(c["name"])
    return out


def active_xp_block(char: dict) -> str | None:
    if char.get("status") in ("retired", "dead"):
        return f"{char['name']} is {char['status']}, so no new XP claims or spends."
    return None
