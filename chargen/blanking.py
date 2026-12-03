"""Background blanking: knock some dots of a Background out for the night; they restore the next night.

A character blanks their own Backgrounds; any member of a coterie can blank the coterie's shared Background,
which takes the dots away from everyone. A blank belongs to the date (America/New_York) it was made on and stops
counting the next day; staff can restore everything early."""
from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from .db import write_audit


def today() -> str:
    return datetime.now(ZoneInfo("America/New_York")).strftime("%Y-%m-%d")


def _blanked(conn, where: str, args: tuple) -> dict[str, int]:
    out: dict[str, int] = {}
    for r in conn.execute(f"SELECT name, SUM(dots) n FROM background_blanks WHERE {where} AND blank_date=? GROUP BY name", (*args, today())):
        out[r["name"]] = int(r["n"])
    return out


def _rows(totals: dict[str, tuple[str, int]], blanked: dict[str, int]) -> list[dict]:
    rows = []
    for key, (label, dots) in sorted(totals.items(), key=lambda kv: kv[1][0].lower()):
        b = min(blanked.get(key, 0), dots)
        rows.append({"name": label, "dots": dots, "blanked": b, "available": dots - b})
    return rows


PEOPLE = ("retainer", "retainers", "mawla", "mawali", "mawlai")      # these blank as whole people, see companions.blank


def character_backgrounds(conn, char: dict) -> list[dict]:
    sheet = char.get("sheet_json") if isinstance(char.get("sheet_json"), dict) else {}
    totals: dict[str, tuple[str, int]] = {}
    for b in sheet.get("backgrounds") or []:
        if isinstance(b, dict) and b.get("name") and int(b.get("dots") or 0) > 0 and str(b["name"]).strip().lower() not in PEOPLE:
            k = str(b["name"]).strip().lower()
            label, have = totals.get(k, (str(b["name"]).strip(), 0))
            totals[k] = (label, have + int(b["dots"]))
    return _rows(totals, _blanked(conn, "character_id=?", (char["id"],)))


def coterie_backgrounds(conn, coterie_id: int) -> list[dict]:
    totals: dict[str, tuple[str, int]] = {}
    for t in conn.execute("SELECT name, SUM(dots) n FROM coterie_traits WHERE coterie_id=? AND kind='background' AND status='active' "
                          "GROUP BY name", (coterie_id,)):
        if t["name"] and int(t["n"] or 0) > 0:
            totals[t["name"].strip().lower()] = (t["name"], int(t["n"]))
    return _rows(totals, _blanked(conn, "coterie_id=?", (coterie_id,)))


def _blank(conn, rows: list[dict], name: str, dots: int) -> dict:
    row = next((r for r in rows if r["name"].lower() == (name or "").strip().lower()), None)
    if not row:
        raise ValueError("Pick one of the Backgrounds on the list.")
    if dots < 1:
        raise ValueError("Blank at least one dot.")
    if dots > row["available"]:
        raise ValueError(f"Only {row['available']} dot{'s' if row['available'] != 1 else ''} of {row['name']} left tonight.")
    return row


def blank_character(conn, char: dict, name: str, dots: int, actor: str = "") -> str:
    row = _blank(conn, character_backgrounds(conn, char), name, int(dots))
    conn.execute("DELETE FROM background_blanks WHERE blank_date < ?", (today(),))
    conn.execute("INSERT INTO background_blanks (character_id, name, dots, blank_date, blanked_by) VALUES (?,?,?,?,?)",
                 (char["id"], row["name"].lower(), int(dots), today(), actor))
    return f"{int(dots)} dot{'s' if int(dots) != 1 else ''} of {row['name']} blanked until tomorrow."


def blank_coterie(conn, coterie_id: int, name: str, dots: int, actor: str = "") -> str:
    row = _blank(conn, coterie_backgrounds(conn, coterie_id), name, int(dots))
    conn.execute("DELETE FROM background_blanks WHERE blank_date < ?", (today(),))
    conn.execute("INSERT INTO background_blanks (coterie_id, name, dots, blank_date, blanked_by) VALUES (?,?,?,?,?)",
                 (coterie_id, row["name"].lower(), int(dots), today(), actor))
    return f"{int(dots)} dot{'s' if int(dots) != 1 else ''} of the coterie's {row['name']} blanked for everyone until tomorrow."


def restore(conn, actor: str, *, character_id: int | None = None, coterie_id: int | None = None) -> int:
    """Staff: bring blanked dots back now. With no target, restores everything."""
    if character_id:
        conn.execute("UPDATE companions SET blanked_on=NULL WHERE parent_character_id=?", (character_id,))
        cur = conn.execute("DELETE FROM background_blanks WHERE character_id=?", (character_id,))
    elif coterie_id:
        cur = conn.execute("DELETE FROM background_blanks WHERE coterie_id=?", (coterie_id,))
    else:
        conn.execute("UPDATE companions SET blanked_on=NULL")
        cur = conn.execute("DELETE FROM background_blanks")
    write_audit(conn, actor, "restore_blanks", "blanking", character_id or coterie_id or 0, after={"rows": cur.rowcount})
    return cur.rowcount
