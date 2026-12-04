"""V5 trait reference data.

Single source of truth for the V5 sheet structure — imported by both the
player route (for the editor) and the staff route (for the read-only sheet
display). Keep player.py + staff.py in sync via this module.
"""
import json
import re
from pathlib import Path

V5_ATTRIBUTES: list[tuple[str, list[tuple[str, str]]]] = [
    ("Physical", [
        ("attr_strength",     "Strength"),
        ("attr_dexterity",    "Dexterity"),
        ("attr_stamina",      "Stamina"),
    ]),
    ("Social", [
        ("attr_charisma",     "Charisma"),
        ("attr_manipulation", "Manipulation"),
        ("attr_composure",    "Composure"),
    ]),
    ("Mental", [
        ("attr_intelligence", "Intelligence"),
        ("attr_wits",         "Wits"),
        ("attr_resolve",      "Resolve"),
    ]),
]

V5_SKILLS: list[tuple[str, list[tuple[str, str]]]] = [
    ("Physical", [
        ("skill_athletics",     "Athletics"),
        ("skill_brawl",         "Brawl"),
        ("skill_craft",         "Craft"),
        ("skill_drive",         "Drive"),
        ("skill_firearms",      "Firearms"),
        ("skill_larceny",       "Larceny"),
        ("skill_melee",         "Melee"),
        ("skill_stealth",       "Stealth"),
        ("skill_survival",      "Survival"),
    ]),
    ("Social", [
        ("skill_animal_ken",    "Animal Ken"),
        ("skill_etiquette",     "Etiquette"),
        ("skill_insight",       "Insight"),
        ("skill_intimidation",  "Intimidation"),
        ("skill_leadership",    "Leadership"),
        ("skill_performance",   "Performance"),
        ("skill_persuasion",    "Persuasion"),
        ("skill_streetwise",    "Streetwise"),
        ("skill_subterfuge",    "Subterfuge"),
    ]),
    ("Mental", [
        ("skill_academics",     "Academics"),
        ("skill_awareness",     "Awareness"),
        ("skill_finance",       "Finance"),
        ("skill_investigation", "Investigation"),
        ("skill_medicine",      "Medicine"),
        ("skill_occult",        "Occult"),
        ("skill_politics",      "Politics"),
        ("skill_science",       "Science"),
        ("skill_technology",    "Technology"),
    ]),
]

V5_DISCIPLINES: list[tuple[str, str]] = [
    ("disc_animalism",          "Animalism"),
    ("disc_auspex",             "Auspex"),
    ("disc_blood_sorcery",      "Blood Sorcery"),
    ("disc_celerity",           "Celerity"),
    ("disc_dominate",           "Dominate"),
    ("disc_fortitude",          "Fortitude"),
    ("disc_obfuscate",          "Obfuscate"),
    ("disc_oblivion",           "Oblivion"),
    ("disc_potence",            "Potence"),
    ("disc_presence",           "Presence"),
    ("disc_protean",            "Protean"),
    ("disc_thin_blood_alchemy", "Thin-Blood Alchemy"),
]

# In-clan discipline map. Caitiff and thin-bloods have no in-clan disciplines.
CLAN_DISCIPLINES: dict[str, list[str]] = {
    "banu-haqim": ["disc_blood_sorcery", "disc_celerity",      "disc_obfuscate"],
    "brujah":     ["disc_celerity",      "disc_potence",       "disc_presence"],
    "gangrel":    ["disc_animalism",     "disc_fortitude",     "disc_protean"],
    "hecata":     ["disc_auspex",        "disc_fortitude",     "disc_oblivion"],
    "lasombra":   ["disc_dominate",      "disc_oblivion",      "disc_potence"],
    "malkavian":  ["disc_auspex",        "disc_dominate",      "disc_obfuscate"],
    "ministry":   ["disc_obfuscate",     "disc_presence",      "disc_protean"],
    "nosferatu":  ["disc_animalism",     "disc_obfuscate",     "disc_potence"],
    "ravnos":     ["disc_animalism",     "disc_obfuscate",     "disc_presence"],
    "salubri":    ["disc_auspex",        "disc_dominate",      "disc_fortitude"],
    "toreador":   ["disc_auspex",        "disc_celerity",      "disc_presence"],
    "tremere":    ["disc_auspex",        "disc_blood_sorcery", "disc_dominate"],
    "tzimisce":   ["disc_animalism",     "disc_dominate",      "disc_protean"],
    "ventrue":    ["disc_dominate",      "disc_fortitude",     "disc_presence"],
}

# Discipline powers catalog — V5-generic, lifted from the friend's data set
# (2026-06-17). Keyed by the disc_* keys above; each power is
# {name, level, summary, dice_pool, rouse_checks, amalgam?[{discipline, level}]}.
# Loaded once at import, mirroring packages/rules/xp_costs.json.
_DISCIPLINE_POWERS_PATH = Path(__file__).parent.parent / "packages" / "rules" / "discipline_powers.json"
DISCIPLINE_POWERS: dict[str, list[dict]] = json.loads(
    _DISCIPLINE_POWERS_PATH.read_text(encoding="utf-8")
)
# Content added from newer books sits at the end of the data files; pickers show lists in
# this order, so keep powers by level then name.
for _pl in DISCIPLINE_POWERS.values():
    _pl.sort(key=lambda p: (int(p.get("level") or 0), str(p.get("name", "")).lower()))


def discipline_powers(disc_key: str, max_level: int | None = None) -> list[dict]:
    """Powers for a discipline, optionally capped at max_level (the character's
    current dots in it). Returns [] for an unknown key."""
    powers = DISCIPLINE_POWERS.get(disc_key, [])
    if max_level is not None:
        powers = [p for p in powers if p["level"] <= max_level]
    return powers


# Merits & Flaws catalog — V5-generic, lifted from the friend's data set
# (2026-06-17). Two flat lists; each entry is {name, costs:[allowed dot values],
# summary, category, advanced, restriction?, excludes?}. Loaded once at import.
_MERITS_FLAWS_PATH = Path(__file__).parent.parent / "packages" / "rules" / "merits_flaws.json"
MERITS_FLAWS: dict[str, list[dict]] = json.loads(
    _MERITS_FLAWS_PATH.read_text(encoding="utf-8")
)
MERIT_CATALOG: list[dict] = MERITS_FLAWS.get("merits", [])
FLAW_CATALOG:  list[dict] = MERITS_FLAWS.get("flaws", [])
for _cat in (MERIT_CATALOG, FLAW_CATALOG):      # alphabetical, whichever book an entry came from
    _cat.sort(key=lambda e: str(e.get("name", "")).lower())

_CULTS_PATH = Path(__file__).parent.parent / "packages" / "rules" / "cults.json"
CULTS: list[str] = json.loads(_CULTS_PATH.read_text(encoding="utf-8")).get("cults", [])

# Mutual exclusions hold both ways, whichever side the catalog lists them on
# (e.g. No Haven lists Haven but Haven's rivals only list No Haven).
_ALL_MF = {m["name"].lower(): m for m in MERIT_CATALOG + FLAW_CATALOG}
for _m in MERIT_CATALOG + FLAW_CATALOG:
    for _ex in list(_m.get("excludes") or []):
        _o = _ALL_MF.get(_ex.lower())
        if _o is not None and _m["name"] not in (_o.get("excludes") or []):
            _o.setdefault("excludes", []).append(_m["name"])

# Split the positive catalog into merits vs backgrounds so the chargen Legacy
# step can show two focused pickers. Background categories follow the friend's
# authoritative classification (MeritsAndFlawsPicker BG title sets); everything
# else is a merit. Loresheets are treated as backgrounds for budget purposes.
_BACKGROUND_CATEGORIES = {"Haven", "Resources", "Kindred", "Mortals", "Fame", "Influence"}
for _m in MERIT_CATALOG:
    _m["kind"] = "background" if _m.get("category") in _BACKGROUND_CATEGORIES else "merit"

# Thin-blood-specific merit/flaw names — a separate 1:1 balanced set (each tb
# merit funded by a tb flaw), free of the normal Advantages pool / flaw cap.
_TB_RESTRICTED_NAMES: set[str] = {
    m["name"].lower() for m in (MERIT_CATALOG + FLAW_CATALOG)
    if m.get("restriction") == "thinblood"
}

# Blood Sorcery Rituals + Oblivion Ceremonies catalog — V5-generic, lifted from
# the friend's data set (2026-06-17). Each entry is {name, level, summary,
# dice_pool, rouse_checks, required_time?, ingredients?, prerequisite_powers?}.
_RITUALS_PATH = Path(__file__).parent.parent / "packages" / "rules" / "rituals_ceremonies.json"
_RITUALS_CEREMONIES: dict[str, list[dict]] = json.loads(
    _RITUALS_PATH.read_text(encoding="utf-8")
)
RITUAL_CATALOG:   list[dict] = _RITUALS_CEREMONIES.get("rituals", [])
CEREMONY_CATALOG: list[dict] = _RITUALS_CEREMONIES.get("ceremonies", [])
for _cat in (RITUAL_CATALOG, CEREMONY_CATALOG):
    _cat.sort(key=lambda e: (int(e.get("level") or 0), str(e.get("name", "")).lower()))

# Loresheets catalog — V5-generic, lifted from the friend's data set
# (2026-06-17). First-class loresheets: each is {id, name, source,
# requires_st_permission, clan_restriction?, dots:[{dot, name, description,
# clan_restriction?}]}, dots 1–5 each granting that level's benefit (cost = dot×3
# XP). The full catalog (with long descriptions) is for server-side display;
# LORESHEET_PICKER is a trimmed projection embedded in the chargen wizard.
_LORESHEETS_PATH = Path(__file__).parent.parent / "packages" / "rules" / "loresheets.json"
LORESHEET_CATALOG: list[dict] = json.loads(_LORESHEETS_PATH.read_text(encoding="utf-8"))
_LORESHEET_BY_ID: dict[str, dict] = {l["id"]: l for l in LORESHEET_CATALOG}
def clan_slug(name: str) -> str:
    """'The Ministry' -> 'ministry', 'Banu Haqim' -> 'banu-haqim', 'Thin-Blood' -> 'thin-blood'."""
    n = (name or "").strip().lower()
    if n.startswith("the "):
        n = n[4:]
    n = n.replace(" ", "-")
    return "thin-blood" if n in ("duskborn", "dusk-born", "thinblood", "thin-blooded") else n     # Corebook glossary: duskborn = thin-blood


def _slugs(restriction) -> list[str] | None:
    return [clan_slug(c) for c in restriction] if restriction else None


LORESHEET_PICKER: list[dict] = [
    {k: v for k, v in {
        "id":   l["id"],
        "name": l["name"],
        "source": l.get("source", ""),
        "requires_st_permission": bool(l.get("requires_st_permission")),
        "clan_restriction": l.get("clan_restriction"),
        "clan_slugs": _slugs(l.get("clan_restriction")),
        "dots": [
            {k2: v2 for k2, v2 in {
                "dot": d["dot"], "name": d["name"], "grants": d.get("grants"),
                "clan_restriction": d.get("clan_restriction"),
                "clan_slugs": _slugs(d.get("clan_restriction")),
                "clan_exclude": d.get("clan_exclude"),
                "clan_exclude_slugs": _slugs(d.get("clan_exclude")),
                "st_flag": d.get("st_flag"),
            }.items() if v2 is not None}
            for d in l.get("dots", [])
        ],
    }.items() if v is not None}
    for l in LORESHEET_CATALOG
]


def get_loresheet(loresheet_id: str) -> dict | None:
    """Full loresheet (with per-dot descriptions) by id, or None."""
    return _LORESHEET_BY_ID.get(loresheet_id)


LORESHEET_DOT_XP = 3   # XP per loresheet dot (V5: dot × 3)


# Flat allow-list of single-value sheet keys. Free-form lists (merits/flaws/
# rituals/ceremonies/formulae) are handled separately by the save route.
SHEET_TRAIT_KEYS: set[str] = (
    {key for _, traits in (V5_ATTRIBUTES + V5_SKILLS) for key, _ in traits}
    | {key for key, _ in V5_DISCIPLINES}
    | {"humanity", "blood_potency", "hunger"}
)

# Most traits cap at 5 dots. Humanity and Blood Potency both go to 10 (V5 RAW).
SHEET_LIMITS: dict[str, int] = {"humanity": 10, "blood_potency": 10, "hunger": 5}


# V5 predator types — kept here so both player creation forms and the
# staff hunting-sites editor draw from the same canonical list.
# Predator type lineup tuned per Steward direction (2026-05):
#   - Ferryman, Hitcher, Smuggler — removed (not in use for the chronicle)
#   - Tithe Collector — added (In Memoriam supplement)
#   - Pursuer, Roadside Killer, Trapdoor — added (Players Guide / LStRR)
#   - Blood Leech (Core Rulebook) + Tithe Collector — flagged as
#     restricted via V5_RESTRICTED_PREDATOR_TYPES below. The wizard hides
#     restricted types from the picker unless the chronicle has unlocked
#     them via a chronicle_restrictions row (migration 022). The legacy
#     chronicle_settings.unlocked_predator_types JSON column is kept for
#     backwards compatibility but no longer authoritative — see
#     web/db.py::is_component_allowed.
V5_PREDATOR_TYPES: list[str] = [
    "Alleycat", "Bagger", "Blood Leech", "Cleaver", "Consensualist",
    "Extortionist", "Farmer", "Graverobber", "Grim Reaper", "Montero",
    "Osiris", "Pursuer", "Roadside Killer", "Sandman", "Scene Queen",
    "Siren", "Tithe Collector", "Trapdoor",
]

