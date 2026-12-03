from tests.conftest import csrf

PLAYER = "777000000000000001"


def _post(c, kind, text, commit=False):
    d = {"_csrf": csrf(c), "csv_text": text}
    if commit:
        d["commit"] = "1"
    return c.post(f"/staff/import/{kind}", data=d, follow_redirects=True)


def test_roster_and_ledger_import(client_factory):
    from chargen.db import get_db
    admin, st = client_factory("admin"), client_factory("staff")
    assert st.get("/staff/import").status_code == 403
    csv_text = (f"Name,Discord,Clan,Type,Status,XP_Total,XP_Spent\nImport Ivy,{PLAYER},Toreador,kindred,active,40,10\n"
                f"Bad Row,notanid,Ventrue,kindred,active,1,0\nOld Jo,{PLAYER},Gangrel,kindred,retired,5,9\n")
    page = _post(admin, "roster", csv_text).text
    assert "1 of 3 rows are ready" in page and "numeric Discord ID" in page and "more than xp_total" in page
    assert "Imported 1 character" in _post(admin, "roster", csv_text, commit=True).text
    with get_db() as conn:
        r = conn.execute("SELECT * FROM characters WHERE name='Import Ivy' AND discord_id=?", (PLAYER,)).fetchone()
        assert r["is_approved"] == 1 and r["xp_total"] == 40 and r["xp_spent"] == 10 and r["clan"] == "Toreador"
        assert conn.execute("SELECT COUNT(*) AS n FROM ledger_entries WHERE character_id=?", (r["id"],)).fetchone()["n"] == 2
    assert "Already exists" in _post(admin, "roster", csv_text).text      # second run skips it
    ledger = f"character_name,xp,player_discord,note,date\nImport Ivy,5,{PLAYER},Old award,2025-01-02\nImport Ivy,-100,,too much,\nNobody,3,,x,\n"
    page = _post(admin, "ledger", ledger).text
    assert "1 of 3 rows are ready" in page and "below the XP" in page and "No such character" in page
    assert "Imported 1 XP entries" in _post(admin, "ledger", ledger, commit=True).text
    with get_db() as conn:
        assert conn.execute("SELECT xp_total FROM characters WHERE id=?", (r["id"],)).fetchone()["xp_total"] == 45
        assert conn.execute("SELECT created_at FROM ledger_entries WHERE character_id=? AND note LIKE 'Imported: Old%'", (r["id"],)).fetchone()["created_at"].startswith("2025-01-02")
        conn.execute("DELETE FROM ledger_entries WHERE character_id=?", (r["id"],))
        conn.execute("DELETE FROM characters WHERE id=?", (r["id"],))


ROD = {"name": "Rod Sample", "clan": "banu haqim", "predator_type": "Sandman", "blood_potency": 2, "humanity": 7, "ambition": "Rule the night",
       "touchstones": "Mom\n\nBest friend", "convictions": "Protect family\n\nNever lie",
       "attributes": {"strength": 2, "dexterity": 3, "stamina": 2, "charisma": 2, "manipulation": 3, "composure": 2, "intelligence": 3, "wits": 2, "resolve": 2},
       "skills": {"brawl": {"value": 2, "spec": ["Grappling"]}, "animal_ken": 1, "stealth": {"value": 3, "spec": []}, "mystery": 2},
       "disciplines": {"celerity": {"name": "Celerity", "powers": {"1": {"name": "Cat's Grace"}}},
                       "blood_sorcery": {"name": "Blood Sorcery", "powers": {"1": {"name": "Made Up Power"}}}},
       "merits": [{"name": "Iron Gullet", "rating": 3}, {"name": "Totally Invented Merit", "rating": 2}], "backgrounds": [{"name": "Resources", "rating": 2}],
       "flaws": [{"name": "Addiction", "rating": 1}], "loresheets": [{"name": "Something", "rating": 1}]}


def test_sheet_conversion_rod():
    import json
    from chargen import sheet_import as si
    sheet, header, notes = si.convert(json.dumps(ROD))
    assert sheet["attr_dexterity"] == 3 and sheet["skill_brawl"] == 2 and sheet["skill_animal_ken"] == 1 and sheet["skill_stealth"] == 3
    assert sheet["specialties"] == [{"skill": "skill_brawl", "name": "Grappling"}]
    assert sheet["disc_celerity"] == 1 and sheet["disc_blood_sorcery"] == 1 and {p["name"] for p in sheet["powers"]} >= {"Cat's Grace", "Made Up Power"}
    assert [m["name"] for m in sheet["merits"]] == ["Iron Gullet", "Totally Invented Merit"] and sheet["backgrounds"][0]["name"] == "Resources"
    assert sheet["flaws"][0]["name"] == "Addiction" and sheet["touchstones"][1] == {"name": "Best friend", "conviction": "Never lie"}
    assert header == {"clan": "Banu Haqim", "predator_type": "Sandman", "ambition": "Rule the night"}
    text = " ".join(notes)
    assert "Skill 'mystery' not recognised" in text and "Made Up Power" in text and "Totally Invented Merit" in text and "Loresheets" in text
    import pytest
    with pytest.raises(ValueError):
        si.convert("not json")
    with pytest.raises(ValueError):
        si.convert('{"hello": 1}')


def test_sheet_import_flow(client_factory):
    import json
    from chargen.db import get_db
    admin = client_factory("admin")
    csv_text = f"character_name,player_discord,clan,xp_total,creation_xp\nSheetless Sam,{PLAYER},Banu Haqim,30,10\n"
    _post(admin, "roster", csv_text, commit=True)
    with get_db() as conn:
        c = conn.execute("SELECT * FROM characters WHERE name='Sheetless Sam'").fetchone()
        assert conn.execute("SELECT SUM(xp_delta) AS n FROM ledger_entries WHERE character_id=?", (c["id"],)).fetchone()["n"] == 20   # creation XP kept out of the ledger
    d = {"_csrf": csrf(admin), "character_id": c["id"], "csv_text": json.dumps(ROD)}
    page = admin.post("/staff/import/sheet", data=d).text
    assert "Check: sheet for Sheetless Sam" in page and "Made Up Power" in page and "Also sets" in page
    r = admin.post("/staff/import/sheet", data={**d, "commit": "1"}, follow_redirects=True)
    assert "Sheet imported for Sheetless Sam" in r.text
    with get_db() as conn:
        c2 = conn.execute("SELECT * FROM characters WHERE id=?", (c["id"],)).fetchone()
        assert json.loads(c2["sheet_json"])["attr_dexterity"] == 3 and c2["predator_type"] == "Sandman" and c2["ambition"] == "Rule the night"
        assert "Sheet imported" in c2["submission_notes"] and "hasn't been entered" not in c2["submission_notes"]
    assert client_factory("player").get(f"/characters/{c['id']}").status_code in (200, 404)
    bad = admin.post("/staff/import/sheet", data={**d, "csv_text": "oops"}, follow_redirects=True)
    assert "valid JSON" in bad.text
    with get_db() as conn:
        conn.execute("DELETE FROM ledger_entries WHERE character_id=?", (c["id"],)); conn.execute("DELETE FROM characters WHERE id=?", (c["id"],))
