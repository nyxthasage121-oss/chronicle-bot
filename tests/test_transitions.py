"""Mortal -> ghoul, mortal/ghoul -> Kindred."""
import pytest
from chargen import v5_traits as v

from chargen import transitions as tr
from chargen.db import create_character, get_character, get_db, update_character, upsert_player


@pytest.fixture
def conn(client_factory):
    client_factory("player")
    with get_db() as c:
        yield c


def mk(conn, name, owner, ctype="kindred", clan="ventrue", sheet=None, xp=0):
    upsert_player(conn, owner, owner)
    ch = create_character(conn, discord_id=owner, name=name, clan=clan, character_type=ctype,
                          sheet_json={"humanity": 7, "merits": [], "flaws": [], "backgrounds": [], **(sheet or {})})
    update_character(conn, ch["id"], is_approved=1, status="active")
    return get_character(conn, ch["id"])


TREM = {"disciplines": {"disc_auspex": 2, "disc_dominate": 1}}
BRUJ = {"disciplines": {"disc_celerity": 2, "disc_potence": 1}}
NOSF = {"disciplines": {"disc_animalism": 2, "disc_obfuscate": 1}}
TB = {"merits": [{"name": "Day Drinker"}], "flaws": [{"name": "Baby Teeth"}], "formulas": ["Body Paint"]}


def test_bp_table_matches_the_book():
    assert [tr.starting_blood_potency(g) for g in (4, 6, 7, 8, 9, 10, 12, 13, 14)] == [5, 3, 3, 2, 2, 1, 1, 1, 0]


def test_mortal_to_ghoul_needs_a_domitor_and_st(conn):
    m = mk(conn, "Mort1", "tm1", "mortal")
    assert tr.plan(conn, m, "ghoul")["errors"]
    assert tr.plan(conn, m, "ghoul", domitor="Prince Vale")["errors"]      # needs a clan, Discipline and power
    bad = tr.plan(conn, m, "ghoul", domitor="Prince Vale", domitor_clan="brujah", discipline="disc_auspex", power="Heightened Senses")
    assert bad["errors"]                                                    # Brujah don't have Auspex
    lvl1 = next(x["name"] for x in v.DISCIPLINE_POWERS["disc_potence"] if x["level"] == 1)
    p = tr.plan(conn, m, "ghoul", domitor="Prince Vale", domitor_clan="brujah", discipline="disc_potence", power=lvl1)
    assert not p["errors"]
    rid = tr.request(conn, m, "ghoul", p)
    assert get_character(conn, m["id"])["character_type"] == "mortal"       # nothing changes until the ST approves
    tr.approve(conn, rid, "staff")
    ch = get_character(conn, m["id"])
    assert ch["character_type"] == "ghoul" and ch["ghoul_regnant"] == "Prince Vale"
    assert ch["domitor_clan"] == "brujah" and ch["sheet_json"]["disc_potence"] == 1
    assert {"discipline": "disc_potence", "name": lvl1, "level": 1} in ch["sheet_json"]["powers"]


def test_mortal_embrace_follows_the_sire_and_loses_a_humanity(conn):
    sire = mk(conn, "Sire2", "ts2", sheet={"generation": 10}, clan="tremere")
    m = mk(conn, "Mort2", "tm2", "mortal", sheet={"humanity": 7})
    p = tr.plan(conn, m, "embrace", sire_id=sire["id"], creation=TREM)
    assert (p["new_clan"], p["new_generation"], p["new_blood_potency"], p["new_humanity"]) == ("tremere", 11, 1, 6)
    rid = tr.request(conn, m, "embrace", p)
    with pytest.raises(ValueError):
        tr.request(conn, m, "embrace", p)                                      # one at a time
    tr.approve(conn, rid, "staff")
    ch = get_character(conn, m["id"])
    assert ch["character_type"] == "kindred" and ch["clan"] == "tremere" and ch["sire"] == "Sire2"
    assert ch["sheet_json"]["generation"] == 11 and ch["sheet_json"]["humanity"] == 6 and ch["sheet_json"]["blood_potency"] == 1
    assert ch["predator_available_at"] and ch["predator_available_at"] > "2026"      # delay (default 60 days) before choosing a Predator Type