# Predator types that are usually banned in chronicles and require staff
# opt-in. The wizard filters these out unless a chronicle_restrictions
# row with mode='unlocked' exists for the name.
V5_RESTRICTED_PREDATOR_TYPES: tuple[str, ...] = (
    "Blood Leech",
    "Tithe Collector",
)

# Predator types valid as a HUNTING-SITE favored predator. The restricted
# types don't represent a mortal hunting profile — Blood Leech feeds on other
# vampires, Tithe Collector bends the Hunger economy — so they're excluded
# from the staff site editor, matching the chargen picker (which hides
# restricted types unless the chronicle explicitly unlocks them).
V5_SITE_PREDATOR_TYPES: list[str] = [
    p for p in V5_PREDATOR_TYPES if p not in V5_RESTRICTED_PREDATOR_TYPES
]


# ── Clan reference: Bane + Compulsion names ──────────────────────────────────
# Concise paraphrased summaries of each clan's signature weakness (Bane) and
# the Compulsion their Beast trends toward when Hunger strikes. Use these as
# at-a-glance reminders during chargen — the player still consults the
# sourcebook for the full mechanical text.
V5_CLAN_INFO: dict[str, dict[str, str]] = {
    "banu-haqim": {
        "name": "Banu Haqim",
        "bane": "Blood Addiction — drinking another vampire's blood is addictive; the Banu Haqim must pass a test or be compelled to keep drinking from that vampire.",
        "compulsion": "Judgment — driven to punish those who break their personal code; bite anyone who transgresses or take a 2-die penalty.",
    },
    "brujah": {
        "name": "Brujah",
        "bane": "Violent Temper — penalty equal to Bane Severity on rolls to resist fury frenzy.",
        "compulsion": "Rebellion — must defy the most recent order, request, or expectation until they've pushed back; 2-die penalty otherwise.",
    },
    "caitiff": {
        "name": "Caitiff",
        "bane": "Clanless stigma — no in-clan Disciplines; raising any Discipline costs new level × 6 XP (between in-clan ×5 and out-of-clan ×7). Vampires who recognize Caitiffs often look down on them.",
        "compulsion": "No fixed Compulsion — staff and player negotiate one at chargen.",
    },
    "gangrel": {
        "name": "Gangrel",
        "bane": "Bestial Features — after each frenzy, gain an animal feature that imposes a penalty equal to Bane Severity until the next sunset.",
        "compulsion": "Feral Impulses — regress to instinct; lose dice on Social/Mental pools and prefer physical solutions for one scene.",
    },
    "hecata": {
        "name": "Hecata",
        "bane": "Painful Kiss — the Kiss is excruciating instead of pleasurable; victims fight, scream, or panic unless restrained.",
        "compulsion": "Morbidity — fixate on death; must dwell on or invoke endings to take meaningful action.",
    },
    "lasombra": {
        "name": "Lasombra",
        "bane": "Distorted Image — they cast no clear reflection, and recording devices distort their image and voice.",
        "compulsion": "Ruthlessness — every plan must include the most direct path to power, even if cruel; 2-die penalty on rolls that don't.",
    },
    "malkavian": {
        "name": "Malkavian",
        "bane": "Fractured Perspective — sensory glitches and intrusive thoughts; penalty on rolls relying on stable perception.",
        "compulsion": "Delusion — perceptions warp; take a 2-die penalty to Dexterity, Manipulation, Composure, and Wits rolls for the scene.",
    },
    "ministry": {
        "name": "The Ministry",
        "bane": "Abhors the Light — bright light (sunlight or any intense source) imposes a penalty equal to Bane Severity to all dice pools, and sunlight inflicts extra Aggravated damage scaling with Bane Severity.",
        "compulsion": "Transgression — tempt someone (or yourself) into breaking a rule, taboo, or vow before the scene ends.",
    },
    "nosferatu": {
        "name": "Nosferatu",
        "bane": "Repulsiveness — physically grotesque; cannot pass for human and take a penalty equal to Bane Severity on Social rolls aimed at making a positive impression.",
        "compulsion": "Cryptophilia — must learn a secret before the scene ends; 2-die penalty until they unearth one.",
    },
    "ravnos": {
        "name": "Ravnos",
        "bane": "Doomed — slumbering in the same haven more than once a week ignites the Blood; roll Bane Severity dice for Aggravated damage per success.",
        "compulsion": "Tempting Fate — must take the most reckless option available; 2-die penalty until they court real danger.",
    },
    "salubri": {
        "name": "Salubri",
        "bane": "Hunted — anyone who drinks a Salubri's blood gains a taste for it and feels compelled to hunt them down; their vitae marks them for diablerie.",
        "compulsion": "Affective Empathy — drawn to another character's distress; must act on their feelings or take a penalty until they intervene.",
    },
    "thin-blood": {
        "name": "Thin-Blood",
        "bane": "None — a thin-blood is clanless and never suffers a clan Bane (Corebook p.111). They rely on Thin-Blood Alchemy; their weaknesses come from thin-blood Flaws.",
        "compulsion": "None — a thin-blood never suffers a clan Compulsion (Corebook p.111).",
    },
    "toreador": {
        "name": "Toreador",
        "bane": "Aesthetic Fixation — surroundings that fall short of their standards impose a penalty equal to Bane Severity on dice pools (the Storyteller picks which).",
        "compulsion": "Obsession — fixate on a person, object, or sensation; can't take attention off it until the scene ends or it leaves their senses.",
    },
    "tremere": {
        "name": "Tremere",
        "bane": "Deficient Blood — their Blood cannot create Blood Bonds normally; each step of a Bond takes additional drinks equal to Bane Severity.",
        "compulsion": "Perfectionism — repeat actions until they get them \"right\"; 2-die penalty on dice pools until a critical win or scene end.",
    },
    "tzimisce": {
        "name": "Tzimisce",
        "bane": "Grounded — must rest with at least two handfuls of soil tied to their identity (homeland, haven, etc.) or take Aggravated damage per night.",
        "compulsion": "Covetousness — must claim something nearby as their own (person, place, idea) before scene's end; 2-die penalty otherwise.",
    },
    "ventrue": {
        "name": "Ventrue",
        "bane": "Rarefied Tastes — can only feed from a narrow preference (specific bloodline, profession, emotion); other blood is rejected.",
        "compulsion": "Arrogance — must impose their will; insist someone obey or follow before the scene ends, otherwise take a 2-die penalty.",
    },
}


# ── Clan Bane chargen flaws ─────────────────────────────────────────────────
# A few clan Banes manifest at character creation as an auto-granted, FREE flaw
# (it does not count against the flaw budget). Nosferatu's Repulsiveness is the
# canonical case — every Nosferatu carries the Repulsive flaw (2 dots). Keyed by
# (clan slug, active bane: 'standard' | 'variant'). Most Banes are runtime
# mechanical effects and grant no chargen flaw, so they're simply absent here.
V5_CLAN_BANE_FLAWS: dict[tuple[str, str], dict] = {
    ("nosferatu", "standard"): {"name": "Repulsive", "dots": 2},
    # Nosferatu's variant Bane (Infestation) replaces the appearance Bane, so a
    # Nosferatu on the variant is "not necessarily deformed" → no Repulsive flaw.
}


# Clan Banes that grant a POOL of chargen Flaw dots scaled by Bane Severity,
# distributed among named Flaws (vs the single fixed flaw above). The Hecata
# variant "Decay" rots their holdings: gain Flaw dots equal to Bane Severity
# split among Retainer / Haven / Resources. Keyed by (clan, active bane); the
# dots are free (src='clan_bane') and computed from the character's Blood
# Potency at runtime.
V5_CLAN_BANE_FLAW_POOLS: dict[tuple[str, str], dict] = {
    ("hecata", "variant"): {
        "options": ["Retainer", "Haven", "Resources"],
    },
}


# V5 Blood Potency → Bane Severity (Corebook p.216). Used to size Bane-scaled
# chargen effects like the Hecata Decay flaw pool.
def bane_severity_for_bp(bp) -> int:
    try:
        bp = int(bp or 0)
    except (TypeError, ValueError):
        bp = 0
    if bp <= 0:
        return 0
    # V5 Corebook p.216: 0 at BP 0, else ceil(BP / 2) + 1
    # → BP 1-2 = 2, 3-4 = 3, 5-6 = 4, 7-8 = 5, 9-10 = 6.
    return (min(bp, 10) + 1) // 2 + 1


# ── Alternate clan Banes (V5 Players Guide, "Clan Bane Variants" pp. 56-59) ──
# A chronicle may swap a clan's standard Bane for its variant, applied CLAN-WIDE
# (a lineage trait, not a personal quirk). Default everywhere is the standard
# Bane. Stored as {name, effect}; the app tracks which Bane is active per clan
# and shows its effect text. Variant effects key off Bane Severity (tracked per
# character) — the app surfaces the rule, not the dice math. Caitiff and
# Thin-Blood have no clan Bane variant.
V5_CLAN_BANE_VARIANTS: dict[str, dict[str, str]] = {
    "banu-haqim": {"name": "Noxious Blood", "effect": "Their vitae is poison to mortals — a mortal who drinks it takes Aggravated damage equal to Bane Severity per Rouse Check's worth ingested, and it cannot heal mortal injuries. Makes Banu Haqim ghouls rare."},
    "brujah":     {"name": "Violence", "effect": "On a messy critical on any Skill test outside combat, the Brujah deals damage (physical or mental) equal to Bane Severity to the subject, in addition to other Hunger results — Aggravated unless a point of Willpower is spent to make it Superficial."},
    "gangrel":    {"name": "Survival Instincts", "effect": "Subtract dice equal to Bane Severity from any roll to resist Terror Frenzy (never below one die)."},
    "hecata":     {"name": "Decay", "effect": "Havens and assets rot around them. Gain Flaw dots equal to Bane Severity split among Retainer, Haven, and Resources; buying those Advantages costs extra XP equal to Bane Severity, and buying off the Flaws costs twice the Background dots."},
    "lasombra":   {"name": "Callousness", "effect": "Deduct dice equal to Bane Severity from any Remorse roll (never below one die)."},
    "malkavian":  {"name": "Unnatural Manifestations", "effect": "Using a Discipline power spooks nearby mortals — non-Intimidation social tests with them suffer a penalty equal to Bane Severity for the scene (not Masquerade-breaking); other vampires instantly recognize the Malkavian as Kindred."},
    "ministry":   {"name": "Cold-Blooded", "effect": "Can use Blush of Life only after recently feeding from a living vessel, and doing so takes Rouse Checks equal to Bane Severity instead of one."},
    "nosferatu":  {"name": "Infestation", "effect": "Their haven is always infested (penalty of 2 + Bane Severity to concentration-requiring activity by anyone); any scene in an enclosed location imposes a penalty equal to Bane Severity, and controlling the vermin with Animalism takes a like penalty. Replaces the appearance Bane — the Nosferatu is not necessarily deformed."},
    "ravnos":     {"name": "Unbirth Name", "effect": "Anyone who speaks the Ravnos's unbirth name to their face gains a bonus equal to Bane Severity to resist the Ravnos's Disciplines, and the Ravnos takes an equal penalty to resist that speaker's supernatural powers."},
    "salubri":    {"name": "Asceticism", "effect": "When Hunger is below 3, suffer a penalty equal to Bane Severity to all Discipline dice pools (in addition to the third-eye effect)."},
    "toreador":   {"name": "Agonizing Empathy", "effect": "When their feeding damages a mortal, the Toreador suffers similar (usually Aggravated) damage in return, capped at Bane Severity per feeding."},
    "tremere":    {"name": "Stolen Blood", "effect": "A Blood Surge requires Rouse Checks equal to Bane Severity; if those would raise Hunger to 5+, they may back off the Surge or perform it and hit Hunger 5."},
    "tzimisce":   {"name": "Cursed Courtesy", "effect": "To enter an inhabited residence uninvited, must spend Willpower equal to Bane Severity and suffer a like Discipline-pool penalty during the stay. Cannot also take the Folkloric Block Flaw."},
    "ventrue":    {"name": "Hierarchy", "effect": "Suffer a Discipline-pool penalty equal to Bane Severity when using powers on a vampire of lower generation, and must spend Willpower equal to Bane Severity to directly attack one."},
}


def active_clan_bane(clan: str | None, bane_choice: str | None = "standard") -> dict | None:
    """Resolve a character's active clan Bane (standard or chosen variant) to a
    {name, effect, variant} dict for display on the sheets. Returns None for
    archetypes with no clan Bane (e.g. mortals, or an unknown clan)."""
    info = V5_CLAN_INFO.get(clan or "")
    if not info:
        return None
    if bane_choice == "variant" and clan in V5_CLAN_BANE_VARIANTS:
        v = V5_CLAN_BANE_VARIANTS[clan]
        return {"name": v["name"], "effect": v["effect"], "variant": True}
    # Standard Bane text in V5_CLAN_INFO reads "Name — effect …"; split it so
    # the sheet can show a bold name + the effect, falling back gracefully.
    bane = info.get("bane", "")
    name, sep, effect = bane.partition("—")
    return {
        "name": (name.strip() if sep else info.get("name", clan)),
        "effect": (effect.strip() if sep else bane),
        "variant": False,
    }


