import pytest

from chargen import companions as cp
from tests.test_xp import conn, make_char  # noqa: F401


class F(dict):
    def get(self, k, d=None):
        return super().get(k, d)


# Weak mortal: two attributes at 2, rest 1; three skills at 2, five at 1
def weak(**extra):
    f = {"attr_strength": 2, "attr_dexterity": 2, "attr_stamina": 1, "attr_charisma": 1, "attr_manipulation": 1, "attr_composure": 1,
         "attr_intelligence": 1, "attr_wits": 1, "attr_resolve": 1,
         "skill_brawl": 2, "skill_athletics": 2, "skill_stealth": 2, "skill_awareness": 1, "skill_larceny": 1, "skill_streetwise": 1,
         "skill_survival": 1, "skill_drive": 1}
    return F({"name": "Joe", "kind": "retainer", "dots": "1", **f, **extra})


def char(conn, bgs):
    return make_char(conn, sheet={"backgrounds": bgs})


def test_retainer_entries_are_separate_people(conn):
    ch = char(conn, [])
    with pytest.raises(ValueError, match="free"):
        cp.save(conn, ch, weak())
    ch = char(conn, [{"name": "Retainer", "dots": 1}, {"name": "Retainer", "dots": 2}])
    cp.save(conn, ch, weak())
    assert cp.allowance(conn, ch)["retainer"] == {"have": [2, 1], "free": [2]}
    with pytest.raises(ValueError, match="free"):
        cp.save(conn, ch, weak(name="Two"))            # the other entry is ●●, not ●
    assert cp.to_build(conn, ch) == ["Retainer ●● — not built yet"]


def test_retainer_validated_against_template(conn):
    ch = char(conn, [{"name": "Retainer", "dots": 1}])
    with pytest.raises(ValueError):
        cp.save(conn, ch, weak(skill_brawl=5))


def test_mawla_elder_coming_soon_and_group_cost(conn):
    ch = char(conn, [{"name": "Mawla", "dots": 3}])
    base = F(name="Aunt", kind="mawla", tier="elder", clan="brujah")
    with pytest.raises(ValueError, match="coming soon"):
        cp.save(conn, ch, base)
    assert cp.mawla_dots("neonate", False) == 1 and cp.mawla_dots("ancilla", False) == 2
    assert cp.mawla_dots("neonate", True) == 2 and cp.mawla_dots("ancilla", True) == 3


MAWLA = dict(attr_strength=4, attr_dexterity=3, attr_stamina=3, attr_charisma=3, attr_manipulation=2, attr_composure=2,
             attr_intelligence=2, attr_wits=2, attr_resolve=1,
             skill_brawl=3, skill_intimidation=3, skill_leadership=3,
             skill_athletics=2, skill_stealth=2, skill_awareness=2, skill_melee=2, skill_persuasion=2,
             skill_larceny=1, skill_streetwise=1, skill_survival=1, skill_drive=1, skill_firearms=1, skill_insight=1, skill_etiquette=1,
             disc_potence=2, disc_celerity=1)


def mawla(**k):
    return F({"kind": "mawla", "tier": "ancilla", "clan": "brujah", "name": "Aunt", **MAWLA, **k})


def test_mawla_single_and_ancilla_standard_only(conn):
    ch = char(conn, [{"name": "Mawla", "dots": 2}])
    cid = cp.save(conn, ch, mawla())
    assert cp.get(conn, cid)["dots"] == 2
    ch = char(conn, [{"name": "Mawla", "dots": 2}])
    with pytest.raises(ValueError, match="2 \\+ 1"):
        cp.save(conn, ch, mawla(disc_celerity=1, disc_potence=3))      # 3+1 is not standard


def test_mawlai_group_needs_one_sheet_per_dot(conn):
    ch = char(conn, [{"name": "Mawla", "dots": 3}])                      # a group of Ancilla = 3 sheets
    for n in ("Ann", "John"):
        cp.save(conn, ch, mawla(name=n, group_name="Coven"))
    assert any("2 of 3 sheets" in t for t in cp.to_build(conn, ch))
    cp.save(conn, ch, mawla(name="Betty", group_name="Coven"))
    assert cp.to_build(conn, ch) == []
    with pytest.raises(ValueError, match="all 3"):
        cp.save(conn, ch, mawla(name="Extra", group_name="Coven"))
    conn.execute("UPDATE chronicle_settings SET mawlai_group_size=2")
    assert cp.group_size(conn, 3) == 2
    conn.execute("UPDATE chronicle_settings SET mawlai_group_size=0")