def test_ghoul_embrace_keeps_humanity_drops_ghoul_traits_and_refunds(conn):
    sire = mk(conn, "Sire3", "ts3", sheet={"generation": 9}, clan="brujah")
    g = mk(conn, "Ghoul3", "tg3", "ghoul", sheet={"humanity": 6, "disc_potence": 1,
           "merits": [{"name": "Blood Empathy", "dots": 2}, {"name": "Iron Gullet", "dots": 1}], "flaws": [{"name": "Distressing Fangs", "dots": 1}]})
    p = tr.plan(conn, g, "embrace", sire_id=sire["id"], creation=BRUJ)  # keeps their Disciplines and may pick the clan spread
    assert [d["label"] for d in p["ghoul_disciplines"]] == ["Potence"]          # flagged for the ST
    assert p["new_humanity"] == 6 and [d["name"] for d in p["dropped"]] == ["Blood Empathy", "Distressing Fangs"]
    assert p["refund_xp"] == 3                                                  # (2 merit dots - 1 flaw dot) x 3 XP
    rid = tr.request(conn, g, "embrace", p)
    tr.approve(conn, rid, "staff", {"new_blood_potency": 2})                    # ST edits a number first
    ch = get_character(conn, g["id"])
    names = [e["name"] for e in ch["sheet_json"]["merits"] + ch["sheet_json"]["flaws"]]
    assert names == ["Iron Gullet"] and ch["sheet_json"]["disc_potence"] == 1    # disciplines are kept
    assert ch["sheet_json"]["blood_potency"] == 2 and ch["xp_total"] == 3


def test_sire_must_be_someone_elses_approved_kindred(conn):
    m = mk(conn, "Mort4", "tm4", "mortal")
    own = mk(conn, "Own4", "tm4", sheet={"generation": 10})
    assert tr.plan(conn, m, "embrace", sire_id=own["id"])["errors"]
    npc = tr.plan(conn, m, "embrace", sire_name="Old Nan", sire_clan="Nosferatu", sire_generation=8, creation=NOSF)
    assert not npc["errors"] and npc["new_generation"] == 9 and npc["new_clan"] == "nosferatu"
    assert any("Storyteller" in n for n in npc["notes"])


def test_pages_render(client_factory):
    player = client_factory("player")
    with get_db() as c:
        m = mk(c, "PageMort", "111111111111111111", "mortal")
    assert "Be Embraced" in player.get(f"/characters/{m['id']}/transition").text
    staff = client_factory("staff")
    assert staff.get("/staff/transitions").status_code == 200


def test_embrace_banner_and_delay_setting(client_factory):
    from tests.conftest import csrf
    c = client_factory("staff")
    r = c.post("/staff/transitions/delay", data={"predator_delay_days": "30", "_csrf": csrf(c)}, follow_redirects=True)
    assert r.status_code == 200 and "30 days" in r.text


def test_thin_blood_caitiff_and_bane_choice(conn):
    from chargen.db import upsert_settings
    upsert_settings(conn, banned_items={})
    s13 = mk(conn, "Sire13", "ts13", sheet={"generation": 13}, clan="brujah")
    m = mk(conn, "MortTB", "tmtb", "mortal")
    p = tr.plan(conn, m, "embrace", sire_id=s13["id"], creation=TB)
    assert (p["new_clan"], p["new_generation"], p["new_blood_potency"], p["new_tier"]) == ("thin-blood", 14, 0, "thinblood")
    rid = tr.request(conn, m, "embrace", p); tr.approve(conn, rid, "staff")
    assert get_character(conn, m["id"])["character_tier"] == "thinblood"
    s12 = mk(conn, "Sire12", "ts12", sheet={"generation": 12}, clan="nosferatu")
    c = mk(conn, "MortCait", "tmc", "mortal")
    assert not tr.plan(conn, c, "embrace", sire_id=s12["id"], outcome="caitiff", creation={"disciplines": {"disc_auspex": 2, "disc_celerity": 1}})["errors"]
    n = mk(conn, "MortNos", "tmn", "mortal")
    p = tr.plan(conn, n, "embrace", sire_id=s12["id"], bane_choice="variant", creation=NOSF)
    assert not p["errors"] and p["bane_options"]["variant"]["name"] == "Infestation"
    upsert_settings(conn, banned_items={"bane": ["nosferatu"]})
    assert "variant" not in (tr.plan(conn, n, "embrace", sire_id=s12["id"])["bane_options"] or {})
    from chargen import restrictions
    assert restrictions.validate_restrictions({"bane_choice": "variant"}, {"banned_items": {"bane": ["nosferatu"]}}, "nosferatu")
    assert not restrictions.validate_restrictions({"bane_choice": "standard"}, {"banned_items": {"bane": ["nosferatu"]}}, "nosferatu")
    upsert_settings(conn, banned_items={})