# ── Predator Type benefit summaries (paraphrased V5 RAW) ────────────────────
# Each entry lists the mechanical benefits a Predator Type grants at chargen.
# These are advisory — staff still validates the exact dot/specialty/merit
# placement during approval. Player chooses among the listed options.
#
# Restricted types (Blood Leech, Tithe Collector) are staff opt-in via
# chronicle_restrictions — the chargen picker hides them unless unlocked.
#
# Each entry also carries a structured `grants` list the wizard renders as
# interactive pickers. Grant kinds:
#   specialty  — options:[{skill,name}]            → player picks one
#   discipline — options:[disc_*]  (the FREE dot)  → player picks one (+1 dot)
#   fixed      — list, name, dots                  → auto-added to that list
#   delta      — trait (humanity/blood_potency)    → auto ± to the trait
#   choice     — prompt, options:[<grant>,…]       → player picks one sub-grant
#   pool       — list, dots, options:[name,…]      → spend N dots across the names
# Lists: merits / backgrounds / flaws (V5 "advantages" map onto these).
V5_PREDATOR_INFO: dict[str, dict] = {
    "Alleycat": {
        "benefits": "+1 Celerity OR Potence. Intimidation (Stickups) OR Brawl (Grappling) specialty. Lose 1 Humanity. Gain Criminal Contacts (•••). Feeds by force or threat.",
        "grants": [
            {"kind": "specialty", "options": [
                {"skill": "skill_intimidation", "name": "Stickups"},
                {"skill": "skill_brawl", "name": "Grappling"}]},
            {"kind": "discipline", "options": ["disc_celerity", "disc_potence"]},
            {"kind": "delta", "trait": "humanity", "delta": -1},
            {"kind": "fixed", "list": "backgrounds", "name": "Criminal Contacts", "dots": 3},
        ],
    },
    "Bagger": {
        "benefits": "+1 Obfuscate (Blood Sorcery/Oblivion per clan). Larceny (Lock Picking) OR Streetwise (Black Market) specialty. Gain Iron Gullet (•••) AND an Enemy (••) flaw. Feeds on stored/preserved blood. Not for Ventrue.",
        "grants": [
            {"kind": "specialty", "options": [
                {"skill": "skill_larceny", "name": "Lock Picking"},
                {"skill": "skill_streetwise", "name": "Black Market"}]},
            {"kind": "discipline", "options": ["disc_blood_sorcery", "disc_oblivion", "disc_obfuscate"],
             "restrict": {"disc_blood_sorcery": ["tremere", "banu-haqim"], "disc_oblivion": ["hecata"]},
             "note": "Blood Sorcery (Tremere/Banu Haqim) · Oblivion (Hecata) · else Obfuscate"},
            {"kind": "fixed", "list": "merits", "name": "Iron Gullet", "dots": 3},
            {"kind": "fixed", "list": "flaws", "name": "Enemy", "dots": 2},
        ],
    },
    "Blood Leech": {
        "benefits": "Staff opt-in. +1 Celerity OR Protean. Brawl (Kindred) OR Stealth (vs Kindred) specialty. Lose 1 Humanity, +1 Blood Potency. Diablerist OR Shunned (••), plus Prey Exclusion: Mortals (••). Feeds on vampire vitae.",
        "grants": [
            {"kind": "specialty", "options": [
                {"skill": "skill_brawl", "name": "Kindred"},
                {"skill": "skill_stealth", "name": "Against Kindred"}]},
            {"kind": "discipline", "options": ["disc_celerity", "disc_protean"]},
            {"kind": "delta", "trait": "humanity", "delta": -1},
            {"kind": "delta", "trait": "blood_potency", "delta": 1},
            {"kind": "choice", "prompt": "Dark Secret", "options": [
                {"kind": "fixed", "list": "flaws", "name": "Dark Secret: Diablerist", "dots": 2},
                {"kind": "fixed", "list": "flaws", "name": "Shunned", "dots": 2}]},
            {"kind": "fixed", "list": "flaws", "name": "Prey Exclusion (Mortals)", "dots": 2},
        ],
    },
    "Cleaver": {
        "benefits": "+1 Dominate OR Animalism. Persuasion (Gaslighting) OR Subterfuge (Coverups) specialty. Gain Herd (••), but Dark Secret: Cleaver (•). Feeds on their own family/friends.",
        "grants": [
            {"kind": "specialty", "options": [
                {"skill": "skill_persuasion", "name": "Gaslighting"},
                {"skill": "skill_subterfuge", "name": "Coverups"}]},
            {"kind": "discipline", "options": ["disc_dominate", "disc_animalism"]},
            {"kind": "fixed", "list": "backgrounds", "name": "Herd", "dots": 2},
            {"kind": "fixed", "list": "flaws", "name": "Dark Secret: Cleaver", "dots": 1},
        ],
    },
    "Consensualist": {
        "benefits": "+1 Auspex OR Fortitude. Medicine (Phlebotomy) OR Persuasion (Vessels) specialty. +1 Humanity. Masquerade Breacher (•) + Prey Exclusion: Non-consenting (•). Only feeds with consent.",
        "grants": [
            {"kind": "specialty", "options": [
                {"skill": "skill_medicine", "name": "Phlebotomy"},
                {"skill": "skill_persuasion", "name": "Vessels"}]},
            {"kind": "discipline", "options": ["disc_auspex", "disc_fortitude"]},
            {"kind": "delta", "trait": "humanity", "delta": 1},
            {"kind": "fixed", "list": "flaws", "name": "Dark Secret: Masquerade Breacher", "dots": 1},
            {"kind": "fixed", "list": "flaws", "name": "Prey Exclusion (Non-consenting)", "dots": 1},
        ],
    },
    "Extortionist": {
        "benefits": "+1 Dominate OR Potence. Intimidation (Coercion) OR Larceny (Security) specialty. 3 dots across Contacts & Resources, but Enemy (••). Feeds in exchange for 'services'.",
        "grants": [
            {"kind": "specialty", "options": [
                {"skill": "skill_intimidation", "name": "Coercion"},
                {"skill": "skill_larceny", "name": "Security"}]},
            {"kind": "discipline", "options": ["disc_dominate", "disc_potence"]},
            {"kind": "pool", "list": "backgrounds", "dots": 3, "options": ["Contacts", "Resources"]},
            {"kind": "fixed", "list": "flaws", "name": "Enemy", "dots": 2},
        ],
    },
    "Farmer": {
        "benefits": "+1 Animalism OR Protean. Animal Ken OR Survival (Hunting) specialty. +1 Humanity. Farmer (••) feeding flaw. Feeds on animals. Not for Ventrue or Blood Potency 3+.",
        "grants": [
            {"kind": "specialty", "options": [
                {"skill": "skill_animal_ken", "name": "Specific Animal"},
                {"skill": "skill_survival", "name": "Hunting"}]},
            {"kind": "discipline", "options": ["disc_animalism", "disc_protean"]},
            {"kind": "delta", "trait": "humanity", "delta": 1},
            {"kind": "fixed", "list": "flaws", "name": "Farmer", "dots": 2},
        ],
    },
    "Graverobber": {
        "benefits": "+1 Fortitude OR Oblivion. Occult (Grave Rituals) OR Medicine (Cadavers) specialty. Iron Gullet (•••) + Haven (•), but Obvious Predator (••) herd flaw. Feeds on corpses/mourners.",
        "grants": [
            {"kind": "specialty", "options": [
                {"skill": "skill_occult", "name": "Grave Rituals"},
                {"skill": "skill_medicine", "name": "Cadavers"}]},
            {"kind": "discipline", "options": ["disc_fortitude", "disc_oblivion"]},
            {"kind": "fixed", "list": "merits", "name": "Iron Gullet", "dots": 3},
            {"kind": "fixed", "list": "backgrounds", "name": "Haven", "dots": 1},
            {"kind": "fixed", "list": "flaws", "name": "Obvious Predator", "dots": 2},
        ],
    },
    "Grim Reaper": {
        "benefits": "+1 Auspex OR Oblivion. Awareness (Death) OR Larceny (Forgery) specialty. +1 Humanity. Allies/Influence (•) in medicine. Prey Exclusion: Healthy Mortals (•). Feeds on the dying.",
        "grants": [
            {"kind": "specialty", "options": [
                {"skill": "skill_awareness", "name": "Death"},
                {"skill": "skill_larceny", "name": "Forgery"}]},
            {"kind": "discipline", "options": ["disc_auspex", "disc_oblivion"]},
            {"kind": "delta", "trait": "humanity", "delta": 1},
            {"kind": "choice", "prompt": "Medical background (•)", "options": [
                {"kind": "fixed", "list": "backgrounds", "name": "Allies (medical)", "dots": 1},
                {"kind": "fixed", "list": "backgrounds", "name": "Influence (medical)", "dots": 1}]},
            {"kind": "fixed", "list": "flaws", "name": "Prey Exclusion (Healthy Mortals)", "dots": 1},
        ],
    },
    "Montero": {
        "benefits": "+1 Dominate OR Obfuscate. Leadership (Hunting Pack) OR Stealth (Stakeout) specialty. Gain Retainers (••). Lose 1 Humanity. Retainers drive prey to the hunter.",
        "grants": [
            {"kind": "specialty", "options": [
                {"skill": "skill_leadership", "name": "Hunting Pack"},
                {"skill": "skill_stealth", "name": "Stakeout"}]},
            {"kind": "discipline", "options": ["disc_dominate", "disc_obfuscate"]},
            {"kind": "fixed", "list": "backgrounds", "name": "Retainers", "dots": 2},
            {"kind": "delta", "trait": "humanity", "delta": -1},
        ],
    },
    "Osiris": {
        "benefits": "+1 Blood Sorcery OR Presence. Occult OR Performance specialty. 3 dots across Fame & Herd; 2 dots across Enemies & Mythic flaws. Feeds on fans/followers.",
        "grants": [
            {"kind": "specialty", "options": [
                {"skill": "skill_occult", "name": "Specific Tradition"},
                {"skill": "skill_performance", "name": "Specific Field"}]},
            {"kind": "discipline", "options": ["disc_blood_sorcery", "disc_presence"],
             "restrict": {"disc_blood_sorcery": ["tremere", "banu-haqim"]},
             "note": "Blood Sorcery (Tremere/Banu Haqim) only; else Presence"},
            {"kind": "pool", "list": "backgrounds", "dots": 3, "options": ["Fame", "Herd"]},
            {"kind": "pool", "list": "flaws", "dots": 2, "options": ["Enemies", "Mythic"]},
        ],
    },
    "Pursuer": {
        "benefits": "+1 Animalism OR Auspex. Investigation (Profiling) OR Stealth (Shadowing) specialty. Gain Bloodhound (•) merit + Contacts (•). Lose 1 Humanity. Stalks prey before striking.",
        "grants": [
            {"kind": "specialty", "options": [
                {"skill": "skill_investigation", "name": "Profiling"},
                {"skill": "skill_stealth", "name": "Shadowing"}]},
            {"kind": "discipline", "options": ["disc_animalism", "disc_auspex"]},
            {"kind": "fixed", "list": "merits", "name": "Bloodhound", "dots": 1},
            {"kind": "fixed", "list": "backgrounds", "name": "Contacts", "dots": 1},
            {"kind": "delta", "trait": "humanity", "delta": -1},
        ],
    },
    "Roadside Killer": {
        "benefits": "+1 Fortitude OR Protean. Survival (the Road) OR Investigation (Vampire Cant) specialty. +2 dots of migrating Herd. Prey Exclusion: Locals. Always on the move.",
        "grants": [
            {"kind": "specialty", "options": [
                {"skill": "skill_survival", "name": "The Road"},
                {"skill": "skill_investigation", "name": "Vampire Cant"}]},
            {"kind": "discipline", "options": ["disc_fortitude", "disc_protean"]},
            {"kind": "fixed", "list": "backgrounds", "name": "Herd (migrating)", "dots": 2},
            {"kind": "fixed", "list": "flaws", "name": "Prey Exclusion (Locals)", "dots": 1},
        ],
    },
    "Sandman": {
        "benefits": "+1 Auspex OR Obfuscate. Medicine (Anesthetics) OR Stealth (Break-in) specialty. Gain Resources (•). Feeds on sleeping mortals.",
        "grants": [
            {"kind": "specialty", "options": [
                {"skill": "skill_medicine", "name": "Anesthetics"},
                {"skill": "skill_stealth", "name": "Break-in"}]},
            {"kind": "discipline", "options": ["disc_auspex", "disc_obfuscate"]},
            {"kind": "fixed", "list": "backgrounds", "name": "Resources", "dots": 1},
        ],
    },
    "Scene Queen": {
        "benefits": "+1 Dominate OR Potence. Etiquette/Leadership/Streetwise (a scene) specialty. Fame (•) + Contacts (•). Disliked (•) OR Prey Exclusion (•). Feeds within a subculture.",
        "grants": [
            {"kind": "specialty", "options": [
                {"skill": "skill_etiquette", "name": "Specific Scene"},
                {"skill": "skill_leadership", "name": "Specific Scene"},
                {"skill": "skill_streetwise", "name": "Specific Scene"}]},
            {"kind": "discipline", "options": ["disc_dominate", "disc_potence"]},
            {"kind": "fixed", "list": "backgrounds", "name": "Fame", "dots": 1},
            {"kind": "fixed", "list": "backgrounds", "name": "Contacts", "dots": 1},
            {"kind": "choice", "prompt": "Flaw", "options": [
                {"kind": "fixed", "list": "flaws", "name": "Disliked (outside subculture)", "dots": 1},
                {"kind": "fixed", "list": "flaws", "name": "Prey Exclusion (other subculture)", "dots": 1}]},
        ],
    },
    "Siren": {
        "benefits": "+1 Fortitude OR Presence. Persuasion (Seduction) OR Subterfuge (Seduction) specialty. Beautiful (••) merit, but Enemy (•) from a spurned partner. Feeds under the guise of sex.",
        "grants": [
            {"kind": "specialty", "options": [
                {"skill": "skill_persuasion", "name": "Seduction"},
                {"skill": "skill_subterfuge", "name": "Seduction"}]},
            {"kind": "discipline", "options": ["disc_fortitude", "disc_presence"]},
            {"kind": "fixed", "list": "merits", "name": "Beautiful", "dots": 2},
            {"kind": "fixed", "list": "flaws", "name": "Enemy (spurned lover)", "dots": 1},
        ],
    },
    "Tithe Collector": {
        "benefits": "Staff opt-in. +1 Dominate OR Presence. Intimidation (Kindred) OR Leadership (Kindred) specialty. 3 dots across Domain & Status, but Adversary (••). Fed by tributes of vessels. (In Memoriam.)",
        "grants": [
            {"kind": "specialty", "options": [
                {"skill": "skill_intimidation", "name": "Kindred"},
                {"skill": "skill_leadership", "name": "Kindred"}]},
            {"kind": "discipline", "options": ["disc_dominate", "disc_presence"]},
            {"kind": "pool", "list": "backgrounds", "dots": 3, "options": ["Domain", "Status"]},
            {"kind": "fixed", "list": "flaws", "name": "Adversary", "dots": 2},
        ],
    },
    "Trapdoor": {
        "benefits": "+1 Protean OR Obfuscate. Persuasion (Marketing) OR Stealth (Ambushes) specialty. Haven (•) + a dot of Retainers/Herd/2nd Haven, but a Creepy/Haunted (•) haven flaw. Lures prey to its lair.",
        "grants": [
            {"kind": "specialty", "options": [
                {"skill": "skill_persuasion", "name": "Marketing"},
                {"skill": "skill_stealth", "name": "Ambushes"}]},
            {"kind": "discipline", "options": ["disc_protean", "disc_obfuscate"]},
            {"kind": "fixed", "list": "backgrounds", "name": "Haven", "dots": 1},
            {"kind": "choice", "prompt": "Extra background (•)", "options": [
                {"kind": "fixed", "list": "backgrounds", "name": "Retainers", "dots": 1},
                {"kind": "fixed", "list": "backgrounds", "name": "Herd", "dots": 1},
                {"kind": "fixed", "list": "backgrounds", "name": "Haven (2nd dot)", "dots": 1}]},
            {"kind": "choice", "prompt": "Haven Flaw", "options": [
                {"kind": "fixed", "list": "flaws", "name": "Haven: Creepy", "dots": 1},
                {"kind": "fixed", "list": "flaws", "name": "Haven: Haunted", "dots": 1}]},
        ],
    },
}


