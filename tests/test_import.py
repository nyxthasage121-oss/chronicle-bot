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