def test_group_dots_and_elder(conn):
    ch = char(conn, [{"name": "Mawla", "dots": 3}])
    with pytest.raises(ValueError, match="coming soon"):
        cp.save(conn, ch, mawla(tier="elder"))
    assert cp.mawla_dots("neonate", True) == 2 and cp.mawla_dots("ancilla", True) == 3


def test_blanking_a_person_blanks_all_of_them(conn):
    from chargen import blanking
    ch = char(conn, [{"name": "Mawla", "dots": 3}, {"name": "Resources", "dots": 2}])
    ids = [cp.save(conn, ch, mawla(name=n, group_name="Coven")) for n in ("A", "B", "C")]
    assert [r["name"] for r in blanking.character_backgrounds(conn, ch)] == ["Resources"]      # people blank separately
    cp.blank(conn, ids[0])
    assert all(cp.get(conn, i)["blanked"] for i in ids)
    blanking.restore(conn, "staff", character_id=ch["id"])
    assert not any(cp.get(conn, i)["blanked"] for i in ids)


def test_one_famulus_and_homebrew_toggle(conn):
    ch = make_char(conn, sheet={"disc_animalism": 1}, clan="gangrel")
    names = {a["name"] for a in cp.catalog(conn, player=True)}
    assert {"Wolf", "Rat", "Bear", "Guard Dog", "Horse", "Bird of Prey", "Bat (Large)"} <= names
    wolf = next(a for a in cp.catalog(conn) if a["name"] == "Wolf")
    cp.bond(conn, ch, wolf["id"], "Fenris")
    with pytest.raises(ValueError, match="only have one"):
        cp.bond(conn, ch, wolf["id"], "Second")
    hb = cp.save_animal(conn, F(name="Raven Swarm", physical="2"), "staff")
    assert "Raven Swarm" not in {a["name"] for a in cp.catalog(conn, player=True)}
    conn.execute("UPDATE chronicle_settings SET homebrew_animals_enabled=1")
    assert "Raven Swarm" in {a["name"] for a in cp.catalog(conn, player=True)}
    assert cp.delete_animal(conn, hb) and not cp.delete_animal(conn, wolf["id"])


def test_bond_needs_animalism(conn):
    ch = make_char(conn)
    with pytest.raises(ValueError, match="Animalism"):
        cp.bond(conn, ch, 1, "x")


def test_pages_render(client_factory):
    assert client_factory("staff").get("/staff/familiars").status_code == 200


def test_player_pages_and_post(client_factory):
    from chargen.db import create_character, get_db, update_character, upsert_player
    from tests.conftest import csrf
    with get_db() as conn:
        upsert_player(conn, "111111111111111111", "dev")
        ch = create_character(conn, discord_id="111111111111111111", name="Pages", clan="gangrel", character_type="kindred",
                              sheet_json={"disc_animalism": 1, "backgrounds": [{"name": "Retainer", "dots": 1}]})
        update_character(conn, ch["id"], is_approved=1, status="active")
    c = client_factory("player")
    for path in (f"/characters/{ch['id']}/companions", f"/characters/{ch['id']}/familiars", f"/characters/{ch['id']}"):
        r = c.get(path)
        assert r.status_code == 200, path
    tok = csrf(c)
    r = c.post(f"/characters/{ch['id']}/companions", data={"_csrf": tok, "kind": "retainer", "name": "Bad", "dots": "1"})
    assert r.status_code == 200 and "Attributes must be" in r.text
    r = c.post(f"/characters/{ch['id']}/familiars/bond", data={"_csrf": tok, "familiar_id": "1", "name": "Fido"}, follow_redirects=False)
    assert r.status_code == 303
    assert "Fido" in c.get(f"/characters/{ch['id']}/familiars").text


def test_staff_group_size_setting(client_factory):
    from chargen.db import get_db, get_settings
    from tests.conftest import csrf
    c = client_factory("staff")
    r = c.post("/staff/familiars/mawlai", data={"_csrf": csrf(c), "mawlai_group_size": "4"}, follow_redirects=False)
    assert r.status_code == 303
    with get_db() as conn:
        assert get_settings(conn)["mawlai_group_size"] == 4
        conn.execute("UPDATE chronicle_settings SET mawlai_group_size=0")