# ── Chargen spreads (Standard V5) ───────────────────────────────────────────
# Skill distributions — counts of skills at each dot level. The player picks
# one; the wizard tracks placement against it (soft-guidance, staff verifies).
V5_SKILL_SPREADS: dict[str, dict] = {
    "jack":       {"label": "Jack-of-all-Trades", "levels": {3: 1, 2: 8, 1: 10},
                   "blurb": "One 3, eight 2s, ten 1s — broad and shallow."},
    "balanced":   {"label": "Balanced",           "levels": {3: 3, 2: 5, 1: 7},
                   "blurb": "Three 3s, five 2s, seven 1s — a steady mix."},
    "specialist": {"label": "Specialist",         "levels": {4: 1, 3: 3, 2: 3, 1: 3},
                   "blurb": "One 4, three 3s, three 2s, three 1s — deep and narrow."},
}

# Discipline distributions. Non-ancilla Kindred use the standard 2+1 in-clan
# spread; In Memoriam ancilla pick Focused / Strategic on the Memoriam step.
# Every Kindred ALSO gets +1 free Discipline dot from their predator type, so
# the wizard tracker target = spread total + PREDATOR_FREE_DISCIPLINE_DOTS.
V5_DISCIPLINE_SPREADS: dict[str, dict] = {
    "standard":  {"label": "Standard (2 + 1)",          "levels": {2: 1, 1: 1}, "total": 3,
                  "blurb": "Two dots in one in-clan Discipline, one in another."},
    "focused":   {"label": "Focused (3 + 1 + 1)",       "levels": {3: 1, 1: 2}, "total": 5,
                  "blurb": "Three in one Discipline, one each in two others. (Ancilla / In Memoriam.)"},
    "strategic": {"label": "Strategic (2 + 2 + 1 + 1)", "levels": {2: 2, 1: 2}, "total": 6,
                  "blurb": "Two each in two Disciplines, one each in two more. (Ancilla / In Memoriam.)"},
}
PREDATOR_FREE_DISCIPLINE_DOTS = 1


# ── Mortals Templates (V5 Core) — Retainer stat blocks ──────────────────────
# Storyteller-character templates used to build Retainers. The Retainer
# background rating selects the template: ● Weak, ●● Average, ●●● Gifted.
# "Deadly" has no Retainer rating (a Retainer maxes at ●●●) and is offered for
# staff-built / special NPCs only. Each template fixes an Attribute multiset
# (all 9 Attributes) and a Skill multiset ({dot_level: count}); unrated Skills
# stay at 0. `advantage_points` / `flaw_max` bound optional Advantage spending
# ("If desired, use Advantage points to buy more Skills"). `specialties` is the
# number of free Specialties the template grants.
MORTAL_TEMPLATES: dict[str, dict] = {
    "weak": {
        "label": "Weak Mortal", "retainer_dots": 1,
        "attributes": [2, 2, 1, 1, 1, 1, 1, 1, 1],
        "skills": {2: 3, 1: 5},
        "advantage_points": 0, "flaw_max": 0, "specialties": 0,
        "blurb": "Two Attributes at 2, the rest at 1; three Skills at 2, five at 1. No Advantages.",
    },
    "average": {
        "label": "Average Mortal", "retainer_dots": 2,
        "attributes": [3, 3, 2, 2, 2, 1, 1, 1, 1],
        "skills": {3: 3, 2: 4, 1: 5},
        "advantage_points": 3, "flaw_max": 2, "specialties": 0,
        "blurb": "Two Attributes at 3, three at 2, the rest at 1; three Skills at 3, "
                 "four at 2, five at 1. Up to 3 Advantage points (max 2 Flaws).",
    },
    "gifted": {
        "label": "Gifted Mortal", "retainer_dots": 3,
        "attributes": [4, 3, 3, 2, 2, 1, 1, 1, 1],
        "skills": {4: 2, 3: 4, 2: 4, 1: 4},
        "advantage_points": 10, "flaw_max": 4, "specialties": 1,
        "blurb": "One Attribute at 4, two at 3, two at 2, the rest at 1; two Skills at 4 "
                 "(one with a Specialty), four at 3, four at 2, four at 1. Up to 10 "
                 "Advantage points (max 4 Flaws).",
    },
    "deadly": {
        "label": "Deadly Mortal", "retainer_dots": None,
        "attributes": [5, 5, 4, 4, 3, 3, 2, 2, 2],
        "skills": {5: 1, 4: 3, 3: 5, 2: 6},
        "advantage_points": 15, "flaw_max": 0, "specialties": 3,
        "blurb": "Two Attributes at 5, two at 4, two at 3, the rest at 2; one Skill at 5, "
                 "three at 4, five at 3, six at 2; three Specialties. Up to 15 Advantage "
                 "points (no Flaws).",
    },
}

# Retainer background rating → Mortals Template. A Retainer maxes at ●●●; Deadly
# is staff-only (no rating maps to it).
RETAINER_DOTS_TO_TEMPLATE: dict[int, str] = {1: "weak", 2: "average", 3: "gifted"}


# ── Chargen RAW validation (Standard ruleset) ───────────────────────────────
# Enforce the V5 priority-allocation spreads server-side. These check the BASE
# allocation — a trait's dots BEFORE starting-XP purchases — because the wizard
# folds bought dots into the trait value and keeps the purchase ledger in
# `xp_buys` (each entry is one dot: {cat, key, label, cost}). Standard ruleset
# only; callers skip this when the chronicle runs homebrew budgets.

# Base attribute spread: one 4, three 3s, four 2s, one 1.
V5_ATTRIBUTE_SPREAD: tuple[int, ...] = (4, 3, 3, 3, 2, 2, 2, 2, 1)

_ATTR_KEYS: list[str] = [k for _, traits in V5_ATTRIBUTES for k, _ in traits]
_SKILL_KEYS: list[str] = [k for _, traits in V5_SKILLS for k, _ in traits]


def _xp_bought_dots(sheet: dict, key: str) -> int:
    """Dots of `key` bought with starting XP. Each xp_buys entry is one dot."""
    return sum(
        1 for b in (sheet.get("xp_buys") or [])
        if isinstance(b, dict) and b.get("key") == key
    )


def base_trait_value(sheet: dict, key: str) -> int:
    """A trait's value BEFORE starting-XP buys (its priority-spread dots)."""
    try:
        final = int(sheet.get(key, 0) or 0)
    except (TypeError, ValueError):
        final = 0
    free = sum(1 for r in sheet.get("lore_dots") or [] if isinstance(r, dict) and r.get("skill") == key)
    return max(0, final - _xp_bought_dots(sheet, key) - min(1, free))


def _spread_shape(levels: dict) -> list[int]:
    """Turn a spread's {dot_level: count} into a sorted-desc list of dot values."""
    shape: list[int] = []
    for lvl, n in levels.items():
        shape.extend([int(lvl)] * int(n))
    return sorted(shape, reverse=True)


def _disc_keys() -> list[str]:
    return [k for k, _ in V5_DISCIPLINES]


# Predator Type Discipline grants.
# Always: a grant may carry its own `restrict` map ({disc: [clan slugs]}) — printed
# clan limits such as Bagger / Siren Blood Sorcery (Tremere, Banu Haqim).
# Optional (Courts of the Damned p.166, "make occult harder"): when the chronicle
# enables the optional occult rules, EVERY Predator Type may grant Blood Sorcery or
# Oblivion only to a clan that has it in-clan (or a holder of the matching merit).
GATED_PREDATOR_DISCIPLINES = ("disc_blood_sorcery", "disc_oblivion")


def predator_grant_options(options: list[str], clan: str | None,
                           names: list[str] | None = None, *,
                           restrict: dict | None = None, strict: bool = False) -> list[str]:
    inclan = set(effective_clan_disciplines(clan or "", names) or [])
    out = []
    for o in options:
        if restrict and o in restrict and (clan or "") not in restrict[o] and o not in inclan:
            continue
        if strict and o in GATED_PREDATOR_DISCIPLINES and o not in inclan:
            continue
        out.append(o)
    return out


def _predator_disc_options(predator_type: str | None, clan: str | None = None,
                           names: list[str] | None = None, strict: bool = False) -> set[str]:
    """Disciplines a predator type can grant a free dot in (its choice options) —
    allowed at creation even when out-of-clan."""
    info = V5_PREDATOR_INFO.get(predator_type or "")
    opts: set[str] = set()
    if info:
        for g in info.get("grants", []):
            if g.get("kind") == "discipline":
                o = list(g.get("options", []) or [])
                opts.update(predator_grant_options(o, clan, names, restrict=g.get("restrict"),
                                                   strict=strict) if clan is not None else o)
    return opts


def _disc_alloc_ok(base_dots: list[int], spread_shape: list[int], free: int) -> bool:
    """True if the Discipline base allocation matches the spread plus the
    predator's free dot. `base_dots` = each Discipline's pre-XP value; `free` is
    0 or 1 (PREDATOR_FREE_DISCIPLINE_DOTS). The free dot may land on any allowed
    Discipline, so for free=1 we accept any single-dot removal that yields the
    spread shape — covering 2+1+1, 3+1, and 2+2 for the standard 2+1."""
    base = sorted((d for d in base_dots if d > 0), reverse=True)
    target = sorted((d for d in spread_shape if d > 0), reverse=True)
    if free <= 0:
        return base == target
    if sum(base) != sum(target) + free:
        return False
    for i in range(len(base)):
        reduced = sorted(
            (d for d in (base[:i] + [base[i] - 1] + base[i + 1:]) if d > 0),
            reverse=True)
        if reduced == target:
            return True
    return False


_DISC_LABEL_TO_KEY = {label: key for key, label in V5_DISCIPLINES}


# ── Retainer (Mortals Template) validation ──────────────────────────────────
_COUNT_WORDS = {1: "one", 2: "two", 3: "three", 4: "four", 5: "five",
                6: "six", 7: "seven", 8: "eight", 9: "nine", 10: "ten"}


def _level_counts(values) -> dict[int, int]:
    """Tally a sequence of dot values into {dot_level: count}."""
    out: dict[int, int] = {}
    for v in values:
        out[int(v)] = out.get(int(v), 0) + 1
    return out


def _describe_levels(levels: dict) -> str:
    """{3: 3, 2: 4, 1: 5} → 'three at 3, four at 2, five at 1'."""
    return ", ".join(
        f"{_COUNT_WORDS.get(int(n), n)} at {lvl}"
        for lvl, n in sorted(levels.items(), key=lambda kv: int(kv[0]), reverse=True)
    )


def _player_advantage_dots(sheet: dict, list_keys) -> int:
    """Sum player-added (no `src` tag) dots across the given sheet list keys."""
    total = 0
    for lk in list_keys:
        for it in (sheet.get(lk) or []):
            if isinstance(it, dict) and not it.get("src"):
                try:
                    total += int(it.get("dots") or it.get("level") or 0)
                except (TypeError, ValueError):
                    pass
    return total


