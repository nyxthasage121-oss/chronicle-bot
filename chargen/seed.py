"""Sample chronicle for local testing and the dev site.

Everything is made through the same functions the site uses, so what you see is
what real play produces: legal sheets, approvals, Predator Type picks, XP claims
and spends, hunting sites, coteries, boons, a retired character.

Characters belong to the test logins (/_dev/login), so signing in as Player,
Player 2, Staff or Helper shows you your own characters straight away.

Run it from the dev site ("Seed sample chronicle") or from a terminal:
    python -m chargen.seed
It only adds what isn't there yet, so running it twice is safe.
"""
import json

from . import coterie as co, legacy, predator, sites, xp
from .db import approve_character, create_character, get_character, update_character, upsert_player
from .v5_traits import CLAN_DISCIPLINES

ACTOR = "dev-seed"
PLAYERS = {
    "player": ("111111111111111111", "TestPlayer"),
    "player2": ("222222222222222222", "TestPlayer2"),
    "staff": ("333333333333333333", "TestStaff"),
    "helper": ("666666666666666666", "TestHelper"),
}
MARKER = "Marcus Vale"          # if this character exists, the chronicle was already seeded

# Three skill builds that all follow the Balanced spread (three 3s, five 2s, seven 1s).
_SKILLS = {
    "brawler": {"brawl": 3, "athletics": 3, "intimidation": 3, "melee": 2, "streetwise": 2, "stealth": 2, "larceny": 2, "drive": 2,
                "awareness": 1, "firearms": 1, "insight": 1, "persuasion": 1, "subterfuge": 1, "survival": 1, "academics": 1},
    "socialite": {"persuasion": 3, "etiquette": 3, "insight": 3, "subterfuge": 2, "performance": 2, "awareness": 2, "leadership": 2, "academics": 2,
                  "athletics": 1, "brawl": 1, "drive": 1, "finance": 1, "politics": 1, "stealth": 1, "streetwise": 1},
    "scholar": {"occult": 3, "academics": 3, "investigation": 3, "awareness": 2, "insight": 2, "science": 2, "technology": 2, "stealth": 2,
                "athletics": 1, "brawl": 1, "etiquette": 1, "medicine": 1, "persuasion": 1, "subterfuge": 1, "larceny": 1},
}
_ATTRS = {   # 4 / 3 3 3 / 2 2 2 2 / 1
    "physical": ["strength", "dexterity", "stamina", "wits", "composure", "resolve", "charisma", "manipulation", "intelligence"],
    "social": ["charisma", "manipulation", "composure", "wits", "dexterity", "intelligence", "resolve", "stamina", "strength"],
    "mental": ["intelligence", "resolve", "wits", "composure", "dexterity", "stamina", "charisma", "manipulation", "strength"],
}
_FREE_SPEC = {"academics": "History", "science": "Chemistry", "performance": "Singing", "craft": "Carpentry"}
_FIRST_SPEC = {"brawler": ("brawl", "Grappling"), "socialite": ("persuasion", "Bargaining"), "scholar": ("occult", "Hermetic Lore")}


def build_sheet(clan: str, style: str, attrs: str) -> dict:
    """A legal neonate sheet: base spreads, 2+1 in-clan Disciplines, 15 Starting XP spent on a third Discipline."""
    sheet: dict = {}
    for dots, key in zip((4, 3, 3, 3, 2, 2, 2, 2, 1), _ATTRS[attrs]):
        sheet[f"attr_{key}"] = dots
    for key, dots in _SKILLS[style].items():
        sheet[f"skill_{key}"] = dots
    sheet["skill_spread"] = "balanced"
    d = CLAN_DISCIPLINES[clan]
    sheet[d[0]], sheet[d[1]], sheet[d[2]] = 2, 1, 2
    sheet["xp_buys"] = [{"cat": "disc", "key": d[2], "label": d[2][5:].title(), "cost": c} for c in (5, 10)]
    sheet["xp_spent"], sheet["starting_xp_pool"] = 15, 15     # what the wizard records: all 15 Starting XP spent
    first = _FIRST_SPEC[style]
    sheet["specialties"] = [{"skill": f"skill_{first[0]}", "name": first[1]}] + [
        {"skill": f"skill_{k}", "name": n} for k, n in _FREE_SPEC.items() if sheet.get(f"skill_{k}")]
    sheet["backgrounds"] = [{"name": "Resources", "dots": 2}, {"name": "Contacts", "dots": 2, "detail": "Street informants"}]
    sheet["merits"] = [{"name": "Iron Will", "dots": 2}]
    sheet["advantages"] = []
    sheet["flaws"] = [{"name": "Enemy", "dots": 1, "detail": "A jealous rival"}, {"name": "Disliked", "dots": 1}]
    sheet["touchstones"] = [{"name": "Their sister, Ana", "conviction": "Never abandon family"},
                            {"name": "Father Doyle", "conviction": "Protect the helpless"}]
    sheet.update(humanity=7, blood_potency=1)
    return sheet


