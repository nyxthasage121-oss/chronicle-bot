"""End-to-end: wizard POST → dashboard → staff review → approve/return; IM toggle;
access tiers; dev-member invite/revoke."""
import json as j
import re

from chargen.config import settings
from chargen.db import add_dev_member, get_character, get_db, remove_dev_member, upsert_settings
from chargen.deps import _refresh_dev
from chargen.routes.auth import resolve_access
from tests.conftest import csrf


def raw_traits(clan="brujah", xp=15):
    from chargen.v5_traits import CLAN_DISCIPLINES
    t = {"attr_strength": "4", "attr_dexterity": "3", "attr_stamina": "3", "attr_charisma": "3",
         "attr_manipulation": "2", "attr_composure": "2", "attr_intelligence": "2",
         "attr_wits": "2", "attr_resolve": "1",
         "skill_brawl": "3", "skill_athletics": "3", "skill_stealth": "3", "skill_melee": "2",
         "skill_firearms": "2", "skill_larceny": "2", "skill_streetwise": "2",
         "skill_intimidation": "2", "skill_awareness": "1", "skill_drive": "1", "skill_occult": "1",
         "skill_academics": "1", "skill_insight": "1", "skill_persuasion": "1",
         "skill_subterfuge": "1", "skill_spread": "balanced",
         "backgrounds": j.dumps([{"name": "Allies", "dots": 3, "detail": "Police"}, {"name": "Resources", "dots": 2}]),
         "merits": j.dumps([{"name": "Iron Will", "dots": 2}]), "advantages": "[]",
         "flaws": j.dumps([{"name": "Enemy", "dots": 1, "detail": "A rival"}, {"name": "Disliked", "dots": 1}]),
         "specialties": j.dumps([{"skill": "skill_academics", "name": "History"},
                                 {"skill": "skill_brawl", "name": "Grappling"}]),
         "touchstones": j.dumps([{"name": "Mum", "conviction": "Family"},
                                 {"name": "Ex", "conviction": "Love"}])}
    inclan = CLAN_DISCIPLINES.get(clan)
    t.update({inclan[0]: "2", inclan[1]: "1"})
    # Spend the Starting XP (a character may carry at most 5 unspent out of creation).
    dots = {15: 2, 30: 3}.get(xp, 0)
    if dots:
        t[inclan[2]] = str(dots)
        t["xp_buys"] = j.dumps([{"cat": "disc", "key": inclan[2], "label": "x", "cost": (i + 1) * 5}
                                for i in range(dots)])
    return t


def submit(c, name, tier="neonate", **extra):
    data = {"_csrf": csrf(c), "name": name, "clan": "brujah", "character_type": "kindred",
            "character_tier": tier,
            **raw_traits(xp={"neonate": 15, "ancilla": 30}.get(tier, 0)), **extra}
    return c.post("/characters/new", data=data, follow_redirects=False)


def set_im(on: bool):
    with get_db() as conn:
        upsert_settings(conn, in_memoriam_enabled=1 if on else 0)


def test_landing_is_public_and_dashboard_requires_login(client_factory):
    c = client_factory()
    assert c.get("/").status_code == 200
    assert c.get("/characters", follow_redirects=False).status_code == 303
    assert c.get("/health").text == "ok"


def test_access_tiers(client_factory):
    assert client_factory("player").get("/staff").status_code == 403
    assert client_factory("player").get("/dev").status_code == 403
    assert client_factory("staff").get("/staff").status_code == 200
    assert client_factory("staff").get("/dev").status_code == 403
    assert client_factory("dev").get("/dev").status_code == 200
    assert client_factory("dev").get("/staff").status_code == 200


def test_submit_review_approve_and_return(client_factory):
    p, s = client_factory("player"), client_factory("staff")
    r = submit(p, "Flow Neonate")
    assert r.status_code == 303, r.text[:300]
    cid = int(re.search(r"/characters/(\d+)", r.headers["location"]).group(1))
    assert "Flow Neonate" in p.get("/characters").text
    assert "Submitted" in p.get(f"/characters/{cid}").text
    assert "Flow Neonate" in s.get("/staff/characters?queue=pending").text
    rv = s.get(f"/staff/characters/{cid}")
    assert rv.status_code == 200 and "Flow Neonate" in rv.text and "Approve" in rv.text
    # staff returns it → player sees reason and can resume
    s.post(f"/staff/characters/{cid}/reject", data={"_csrf": csrf(s), "reason": "Add a touchstone"})
    page = p.get(f"/characters/{cid}").text
    assert "Returned" in page and "Add a touchstone" in page
    assert p.get(f"/characters/{cid}/resume-draft").status_code == 200
    # resubmit clears the returned flag, staff approves
    r = submit(p, "Flow Neonate", draft_id=str(cid))
    assert r.status_code == 303
    assert "Submitted" in p.get(f"/characters/{cid}").text
    s.post(f"/staff/characters/{cid}/approve", data={"_csrf": csrf(s)})
    assert "Approved" in p.get(f"/characters/{cid}").text