def validate_retainer_template(
    sheet: dict, template: str, *, is_ghoul: bool = False,
) -> list[str]:
    """Validate a Retainer stat block against a V5 Mortals Template.

    The Attribute multiset and Skill multiset must match the template
    (Weak / Average / Gifted / Deadly) exactly, the Specialty count must meet
    the template's grant, Disciplines must be 0 (mortal) or exactly 1 dot
    (ghoul, from the domitor's clan), and Advantage / Flaw points must stay
    within the template's bounds. Returns human-readable errors ([] == valid).
    """
    tpl = MORTAL_TEMPLATES.get((template or "").lower())
    if not tpl:
        return [f"Unknown Retainer template '{template}'."]
    errors: list[str] = []

    # Attributes — the 9 values (sorted desc) must equal the template multiset.
    attrs = sorted((int(sheet.get(k, 0) or 0) for k in _ATTR_KEYS), reverse=True)
    if attrs != sorted(tpl["attributes"], reverse=True):
        errors.append(
            f"Attributes must be {_describe_levels(_level_counts(tpl['attributes']))} "
            f"for a {tpl['label']}."
        )

    # Skills — counts at each dot level must match the template.
    have = _level_counts(v for v in (int(sheet.get(k, 0) or 0) for k in _SKILL_KEYS) if v > 0)
    want = {int(k): int(v) for k, v in tpl["skills"].items()}
    if have != want:
        errors.append(f"Skills must be {_describe_levels(want)} for a {tpl['label']}.")

    # Specialties — at least the template's granted count.
    spec_n = len([s for s in (sheet.get("specialties") or [])
                  if isinstance(s, dict) and s.get("name")])
    if spec_n < tpl["specialties"]:
        noun = "Specialty" if tpl["specialties"] == 1 else "Specialties"
        errors.append(f"A {tpl['label']} has {tpl['specialties']} {noun} (you have {spec_n}).")

    # Disciplines — mortal 0, ghoul exactly 1 dot.
    disc_total = sum(int(sheet.get(k, 0) or 0) for k in _disc_keys())
    if is_ghoul:
        if disc_total != 1:
            errors.append("A ghoul Retainer has exactly 1 Discipline dot "
                          "(from the domitor's clan).")
    elif disc_total > 0:
        errors.append("A mortal Retainer has no Disciplines — mark it a ghoul "
                      "to grant one dot.")

    # Advantage / Flaw point bounds.
    adv = _player_advantage_dots(sheet, ("merits", "advantages", "backgrounds"))
    if adv > tpl["advantage_points"]:
        errors.append(f"Advantages total {adv} points — a {tpl['label']} allows "
                      f"up to {tpl['advantage_points']}.")
    flaws = _player_advantage_dots(sheet, ("flaws",))
    if flaws > tpl["flaw_max"]:
        if tpl["flaw_max"] == 0:
            errors.append(f"A {tpl['label']} takes no Flaws (you have {flaws}).")
        else:
            errors.append(f"Flaws total {flaws} points — a {tpl['label']} allows "
                          f"up to {tpl['flaw_max']}.")

    return errors


def validate_mawla_kindred(sheet: dict, clan: str) -> list[str]:
    """Validate a Mawla (Kindred mentor) against the standard V5 spreads —
    Attributes 4/3/3/3/2/2/2/2/1, one of the three Skill distributions, in-clan
    Disciplines in the standard 2 + 1 shape, and the no-5-at-creation cap.
    Specialties / Advantages / Flaws are left to staff and play — a Mawla is a
    mentor NPC, not a full PC. Returns human-readable errors ([] == valid)."""
    errors: list[str] = []

    attrs = sorted((int(sheet.get(k, 0) or 0) for k in _ATTR_KEYS), reverse=True)
    if attrs != sorted(V5_ATTRIBUTE_SPREAD, reverse=True):
        errors.append("Attributes must use the V5 spread — one at 4, three at 3, "
                      "four at 2, one at 1.")

    skill_vals = sorted((v for v in (int(sheet.get(k, 0) or 0) for k in _SKILL_KEYS)
                         if v > 0), reverse=True)
    if skill_vals not in [_spread_shape(spr["levels"]) for spr in V5_SKILL_SPREADS.values()]:
        errors.append("Skills must match one of the three distributions — "
                      "Jack-of-all-Trades, Balanced, or Specialist.")

    inclan = CLAN_DISCIPLINES.get(clan)
    if inclan is not None:
        disc_labels = dict(V5_DISCIPLINES)
        for k in _disc_keys():
            if int(sheet.get(k, 0) or 0) > 0 and k not in set(inclan):
                errors.append(f"{disc_labels.get(k, k)} isn't in-clan for "
                              f"{clan or 'this clan'} — a Mawla's Disciplines must be in-clan.")
    base_disc = [int(sheet.get(k, 0) or 0) for k in _disc_keys()]
    if not _disc_alloc_ok(base_disc,
                          _spread_shape(V5_DISCIPLINE_SPREADS["standard"]["levels"]), 0):
        errors.append("Disciplines must follow the standard 2 + 1 spread — "
                      "two in one in-clan Discipline, one in another.")

    if any(int(sheet.get(k, 0) or 0) >= 5
           for k in (_ATTR_KEYS + _SKILL_KEYS + _disc_keys())):
        errors.append("Nothing can be raised to 5 at creation.")

    return errors


def validate_chargen_raw(
    sheet: dict, *, character_type: str = "kindred",
    clan: str = "", predator_type: str | None = None,
    advantage_pool: int | None = None, flaw_cap: int | None = None,
    flaw_min: int = 2, character_tier: str = "", strict_occult: bool = False,
) -> list[str]:
    """Validate a chargen sheet against V5 "rules as written" priority spreads.

    Checks the BASE allocation (before starting-XP): attributes must be the
    4/3/3/3/2/2/2/2/1 spread, and skills must match one of the three
    distributions (Jack-of-all-Trades / Balanced / Specialist). Returns a list
    of human-readable errors (empty == valid). Standard ruleset only — callers
    skip this when the chronicle runs homebrew budgets.
    """
    errors: list[str] = []

    # A thin-blood is identified either by clan or by the Thin-Blood tier — the
    # wizard accepts both, so honour both here (the discipline-spread exemption
    # and the 1:1 thin-blood Merit funding both key off this).
    _is_thinblood = (
        (clan or "").strip().lower() in ("thin-blood", "thinblood")
        or (character_tier or "").strip().lower() == "thinblood"
    )

    # Attributes — the multiset of base values must equal the V5 spread.
    attr_base = sorted((base_trait_value(sheet, k) for k in _ATTR_KEYS), reverse=True)
    if attr_base != sorted(V5_ATTRIBUTE_SPREAD, reverse=True):
        errors.append(
            "Attributes must use the V5 spread — one at 4, three at 3, four at 2, "
            f"one at 1 (before starting XP). Your base spread is {attr_base}."
        )

    # Skills — base allocation must match one of the three distributions exactly.
    skill_base = sorted(
        (v for v in (base_trait_value(sheet, k) for k in _SKILL_KEYS) if v > 0),
        reverse=True,
    )
    shapes = {slug: _spread_shape(spr["levels"]) for slug, spr in V5_SKILL_SPREADS.items()}
    chosen = (sheet.get("skill_spread") or "").strip().lower()
    if chosen in shapes:
        if skill_base != shapes[chosen]:
            spr = V5_SKILL_SPREADS[chosen]
            errors.append(
                f"Skills don't match the chosen {spr['label']} distribution "
                f"(before starting XP). {spr['blurb']}"
            )
    elif skill_base not in shapes.values():
        errors.append(
            "Skills must match one of the three distributions — Jack-of-all-Trades, "
            "Balanced, or Specialist (before starting XP)."
        )

    # Specialties — V5 grants one free Skill specialty plus one more for each
    # dotted Academics / Craft / Performance / Science. The player must assign at
    # least that many; predator-granted specialties carry `src` and don't count
    # toward the free allotment.
    free_specialties = 1 + sum(
        1 for k in ("skill_academics", "skill_science", "skill_craft", "skill_performance")
        if int(sheet.get(k, 0) or 0) > 0
    )
    player_specialties = [
        s for s in (sheet.get("specialties") or [])
        if isinstance(s, dict) and not s.get("src")
    ]
    if len(player_specialties) < free_specialties:
        errors.append(
            f"Assign your {free_specialties} free Skill "
            f"{'specialty' if free_specialties == 1 else 'specialties'} — one free, plus "
            "one for each dotted Academics, Craft, Performance, or Science "
            f"(you have {len(player_specialties)})."
        )

    # No trait may reach 5 at creation — Attributes, Skills, and Disciplines cap
    # at 4 dots (a 5th dot comes later, through play).
    if any(int(sheet.get(k, 0) or 0) >= 5
           for k in (_ATTR_KEYS + _SKILL_KEYS + _disc_keys())):
        errors.append(
            "Nothing can be raised to 5 at creation — Attributes, Skills, and "
            "Disciplines cap at 4 dots."
        )

    # Disciplines (Kindred) — base (pre-XP) dots must sit in in-clan Disciplines.
    # A predator type may grant one out-of-clan exception. Caitiff (no in-clan
    # list) and thin-bloods are exempt here; out-of-clan dots bought with starting
    # XP are fine (they're not part of the base allocation).
    if character_type == "kindred":
        inclan = effective_clan_disciplines(clan, trait_names(sheet))
        if inclan is not None:
            allowed = set(inclan) | _predator_disc_options(predator_type, clan, trait_names(sheet), strict_occult)
            disc_labels = dict(V5_DISCIPLINES)
            for k in _disc_keys():
                if base_trait_value(sheet, k) > 0 and k not in allowed:
                    errors.append(
                        f"{disc_labels.get(k, k)} isn't in-clan for "
                        f"{clan or 'your clan'} — base Discipline dots must be in-clan "
                        "(a predator type may grant one exception); out-of-clan "
                        "Disciplines can be bought with XP."
                    )

        # Discipline COUNT / shape — base (pre-XP) dots must match the spread
        # (2+1 standard, or the chosen Ancilla spread) PLUS the predator's free
        # dot. Thin-bloods use Alchemy instead of Disciplines, so they're exempt.
        if not _is_thinblood:
            _spread_slug = (sheet.get("discipline_spread") or "standard").strip().lower()
            _spread = V5_DISCIPLINE_SPREADS.get(_spread_slug) or V5_DISCIPLINE_SPREADS["standard"]
            _free = PREDATOR_FREE_DISCIPLINE_DOTS if predator_type else 0
            _base_disc = [base_trait_value(sheet, k) for k in _disc_keys()]
            if not _disc_alloc_ok(_base_disc, _spread_shape(_spread["levels"]), _free):
                errors.append(
                    f"Disciplines must follow the {_spread['label']} spread"
                    + (" plus your predator's free dot" if _free else "")
                    + f" — {_spread['total'] + _free} base dots before starting XP. "
                    + (_spread["blurb"].replace("in-clan ", "").replace("in-clan", "")
                       if (clan or "").lower() == "caitiff" else _spread["blurb"])
                )
        else:
            # Thin-bloods: exactly 1 base dot of Thin-Blood Alchemy and no other
            # Discipline, except one dot per Discipline Affinity Merit.
            _alch = base_trait_value(sheet, "disc_thin_blood_alchemy")
            # The Thin-blood Alchemist Merit grants one more dot (and a formula).
            _alch_want = 1 + (1 if "thin-blood alchemist" in trait_names(sheet) else 0)
            if _alch != _alch_want:
                errors.append(f"Thin-bloods start with {_alch_want} dot{'s' if _alch_want > 1 else ''} of Thin-Blood Alchemy"
                              f"{' (1, plus 1 from Thin-blood Alchemist)' if _alch_want > 1 else ''} (you have {_alch}).")
            _others = {k: base_trait_value(sheet, k) for k in _disc_keys() if k != "disc_thin_blood_alchemy"}
            _others = {k: n for k, n in _others.items() if n > 0}
            _aff = sum(1 for n in trait_names(sheet) if n == "discipline affinity") + (1 if predator_type else 0)
            _aff_merits = sum(1 for n in trait_names(sheet) if n == "discipline affinity")
            if sum(_others.values()) < _aff_merits:
                errors.append("Discipline Affinity: choose the Discipline it applies to (one dot).")
            if sum(_others.values()) > _aff or any(n > 1 for n in _others.values()):
                errors.append("Thin-bloods have no Disciplines besides Alchemy at creation — each "
                              "Discipline Affinity Merit (and your predator type) grants one dot in one other Discipline.")

    # Ghouls (V5): at most 1 Discipline dot at creation, in a single Discipline
    # drawn from the regnant's clan (staff verify which). More comes later via
    # XP or at staff discretion.
    elif character_type == "ghoul":
        _ghoul_disc_dots = sum(base_trait_value(sheet, k) for k in _disc_keys())
        if _ghoul_disc_dots > 1:
            errors.append(
                "A Ghoul starts with at most 1 Discipline dot at creation, in a "
                "single Discipline drawn from the regnant's clan. Buy more later "
                "with XP or at staff discretion."
            )

    # Advantages — player-added (no `src`) Merits + Backgrounds + Advantages must
    # fit the pool; Flaws must hit the minimum and not exceed the cap. Auto-granted
    # entries (clan bane, predator grants) carry a `src` tag and don't count.
    if advantage_pool is not None:
        def _player_dots(list_key: str) -> int:
            total = 0
            for it in (sheet.get(list_key) or []):
                if not isinstance(it, dict):
                    continue
                # Extra "narrative" flaws a player tacks on in the Advance step
                # are marked bonus and don't count toward the creation cap.
                if it.get("bonus"):
                    continue
                # Thin-blood-specific merits/flaws are a separate balanced set,
                # free of the normal pool / cap — exclude them here.
                if str(it.get("name", "")).strip().lower() in _TB_RESTRICTED_NAMES:
                    continue
                try:
                    dots = int(it.get("dots", 0) or 0)
                except (TypeError, ValueError):
                    continue
                if not it.get("src"):
                    # +1 dots a loresheet adds on top of the player's own (Temple of Boom 4) are free.
                    dots = max(0, dots - len(it.get("boosts") or []))
                if it.get("src"):
                    # Granted dots are free, EXCEPT the portion a creation-dot
                    # upgrade (Beautiful → Stunning) added above the granted base
                    # recorded in granted_dots.
                    try:
                        free = int(it.get("granted_dots"))
                    except (TypeError, ValueError):
                        continue   # fully granted → no pool cost
                    dots = max(0, dots - free)
                    if dots <= 0:
                        continue
                total += dots
            return total

        # Loresheets count the same as Merits/Backgrounds — they draw the same
        # Advantages pool. Each picked entry costs its own level (non-cumulative),
        # so a loresheet's cost is the sum of its selected `levels`.
        def _loresheet_dots() -> int:
            total = 0
            for it in (sheet.get("loresheets") or []):
                if not (isinstance(it, dict) and not it.get("src")):
                    continue
                for lv in (it.get("levels") or []):
                    try:
                        total += int(lv)
                    except (TypeError, ValueError):
                        pass
            return total

        adv = (_player_dots("merits") + _player_dots("backgrounds")
               + _player_dots("advantages") + _loresheet_dots())
        if adv > advantage_pool:
            errors.append(
                f"Advantages (Merits + Backgrounds + Loresheets) total {adv} dots — "
                f"the limit is {advantage_pool} at creation."
            )
        flaw_dots = _player_dots("flaws")
        if flaw_dots < flaw_min:
            errors.append(
                f"Take at least {flaw_min} dots of Flaws at creation "
                f"(you have {flaw_dots})."
            )
        if flaw_cap is not None and flaw_dots > flaw_cap:
            errors.append(
                f"Flaws total {flaw_dots} dots — the limit is {flaw_cap} at creation."
            )

        # Thin-bloods take 1–3 Thin-Blood Merits and the SAME number of Thin-Blood
        # Flaws (Core pp.134, 182; Players Guide p.134). They have no dot value.
        if _is_thinblood:
            def _tb_count(list_key: str) -> int:
                return sum(
                    1 for it in (sheet.get(list_key) or [])
                    if isinstance(it, dict)
                    and str(it.get("name", "")).strip().lower() in _TB_RESTRICTED_NAMES
                )
            tb_m, tb_f = _tb_count("merits"), _tb_count("flaws")
            if not 1 <= tb_m <= 3:
                errors.append(f"Thin-bloods take between one and three Thin-Blood Merits (you have {tb_m}).")
            if tb_m != tb_f:
                errors.append(
                    f"Thin-Blood Merits ({tb_m}) and Thin-Blood Flaws ({tb_f}) must be equal — "
                    "each Flaw balances a Merit."
                )

    return errors