def _choices(ptype: str) -> dict:
    """First option for every Predator Type choice, like a player clicking down the list."""
    from .v5_traits import V5_PREDATOR_INFO
    out: dict = {}
    for i, g in enumerate(V5_PREDATOR_INFO[ptype]["grants"]):
        if g["kind"] == "specialty":
            out[f"s{i}"] = 0
        elif g["kind"] == "choice":
            out[f"c{i}"] = 0
        elif g["kind"] == "discipline":
            out[f"d{i}"] = g["options"][0]
    return out


class _Form(dict):
    def getlist(self, k):
        v = self.get(k)
        return v if isinstance(v, list) else ([] if v is None else [v])


def _character(conn, who: str, name: str, clan: str, style: str, attrs: str, *, state: str = "approved",
               ptype: str | None = None, concept: str = "") -> dict:
    pid = PLAYERS[who][0]
    row = conn.execute("SELECT id FROM characters WHERE discord_id=? AND name=?", (pid, name)).fetchone()
    if row:
        return get_character(conn, row["id"])
    ch = create_character(conn, discord_id=pid, name=name, clan=clan, concept=concept, sheet_json=build_sheet(clan, style, attrs))
    extra = {"character_tier": "neonate", "is_draft": 1 if state == "draft" else 0}
    if state == "returned":
        extra.update(rejection_reason="Please name the rival behind your Enemy flaw.", rejected_at="2026-01-01T00:00:00Z")
    update_character(conn, ch["id"], **extra)
    if state in ("approved", "retired"):
        approve_character(conn, ch["id"], ACTOR)
        if ptype:
            predator.apply(conn, get_character(conn, ch["id"]), ptype, _choices(ptype), ACTOR)
    return get_character(conn, ch["id"])