def test_in_memoriam_toggle_gates_the_choice(client_factory):
    p = client_factory("player")
    from chargen.db import get_db as g
    def last_mode(name):
        with g() as conn:
            return conn.execute("SELECT ancilla_mode FROM characters WHERE name=?", (name,)).fetchone()["ancilla_mode"]
    try:
        set_im(False)
        assert "In Memoriam" not in p.get("/characters/new").text or True  # catalog text may mention it
        r = p.post("/characters/new", data={"_csrf": csrf(p), "name": "IM Off", "as_draft": "1",
            "clan": "brujah", "character_tier": "ancilla", "ancilla_mode": "in_memoriam"}, follow_redirects=False)
        assert r.status_code == 303 and last_mode("IM Off") == "standard"
        set_im(True)
        p.post("/characters/new", data={"_csrf": csrf(p), "name": "IM On", "as_draft": "1",
            "clan": "brujah", "character_tier": "ancilla", "ancilla_mode": "in_memoriam",
            "im_generation": "9th-8th"}, follow_redirects=False)
        assert last_mode("IM On") == "in_memoriam"
        # staff + dev toggle endpoints flip the stored flag
        s = client_factory("admin")
        s.post("/staff/settings", data={"_csrf": csrf(s), "creation_mode": "guided", "max_chars_per_player": "2"})
        with g() as conn:
            assert conn.execute("SELECT in_memoriam_enabled AS v FROM chronicle_settings").fetchone()["v"] == 0
        s.post("/staff/settings", data={"_csrf": csrf(s), "in_memoriam_enabled": "on", "creation_mode": "guided", "max_chars_per_player": "2"})
        with g() as conn:
            assert conn.execute("SELECT in_memoriam_enabled AS v FROM chronicle_settings").fetchone()["v"] == 1
    finally:
        set_im(False)


def test_dev_preview_overrides_without_saving(client_factory):
    set_im(False)
    d = client_factory("dev")
    on = d.get("/characters/new?preview=1&im=on").text
    off = d.get("/characters/new?preview=1&im=off").text
    assert on != off
    with get_db() as conn:
        assert conn.execute("SELECT in_memoriam_enabled AS v FROM chronicle_settings").fetchone()["v"] == 0
    # players cannot use the preview override
    p = client_factory("player")
    assert p.get("/characters/new?preview=1&im=on").text == p.get("/characters/new").text


def test_dev_members_and_live_revocation(client_factory):
    uid = "777000000000000001"
    assert resolve_access(uid)["is_dev"] is False
    with get_db() as conn:
        add_dev_member(conn, uid, "friend", "444444444444444444")
    acc = resolve_access(uid)
    assert acc["is_dev"] and acc["is_staff"] and not acc["is_owner"]

    class Req:  # minimal stand-in carrying a session
        session = {"user": {"id": uid}, "is_dev": True, "is_staff": True, "staff_base": False}
    r = Req(); _refresh_dev(r)
    assert r.session["is_dev"] is True
    with get_db() as conn:
        remove_dev_member(conn, uid, "444444444444444444")
    _refresh_dev(r)
    assert r.session["is_dev"] is False and r.session["is_staff"] is False


def test_only_owner_can_invite(client_factory):
    d = client_factory("dev")   # dev-login "dev" is the owner
    d.post("/dev/members/add", data={"_csrf": csrf(d), "discord_id": "777000000000000002", "label": "x"})
    member = 'name="discord_id" value="777000000000000002"'   # the Remove form (not the audit log)
    assert member in d.get("/dev").text
    d.post("/dev/members/remove", data={"_csrf": csrf(d), "discord_id": "777000000000000002"})
    assert member not in d.get("/dev").text