# ── Merit rules, power prerequisites, in-clan swaps ─────────────────────────
# Enforced on the server at submission so the checks hold even if the wizard's
# browser-side gating is bypassed. Wizard JS mirrors these for live feedback.

def trait_names(sheet: dict) -> list[str]:
    """Lower-cased names of every merit/background/advantage/flaw on a sheet."""
    out: list[str] = []
    for key in ("merits", "backgrounds", "advantages", "flaws"):
        for it in sheet.get(key) or []:
            if isinstance(it, dict) and it.get("name"):
                out.append(str(it["name"]).strip().lower())
    return out


def _merit_flaw_by_name() -> dict[str, dict]:
    return {m["name"].lower(): m for m in MERIT_CATALOG + FLAW_CATALOG}


def effective_clan_disciplines(clan: str, names: list[str] | None = None,
                               access: list[dict] | None = None) -> list[str] | None:
    """In-clan Disciplines for a clan, after any merit that swaps one (Protean
    Sorcerer / Oblivion's Corruption replace Protean) and any loresheet dot that
    makes a Discipline in-clan. None for clanless."""
    base = CLAN_DISCIPLINES.get(clan)
    if base is None:
        return None
    discs = list(base)
    idx = _merit_flaw_by_name()
    for n in names or []:
        swap = (idx.get(n) or {}).get("clan_discipline_swap")
        if swap and swap["remove"] in discs and swap["add"] not in discs:
            discs[discs.index(swap["remove"])] = swap["add"]
    for a in access or []:
        if a.get("in_clan") and a.get("discipline") and a["discipline"] not in discs:
            discs.append(a["discipline"])
    return discs


def low_clan_disciplines(clan: str, low_clans: list[str]) -> list[str]:
    """Disciplines Trade Among Equals may name: those of any Low Clan, minus the
    character's own in-clan ones, in book order."""
    own = set(CLAN_DISCIPLINES.get(clan) or [])
    out: list[str] = []
    for c in low_clans:
        for d in CLAN_DISCIPLINES.get(c, []):
            if d not in own and d not in out:
                out.append(d)
    return out


def loresheet_access(sheet: dict, clan: str = "", low_clans: list[str] | None = None) -> list[dict]:
    """Discipline access granted by the loresheet dots a sheet has selected.

    Each entry: {gkey, discipline, options, in_clan, teacher_free}. `discipline`
    is the single fixed Discipline, or the player's pick (sheet
    `discipline_access_picks[gkey]`) when the dot offers a choice — None until
    chosen or when the pick isn't one of the options."""
    picks = sheet.get("discipline_access_picks") or {}
    out: list[dict] = []
    for ls in sheet.get("loresheets") or []:
        cat = _LORESHEET_BY_ID.get(str((ls or {}).get("id", "")))
        if not cat:
            continue
        for lv in ls.get("levels") or []:
            d = next((x for x in cat.get("dots", []) if int(x["dot"]) == int(lv)), None)
            for g in (d or {}).get("grants") or []:
                if not isinstance(g, dict) or g.get("kind") != "discipline_access":
                    continue
                gkey = f"ls:{cat['id']}:{int(lv)}"
                opts = g.get("options")
                if opts == "low_clan":
                    opts = low_clan_disciplines(clan, low_clans if low_clans is not None else [])
                opts = list(opts or [])
                pick = picks.get(gkey) if isinstance(picks, dict) else None
                disc = opts[0] if len(opts) == 1 else (pick if pick in opts else None)
                out.append({"gkey": gkey, "discipline": disc, "options": opts,
                            "in_clan": bool(g.get("in_clan")),
                            "teacher_free": bool(g.get("teacher_free")),
                            "name": f"{cat['name']} {int(lv)}"})
    return out


def _mawla_dots(sheet: dict) -> int:
    n = 0
    for key in ("backgrounds", "merits", "advantages"):
        for it in sheet.get(key) or []:
            if isinstance(it, dict) and str(it.get("name", "")).strip().lower() == "mawla":
                try:
                    n += int(it.get("dots", 0) or 0)
                except (TypeError, ValueError):
                    pass
    return n


def validate_discipline_access(sheet: dict, clan: str, low_clans: list[str]) -> list[str]:
    """Loresheet Discipline picks, the High/Low Clan loresheets, and the Mawla rule.

    A Kindred who has dots in a Discipline outside their clan needs a teacher —
    the Mawla background — unless it's the predator type's free Discipline or a
    loresheet dot waives the teacher. Caitiff and thin-bloods are exempt (they
    have no clan Disciplines to be outside of)."""
    import re as _re
    errors: list[str] = []
    slug = (clan or "").lower()
    clanless = slug in ("caitiff", "thin-blood", "")
    for ls in sheet.get("loresheets") or []:
        lid = str((ls or {}).get("id", ""))
        if lid == "low-clan" and (clanless or slug not in low_clans):
            errors.append("The Low Clan loresheet is only for Low Clan Kindred in this domain.")
        if lid == "high-clan" and (clanless or slug in low_clans):
            errors.append("The High Clan loresheet is only for High Clan Kindred in this domain.")
    access = loresheet_access(sheet, slug, low_clans)
    for a in access:
        if len(a["options"]) > 1 and a["discipline"] is None:
            errors.append(f"{a['name']}: choose which Discipline it applies to.")
        if a["options"] == [] and a["discipline"] is None:
            errors.append(f"{a['name']} has no Discipline you can choose.")
    if clanless:
        return errors
    base = set(CLAN_DISCIPLINES.get(slug) or [])
    inclan = set(effective_clan_disciplines(slug, trait_names(sheet)) or [])
    free = {a["discipline"] for a in access if a["discipline"] and a["teacher_free"]}
    pc = sheet.get("predator_choices") or {}
    free |= {v for k, v in pc.items() if _re.fullmatch(r"d\d+", str(k)) and str(v).startswith("disc_")} \
        if isinstance(pc, dict) else set()
    # An access Discipline that is in-clan but needs a teacher (Trade Among Equals).
    needs_teacher_inclan = {a["discipline"] for a in access
                            if a["discipline"] and a["in_clan"] and not a["teacher_free"]}
    has_mawla = _mawla_dots(sheet) > 0
    for key, _label in V5_DISCIPLINES:
        if key == "disc_thin_blood_alchemy" or int(sheet.get(key) or 0) <= 0:
            continue
        outside = key not in inclan
        if (outside or key in needs_teacher_inclan) and key not in free and not has_mawla:
            errors.append(f"{dict(V5_DISCIPLINES)[key]} is outside your clan's Disciplines — "
                          "take the Mawla background (who taught you) first.")
    return errors


def validate_merit_rules(sheet: dict, clan: str) -> list[str]:
    """Clan-restricted merits, type-restricted merits/flaws (Thin-blood, Caitiff, Ghoul)
    and mutually-exclusive pairs. Entries granted by a predator type or loresheet are exempt
    from the type check."""
    errors: list[str] = []
    idx = _merit_flaw_by_name()
    taken = trait_names(sheet)
    clan = (clan or "").lower()
    for n in sorted(set(taken)):
        m = idx.get(n)
        if not m:
            continue
        allowed = m.get("clan_restriction")
        if allowed and clan not in allowed:
            errors.append(f"{m['name']} is only available to "
                          + ", ".join(a.title() for a in allowed) + ".")
        if clan in [x.lower() for x in m.get("clan_exclude") or []]:
            errors.append(f"{m['name']} isn't available to {clan.replace('-', ' ').title()}.")
        for it in [i for key in ("merits", "backgrounds", "advantages", "flaws") for i in sheet.get(key) or []
                   if isinstance(i, dict) and not i.get("src") and str(i.get("name", "")).strip().lower() == n]:
            dots = str(int(it.get("dots", 0) or 0))
            if clan in [x.lower() for x in (m.get("dot_clan_exclude") or {}).get(dots, [])]:
                errors.append(f"{m['name']} at {dots} dots isn't available to {clan.replace('-', ' ').title()}.")
            lim = (m.get("dot_clan_limits") or {}).get(dots)
            if lim and clan not in [clan_slug(x) for x in lim] and m["name"] != "Mystic of the Void":
                errors.append(f"{m['name']} at {dots} dots is only for " + " / ".join(lim) + ".")
        for ex in m.get("excludes") or []:
            if ex.lower() in taken and n < ex.lower():   # report each pair once
                errors.append(f"{m['name']} can't be combined with {ex}.")
    # Thin-blood Clan Curse: one clan's Bane (severity 1). Brujah / Gangrel only with Bestial Temper, Tremere only
    # with Catenating Blood (Core p.182).
    for it in sheet.get("flaws") or []:
        _nm = str(it.get("name", "")).strip().lower() if isinstance(it, dict) else ""
        if _nm == "clan curse (caitiff)" and not it.get("src"):     # Players Guide p.127: sire's clan Bane at half severity
            if clan_slug(it.get("detail") or "") not in V5_CLAN_INFO or clan_slug(it.get("detail") or "") in ("caitiff", "thin-blood"):
                errors.append("Clan Curse (Caitiff): pick your sire's clan.")
        elif _nm == "clan curse" and not it.get("src"):
            pick = clan_slug(it.get("detail") or "")
            if pick not in V5_CLAN_INFO or pick in ("caitiff", "thin-blood"):
                errors.append("Clan Curse: pick which clan's Bane you suffer.")
            elif pick in ("brujah", "gangrel") and "bestial temper" not in taken:
                errors.append(f"Clan Curse: the {pick.title()} Bane needs the Bestial Temper Flaw.")
            elif pick == "tremere" and "catenating blood" not in taken:
                errors.append("Clan Curse: the Tremere Bane needs the Catenating Blood Merit.")
    type_ok = {"thinblood": clan == "thin-blood", "caitiff": clan == "caitiff", "ghoul": False}
    type_name = {"thinblood": "Thin-blood", "caitiff": "Caitiff", "ghoul": "ghoul"}
    seen: set = set()
    for key in ("merits", "backgrounds", "advantages", "flaws"):
        for it in sheet.get(key) or []:
            if not isinstance(it, dict) or it.get("src"):
                continue
            m = idx.get(str(it.get("name", "")).strip().lower())
            r = m.get("restriction") if m else None
            if r in type_ok and not type_ok[r] and m["name"] not in seen:
                seen.add(m["name"])
                errors.append(f"{m['name']} is only for {type_name[r]} characters.")
    return errors


def cult_ok(entry: dict | None, cult: str) -> bool:
    """Cult/religion merits and flaws: open to members of the named cult, or to
    any cult member when the entry says 'any'."""
    need = (entry or {}).get("cult")
    if not need:
        return True
    cult = (cult or "").strip()
    return bool(cult) and ("any" in need or cult in need)


def validate_cult_traits(sheet: dict) -> list[str]:
    errors: list[str] = []
    idx = _merit_flaw_by_name()
    cult = str(sheet.get("cult") or "")
    seen: set = set()
    for key in ("merits", "backgrounds", "advantages", "flaws"):
        for it in sheet.get(key) or []:
            if not isinstance(it, dict) or it.get("src"):
                continue
            m = idx.get(str(it.get("name", "")).strip().lower())
            if m and not cult_ok(m, cult) and m["name"] not in seen:
                seen.add(m["name"])
                need = [c for c in m["cult"] if c != "any"]
                errors.append(f"{m['name']} needs you to belong to " + (" / ".join(need) if need else "a cult or religion")
                              + " — pick your cult on the identity step.")
    return errors