def test_predator_pick_flow(conn):
    from chargen import predator
    from chargen.db import update_character
    sire = mk(conn, "SireP", "tsp", sheet={"generation": 10}, clan="brujah")
    m = mk(conn, "MortP", "tmp", "mortal", sheet={"humanity": 7})
    rid = tr.request(conn, m, "embrace", tr.plan(conn, m, "embrace", sire_id=sire["id"], creation=BRUJ)); tr.approve(conn, rid, "staff")
    ch = get_character(conn, m["id"])
    assert predator.status(conn, ch)["state"] == "locked"
    assert predator.plan(conn, ch, "Alleycat", {})["errors"]                    # not open yet
    update_character(conn, ch["id"], predator_available_at="2000-01-01")
    ch = get_character(conn, m["id"])
    assert predator.status(conn, ch)["state"] == "open"
    assert predator.plan(conn, ch, "Alleycat", {})["errors"]                    # needs its choices
    choices = {"s0": 0, "d1": "disc_celerity"}
    assert not predator.plan(conn, ch, "Alleycat", choices)["errors"]
    pid = predator.request(conn, ch, "Alleycat", choices)
    assert predator.status(conn, ch)["state"] == "pending"
    tr.approve(conn, pid, "staff")
    ch = get_character(conn, m["id"])
    sh = ch["sheet_json"]
    assert ch["predator_type"] == "Alleycat" and sh["humanity"] == 5 and sh["disc_celerity"] >= 1
    assert any(b["name"] == "Criminal Contacts" and b["src"] == "predator" for b in sh["backgrounds"])


def test_predator_and_transition_pages_render(client_factory):
    from chargen import predator
    player = client_factory("player")
    with get_db() as c:
        sire = mk(c, "SireR", "tsr", sheet={"generation": 10}, clan="brujah")
        k = mk(c, "KindR", "111111111111111111", sheet={"humanity": 7})
        c.execute("UPDATE characters SET predator_available_at='2000-01-01', predator_type=NULL WHERE id=?", (k["id"],))
    r = player.get(f"/characters/{k['id']}/predator")
    assert r.status_code == 200 and "Alleycat" in r.text
    assert "Pick it now" in player.get(f"/characters/{k['id']}").text
    assert client_factory("staff").get("/staff/transitions").status_code == 200


def test_caitiff_and_thinblood_traits_have_their_own_ban_lists(conn):
    from chargen import restrictions as R
    opts = R.ban_options()
    assert any(o["key"] == "Mark of Caine" for o in opts["caitiff_trait"]) and any(o["key"] == "Day Drinker" for o in opts["thinblood_trait"])
    assert not any(o["key"] == "Day Drinker" for o in opts["merit"])
    st = {"banned_items": {"thinblood_trait": ["Day Drinker"], "caitiff_trait": ["Mark of Caine"]}}
    assert all(m["name"] != "Day Drinker" for m in R.catalogs(st)["merit_catalog"])
    assert R.validate_restrictions({"merits": [{"name": "Day Drinker", "dots": 3}]}, st)
    assert not R.validate_restrictions({"merits": [{"name": "Day Drinker", "dots": 3}]}, {})


def test_embrace_creation_rules(conn):
    sire = mk(conn, "SireC", "tsc", sheet={"generation": 10}, clan="brujah")
    m = mk(conn, "MortC", "tmc2", "mortal")
    assert tr.plan(conn, m, "embrace", sire_id=sire["id"])["errors"]                                   # must pick a spread
    assert tr.plan(conn, m, "embrace", sire_id=sire["id"], creation={"disciplines": {"disc_auspex": 2, "disc_celerity": 1}})["errors"]   # not in-clan
    assert tr.plan(conn, m, "embrace", sire_id=sire["id"], creation={"disciplines": {"disc_celerity": 3}})["errors"]
    ok = tr.plan(conn, m, "embrace", sire_id=sire["id"], creation=BRUJ)
    assert not ok["errors"]
    rid = tr.request(conn, m, "embrace", ok); tr.approve(conn, rid, "staff")
    sh = get_character(conn, m["id"])["sheet_json"]
    assert sh["disc_celerity"] == 2 and sh["disc_potence"] == 1
    # caitiff: any Disciplines; Caitiff-only Merits allowed, Mark of Caine is Caitiff-only
    c = mk(conn, "MortCa", "tmca", "mortal")
    pc = tr.plan(conn, c, "embrace", sire_id=sire["id"], outcome="caitiff",
                 creation={"disciplines": {"disc_auspex": 2, "disc_celerity": 1}, "merits": [{"name": "Mark of Caine"}]})
    assert not pc["errors"], pc["errors"]
    # thin-blood: needs balanced Merits/Flaws and a formula; Discipline Affinity needs a Discipline
    s13 = mk(conn, "Sire13b", "ts13b", sheet={"generation": 13}, clan="brujah")
    t = mk(conn, "MortT", "tmt", "mortal")
    assert tr.plan(conn, t, "embrace", sire_id=s13["id"], creation={**TB, "flaws": []})["errors"]
    assert tr.plan(conn, t, "embrace", sire_id=s13["id"], creation={**TB, "formulas": []})["errors"]
    good = tr.plan(conn, t, "embrace", sire_id=s13["id"], creation=TB)
    assert not good["errors"]
    rid = tr.request(conn, t, "embrace", good); tr.approve(conn, rid, "staff")
    sh = get_character(conn, t["id"])["sheet_json"]
    assert sh["disc_thin_blood_alchemy"] == 1 and sh["formulae"][0]["name"] == "Body Paint"
