"""Save features: autosave, Save Draft, resume, short-form staging, validation
re-render, after-creation edits (narrative only), and PDF/print output."""
import json as j
import re

from chargen.db import get_character, get_db, upsert_settings
from tests.conftest import csrf
from tests.test_flow import raw_traits, submit


def autosave(c, **fields):
    return c.post("/characters/new", data={"_csrf": csrf(c), "autosave": "1", "as_draft": "1", **fields})


def char_by_name(name):
    with get_db() as conn:
        row = conn.execute("SELECT id FROM characters WHERE name=? ORDER BY id DESC", (name,)).fetchone()
        return get_character(conn, row["id"]) if row else None


def test_autosave_creates_then_updates_same_draft(client_factory):
    p = client_factory("player")
    r = autosave(p, name="Autosave WIP", clan="brujah", attr_strength="4", merits=j.dumps([{"name": "Iron Will", "dots": 2}]))
    assert r.status_code == 200 and r.json()["ok"] is True
    did = r.json()["draft_id"]
    with get_db() as conn:
        ch = get_character(conn, did)
    assert ch["is_draft"] == 1 and ch["sheet_json"]["attr_strength"] == 4
    assert ch["sheet_json"]["merits"][0]["name"] == "Iron Will"
    r2 = autosave(p, name="Autosave WIP v2", clan="brujah", draft_id=str(did), attr_strength="3")
    assert r2.json()["draft_id"] == did
    with get_db() as conn:
        assert conn.execute("SELECT COUNT(*) AS n FROM characters WHERE name LIKE 'Autosave WIP%'").fetchone()["n"] == 1
        ch = get_character(conn, did)
    assert ch["name"] == "Autosave WIP v2" and ch["sheet_json"]["attr_strength"] == 3


def test_autosave_needs_only_a_name_and_reports_errors(client_factory):
    p = client_factory("player")
    r = autosave(p, name="")
    assert r.json()["ok"] is False and r.json()["errors"]


def test_drafts_are_private_to_owner_and_hidden_from_review_queue(client_factory):
    p, other, s = client_factory("player"), client_factory("player2"), client_factory("staff")
    did = autosave(p, name="Private Draft", clan="ventrue").json()["draft_id"]
    assert "Private Draft" in p.get("/characters").text
    assert other.get(f"/characters/{did}/resume-draft").status_code == 404
    assert other.get(f"/characters/{did}").status_code == 404
    assert "Private Draft" not in s.get("/staff/characters?queue=pending").text


def test_resume_draft_restores_saved_progress(client_factory):
    p = client_factory("player")
    did = autosave(p, name="Resume Me", clan="toreador", concept="Gallery owner",
                   attr_strength="4", skill_spread="balanced").json()["draft_id"]
    page = p.get(f"/characters/{did}/resume-draft")
    assert page.status_code == 200
    for needle in ("Resume Me", "Gallery owner", "toreador", "attr_strength"):
        assert needle in page.text
    assert re.search(r'(?:"|&#34;)draft_id(?:"|&#34;)\s*:\s*(?:"|&#34;)%d' % did, page.text)