def _power_index() -> dict[tuple[str, str], dict]:
    return {(d, p["name"].lower()): p for d, ps in DISCIPLINE_POWERS.items() for p in ps}


def validate_powers(sheet: dict) -> list[str]:
    """V5 power rules (Core p.244): every Discipline dot gives ONE power from that
    level or below — so a Discipline has at most as many powers as dots, and
    sorted by level the n-th power can be no higher than level n (two dots may
    hold L1+L1 or L1+L2, never L2+L2). Amalgam powers need their other
    Discipline, and some powers name a prerequisite power. Ingrained Discipline
    powers sit outside the dot count (see validate_ingrained)."""
    errors: list[str] = []
    all_powers = [p for p in sheet.get("powers") or [] if isinstance(p, dict)]
    index = _power_index()
    labels = dict(V5_DISCIPLINES)
    have_names = {str(p.get("name", "")).lower() for p in all_powers}

    def _level(p):
        cat = index.get((p.get("discipline"), str(p.get("name", "")).lower()))
        return int(cat["level"] if cat else p.get("level", 1) or 1)

    by_disc: dict[str, list[dict]] = {}
    for p in all_powers:
        if not p.get("ingrained"):
            by_disc.setdefault(p.get("discipline"), []).append(p)
    for disc, plist in by_disc.items():
        if disc == "disc_thin_blood_alchemy":
            continue   # Alchemy grants formulae, not one power per dot
        dots = int(sheet.get(disc, 0) or 0)
        label = labels.get(disc, disc)
        if len(plist) > dots:
            errors.append(f"{label}: {len(plist)} powers but only {dots} dot{'s' if dots != 1 else ''} — "
                          "each dot gives one power.")
            continue
        for i, lv in enumerate(sorted(_level(p) for p in plist), start=1):
            if lv > i:
                errors.append(f"{label}: a level-{lv} power needs a dot of that level — each dot "
                              "gives one power of its level or lower (L1+L2 is fine, L2+L2 isn't).")
                break
    for p in all_powers:
        disc, name = p.get("discipline"), str(p.get("name", ""))
        cat = index.get((disc, name.lower()))
        for a in (cat or {}).get("amalgam") or []:
            if int(sheet.get(a["discipline"], 0) or 0) < a["level"]:
                errors.append(f"{name}: amalgam — needs {labels.get(a['discipline'], a['discipline'])} {a['level']}.")
        for req in (cat or {}).get("prerequisite_powers") or []:
            if req.lower() not in have_names:
                errors.append(f"{name}: requires the {req} power.")
    return errors


def power_slots_open(sheet: dict) -> list[tuple[str, int]]:
    """Disciplines with dots that have no power chosen yet: [(label, n)]."""
    labels = dict(V5_DISCIPLINES)
    counts: dict[str, int] = {}
    for p in sheet.get("powers") or []:
        if isinstance(p, dict) and not p.get("ingrained"):
            counts[p.get("discipline")] = counts.get(p.get("discipline"), 0) + 1
    out = []
    for key, label in labels.items():
        if key == "disc_thin_blood_alchemy":
            continue
        gap = int(sheet.get(key, 0) or 0) - counts.get(key, 0)
        if gap > 0:
            out.append((label, gap))
    return out


MARCONIUS_ID = "descendant-of-marconius"
_FOLKLORIC = ("folkloric bane", "folkloric block")
# Blood Sorcery ward / warding-circle rituals — Marconius (dot 1) can learn these as Oblivion ceremonies.
WARD_RITUALS: dict[str, dict] = {r["name"].lower(): r for r in RITUAL_CATALOG
                                 if re.search(r"\bward", r["name"], re.I)}


def marconius_levels(sheet: dict) -> set[int]:
    out: set[int] = set()
    for ls in sheet.get("loresheets") or []:
        if isinstance(ls, dict) and not ls.get("src") and ls.get("id") == MARCONIUS_ID:
            out |= {int(x) for x in ls.get("levels") or [] if str(x).isdigit()}
    return out


def _ceremony_prereq_message(sheet: dict, c: dict | None) -> str | None:
    """Why this catalogue ceremony's prerequisite power is missing, or None when it's met.
    Mystic of the Void powers count as known; names we can't find in the power catalogue are ignored."""
    if not c:
        return None
    known = {p["name"].lower() for ps in DISCIPLINE_POWERS.values() for p in ps}
    have = {str(p.get("name", "")).lower() for p in sheet.get("powers") or [] if isinstance(p, dict)}
    have |= {str(n).lower() for n in sheet.get("mystic_powers") or []}   # Mystic of the Void
    reqs = [r for r in c.get("prerequisite_powers") or [] if r.lower() in known]
    if not reqs:
        return None
    # prerequisite_mode: "any" (default; the books print "X or Y") or "all".
    if (c.get("prerequisite_mode") or "any") == "all":
        missing = [r for r in reqs if r.lower() not in have]
        return f"{c['name']} needs the " + " and ".join(missing) + " power." if missing else None
    if not any(r.lower() in have for r in reqs):
        return f"{c['name']} needs the " + " or ".join(reqs) + " power."
    return None


def validate_ritual_prereqs(sheet: dict) -> list[str]:
    """Ceremonies list the Oblivion power(s) they build on. Having any one of
    them satisfies it (Misfortune's Hand reads "X or Y"). Descendant of Marconius
    (dot 2) lifts the requirement at the price of a Flaw per ceremony — see
    validate_marconius."""
    if 2 in marconius_levels(sheet):
        return []
    cat = {c["name"].lower(): c for c in CEREMONY_CATALOG}
    errors = []
    for it in sheet.get("ceremonies") or []:
        msg = _ceremony_prereq_message(sheet, cat.get(str((it or {}).get("name", "")).lower()))
        if msg:
            errors.append(msg)
    return errors


def validate_marconius(sheet: dict) -> list[str]:
    """Descendant of Marconius (Courts of the Damned p.219).
    Dot 1: Blood Sorcery ward / warding-circle rituals can be learned as Oblivion ceremonies with no
    prerequisite; the first one needs a Folkloric Bane or Block Flaw.
    Dot 2: ceremonies can be learned without their prerequisite power, each needing its own Folkloric
    Bane or Block Flaw (not needed when the prerequisite is met, e.g. through Mystic of the Void)."""
    errors: list[str] = []
    lv = marconius_levels(sheet)
    cat = {c["name"].lower(): c for c in CEREMONY_CATALOG}
    cers = [i for i in sheet.get("ceremonies") or [] if isinstance(i, dict) and i.get("name")]
    wards = [i for i in cers if str(i["name"]).lower() in WARD_RITUALS and str(i["name"]).lower() not in cat]
    if wards and 1 not in lv:
        for w in wards:
            errors.append(f"{w['name']} is a Blood Sorcery ward — only Descendant of Marconius (entry 1) "
                          "lets you learn it as an Oblivion ceremony.")
    flaws = [f for f in sheet.get("flaws") or []
             if isinstance(f, dict) and str(f.get("gkey", "")).startswith(f"ls:{MARCONIUS_ID}:")]
    by_dot = {1: [f for f in flaws if str(f["gkey"]).endswith(":1")],
              2: [f for f in flaws if str(f["gkey"]).endswith(":2")]}
    if 1 in lv and wards and len(by_dot[1]) != 1:
        errors.append("Descendant of Marconius (1): your first Warding Ceremony needs one Folkloric Bane or Block Flaw.")
    if 2 in lv:
        for c in cers:
            nm = str(c["name"]).lower()
            if nm in wards_names(wards) and 1 in lv:
                continue                      # dot 1 already waives a ward's prerequisite
            if _ceremony_prereq_message(sheet, cat.get(nm)):
                if not any(str(f.get("ceremony", "")).lower() == nm for f in by_dot[2]):
                    errors.append(f"Descendant of Marconius (2): {c['name']} needs a Folkloric Bane or Block Flaw "
                                  "because you lack its prerequisite power.")
    for f in flaws:
        if str(f.get("name", "")).lower() not in _FOLKLORIC:
            errors.append("Descendant of Marconius: the Flaw must be Folkloric Bane or Folkloric Block.")
        elif not str(f.get("detail", "")).strip():
            errors.append(f"Descendant of Marconius: say which {f['name']} you take.")
    return errors


def wards_names(wards: list[dict]) -> set[str]:
    return {str(w["name"]).lower() for w in wards}


def validate_loresheet_specialties(sheet: dict) -> list[str]:
    """Specialties a loresheet dot grants (free; they don't use the normal allowance).
    Each grant is `count` picks of the skills/names it allows; the sheet stores them
    as specialties tagged src='loresheet' with gkey 'ls:<id>:<dot>' and sid '<grant>.<n>'.
    Grants marked `or_dot` give the Skill's first dot instead when the player lacks the Skill:
    those picks sit in sheet['lore_dots'] ({skill, gkey, sid}) and need no specialty name."""
    errors: list[str] = []
    have = [s for s in sheet.get("specialties") or []
            if isinstance(s, dict) and s.get("src") == "loresheet"]
    dots = [s for s in sheet.get("lore_dots") or [] if isinstance(s, dict)]
    for ls in sheet.get("loresheets") or []:
        if not isinstance(ls, dict) or ls.get("src"):
            continue                       # XP-bought entries don't apply creation grants
        cat = _LORESHEET_BY_ID.get(str(ls.get("id", "")))
        for lv in ls.get("levels") or [] if cat else []:
            d = next((x for x in cat.get("dots", []) if int(x["dot"]) == int(lv)), None)
            gkey = f"ls:{cat['id']}:{int(lv)}"
            grants = [g for g in (d or {}).get("grants") or []
                      if isinstance(g, dict) and g.get("kind") == "specialty"]
            for gi, g in enumerate(grants):
                pre = f"{gi}."
                mine = [s for s in have if s.get("gkey") == gkey and str(s.get("sid", "")).startswith(pre)]
                mydots = [s for s in dots if s.get("gkey") == gkey and str(s.get("sid", "")).startswith(pre)] if g.get("or_dot") else []
                label = f"{cat['name']} ({int(lv)})"
                if len(mine) + len(mydots) != int(g.get("count", 1)):
                    errors.append(f"{label}: choose the {g.get('count', 1)} specialt"
                                  f"{'y' if g.get('count', 1) == 1 else 'ies'} it grants.")
                    continue
                seen = set()
                for sp in mydots:
                    skill = sp.get("skill")
                    if skill not in (g.get("skills") or []):
                        errors.append(f"{label}: {skill} isn't one of the allowed Skills.")
                    elif base_trait_value(sheet, skill) != 0:
                        errors.append(f"{label}: the free first dot in {skill.replace('skill_', '').replace('_', ' ').title()} "
                                      "only applies if you have no other dots in it — keep it at one dot or take a specialty.")
                    if (skill, "") in seen:
                        errors.append(f"{label}: pick different Skills.")
                    seen.add((skill, ""))
                for sp in mine:
                    skill, name = sp.get("skill"), str(sp.get("name", "")).strip()
                    if g.get("options"):
                        ok = any(o["skill"] == skill and o["name"].lower() == name.lower() for o in g["options"])
                    else:
                        ok = skill in (g.get("skills") or []) and bool(name)
                        if ok and g.get("name"):
                            ok = name.lower() == g["name"].lower()
                        if ok and g.get("names"):
                            ok = name.lower() in [n.lower() for n in g["names"]]
                    if not ok:
                        errors.append(f"{label}: {name or 'a blank specialty'} isn't one of the allowed choices.")
                    elif g.get("or_dot") and base_trait_value(sheet, skill) < 1:
                        errors.append(f"{label}: you have no dots in "
                                      f"{skill.replace('skill_', '').replace('_', ' ').title()} — take its free first dot instead of a specialty.")
                    if (skill, name.lower()) in seen:
                        errors.append(f"{label}: pick different specialties.")
                    seen.add((skill, name.lower()))
    return errors


def validate_details(sheet: dict) -> list[str]:
    """Merits, backgrounds and flaws that name a person, group or thing must say which
    (Contacts: who, Enemy: whom...). Granted entries (predator type, loresheet) are exempt."""
    errors: list[str] = []
    idx = _merit_flaw_by_name()
    for key in ("merits", "backgrounds", "advantages", "flaws"):
        for it in sheet.get(key) or []:
            if not isinstance(it, dict) or it.get("src"):
                continue
            nm = str(it.get("name", "")).strip().lower()
            m = idx.get(nm)
            if ((m and m.get("needs_detail")) or nm == "allies") and not str(it.get("detail", "")).strip():
                errors.append(f"{(m or {}).get('name') or it.get('name')}: say which (who, what or where) in the box beside it.")
    return errors


def validate_creation_max(sheet: dict, cap: int, disc_cap: int | None = None) -> list[str]:
    """Nothing above `cap` dots at creation (staff setting; default 4). Flaws excluded."""
    errors: list[str] = []
    for k, v in sheet.items():
        if not k.startswith(("attr_", "skill_", "disc_")) or not isinstance(v, (int, float)):
            continue
        limit = (disc_cap if disc_cap is not None else cap) if k.startswith("disc_") else cap
        if v > limit:
            errors.append(f"{k.split('_', 1)[1].replace('_', ' ').title()} can't be above {limit} at creation.")
    for key in ("merits", "backgrounds", "advantages"):
        for it in sheet.get(key) or []:
            try:
                dots = int(it.get("dots", 0) or 0) if isinstance(it, dict) else 0
            except (TypeError, ValueError):
                dots = 0
            if isinstance(it, dict):
                dots -= len(it.get("boosts") or [])      # loresheet +1s sit above the creation limit
            if dots > cap:
                errors.append(f"{it.get('name', 'A trait')} can't be above {cap} dots at creation.")
    for ls in sheet.get("loresheets") or []:
        for lv in (ls.get("levels") or []) if isinstance(ls, dict) else []:
            if int(lv) > cap:
                errors.append(f"{ls.get('name', 'Loresheet')} entry {int(lv)} isn't available at creation (limit {cap}).")
    return errors