def seed(conn) -> dict:
    """Add the sample chronicle. Returns what was made, for the flash message."""
    for pid, uname in PLAYERS.values():
        upsert_player(conn, pid, uname)
    if conn.execute("SELECT 1 FROM characters WHERE name=?", (MARKER,)).fetchone():
        return {"skipped": True}

    # Hunting sites first, so coteries can claim them.
    site_ids = {}
    for name, area, dcs, tags, desc in [
        ("Hell's Kitchen Docks", "Manhattan", (3, 4, 5), ["Nightlife", "Transitions"], "Piers, shipping crews and late bars."),
        ("Upper East Side Galas", "Manhattan", (6, 5, 2), ["Members Only", "Cultural Landmark"], "Charity balls and private museums."),
        ("Bushwick Warehouses", "Brooklyn", (4, 2, 4), ["Abandoned Building", "Nightlife"], "Raves and squats in old factories."),
    ]:
        row = conn.execute("SELECT id FROM hunting_sites WHERE name=?", (name,)).fetchone()
        site_ids[name] = row["id"] if row else sites.save_site(conn, ACTOR, None, _Form(
            name=name, area=area, description=desc, dc_force=str(dcs[0]), dc_stealth=str(dcs[1]), dc_seduction=str(dcs[2]), tags=tags))

    marcus = _character(conn, "player", "Marcus Vale", "brujah", "brawler", "physical", ptype="Alleycat", concept="Union enforcer turned anarch")
    _character(conn, "player", "Lena Whitmore", "toreador", "socialite", "social", state="submitted", concept="Gallery owner")
    _character(conn, "player", "Unfinished Ventrue", "ventrue", "socialite", "social", state="draft")
    dario = _character(conn, "player2", "Dario Cruz", "gangrel", "brawler", "physical", ptype="Alleycat", concept="Bike courier")
    kat = _character(conn, "player2", "Kat Nguyen", "tremere", "scholar", "mental", concept="Grad student in the occult")
    _character(conn, "player2", "Sister Agnes", "nosferatu", "scholar", "mental", state="returned", concept="Archivist under the city")
    tobias = _character(conn, "player2", "Tobias Reed", "malkavian", "scholar", "mental", state="retired", concept="Retired street prophet")
    isabel = _character(conn, "staff", "Isabel Moreau", "ventrue", "socialite", "social", ptype="Siren", concept="Hedge-fund heiress")
    sam = _character(conn, "helper", "Sam Okafor", "brujah", "brawler", "physical", concept="Boxing coach")
    # Older tiers waiting in the review queue, so staff can see those review layouts.
    cel = _character(conn, "helper", "Celeste Arden", "toreador", "socialite", "social", state="submitted", concept="Ancilla of the old court")
    update_character(conn, cel["id"], character_tier="ancilla", ancilla_mode="standard")
    cyp = _character(conn, "staff", "Brother Cyprian", "tremere", "scholar", "mental", state="submitted", concept="Centuries in the chantry")
    update_character(conn, cyp["id"], character_tier="ancilla", ancilla_mode="in_memoriam", im_generation="9th-8th")

    # A night is open, with claims and spends in every state.
    # One claim per night: last night's are approved, tonight's is waiting on staff.
    from datetime import date, timedelta
    from .clock import today_str
    today = date.fromisoformat(today_str())
    xp.create_period(conn, "Seed night 1", str(today - timedelta(days=6)), str(today), ACTOR)
    crit = [c["id"] for c in xp.list_criteria(conn, active_only=True)]
    for ch in (marcus, dario):
        cl = xp.submit_claim(conn, get_character(conn, ch["id"]), crit[:2], ["https://example.com/scene/1"], None)
        xp.approve_claim(conn, cl["id"], ACTOR)
    xp.create_period(conn, "Seed night 2", str(today), str(today + timedelta(days=6)), ACTOR)
    xp.submit_claim(conn, get_character(conn, marcus["id"]), crit[:1], ["https://example.com/scene/2"], None)        # waiting on staff
    sp = xp.submit_spend(conn, get_character(conn, dario["id"]), {"kind": "skill", "trait": "skill_medicine"}, None)
    xp.approve_spend(conn, sp["id"], ACTOR)
    xp.submit_spend(conn, get_character(conn, marcus["id"]), {"kind": "skill", "trait": "skill_science"}, None)      # waiting on staff

    # An active coterie holding a site, and one still forming in a busy area.
    for leftover in ("The Night Watch", "Brooklyn Strays"):     # a dev-site reset keeps coteries; clear old seed ones
        conn.execute("UPDATE coteries SET status='disbanded' WHERE name=? AND status='active'", (leftover,))
    watch = co.create(conn, get_character(conn, marcus["id"]), "The Night Watch", "Dockside anarchs", "They keep the piers quiet.", True,
                      site_ids["Hell's Kitchen Docks"])
    for ch in (dario, isabel):
        co.respond_invite(conn, co.invite(conn, watch["id"], ch["id"], marcus["discord_id"]), ch["discord_id"], True)
    co.add_free_dots(conn, watch["id"], marcus["id"], "chasse", None, 2)
    co.add_free_dots(conn, watch["id"], marcus["id"], "portillon", None, 1)
    for ch in (marcus, dario, isabel):
        co.agree(conn, watch["id"], ch["id"])
    co.submit(conn, watch["id"], marcus["discord_id"])
    co.approve(conn, watch["id"], ACTOR)
    strays = co.create(conn, get_character(conn, kat["id"]), "Brooklyn Strays", "New blood", "", True, site_ids["Bushwick Warehouses"])
    co.respond_invite(conn, co.invite(conn, strays["id"], sam["id"], kat["discord_id"]), sam["discord_id"], True)

    # Boons: between two characters, and a coterie owing a named NPC.
    from . import boons
    boons.staff_add(conn, ACTOR, {"character_id": dario["id"]}, {"character_id": marcus["id"]}, "minor", "neonate",
                    "Dario covered for Marcus at the Elysium.")
    boons.staff_add(conn, ACTOR, {"name": "The Seneschal"}, {"coterie_id": watch["id"]}, "minor", "council",
                    "Permission to hunt the docks during the blackout.")

    # A retired character (with a bonus if the chronicle's retirement rule gives one).
    legacy.end_career(conn, get_character(conn, tobias["id"]), "retired", ACTOR, "Seed: retired")
    return {"characters": 11, "sites": 3, "coteries": 2, "boons": 2}


def main() -> None:
    from .db import get_db, run_migrations
    run_migrations()
    with get_db() as conn:
        r = seed(conn)
    print("Already seeded — nothing added." if r.get("skipped") else
          f"Seeded {r['characters']} characters, {r['sites']} hunting sites, {r['coteries']} coteries and {r['boons']} boons.")


if __name__ == "__main__":
    main()