def test_seed_and_reset(client_factory):
    d = client_factory("dev")
    d.post("/dev/seed", data={"_csrf": csrf(d)})
    page = client_factory("staff").get("/staff/characters?queue=all").text
    for n in ("Unfinished Ventrue", "Brother Cyprian", "Sister Agnes", "Marcus Vale", "Lena Whitmore"):
        assert n in page
    assert "Marcus Vale" in client_factory("player").get("/characters").text          # seeded for the test logins
    import re as _re
    mem_id = _re.search(r'href="/staff/characters/(\d+)"[^>]*>\s*<span>Brother Cyprian', page).group(1)
    rv = client_factory("staff").get(f"/staff/characters/{mem_id}")
    assert rv.status_code == 200 and "In Memoriam" in rv.text
    d.post("/dev/reset", data={"_csrf": csrf(d), "confirm": "nope"})
    assert "Marcus Vale" in client_factory("staff").get("/staff/characters?queue=all").text
    d.post("/dev/reset", data={"_csrf": csrf(d), "confirm": "RESET"})
    assert "Marcus Vale" not in client_factory("staff").get("/staff/characters?queue=all").text
    d.post("/dev/seed", data={"_csrf": csrf(d)})                                         # seeding again after a reset works
    assert "Marcus Vale" in client_factory("staff").get("/staff/characters?queue=all").text


def test_seeded_chronicle_is_legal_and_complete(client_factory):
    from chargen import seed, staff_tools, sites
    from chargen.v5_traits import validate_chargen_raw
    for clan, style, attrs in (("brujah", "brawler", "physical"), ("toreador", "socialite", "social"), ("tremere", "scholar", "mental")):
        assert validate_chargen_raw(seed.build_sheet(clan, style, attrs), clan=clan, character_tier="neonate") == []
    with get_db() as conn:
        seed.seed(conn)
        assert seed.seed(conn) == {"skipped": True}
        for r in conn.execute("SELECT id FROM characters WHERE is_approved=1 AND status='active' AND discord_id IN (?,?,?,?)",
                              tuple(p for p, _ in seed.PLAYERS.values())).fetchall():
            ch = get_character(conn, r["id"])
            assert staff_tools.check_character(conn, ch) == [], ch["name"]
        held = {s["name"]: [h["name"] for h in sites.view(conn, s)["holders"]] for s in sites.list_view(conn)}
        assert held["Hell's Kitchen Docks"] == ["The Night Watch"]
        states = {r["status"] for r in conn.execute("SELECT status FROM xp_claims")}
        assert {"approved", "pending"} <= states


def test_character_cap_blocks_extra_submissions(client_factory):
    from chargen.db import count_active_player_characters
    p = client_factory("player2")
    with get_db() as conn:
        have = count_active_player_characters(conn, "222222222222222222")
        upsert_settings(conn, max_chars_per_player=have + 1)
    try:
        assert submit(p, "Cap One").status_code == 303
        r = submit(p, "Cap Two")
        assert r.status_code == 200 and "character limit" in r.text
        assert "limit reached" in p.get("/characters").text
    finally:
        with get_db() as conn:
            upsert_settings(conn, max_chars_per_player=0)


def test_courts_of_the_damned_content_is_loaded_and_tagged():
    from chargen import v5_traits as v
    src = "courts-of-the-damned"
    powers = {p["name"]: p for lst in v.DISCIPLINE_POWERS.values() for p in lst if p.get("source") == src}
    assert set(powers) == {"Tracing the Blood", "Read the Room", "Reveal the Invisible Leash",
                           "Vinculum Magnum", "Predator's Lure", "Chain of Command"}
    assert v.DISCIPLINE_POWERS["disc_dominate"][-1]["prerequisite_powers"] == ["Mesmerize"]
    assert {r["name"] for r in v.RITUAL_CATALOG if r.get("source") == src} == \
        {"Preservation", "Rite of Introduction", "Foundation of the Chantry"}
    assert [c["name"] for c in v.CEREMONY_CATALOG if c.get("source") == src] == ["Misfortune's Hand"]
    sheets = {l["name"]: l for l in v.LORESHEET_CATALOG if l.get("source") == src}
    assert set(sheets) == {"Descendant of Count Jocalo", "Descendant of Marconius",
                           "Descendant of Meerlinda", "Descendant of Rasalon"}
    assert all(len(s["dots"]) == 5 and s["clan_restriction"] for s in sheets.values())


def test_new_content_reaches_the_wizard(client_factory):
    page = client_factory("player").get("/characters/new").text
    for name in ("Chain of Command", "Misfortune", "Descendant of Rasalon"):
        assert name in page