def validate_mystic(sheet: dict, clan: str) -> list[str]:
    """Mystic of the Void (Tattered Facade p.100): one Oblivion Power you don't know
    (level <= your Oblivion dots) counts as known for ceremony prerequisites.
    Hecata and Lasombra may take it at two dots for three Powers instead."""
    mv = next((m for key in ("merits", "advantages") for m in sheet.get(key) or []
               if isinstance(m, dict) and str(m.get("name", "")).strip().lower() == "mystic of the void"), None)
    picks = [str(n) for n in sheet.get("mystic_powers") or []]
    if not mv:
        return ["Mystic of the Void powers were chosen without the merit."] if picks else []
    errors: list[str] = []
    try:
        dots = int(mv.get("dots", 1) or 1)
    except (TypeError, ValueError):
        dots = 1
    if dots >= 2 and (clan or "").lower() not in ("hecata", "lasombra"):
        errors.append("Mystic of the Void at two dots is only for Hecata and Lasombra.")
        dots = 1
    oblivion = int(sheet.get("disc_oblivion") or 0)
    if oblivion < 1:
        return errors + ["Mystic of the Void needs at least one dot of Oblivion."]
    need = 3 if dots >= 2 else 1
    if len(picks) != need:
        errors.append(f"Mystic of the Void: choose {need} Oblivion Power{'s' if need > 1 else ''}.")
    known = {str(p.get("name", "")).lower() for p in sheet.get("powers") or [] if isinstance(p, dict)}
    cat = {p["name"].lower(): p for p in DISCIPLINE_POWERS.get("disc_oblivion", [])}
    if len({n.lower() for n in picks}) != len(picks):
        errors.append("Mystic of the Void: each Power can only be chosen once.")
    for n in picks:
        p = cat.get(n.lower())
        if not p:
            errors.append(f"Mystic of the Void: {n} isn't an Oblivion Power.")
        elif p["level"] > oblivion:
            errors.append(f"Mystic of the Void: {p['name']} is above your Oblivion rating.")
        elif n.lower() in known:
            errors.append(f"Mystic of the Void: you already know {p['name']}.")
    return errors


def free_ritual_grants(sheet: dict) -> int:
    """Extra free rituals granted by selected loresheet dots (Al-Ashrad 5, Milwaukee Chantry 3)."""
    n = 0
    for ls in sheet.get("loresheets") or []:
        cat = _LORESHEET_BY_ID.get(str((ls or {}).get("id", ""))) if isinstance(ls, dict) and not ls.get("src") else None
        for lv in (ls.get("levels") or []) if cat else []:
            d = next((x for x in cat.get("dots", []) if int(x["dot"]) == int(lv)), None)
            n += sum(int(g.get("count", 1)) for g in (d or {}).get("grants") or []
                     if isinstance(g, dict) and g.get("kind") == "free_ritual")
    return n


def validate_creation_rituals(sheet: dict) -> list[str]:
    """Blood Sorcery and Oblivion each come with one Level 1 ritual / ceremony at
    creation (Core p.246; Players Guide). Further ones are bought with XP."""
    errors: list[str] = []
    for disc, key, noun in (("disc_blood_sorcery", "rituals", "ritual"),
                            ("disc_oblivion", "ceremonies", "ceremony")):
        if int(sheet.get(disc) or 0) < 1:
            continue
        items = [i for i in sheet.get(key) or [] if isinstance(i, dict) and i.get("name")]
        paid = sum(1 for b in sheet.get("xp_buys") or []
                   if isinstance(b, dict) and b.get("cat") in (noun, key))
        if not any(int(i.get("level", 0) or 0) == 1 for i in items):
            errors.append(f"Pick your free Level 1 {noun} (it comes with the Discipline).")
        elif len(items) > 1 + paid + (free_ritual_grants(sheet) if key == "rituals" else 0):
            errors.append(f"You only get one free {noun} at creation — remove the extras or buy them with XP.")
    return errors


INGRAINED_RANK_CAP = 3   # "three ranks' worth of new powers" (Tattered Facade p.108)


def validate_ingrained(sheet: dict, clan: str, has_flaw: bool, discipline: str | None) -> list[str]:
    """Ingrained Discipline Flaw: one Discipline (three dots or more, normally a
    clan Discipline; Caitiff may pick any) opens three ranks' worth of extra
    powers — three level-1s, a level-3, or a level-2 plus a level-1. They are
    bought from the normal XP pool and don't change the Discipline rating."""
    errors: list[str] = []
    extra = [p for p in sheet.get("powers") or [] if isinstance(p, dict) and p.get("ingrained")]
    if not has_flaw:
        return ["Ingrained powers need the Ingrained Discipline Flaw."] if extra else []
    labels = dict(V5_DISCIPLINES)
    if not discipline:
        errors.append("Choose the Discipline for your Ingrained Discipline Flaw.")
        return errors
    if discipline not in labels:
        return ["Unknown Discipline for the Ingrained Discipline Flaw."]
    inclan = effective_clan_disciplines(clan, trait_names(sheet))
    if clan != "caitiff" and inclan is not None and discipline not in inclan:
        errors.append(f"{labels[discipline]} isn't a clan Discipline for {clan or 'your clan'} — "
                      "the Ingrained flaw is limited to those unless your Storyteller waives it.")
    if int(sheet.get(discipline, 0) or 0) < 3:
        errors.append(f"The Ingrained Discipline Flaw needs at least 3 dots in {labels[discipline]}.")
    for p in extra:
        if p.get("discipline") != discipline:
            errors.append(f"{p.get('name')}: Ingrained powers must be in {labels[discipline]}.")
    if sum(int(p.get("level", 1) or 1) for p in extra) > INGRAINED_RANK_CAP:
        errors.append(f"Ingrained powers are limited to {INGRAINED_RANK_CAP} ranks in total "
                      "(three level-1s, one level-3, or a level-2 and a level-1).")
    return errors


def _bundle_present(sheet: dict, gkey: str, grants: list[dict]) -> bool:
    """All of a bundle option's granted traits sit on the sheet under this loresheet dot."""
    for g in grants:
        lst = sheet.get({"flaw": "flaws", "background": "backgrounds"}.get(g["kind"], "merits")) or []
        if not any(isinstance(x, dict) and x.get("gkey") == gkey and x.get("name") == g["name"]
                   and (x.get("detail") or "") == (g.get("detail") or "") for x in lst):
            return False
    return True


def validate_loresheets(sheet: dict, clan: str) -> list[str]:
    """Clan-limited loresheets (whole sheet or single entries)."""
    errors: list[str] = []
    live = {f"ls:{ls.get('id')}:{lv}" for ls in sheet.get("loresheets") or [] if isinstance(ls, dict)
            for lv in ls.get("levels") or []}
    for b in sheet.get("backgrounds") or []:
        if isinstance(b, dict) and any(g not in live for g in b.get("boosts") or []):
            errors.append(f"{b.get('name')}: it has a +1 from a loresheet you no longer have.")
    for ls in sheet.get("loresheets") or []:
        cat = _LORESHEET_BY_ID.get(str((ls or {}).get("id", "")))
        if not cat:
            continue
        slugs = _slugs(cat.get("clan_restriction"))
        if slugs and (clan or "").lower() not in slugs:
            errors.append(f"{cat['name']} is only for " + " / ".join(cat["clan_restriction"]) + ".")
            continue
        for lv in ls.get("levels") or []:
            d = next((x for x in cat.get("dots", []) if int(x["dot"]) == int(lv)), None)
            dslugs = _slugs((d or {}).get("clan_restriction"))
            if dslugs and (clan or "").lower() not in dslugs:
                errors.append(f"{cat['name']} entry {lv} is only for " + " / ".join(d["clan_restriction"]) + ".")
            xslugs = _slugs((d or {}).get("clan_exclude"))
            if xslugs and (clan or "").lower() in xslugs:
                errors.append(f"{cat['name']} entry {lv} isn't available to " + " / ".join(d["clan_exclude"]) + ".")
            gk = f"ls:{cat['id']}:{lv}"
            for g in (d or {}).get("grants") or []:
                if g.get("kind") == "background_boost":
                    own = [b for b in sheet.get("backgrounds") or [] if isinstance(b, dict) and not b.get("src")
                           and str(b.get("name", "")).lower() == g["name"].lower()]
                    granted = [b for b in sheet.get("backgrounds") or [] if isinstance(b, dict) and b.get("gkey") == gk
                               and b.get("name") == g["name"]]
                    if own and gk not in (own[0].get("boosts") or []):
                        errors.append(f"{cat['name']} ({lv}): the +1 {g['name']} dot must be added to your own {g['name']}.")
                    elif not own and not granted:
                        errors.append(f"{cat['name']} ({lv}): its {g['name']} dot is missing.")
                if g.get("kind") == "bundle_choice":
                    if not any(_bundle_present(sheet, gk, o["grants"]) for o in g["options"]):
                        errors.append(f"{cat['name']} ({lv}): choose one of its options.")
                elif g.get("kind") == "notes":
                    notes = (sheet.get("lore_notes") or {}).get(gk) or []
                    if len(notes) != len(g["fields"]) or not all(str(n).strip() for n in notes):
                        errors.append(f"{cat['name']} ({lv}): fill in " + ", ".join(g["fields"]) + ".")
            for g in (d or {}).get("grants") or []:
                if g.get("kind") != "flaw_choice":
                    continue
                gkey = f"ls:{cat['id']}:{lv}"
                picked = [f for f in sheet.get("flaws") or []
                          if isinstance(f, dict) and f.get("gkey") == gkey]
                ok = {o["name"].lower() for o in g.get("options") or []}
                if len(picked) != 1 or str(picked[0].get("name", "")).lower() not in ok:
                    errors.append(f"{cat['name']} ({lv}): choose one of " + " / ".join(o["name"] for o in g["options"]) + " as its Flaw.")
                elif g.get("needs_detail") and not str(picked[0].get("detail", "")).strip():
                    errors.append(f"{cat['name']} ({lv}): say which {picked[0]['name']}.")
    return errors


# ── In Memoriam (Oceans of Time) — server-side recompute ────────────────────
IM_GENERATIONS = {"12th", "11th-10th", "9th-8th"}
IM_EMBRACE_AGES = {"up_to_100": (3, 0), "up_to_150": (4, 1), "over_150": (5, 2)}   # eras, humanity loss
IM_ERA_TYPES = {"adversity", "calm", "intrigue", "excess", "violence", "sorcery", "torpor"}
_IM_BASE_LOSS = {"violence": 1, "sorcery": 1}
_IM_FAIL_LOSS = {"adversity": 1, "intrigue": 1}          # Humanity lost when the gambit roll is 1-5
IM_GENERATION_FLAWS = {"12th": 0, "11th-10th": 3, "9th-8th": 5}


def _im_roll(v):
    try:
        n = int(v)
    except (TypeError, ValueError):
        return None
    return n if 1 <= n <= 10 else None


def im_summary(im: dict, generation: str) -> dict:
    """Humanity and auto-granted Flaw dots implied by an In Memoriam build.
    Mirrors imTotals in the wizard so the server doesn't have to trust it."""
    loss = IM_EMBRACE_AGES.get((im or {}).get("embrace_age"), (0, 0))[1]
    traded = generation == "9th-8th" and bool((im or {}).get("humanity_sacrifice"))
    loss += 1 if traded else 0
    dark_secret = False
    for era in (im or {}).get("eras") or []:
        t = era.get("type") if isinstance(era, dict) else None
        if t not in IM_ERA_TYPES:
            continue
        roll = _im_roll(era.get("gambit_roll"))
        failed = roll is not None and roll <= 5
        loss += _IM_BASE_LOSS.get(t, 0)
        if t == "violence" and failed:
            dark_secret = True
        elif era.get("gambit_taken") and failed:
            loss += _IM_FAIL_LOSS.get(t, 0)
    return {"humanity": max(4, 7 - loss), "dark_secret": dark_secret}


def validate_in_memoriam(im: dict, generation: str | None) -> list[str]:
    errors: list[str] = []
    if generation not in IM_GENERATIONS:
        errors.append("In Memoriam: pick a generation (12th, 11th–10th or 9th–8th).")
    age = (im or {}).get("embrace_age")
    if age not in IM_EMBRACE_AGES:
        errors.append("In Memoriam: pick when you were Embraced.")
        return errors
    eras = [e for e in (im or {}).get("eras") or [] if isinstance(e, dict)]
    want = IM_EMBRACE_AGES[age][0]
    if len(eras) != want:
        errors.append(f"In Memoriam: an Embrace that old takes exactly {want} eras (you have {len(eras)}).")
    blocked = False
    for i, e in enumerate(eras, 1):
        t = e.get("type")
        if t not in IM_ERA_TYPES:
            errors.append(f"In Memoriam: era {i} has no valid type.")
            continue
        if t == "violence":
            if blocked:
                errors.append(f"In Memoriam: era {i} — Violence can't be chosen again after a failed Violence roll.")
            roll = _im_roll(e.get("gambit_roll"))
            if roll is None:
                errors.append(f"In Memoriam: era {i} (Violence) needs its d10 roll.")
            elif roll <= 5:
                blocked = True
        elif e.get("gambit_taken") and _im_roll(e.get("gambit_roll")) is None:
            errors.append(f"In Memoriam: era {i} took a gambit but has no d10 roll (1–10).")
    return errors