def test_save_draft_button_redirects_to_dashboard(client_factory):
    p = client_factory("player")
    r = p.post("/characters/new", data={"_csrf": csrf(p), "as_draft": "1", "name": "Manual Save", "clan": "gangrel"},
               follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/characters"
    assert "Manual Save" in p.get("/characters").text
    assert char_by_name("Manual Save")["is_draft"] == 1


def test_validation_error_keeps_progress(client_factory):
    p = client_factory("player")
    r = p.post("/characters/new", data={"_csrf": csrf(p), "name": "Rerender Probe", "clan": "brujah",
        "character_type": "kindred", "character_tier": "neonate", "attr_strength": "4",
        "attr_dexterity": "3", "attr_stamina": "2", "skill_spread": "balanced"})
    assert r.status_code == 200
    assert re.search(r'(?:"|&#34;|&quot;)sheet(?:"|&#34;|&quot;)\s*:', r.text) and "attr_strength" in r.text


def test_finishing_a_resumed_draft_updates_it_not_duplicates(client_factory):
    p = client_factory("player")
    did = autosave(p, name="Finish Me", clan="brujah").json()["draft_id"]
    r = submit(p, "Finish Me", draft_id=str(did))
    assert r.status_code == 303 and r.headers["location"] == f"/characters/{did}"
    with get_db() as conn:
        assert conn.execute("SELECT COUNT(*) AS n FROM characters WHERE name='Finish Me'").fetchone()["n"] == 1
        assert get_character(conn, did)["is_draft"] == 0


def test_short_form_stages_draft_until_submit_for_review(client_factory):
    p, s = client_factory("player"), client_factory("staff")
    with get_db() as conn:
        upsert_settings(conn, require_sheet_on_create=0)
    try:
        r = p.post("/characters/new", data={"_csrf": csrf(p), "name": "Short Form", "clan": "nosferatu",
                   "character_type": "kindred", "character_tier": "neonate"}, follow_redirects=False)
        assert r.status_code == 303
        ch = char_by_name("Short Form")
        assert ch["is_draft"] == 1 and ch["post_wizard"] == 1
        assert "Short Form" not in s.get("/staff/characters?queue=pending").text
        p.post(f"/characters/{ch['id']}/submit-for-review", data={"_csrf": csrf(p)})
        assert "Short Form" in s.get("/staff/characters?queue=pending").text
    finally:
        with get_db() as conn:
            upsert_settings(conn, require_sheet_on_create=1)


def test_revenants_are_gone(client_factory):
    p = client_factory("player")
    page = p.get("/characters/new").text
    assert "revenantsEnabled" not in page and "revenant_family" not in page and "Revenant Family *" not in page
    p.post("/characters/new", data={"_csrf": csrf(p), "as_draft": "1", "name": "Not A Revenant",
           "character_type": "revenant"})
    assert char_by_name("Not A Revenant")["character_type"] == "kindred"


def test_about_edit_changes_narrative_but_never_stats(client_factory):
    p, s = client_factory("player"), client_factory("staff")
    r = submit(p, "Editable One")
    cid = int(re.search(r"/characters/(\d+)", r.headers["location"]).group(1))
    s.post(f"/staff/characters/{cid}/approve", data={"_csrf": csrf(s)})
    before = char_by_name("Editable One")
    p.post(f"/characters/{cid}/about", data={"_csrf": csrf(p), "concept": "New concept", "backstory": "Long ago…",
           "true_age": "212", "attr_strength": "5", "clan": "ventrue", "xp_total": "999", "disc_potence": "5"})
    after = char_by_name("Editable One")
    assert after["concept"] == "New concept" and after["backstory"] == "Long ago…" and after["true_age"] == 212
    assert after["sheet_json"] == before["sheet_json"]                       # stats untouched
    assert (after["clan"], after["xp_total"], after["is_approved"]) == (before["clan"], before["xp_total"], 1)


def test_about_edit_locked_while_under_review(client_factory):
    p, s = client_factory("player"), client_factory("staff")
    cid = int(re.search(r"/characters/(\d+)", submit(p, "Under Review").headers["location"]).group(1))
    s.get(f"/staff/characters/{cid}")                                          # opens review
    p.post(f"/characters/{cid}/about", data={"_csrf": csrf(p), "concept": "sneaky"})
    assert char_by_name("Under Review")["concept"] != "sneaky"


def test_pdf_and_print(client_factory):
    p, other, s = client_factory("player"), client_factory("player2"), client_factory("staff")
    cid = int(re.search(r"/characters/(\d+)", submit(p, "Print Me").headers["location"]).group(1))
    for client, url in ((p, f"/characters/{cid}/sheet.pdf"), (s, f"/staff/characters/{cid}/sheet.pdf")):
        r = client.get(url)
        assert r.status_code == 200 and r.headers["content-type"] == "application/pdf" and r.content[:5] == b"%PDF-"
    assert "Print Me" in p.get(f"/characters/{cid}/print").text
    assert "Print Me" in s.get(f"/staff/characters/{cid}/print").text
    assert other.get(f"/characters/{cid}/sheet.pdf").status_code == 404
    assert other.get(f"/characters/{cid}/print").status_code == 404
    assert p.get(f"/staff/characters/{cid}/sheet.pdf").status_code == 403


def test_damaged_draft_is_kept_not_overwritten(client_factory):
    p = client_factory("player")
    did = autosave(p, name="Broken", clan="brujah", attr_strength="4").json()["draft_id"]
    with get_db() as conn:
        conn.execute("UPDATE characters SET sheet_json=? WHERE id=?", ('{"attr_strength": 4, "oops', did))
        assert get_character(conn, did)["sheet_corrupt"] is True
    # The wizard still opens, with a warning banner
    page = p.get(f"/characters/{did}/resume-draft")
    assert page.status_code == 200 and "couldn&#39;t be loaded" in page.text or "couldn't be loaded" in page.text
    # A later autosave replaces the sheet but keeps the damaged text
    assert autosave(p, name="Broken", clan="brujah", draft_id=str(did), attr_strength="3").json()["ok"]
    with get_db() as conn:
        ch = get_character(conn, did)
        assert ch["sheet_json"]["attr_strength"] == 3
        assert ch["sheet_backup"] == '{"attr_strength": 4, "oops'
    # Staff are warned and can read the raw text
    staff = client_factory("staff")
    with get_db() as conn:
        conn.execute("UPDATE characters SET is_draft=0, status='submitted' WHERE id=?", (did,))
    r = staff.get(f"/staff/characters/{did}")
    assert r.status_code == 200 and "Damaged sheet data" in r.text and "oops" in r.text


def test_exports(client_factory):
    p, other, s = client_factory("player"), client_factory("player2"), client_factory("staff")
    cid = int(re.search(r"/characters/(\d+)", submit(p, "Export Me").headers["location"]).group(1))
    inc = p.get(f"/characters/{cid}/export/inconnu.json")
    assert inc.status_code == 200 and "attachment" in inc.headers["content-disposition"]
    d = inc.json()
    assert d["name"] == "Export Me" and d["splat"] == "vampire" and 4 <= d["health"] <= 20
    by = {t["name"]: t for t in d["traits"]}
    assert by["Strength"]["rating"] == 4 and by["Brawl"]["subtraits"] == ["Grappling"]
    assert len(set(t["name"].lower() for t in d["traits"])) == len(d["traits"])
    assert all(len(t["name"]) <= 20 for t in d["traits"])
    fv = s.get(f"/staff/characters/{cid}/export/foundry.json").json()
    assert fv["type"] == "vampire" and fv["system"]["attributes"]["strength"]["value"] == 4
    assert fv["system"]["skills"]["brawl"]["bonuses"][0]["source"] == "Grappling"
    kinds = {(i["type"], i["system"].get("featuretype")) for i in fv["items"]}
    assert ("clan", None) in kinds and ("feature", "flaw") in kinds and ("feature", "merit") in kinds
    assert other.get(f"/characters/{cid}/export/inconnu.json").status_code == 404
    assert p.get(f"/staff/characters/{cid}/export/foundry.json").status_code == 403
    assert p.get(f"/characters/{cid}/export/bogus.json").status_code == 404


def test_server_reseeds_blood_potency_and_humanity(client_factory):
    """A hand-edited request can't raise BP/Humanity; the tier seeds them."""
    import json as j
    from chargen.db import get_db
    from tests.conftest import csrf
    from tests.test_flow import raw_traits
    p = client_factory("player")
    d = {"_csrf": csrf(p), "name": "Reseed", "clan": "brujah", "character_type": "kindred",
         "character_tier": "neonate", **raw_traits(xp=15), "blood_potency": "3", "humanity": "10"}
    assert p.post("/characters/new", data=d, follow_redirects=False).status_code == 303
    with get_db() as c:
        sh = j.loads(c.execute("SELECT sheet_json FROM characters WHERE name='Reseed'").fetchone()["sheet_json"])
    assert (sh["blood_potency"], sh["humanity"]) == (1, 7)


def test_ancilla_needs_full_flaw_allowance(client_factory):
    from tests.conftest import csrf
    from tests.test_flow import raw_traits
    p = client_factory("player")
    d = {"_csrf": csrf(p), "name": "AncFlaw", "clan": "brujah", "character_type": "kindred",
         "character_tier": "ancilla", **raw_traits(xp=30)}
    r = p.post("/characters/new", data=d, follow_redirects=False)   # 2 flaw dots only
    assert r.status_code == 200 and "at least 3 dots of Flaws" in r.text


def test_mortal_sheet_drops_disciplines(client_factory):
    import json as j
    from chargen.db import get_db
    from tests.conftest import csrf
    from tests.test_flow import raw_traits
    p = client_factory("player")
    t = raw_traits(xp=0)
    t.update(disc_potence="1")
    d = {"_csrf": csrf(p), "name": "MortalDisc", "clan": "", "character_type": "mortal",
         "character_tier": "neonate", **t, "blood_potency": "3"}
    assert p.post("/characters/new", data=d, follow_redirects=False).status_code == 303
    with get_db() as c:
        sh = j.loads(c.execute("SELECT sheet_json FROM characters WHERE name='MortalDisc'").fetchone()["sheet_json"])
    assert not [k for k in sh if k.startswith("disc_")] and "blood_potency" not in sh


def test_thinblood_alchemy_and_discipline_rules():
    from chargen.v5_traits import validate_chargen_raw
    def errs(**sheet):
        return [e for e in validate_chargen_raw(sheet, clan="thin-blood", advantage_pool=9, flaw_cap=2,
                flaw_min=0, character_tier="thinblood") if "Alchemy" in e or "Discipline Affinity" in e]
    assert errs(disc_thin_blood_alchemy=1) == []
    assert errs(disc_thin_blood_alchemy=0) and errs(disc_thin_blood_alchemy=2)
    assert errs(disc_thin_blood_alchemy=1, disc_potence=1)
    assert errs(disc_thin_blood_alchemy=1, disc_potence=1,
                merits=[{"name": "Discipline Affinity", "dots": 1}]) == []


def test_ghoul_needs_domitor_and_is_flagged(client_factory):
    from tests.conftest import csrf
    from tests.test_flow import raw_traits
    p = client_factory("player")
    t = raw_traits(xp=0)
    for k in [k for k in t if k.startswith("disc_")]:
        t.pop(k)
    d = {"_csrf": csrf(p), "name": "Ghouly", "clan": "", "character_type": "ghoul", "character_tier": "neonate", **t}
    r = p.post("/characters/new", data=d, follow_redirects=False)
    assert r.status_code == 200 and "must name their domitor" in r.text
    d["ghoul_regnant"] = "Lord Vance"
    assert p.post("/characters/new", data=d, follow_redirects=False).status_code == 303
    from chargen.review_warnings import review_warnings
    w = review_warnings({"character_type": "ghoul", "ghoul_regnant": "Lord Vance"}, {}, {})
    assert any("domitor" in x["text"] and "Lord Vance" in x["text"] for x in w)


def test_in_memoriam_server_checks():
    from chargen.v5_traits import im_summary, validate_in_memoriam
    ok = {"embrace_age": "up_to_100", "eras": [{"type": "calm"}, {"type": "excess"}, {"type": "torpor"}]}
    assert validate_in_memoriam(ok, "12th") == []
    assert validate_in_memoriam({**ok, "eras": ok["eras"] + [{"type": "calm"}]}, "12th")      # too many eras
    assert validate_in_memoriam({**ok, "eras": [{"type": "calm"}, {"type": "x"}, {"type": "calm"}]}, "12th")
    assert validate_in_memoriam(ok, "7th")                                                     # bad generation
    assert validate_in_memoriam({**ok, "eras": [{"type": "calm", "gambit_taken": True}] + ok["eras"][1:]}, "12th")  # no roll
    viol = lambda r: {"type": "violence", "gambit_roll": r}
    assert validate_in_memoriam({**ok, "eras": [viol(2), viol(9), {"type": "calm"}]}, "12th")  # repeat after fail
    assert not validate_in_memoriam({**ok, "eras": [viol(9), viol(8), {"type": "calm"}]}, "12th")
    s = im_summary({"embrace_age": "over_150", "eras": [viol(2)] * 5}, "12th")
    assert s["humanity"] == 4 and s["dark_secret"]
    assert im_summary({"embrace_age": "up_to_100", "eras": [{"type": "adversity", "gambit_taken": True, "gambit_roll": 3}] * 3}, "12th")["humanity"] == 4


def test_in_memoriam_submit_recomputes_and_grants_dark_secret(client_factory):
    import json as j
    from chargen.db import get_db, upsert_settings
    from tests.conftest import csrf
    from tests.test_flow import raw_traits
    with get_db() as c:
        upsert_settings(c, in_memoriam_enabled=1)
    p = client_factory("player")
    im = {"embrace_age": "up_to_100", "eras": [{"type": "violence", "gambit_roll": 2}, {"type": "calm"}, {"type": "calm"}]}
    d = {"_csrf": csrf(p), "name": "IMDark", "clan": "brujah", "character_type": "kindred", "character_tier": "ancilla",
         "ancilla_mode": "in_memoriam", "im_generation": "12th", "in_memoriam": j.dumps(im),
         "im_computed_humanity": "10", **raw_traits(xp=0)}
    r = p.post("/characters/new", data=d, follow_redirects=False)
    assert r.status_code == 303, r.text[:300]
    with get_db() as c:
        sh = j.loads(c.execute("SELECT sheet_json FROM characters WHERE name='IMDark'").fetchone()["sheet_json"])
    assert sh["humanity"] == 6                                  # 7 - 1 (Violence), posted 10 ignored
    assert any(f.get("src") == "im_violence" and f["dots"] == 2 for f in sh["flaws"])
    d["name"] = "IMBad"; d["in_memoriam"] = j.dumps({**im, "eras": im["eras"] * 3})
    assert p.post("/characters/new", data=d, follow_redirects=False).status_code == 200


def test_wizard_has_review_checklist(client_factory):
    page = client_factory("player").get("/characters/new").text
    assert "get reviewChecks()" in page and "Ready to submit" in page and "Submit anyway" in page


def test_books_and_bans(client_factory):
    import json as j
    from chargen import restrictions as r
    from chargen.db import get_db, upsert_settings
    from tests.conftest import csrf
    from tests.test_flow import raw_traits
    st = client_factory("admin")
    page = st.get("/staff/settings").text
    assert "Books in use" in page and "Banned items" in page and "Courts of the Damned" in page
    # staff turn off Courts of the Damned and ban Iron Will, via the real form
    form = {"_csrf": csrf(st), "restrictions_present": "1", "ban_merit": "Iron Gullet", "max_chars_per_player": "0"}
    for b in r.BOOKS:
        if b["slug"] not in ("courts-of-the-damned",) and not b.get("locked"):
            form[f"book_{b['slug']}"] = "on"
    assert st.post("/staff/settings", data=form, follow_redirects=False).status_code == 303
    with get_db() as c:
        s = c.execute("SELECT disabled_books, banned_items FROM chronicle_settings WHERE id=1").fetchone()
    assert j.loads(s["disabled_books"]) == ["courts-of-the-damned"] and j.loads(s["banned_items"])["merit"] == ["Iron Gullet"]
    cats = r.catalogs({"disabled_books": ["courts-of-the-damned"], "banned_items": {"merit": ["Iron Gullet"]}})
    assert "Iron Gullet" not in [m["name"] for m in cats["merit_catalog"]]
    assert "Protean Sorcerer" not in [m["name"] for m in cats["merit_catalog"]]
    assert not any(l.get("source") == "courts-of-the-damned" for l in cats["loresheet_picker"])
    # submitting a banned merit is refused
    p = client_factory("player")
    d = {"_csrf": csrf(p), "name": "Banned", "clan": "brujah", "character_type": "kindred",
         "character_tier": "neonate", **raw_traits(xp=15),
         "merits": j.dumps([{"name": "Iron Gullet", "dots": 3}]),
         "backgrounds": j.dumps([{"name": "Allies", "dots": 3, "detail": "Police"}])}
    res = p.post("/characters/new", data=d, follow_redirects=False)
    assert res.status_code == 200 and "Iron Gullet has been banned by staff" in res.text
    with get_db() as c:
        upsert_settings(c, disabled_books=[], banned_items={})
    assert p.post("/characters/new", data=d, follow_redirects=False).status_code == 303


def test_clan_limits_in_merit_summaries_are_enforced():
    from chargen.v5_traits import validate_merit_rules, validate_details
    uan = lambda dots: {"merits": [{"name": "Up All Night", "dots": dots}]}
    assert validate_merit_rules(uan(2), "nosferatu")
    assert validate_merit_rules(uan(2), "hecata") == [] and validate_merit_rules(uan(4), "hecata")
    assert validate_merit_rules(uan(4), "brujah") == []
    ci = {"merits": [{"name": "Consanguineous Sense", "dots": 1}]}
    assert validate_merit_rules(ci, "caitiff") and validate_merit_rules(ci, "thin-blood") and not validate_merit_rules(ci, "ventrue")
    sf = lambda dots: {"merits": [{"name": "Sins of the Fathers", "dots": dots}]}
    assert validate_merit_rules(sf(3), "caitiff") and not validate_merit_rules(sf(1), "caitiff")
    assert validate_details({"merits": [{"name": "Fame", "dots": 1}]})            # now asks which subculture
    assert not validate_details({"merits": [{"name": "Fame", "dots": 1, "detail": "Goths"}]})
