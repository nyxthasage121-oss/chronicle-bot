"""Warnings shown to staff at the top of a character review. They never block
approval — they point out what a Storyteller should check or sign off."""
from . import v5_traits as v


def review_warnings(char: dict, sheet: dict, settings: dict | None) -> list[dict]:
    """[{level: 'check'|'problem', text}] — 'problem' = a rule looks broken."""
    out: list[dict] = []
    settings = settings or {}
    clan = char.get("clan") or ""
    labels = dict(v.V5_DISCIPLINES)

    def add(level, text):
        out.append({"level": level, "text": text})

    if char.get("sheet_corrupt") or char.get("sheet_backup"):
        add("problem", "This character's saved sheet data was damaged and has been reset. The raw "
                       "text is kept below — ask the player to re-check every section.")

    # Ghouls: the named domitor must be a real player on the server.
    if char.get("character_type") == "ghoul":
        dom = (char.get("ghoul_regnant") or "").strip()
        add("check", f"Ghoul domitor: “{dom}” — confirm this is a Kindred character on the server and that "
                     "their player agrees." if dom else "Ghoul has no domitor named.")

    # Mawla of three or more dots: Elder (or a big Mawlai group); Elder creation isn't built yet.
    for b in (sheet.get("backgrounds") or []):
        if isinstance(b, dict) and str(b.get("name", "")).strip().lower() == "mawla" and int(b.get("dots") or 0) >= 3:
            add("check", f"Mawla {'●' * int(b['dots'])}: an Elder or a group of Ancilla. Elder creation isn't built yet — "
                         "agree with the player how it's handled for now.")
    if char.get("mawla_of_character_id"):
        add("check", "This is a Mawla sheet built for another character (standard creation, Neonate or Ancilla).")

    # Loresheets: every one needs Storyteller sign-off; clan limits are rule breaks.
    for ls in sheet.get("loresheets") or []:
        cat = v.get_loresheet(str((ls or {}).get("id", "")))
        if cat and cat.get("requires_st_permission"):
            levels = ", ".join(str(x) for x in ls.get("levels") or [])
            add("check", f"Loresheet “{cat['name']}” (entries {levels}) needs Storyteller approval.")
    for e in v.validate_loresheets(sheet, clan):
        add("problem", e)
    # Entry-level notes for the Storyteller, plus anything the player wrote in for the entry.
    for ls in sheet.get("loresheets") or []:
        cat = v.get_loresheet(str((ls or {}).get("id", "")))
        for lv in (ls.get("levels") or []) if cat else []:
            d = next((x for x in cat.get("dots", []) if int(x["dot"]) == int(lv)), None)
            if d and d.get("st_flag"):
                add("check", f"{cat['name']} ({int(lv)}): {d['st_flag']}")
            notes = (sheet.get("lore_notes") or {}).get(f"ls:{cat['id']}:{int(lv)}")
            if notes:
                add("check", f"{cat['name']} ({int(lv)}) — player named: " + "; ".join(n for n in notes if n))
    # Entries whose text adds a flaw the system doesn't apply on its own.
    import re
    for ls in sheet.get("loresheets") or []:
        cat = v.get_loresheet(str((ls or {}).get("id", "")))
        for lv in (ls.get("levels") or []) if cat and not ls.get("src") else []:
            d = next((x for x in cat.get("dots", []) if int(x["dot"]) == int(lv)), None)
            if d and re.search(r"\bflaw\b", d.get("description", ""), re.I) \
                    and not any(g.get("kind") == "flaw" for g in d.get("grants") or []):
                add("check", f"{cat['name']} ({int(lv)}) mentions a flaw — confirm the player took it.")

    # Ingrained Discipline Flaw.
    if char.get("has_ingrained_flaw"):
        disc = char.get("ingrained_discipline")
        extra = [p for p in sheet.get("powers") or [] if isinstance(p, dict) and p.get("ingrained")]
        ranks = sum(int(p.get("level", 1) or 1) for p in extra)
        add("check", "Ingrained Discipline Flaw: Storyteller consent needed"
            + (f" — {labels.get(disc, disc)}, {ranks} of 3 ranks used." if disc else " — no Discipline chosen."))
        for e in v.validate_ingrained(sheet, clan, True, disc):
            add("problem", e)

    # Optional occult rules in play.
    names = v.trait_names(sheet)
    for n in ("protean sorcerer", "oblivion's corruption"):
        if n in names:
            add("check", f"Optional occult rule in use: {n.title()} (Courts of the Damned p.166).")
    for gi, pick in (sheet.get("predator_choices") or {}).items():
        if pick in v.GATED_PREDATOR_DISCIPLINES and pick not in (v.effective_clan_disciplines(clan, names) or []):
            add("check", f"Predator Type gave an out-of-clan {labels.get(pick, pick)} dot.")

    # Restricted predator type that staff unlocked.
    if char.get("predator_type") in v.V5_RESTRICTED_PREDATOR_TYPES:
        add("check", f"Restricted Predator Type: {char['predator_type']}.")

    # Powers vs dots, prerequisites, ceremonies, merits.
    for label, n in v.power_slots_open(sheet):
        add("check", f"{label}: {n} dot{'s' if n != 1 else ''} with no power chosen.")
    for e in (v.validate_powers(sheet) + v.validate_ritual_prereqs(sheet)
              + v.validate_merit_rules(sheet, clan)):
        add("problem", e)

    # Starting XP.
    buys = [b for b in sheet.get("xp_buys") or [] if isinstance(b, dict)]
    if buys and char.get("character_tier"):
        spent = sum(int(b.get("cost", 0) or 0) for b in buys)
        from .db import tier_budget
        tier = char["character_tier"] if char.get("character_type") == "kindred" else char.get("character_type")
        pool = int(tier_budget(settings, tier).get("xp", 0) or 0)
        if char.get("ancilla_mode") != "in_memoriam" and spent > pool:
            add("problem", f"Starting XP overspent: {spent} of {pool}.")
        if sheet.get("xp_spent") not in (None, spent):
            add("problem", f"Recorded XP spent ({sheet.get('xp_spent')}) doesn't match its purchases ({spent}).")

    # Thin-blood balance.
    if clan == "thin-blood" or char.get("character_tier") == "thinblood":
        tb = v._TB_RESTRICTED_NAMES
        m = sum(1 for x in sheet.get("merits") or [] if str(x.get("name", "")).lower() in tb)
        f = sum(1 for x in sheet.get("flaws") or [] if str(x.get("name", "")).lower() in tb)
        if m != f or not 1 <= m <= 3:
            add("problem", f"Thin-Blood Merits ({m}) and Flaws ({f}) should be equal, one to three each.")
    return out
