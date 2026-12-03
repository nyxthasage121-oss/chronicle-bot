"""player.py — player side: dashboard, creation wizard, drafts, review submission.

The wizard routes (create / resume-draft / sheet parsing / image upload) are
extracted from Enoch's player.py; the dashboard + detail pages are new."""
import contextvars
import json
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from ..deps import csrf_protect, require_auth
from ..forms import form_int
from .. import restrictions as _restrictions
from ..db import (
    count_active_player_characters, create_character, delete_character, get_character_for_player,
    get_db, get_settings, list_player_characters, tier_budget, update_character,
    low_clans as _db_low_clans, creation_max_dots as _db_creation_max, creation_max_disc as _db_creation_disc, MAX_BANKED_XP as _MAX_BANKED_XP,
)
from ..main import _ctx, templates

router = APIRouter(tags=["player"])

# Dev-site wizard preview: overrides applied to the settings the wizard reads,
# for the current request only (never persisted).
_preview: contextvars.ContextVar[dict | None] = contextvars.ContextVar("preview", default=None)

from .. import v5_traits as _v5
from ..v5_traits import (
    V5_ATTRIBUTES   as _V5_ATTRIBUTES,
    V5_SKILLS       as _V5_SKILLS,
    V5_DISCIPLINES  as _V5_DISCIPLINES,
    DISCIPLINE_POWERS as _DISCIPLINE_POWERS,
    CULTS,
    MERIT_CATALOG   as _MERIT_CATALOG,
    FLAW_CATALOG    as _FLAW_CATALOG,
    RITUAL_CATALOG  as _RITUAL_CATALOG,
    CEREMONY_CATALOG as _CEREMONY_CATALOG,
    LORESHEET_PICKER as _LORESHEET_PICKER,
    LORESHEET_CATALOG as _LORESHEET_CATALOG,
    LORESHEET_DOT_XP as _LORESHEET_DOT_XP,
    get_loresheet   as _get_loresheet,
    V5_CLAN_INFO    as _V5_CLAN_INFO,
    V5_PREDATOR_INFO as _V5_PREDATOR_INFO,
    V5_SKILL_SPREADS as _V5_SKILL_SPREADS,
    V5_DISCIPLINE_SPREADS as _V5_DISCIPLINE_SPREADS,
    PREDATOR_FREE_DISCIPLINE_DOTS as _PREDATOR_FREE_DISCIPLINE_DOTS,
    CLAN_DISCIPLINES as _CLAN_DISCIPLINES,
    SHEET_TRAIT_KEYS as _SHEET_TRAIT_KEYS,
    SHEET_LIMITS    as _SHEET_LIMITS,
    validate_chargen_raw as _validate_chargen_raw,
    V5_ATTRIBUTE_SPREAD as _V5_ATTRIBUTE_SPREAD,
    MORTAL_TEMPLATES as _MORTAL_TEMPLATES,
    RETAINER_DOTS_TO_TEMPLATE as _RETAINER_DOTS_TO_TEMPLATE,
    validate_retainer_template as _validate_retainer_template,
)

# Make the V5 reference catalogs available to every template render (the chargen
# wizard pickers, and the edit page) without threading them through each call.
templates.env.globals["discipline_powers"] = _DISCIPLINE_POWERS
templates.env.globals["cults"] = CULTS
def _legacy_options(discord_id, draft_id=0) -> list[dict]:
    from .. import legacy
    if not discord_id:
        return []
    try:
        draft_id = int(draft_id or 0)
    except (TypeError, ValueError):
        draft_id = 0
    with get_db() as conn:
        return [{"id": b["id"], "amount": b["amount"], "source_name": b["source_name"], "selected": b["status"] == "reserved"}
                for b in legacy.available_for(conn, str(discord_id), draft_id)]


def _legacy_from(char_id: int):
    """The retirement bonus this character left behind, if any (for the character page)."""
    with get_db() as conn:
        r = conn.execute("SELECT * FROM legacy_bonuses WHERE source_character_id=? AND status!='void' ORDER BY id DESC LIMIT 1", (char_id,)).fetchone()
        return dict(r) if r else None


def _legacy_into(char_id: int):
    """The retirement bonus this character was built with, if any."""
    with get_db() as conn:
        r = conn.execute("SELECT * FROM legacy_bonuses WHERE reserved_for_character_id=? AND status IN ('reserved','used')", (char_id,)).fetchone()
        return dict(r) if r else None


templates.env.globals["legacy_options"] = _legacy_options
templates.env.globals["legacy_from"] = _legacy_from
templates.env.globals["legacy_into"] = _legacy_into
templates.env.globals["restriction_books"] = _restrictions.BOOKS
templates.env.globals["restriction_kinds"] = _restrictions.BAN_KINDS
templates.env.globals["restriction_options"] = _restrictions.ban_options()
templates.env.globals["merit_catalog"] = _MERIT_CATALOG
templates.env.globals["flaw_catalog"] = _FLAW_CATALOG
templates.env.globals["ritual_catalog"] = _RITUAL_CATALOG
templates.env.globals["ceremony_catalog"] = _CEREMONY_CATALOG
templates.env.globals["loresheet_picker"] = _LORESHEET_PICKER
templates.env.globals["loresheets_by_id"] = {l["id"]: l for l in _LORESHEET_CATALOG}
templates.env.globals["loresheet_dot_xp"] = _LORESHEET_DOT_XP


_CLANS = [
    ("banu-haqim",   "Banu Haqim"),
    ("brujah",       "Brujah"),
    ("gangrel",      "Gangrel"),
    ("hecata",       "Hecata"),
    ("lasombra",     "Lasombra"),
    ("malkavian",    "Malkavian"),
    ("ministry",     "The Ministry"),
    ("nosferatu",    "Nosferatu"),
    ("ravnos",       "Ravnos"),
    ("salubri",      "Salubri"),
    ("toreador",     "Toreador"),
    ("tremere",      "Tremere"),
    ("tzimisce",     "Tzimisce"),
    ("ventrue",      "Ventrue"),
    # ── Outliers (no in-clan disciplines) ──
    ("caitiff",      "Caitiff"),
    ("thin-blood",   "Thin-Blood"),
]

from ..v5_traits import (
    V5_PREDATOR_TYPES as _PREDATOR_TYPES,
    V5_RESTRICTED_PREDATOR_TYPES as _RESTRICTED_PREDATOR_TYPES,
    V5_CLAN_BANE_FLAWS as _V5_CLAN_BANE_FLAWS,
    V5_CLAN_BANE_FLAW_POOLS as _V5_CLAN_BANE_FLAW_POOLS,
    V5_CLAN_BANE_VARIANTS as _V5_CLAN_BANE_VARIANTS,
    bane_severity_for_bp as _bane_severity_for_bp,
    active_clan_bane as _active_clan_bane,
)


def _clan_bane_flaws() -> dict[str, dict]:
    """Per-clan chargen Bane flaws keyed by which Bane is active, e.g.
    {'nosferatu': {'standard': {'name': 'Repulsive', 'dots': 2}}}. JSON-safe
    for the wizard — the player picks standard vs variant at clan selection
    and the active choice drives the auto-granted flaw."""
    out: dict[str, dict] = {}
    for (clan, bane), flaw in _V5_CLAN_BANE_FLAWS.items():
        out.setdefault(clan, {})[bane] = flaw
    return out


def _clan_bane_flaw_pools() -> dict[str, dict]:
    """Per-clan Bane flaw POOLS keyed by active Bane, e.g.
    {'hecata': {'variant': {'options': ['Retainer', 'Haven', 'Resources']}}}.
    The dots distributed equal the character's Bane Severity."""
    out: dict[str, dict] = {}
    for (clan, bane), spec in _V5_CLAN_BANE_FLAW_POOLS.items():
        out.setdefault(clan, {})[bane] = spec
    return out


def _clan_bane_flaw_for(clan: str, choice: str) -> dict | None:
    """The chargen flaw a clan's active Bane grants (None for most)."""
    return _V5_CLAN_BANE_FLAWS.get((clan, choice if choice in ("standard", "variant") else "standard"))


def _clan_bane_flaw_pool_for(clan: str, choice: str) -> dict | None:
    """The chargen flaw-pool a clan's active Bane grants (None for most)."""
    return _V5_CLAN_BANE_FLAW_POOLS.get((clan, choice if choice in ("standard", "variant") else "standard"))


def _available_predator_types() -> list[str]:
    """The predator-type lineup the player wizard renders, after honoring
    the chronicle's component-restriction table. Default-restricted types
    (Blood Leech, Tithe Collector) are hidden unless an 'unlocked' row
    exists; default-allowed types are visible unless a 'banned' row
    exists. See web/db.py::is_component_allowed."""
    from ..db import is_component_allowed
    with get_db() as conn:
        return [
            p for p in _PREDATOR_TYPES
            if is_component_allowed(conn, "predator_type", p,
                                    _RESTRICTED_PREDATOR_TYPES)
        ]

_COVENANTS = ["Camarilla", "Anarch Movement", "Hecata Clan", "Autarkis", "None / Unknown"]

# Lore guidance only — the choice stays open to the player whatever their clan.
# Source: Courts of the Damned (Camarilla, Anarch and Outside the Gates chapters).
_SECT_GUIDE = {
    "Camarilla": {"clans": "Malkavian, Nosferatu, Toreador, Tremere, Ventrue, Banu Haqim, and individual Lasombra",
                  "blurb": "Founded by seven clans: Brujah, Gangrel, Malkavian, Nosferatu, Toreador, Tremere and Ventrue. Brujah and Gangrel left after the 2012 Conclave of Prague; the Banu Haqim joined after the 2017 Vermilion Wedding, and Lasombra individuals were allowed in from 2019. Any clan can appear in a Camarilla court."},
    "Anarch Movement": {"clans": "Brujah, Gangrel and the Ministry, with Caitiff, thin-bloods and others welcome",
                        "blurb": "Three clans dominate the Movement: Brujah (its heart), Gangrel and the Ministry. Everyone is invited to the revolution, though you must prove yourself, especially if you come from Camarilla culture."},
    "Hecata Clan": {"clans": "Hecata and their bloodlines",
                    "blurb": "Once the independent Giovanni. Individual Hecata live in Camarilla and Anarch cities, but many keep their own family-run domains apart from the sects (Venice is the famous example)."},
    "Autarkis": {"clans": "Ravnos, Salubri, independent Gangrel and Tzimisce, and any Kindred who answers to no sect",
                 "blurb": "Hermits, nomads, settlers in sect domains and citizens of autarkies. Autarkis range from the exiled and forgotten to absolute rulers of their own cities. Caitiff and Duskborn often go it alone too, though many end up joining the Anarchs."},
}
templates.env.globals["sect_guide"] = _SECT_GUIDE


def _chronicle_settings() -> dict:
    """All chronicle-wide settings, used to drive the wizard branching."""
    with get_db() as conn:
        s = dict(get_settings(conn) or {})
    s.update(_preview.get() or {})
    return s


def _is_sheet_required() -> bool:
    return bool(_chronicle_settings().get("require_sheet_on_create", 1))


def _char_cap() -> int:
    """Per-player character cap (0 = unlimited)."""
    try:
        return int(_chronicle_settings().get("max_chars_per_player", 2) or 0)
    except (TypeError, ValueError):
        return 0


def _player_at_cap(discord_id: str) -> int:
    """Return the cap value if the player is at/over it (truthy), else 0.
    Counts active + pending characters; drafts / retired / dead don't count."""
    cap = _char_cap()
    if not cap:
        return 0
    from ..db import count_active_player_characters
    with get_db() as conn:
        have = count_active_player_characters(conn, str(discord_id))
    return cap if have >= cap else 0


def _wizard_extras() -> dict:
    """Settings the wizard JS needs at render time.

    The new ruleset selector controls which budget table the wizard
    enforces. We pre-compute every tier's budget so the Alpine state
    can swap budgets when the player toggles character type / tier
    without another HTTP round-trip."""
    from ..db import tier_budget
    s = _chronicle_settings()
    ruleset = (s.get("active_ruleset") or "standard").lower()
    # Pre-resolve a budget per tier so the wizard can switch live.
    tier_budgets = {
        tier: tier_budget(s, tier)
        for tier in ("mortal", "ghoul", "fledgling", "thinblood", "neonate", "ancilla")
    }
    # Default tier shown in the wizard is neonate — that's the budget
    # the sidebar initializes against on first render.
    default = tier_budgets["neonate"]
    return {
        "require_sheet":      bool(s.get("require_sheet_on_create", 1)),
        "clan_info":          _V5_CLAN_INFO,
        # Per-clan chargen Bane flaws keyed by choice (e.g. Nosferatu standard
        # → Repulsive ••, free) + the variant Bane name/effect the player can
        # pick at clan selection.
        "clan_bane_flaws":    _clan_bane_flaws(),
        "clan_bane_flaw_pools": _clan_bane_flaw_pools(),
        "clan_bane_variants": _restrictions.allowed_bane_variants(s),
        "predator_info":      _V5_PREDATOR_INFO,
        # Label lookups so the wizard's predator-grant pickers can render
        # human names for skill_*/disc_* keys without re-deriving them in JS.
        "skill_labels":       {k: lbl for _, traits in _V5_SKILLS for k, lbl in traits},
        "disc_labels":        {k: lbl for k, lbl in _V5_DISCIPLINES},
        # Chargen spreads — the wizard's skill/discipline trackers read these.
        "skill_spreads":      _V5_SKILL_SPREADS,
        "discipline_spreads": _V5_DISCIPLINE_SPREADS,
        "predator_free_disc_dots": _PREDATOR_FREE_DISCIPLINE_DOTS,
        "active_ruleset":     ruleset,
        "in_memoriam_enabled": bool(s.get("in_memoriam_enabled", 0)),
        "optional_occult_rules": bool(s.get("optional_occult_rules", 0)),
        "max_banked_xp":      _MAX_BANKED_XP,
        "creation_max_dots":  _db_creation_max(s),
        "creation_max_disc":  _db_creation_disc(s),
        "low_clans":          _db_low_clans(s),
        "creation_mode":      (s.get("creation_mode") or "guided").lower(),
        "tier_budgets":       tier_budgets,
        **_restrictions.catalogs(s),
        # Default budget shape (neonate) — Alpine swaps in tier_budgets
        # when the player picks a different tier mid-wizard.
        "budgets": {
            "starting_xp":  default["xp"],
            "merits":       default["merits"],
            "advantages":   default["advantages"],
            "backgrounds":  default["backgrounds"],
            "flaw_cap":     default["flaw_cap"],
            "homebrew":     ruleset == "homebrew",
            "ruleset":      ruleset,
        },
    }




@router.post("/characters/new", response_class=HTMLResponse)
async def character_create(
    request: Request,
    user: dict = Depends(require_auth),
    _: None = Depends(csrf_protect),
):
    form = await request.form()
    name             = (form.get("name") or "").strip()
    clan             = (form.get("clan") or "").strip()
    predator_type    = (form.get("predator_type") or "").strip() or None
    concept          = (form.get("concept") or "").strip() or None
    sire             = (form.get("sire") or "").strip() or None
    covenant         = (form.get("covenant") or "").strip() or None
    profile_blurb    = (form.get("profile_blurb") or "").strip() or None
    submission_notes = (form.get("submission_notes") or "").strip() or None
    has_ingrained    = form.get("has_ingrained_flaw") == "on"
    ingrained_discipline = (form.get("ingrained_discipline") or "").strip() or None
    character_type   = (form.get("character_type") or "kindred").strip().lower()
    # Normalize character_type up front so downstream tier-nulling and
    # ancilla-mode logic see the canonical value.
    if character_type not in {"kindred", "mortal", "ghoul"}:
        character_type = "kindred"
    ghoul_regnant    = (form.get("ghoul_regnant") or "").strip() or None
    as_draft         = form.get("as_draft") == "1"
    # Background autosave (save-as-you-go): the wizard posts this on step
    # navigation via fetch. It's always a tolerant draft write and returns the
    # draft_id as JSON instead of redirecting, so the page never reloads.
    autosave         = form.get("autosave") == "1"
    if autosave:
        as_draft = True
    draft_id_raw     = (form.get("draft_id") or "").strip()
    draft_id         = int(draft_id_raw) if draft_id_raw.isdigit() else 0
    require_sheet    = _is_sheet_required()

    # Phase 4: ancilla tier + In Memoriam
    # Kindred tiers per V5 Sea of Time. Elder is staff-seeded only.
    # Anything outside the recognised list coerces to fledgling (the
    # safest "no XP bonus" fallback).
    character_tier   = (form.get("character_tier") or "neonate").strip().lower()
    if character_tier not in {"fledgling", "thinblood", "neonate", "ancilla"}:
        character_tier = "neonate"
    # A thin-blood is both a clan and a tier (BP 0, Alchemy, own budget): keep the two in step so a
    # thin-blood clan with another tier can't pick up Blood Potency 1 or a full Discipline spread.
    if character_type == "kindred" and (_v5.clan_slug(clan) == "thin-blood" or character_tier == "thinblood"):
        clan, character_tier = "thin-blood", "thinblood"
    # A sheet built for a Mawla entry is always a Kindred Neonate or Ancilla using standard creation (no In Memoriam).
    mawla_sheet, mawla_problem = None, None
    if draft_id:
        with get_db() as _c:
            _d = get_character_for_player(_c, draft_id, user["id"])
        if _d and _d.get("mawla_of_character_id"):
            mawla_sheet = _d
            character_type, character_tier = "kindred", _d.get("character_tier") if _d.get("character_tier") in ("neonate", "ancilla") else "neonate"
            if _v5.clan_slug(clan) in ("thin-blood", "caitiff"):
                mawla_problem = "A Mawla has to be a Neonate or Ancilla of a clan, not Caitiff or thin-blood."
    # Tier only applies to Kindred. For non-Kindred we leave the column
    # at its 'neonate' DB default rather than NULL (the column is NOT
    # NULL since migration 010) — templates check character_type before
    # reading the tier, so the placeholder is harmless.
    ancilla_mode_raw = (form.get("ancilla_mode") or "").strip().lower()
    ancilla_mode     = ancilla_mode_raw if ancilla_mode_raw in {"standard", "in_memoriam"} else None
    if character_type != "kindred" or character_tier != "ancilla":
        ancilla_mode = None
    else:
        # In Memoriam is now an opt-in the player CHOOSES (migration 040). Honor
        # their pick, but fold it back to standard if the chronicle hasn't
        # enabled the Era Builder; default a missing pick to standard.
        if ancilla_mode == "in_memoriam" and not _chronicle_settings().get("in_memoriam_enabled"):
            ancilla_mode = "standard"
        elif ancilla_mode is None:
            ancilla_mode = "standard"
    im_generation        = (form.get("im_generation") or "").strip() or None
    im_discipline_spread = (form.get("im_discipline_spread") or "").strip() or None
    if mawla_sheet:
        ancilla_mode, im_generation, im_discipline_spread = ("standard" if character_tier == "ancilla" else None), None, None
    try:
        in_memoriam = json.loads(form.get("in_memoriam") or "{}")
        if not isinstance(in_memoriam, dict):
            in_memoriam = {}
    except (ValueError, TypeError):
        in_memoriam = {}
    # Only persist these when relevant
    if ancilla_mode != "in_memoriam":
        in_memoriam = {}
        im_generation = None
        im_discipline_spread = None

    # Phase 5: V5 chargen metadata
    ambition       = (form.get("ambition")     or "").strip() or None
    desire         = (form.get("desire")       or "").strip() or None
    profession     = (form.get("profession")   or "").strip() or None
    pronouns       = (form.get("pronouns")     or "").strip() or None
    backstory      = (form.get("backstory")    or "").strip() or None
    try:
        true_age = form_int(form.get("true_age")) or None
    except ValueError:
        true_age = None
    try:
        apparent_age = form_int(form.get("apparent_age")) or None
    except ValueError:
        apparent_age = None

    errors: list[str] = []
    if not name:
        errors.append("Character name is required.")
    elif len(name) > 80:
        errors.append("Name must be 80 characters or fewer.")

    # Drafts are tolerant — we only require a name. Everything else can be
    # filled in across multiple sessions. Full validation only runs when
    # the player explicitly submits.
    if not as_draft:
        # Clan required for Kindred only. Mortals have none, Ghouls inherit
        # from their domitor.
        if character_type == "kindred":
            if not clan or clan not in {c[0] for c in _CLANS}:
                errors.append("Please select a valid clan.")
        else:
            clan = clan if (clan and clan in {c[0] for c in _CLANS}) else ""
        if character_type == "ghoul" and not ghoul_regnant:
            errors.append("A Ghoul must name their domitor (the Kindred who sustains them).")
        if predator_type and predator_type not in _PREDATOR_TYPES:
            errors.append("Please select a valid predator type.")
        elif predator_type and predator_type not in _available_predator_types():
            errors.append(f"{predator_type} is locked in this chronicle — ask staff to unlock it.")

        # Touchstones: V5 chargen requires 2-3. Only enforce on full-sheet
        # final submissions; short-form submits skip the Soul step entirely.
        if require_sheet:
            try:
                touchstones = json.loads(form.get("touchstones") or "[]")
            except (ValueError, TypeError):
                touchstones = []
            # The wizard stores touchstones as {name, conviction} dicts;
            # smoke tests sometimes post plain strings. Count any entry
            # whose name (or string body) is non-empty.
            def _counts(t):
                if isinstance(t, dict):
                    return bool(str(t.get("name") or "").strip())
                if isinstance(t, str):
                    return bool(t.strip())
                return False
            touch_count = len([t for t in touchstones if _counts(t)])
            if touch_count < 2:
                errors.append("Please provide at least 2 touchstones.")
            elif touch_count > 3:
                errors.append("Maximum 3 touchstones allowed at creation.")
    else:
        # On drafts, sanitize clan to a known value but don't error.
        if clan and clan not in {c[0] for c in _CLANS}:
            clan = ""

    # Per-player character cap — block a non-draft submission that would push
    # the player past their active+pending limit (drafts don't count, and a
    # draft being finalized isn't counted yet).
    if mawla_problem:
        errors.append(mawla_problem)
    if not as_draft and not mawla_sheet:
        capped = _player_at_cap(str(user["id"]))
        if capped:
            errors.append(f"You've reached the {capped}-character limit for this chronicle.")

    def _rerender_wizard(errs):
        # Keep only string fields — the profile_image UploadFile is not
        # JSON-serializable and would 500 the wizard's `initialForm | tojson`.
        _form = {k: v for k, v in form.items() if isinstance(v, str)}
        # Re-hydrate the wizard's sheet so a validation error doesn't wipe all
        # the player's progress. The Alpine init reads initialForm.sheet (the
        # draft-resume path); rebuild that object from the flat posted fields.
        try:
            _form["sheet"] = _parse_sheet_from_form(form, base={})
        except Exception:
            pass
        return templates.TemplateResponse(
            request, "player/character_create.html",
            _ctx(request, clans=_CLANS, predator_types=_available_predator_types(),
                 covenants=_COVENANTS,
                 v5_attributes=_V5_ATTRIBUTES, v5_skills=_V5_SKILLS,
                 v5_disciplines=_V5_DISCIPLINES,
                 clan_disciplines=_CLAN_DISCIPLINES,
                 errors=errs,
                 form=_form,
                 **_wizard_extras()),
        )

    if errors:
        if autosave:
            return JSONResponse({"ok": False, "errors": errors})
        return _rerender_wizard(errors)

    # Always parse the sheet from the form — drafts preserve what the
    # player typed even if it's incomplete. Final submission re-uses it.
    sheet = _parse_sheet_from_form(form, base={}) if (require_sheet or as_draft) else {}

    # Seed initial V5 stats based on character archetype + tier. Only
    # apply when the player hasn't already typed something (drafts
    # preserve in-progress values; final submission fills in defaults).
    if character_type == "kindred":
        # Sea-of-Time per-tier starting Blood Potency + Humanity. The wizard
        # only PREVIEWS these (they aren't posted), so the route is the
        # authoritative seed — it must match applyTierBloodDefaults() in
        # character_create.html. Older code seeded a flat BP 1 / Humanity 7 for
        # every tier, which understated Ancilla (BP 2 / Humanity 6) and
        # overstated Thin-blood (BP 0).
        _tier_bp       = {"thinblood": 0, "fledgling": 1, "neonate": 1, "ancilla": 2}
        _tier_humanity = {"thinblood": 7, "fledgling": 7, "neonate": 7, "ancilla": 6}
        # The wizard never posts these, so any posted value is a hand-edited
        # request: always re-seed from the tier (In Memoriam trusts its own math).
        sheet.pop("blood_potency", None)
        if ancilla_mode != "in_memoriam":
            sheet.pop("humanity", None)
        if "blood_potency" not in sheet:
            if ancilla_mode == "in_memoriam" and im_generation:
                sheet["blood_potency"] = {"12th": 1, "11th-10th": 2, "9th-8th": 3}.get(im_generation, 1)
            else:
                sheet["blood_potency"] = _tier_bp.get(character_tier, 1)
        if "humanity" not in sheet:
            if ancilla_mode == "in_memoriam":
                # Recomputed from the era log (never trusted from the browser);
                # RAW floor 4.
                from ..v5_traits import im_summary
                sheet["humanity"] = im_summary(in_memoriam, im_generation or "")["humanity"]
            else:
                sheet["humanity"] = _tier_humanity.get(character_tier, 7)
        if "hunger" not in sheet:
            sheet["hunger"] = 1
    elif character_type == "ghoul":
        sheet.setdefault("humanity", 7)
        # Ghouls don't have Hunger or independent BP
        sheet.pop("hunger", None)
        sheet.pop("blood_potency", None)
    elif character_type == "mortal":
        sheet.setdefault("humanity", 7)
        sheet.pop("hunger", None)
        sheet.pop("blood_potency", None)
        # Mortals have no Disciplines (or the powers/rituals that hang off them).
        for _k in [k for k in sheet if k.startswith("disc_")]:
            sheet.pop(_k, None)
        for _k in ("powers", "rituals", "ceremonies", "formulae"):
            sheet.pop(_k, None)

    # Apply the predator type's flat Humanity / Blood Potency grants on top of
    # the seeded base. The wizard previews this, but humanity/BP are seeded
    # server-side (not posted), so persist the delta here to match.
    if character_type == "kindred" and predator_type in _V5_PREDATOR_INFO:
        for g in _V5_PREDATOR_INFO[predator_type].get("grants", []):
            if g.get("kind") == "delta":
                trait = g.get("trait")
                if trait in ("humanity", "blood_potency") and trait in sheet:
                    sheet[trait] = max(0, min(10, int(sheet[trait]) + int(g.get("delta", 0))))

    # Apply the clan's active-Bane chargen flaw (e.g. Nosferatu standard →
    # Repulsive ••) server-side too, so it lands even if the form omits it.
    # Free — tagged src='clan_bane' so the budget + sheets treat it as
    # auto-granted. The player picks standard vs variant at clan selection;
    # the Nosferatu variant (Infestation) grants no flaw.
    _bane_choice = (form.get("bane_choice") or "standard").strip()
    if _bane_choice not in ("standard", "variant"):
        _bane_choice = "standard"
    if require_sheet or as_draft:
        sheet["bane_choice"] = _bane_choice
        # Stash the active variant Bane's name so the sheets can show it
        # without re-deriving from the reference data.
        if _bane_choice == "variant" and clan in _V5_CLAN_BANE_VARIANTS:
            sheet["bane_variant_name"] = _V5_CLAN_BANE_VARIANTS[clan]["name"]
        else:
            sheet.pop("bane_variant_name", None)
        _bane_flaw = _clan_bane_flaw_for(clan, _bane_choice)
        _flaws = sheet.setdefault("flaws", [])
        # Strip any stale clan-Bane flaw, then re-apply the active one (if the
        # chosen Bane grants one) — mirrors the wizard's resolveClanBane so a
        # switch to a flawless variant (e.g. Nosferatu Infestation) clears it.
        _flaws[:] = [f for f in _flaws
                     if not (isinstance(f, dict) and f.get("src") == "clan_bane")]
        if _bane_flaw:
            _flaws.append({"name": _bane_flaw["name"], "dots": _bane_flaw["dots"],
                           "src": "clan_bane"})
        # Pool bane (e.g. Hecata Decay): distribute Bane Severity Flaw dots
        # among the named Flaws — free, auto-applied. Honors the player's
        # allocation and auto-fills any unspent dots into the first option so
        # the effect always lands.
        _pool = _clan_bane_flaw_pool_for(clan, _bane_choice)
        if _pool:
            _sev = _bane_severity_for_bp(sheet.get("blood_potency"))
            try:
                _alloc = json.loads(form.get("bane_flaw_pool") or "{}")
            except (ValueError, TypeError):
                _alloc = {}
            _alloc = _alloc if isinstance(_alloc, dict) else {}
            _cleaned_pool: dict[str, int] = {}
            _total = 0
            for _name in _pool["options"]:
                try:
                    _d = max(0, int(_alloc.get(_name, 0)))
                except (TypeError, ValueError):
                    _d = 0
                _d = min(_d, max(0, _sev - _total))   # don't exceed the pool
                if _d > 0:
                    _cleaned_pool[_name] = _d
                    _total += _d
            if _total < _sev and _pool["options"]:    # auto-fill the remainder
                _first = _pool["options"][0]
                _cleaned_pool[_first] = _cleaned_pool.get(_first, 0) + (_sev - _total)
            for _name, _d in _cleaned_pool.items():
                _flaws.append({"name": _name, "dots": min(5, _d), "src": "clan_bane"})
            sheet["bane_flaw_pool"] = _cleaned_pool
        else:
            sheet.pop("bane_flaw_pool", None)

    # In Memoriam: a failed Violence roll gives Dark Secret (••) — applied here, free,
    # and re-derived each save so it can't stack or be dropped.
    if ancilla_mode == "in_memoriam" and (require_sheet or as_draft):
        from ..v5_traits import im_summary
        _fl = sheet.setdefault("flaws", [])
        _fl[:] = [f for f in _fl if not (isinstance(f, dict) and f.get("src") == "im_violence")]
        if im_summary(in_memoriam, im_generation or "")["dark_secret"]:
            _fl.append({"name": "Dark Secret", "dots": 2, "src": "im_violence",
                        "detail": "Failed Time of Violence roll"})

    # Retirement bonus the player chose for this character (validated: theirs and still unused).
    from .. import legacy as _legacy
    _lid_raw = (form.get("legacy_bonus_id") or "").strip()
    _lid = int(_lid_raw) if _lid_raw.isdigit() else 0
    with get_db() as _lc:
        _lb = _legacy.find_for_draft(_lc, str(user["id"]), _lid, draft_id) if _lid else None
    legacy_id, legacy_xp = (_lb["id"], _lb["amount"]) if _lb else (0, 0)

    # V5 RAW chargen validation (Standard ruleset only). The base allocation —
    # attributes + skills before starting-XP buys — must follow the priority
    # spreads. Drafts stay tolerant; only full submissions are gated, and only
    # under the standard ruleset (homebrew runs its own tier budgets).
    if not as_draft and require_sheet:
        _settings = _chronicle_settings()
        _creation_mode = (_settings.get("creation_mode") or "guided").lower()
        _ruleset = (_settings.get("active_ruleset") or "standard").lower()
        # Open mode = no enforcement (players just enter their sheet). In Memoriam
        # characters follow the Era rules instead of the Standard spreads, so they
        # skip this Standard RAW check too (IM validation lives in the Era flow).
        # Starting XP can never be overspent, in any creation mode or character type.
        if ancilla_mode == "in_memoriam":
            from ..v5_traits import validate_in_memoriam
            _im_errs = validate_in_memoriam(in_memoriam, im_generation)
            if _im_errs:
                return _rerender_wizard(_im_errs)
        xp_errs = _xp_errors(sheet, clan=clan, character_type=character_type,
                             character_tier=character_tier, settings=_settings,
                             in_memoriam=ancilla_mode == "in_memoriam",
                             enforce_unspent=_creation_mode != "open", legacy_xp=legacy_xp)
        if xp_errs:
            return _rerender_wizard(xp_errs)
        _ban_errs = _restrictions.validate_restrictions(sheet, _settings, clan)
        if _ban_errs:
            return _rerender_wizard(_ban_errs)
        # Merit clan limits / exclusions and Discipline-power prerequisites
        # (amalgams, one power per lower level, named prerequisites) hold in
        # every mode except Open, including In Memoriam and homebrew.
        if _creation_mode != "open" and character_type == "kindred":
            from ..v5_traits import (validate_creation_rituals, validate_discipline_access,
                                     validate_ingrained, validate_loresheets, validate_merit_rules,
                                     validate_creation_max, validate_cult_traits, validate_marconius, validate_details, validate_loresheet_specialties,
                                     validate_mystic, validate_powers,
                                     validate_ritual_prereqs)
            rule_errors = (validate_merit_rules(sheet, clan) + validate_cult_traits(sheet) + validate_loresheets(sheet, clan)
                           + validate_discipline_access(sheet, clan, _db_low_clans(_settings))
                           + validate_powers(sheet) + validate_ritual_prereqs(sheet) + validate_marconius(sheet)
                           + validate_mystic(sheet, clan) + validate_loresheet_specialties(sheet)
                           + validate_details(sheet) + validate_creation_max(sheet, _db_creation_max(_settings), _db_creation_disc(_settings))
                           + ([] if ancilla_mode == "in_memoriam" else validate_creation_rituals(sheet))
                           + validate_ingrained(sheet, clan, has_ingrained, ingrained_discipline))
            if not _settings.get("optional_occult_rules") and any(
                    n in ("protean sorcerer", "oblivion's corruption")
                    for n in __import__("chargen.v5_traits", fromlist=["x"]).trait_names(sheet)):
                rule_errors.append("Protean Sorcerer and Oblivion's Corruption are optional rules "
                                   "that this chronicle hasn't enabled.")
            if rule_errors:
                return _rerender_wizard(rule_errors)
        if _creation_mode != "open" and _ruleset == "standard" and ancilla_mode != "in_memoriam":
            from ..db import tier_budget
            _bud = tier_budget(_settings, character_tier)
            raw_errors = _validate_chargen_raw(
                sheet, character_type=character_type,
                clan=clan, predator_type=predator_type,
                advantage_pool=_bud["merits"] + _bud["advantages"] + _bud["backgrounds"],
                flaw_cap=_bud["flaw_cap"], character_tier=character_tier,
                # Ancilla "take" their full Flaw allowance; every other tier needs 2.
                flaw_min=min(_bud["flaw_cap"], 3) if character_tier == "ancilla" else 2,
                strict_occult=bool(_settings.get("optional_occult_rules")),
            )
            if raw_errors:
                return _rerender_wizard(raw_errors)

    # Short-form Submit moves the character past the wizard but keeps it in
    # the draft state so the player can keep editing the sheet on the detail
    # page. `post_wizard` (a real column, migration 026) flags this so the
    # roster's resume link routes to the detail page, not back into the
    # wizard. This used to be an `_post_wizard` sentinel inside sheet_json —
    # routing state doesn't belong in the character blob.
    post_wizard = 1 if (not require_sheet and not as_draft) else 0

    from ..db import update_character
    with get_db() as conn:
        # If this submission carries a draft_id, update that row in place
        # (after verifying ownership). Otherwise create a new character.
        existing = None
        if draft_id:
            existing = get_character_for_player(conn, draft_id, user["id"])
            if not existing or not existing.get("is_draft"):
                # Stale or stolen draft id — fall back to create new.
                existing = None

        if existing:
            update_character(
                conn, existing["id"],
                name=name, clan=clan, predator_type=predator_type,
                concept=concept, sire=sire, covenant=covenant,
                sheet_json=sheet, has_ingrained_flaw=has_ingrained,
                ingrained_discipline=ingrained_discipline if has_ingrained else None,
                character_type=character_type,
                ghoul_regnant=ghoul_regnant,
                character_tier=character_tier, ancilla_mode=ancilla_mode,
                im_generation=im_generation,
                im_discipline_spread=im_discipline_spread,
                in_memoriam=in_memoriam,
                ambition=ambition, desire=desire, profession=profession,
                true_age=true_age, apparent_age=apparent_age,
                pronouns=pronouns, backstory=backstory,
                # Short-form chronicles stage submissions as drafts so
                # the player can fill the external sheet on the detail
                # page before staff sees it in the review queue. The
                # detail-page "Submit for Review" button flips this.
                is_draft=1 if (as_draft or not require_sheet) else 0,
                **({} if as_draft else {"rejection_reason": None, "rejected_at": None}),
                submission_notes=submission_notes,
                post_wizard=post_wizard,
            )
            if profile_blurb:
                update_character(conn, existing["id"], profile_blurb=profile_blurb)
            char = {"id": existing["id"]}
        else:
            char = create_character(
                conn,
                discord_id=user["id"],
                name=name, clan=clan, predator_type=predator_type,
                concept=concept, sire=sire, covenant=covenant,
                sheet_json=sheet, has_ingrained_flaw=has_ingrained,
                character_type=character_type,
                ghoul_regnant=ghoul_regnant,
            )
            post_fields = {
                "ingrained_discipline":  ingrained_discipline if has_ingrained else None,
                "character_tier":        character_tier,
                "ancilla_mode":          ancilla_mode,
                "im_generation":         im_generation,
                "im_discipline_spread":  im_discipline_spread,
                "in_memoriam":           in_memoriam,
                "ambition":              ambition,
                "desire":                desire,
                "profession":            profession,
                "true_age":              true_age,
                "apparent_age":          apparent_age,
                "pronouns":              pronouns,
                "backstory":             backstory,
            }
            if profile_blurb:
                post_fields["profile_blurb"] = profile_blurb
            if submission_notes:
                post_fields["submission_notes"] = submission_notes
            # Short-form chronicles stage even non-draft submissions as
            # drafts so the player can fill the external sheet on the
            # detail page before the character lands in the staff queue.
            if as_draft or not require_sheet:
                post_fields["is_draft"] = 1
            post_fields["post_wizard"] = post_wizard
            update_character(conn, char["id"], **post_fields)
        _legacy.set_reservation(conn, str(user["id"]), char["id"], legacy_id)

    # Optional profile image — wizard only. If the player attached a file,
    # save it now that we have a character_id. Failures are non-fatal: the
    # character is already saved, we just flash an error and proceed.
    upload = form.get("profile_image")
    if upload is not None and hasattr(upload, "filename") and upload.filename:
        url, image_error = await _persist_uploaded_image(upload, char["id"])
        if url:
            with get_db() as conn:
                update_character(conn, char["id"], profile_image_url=url)
        elif image_error:
            request.session.setdefault("flash", []).append({
                "kind": "error",
                "message": f"Profile image not saved: {image_error}",
            })

    # Background autosave: return the draft id as JSON (no redirect) so the
    # wizard keeps editing in place and reuses the same draft next time.
    if autosave:
        return JSONResponse({"ok": True, "draft_id": char["id"]})

    # Draft branch: send the player back to their roster with a soft
    # "saved" flash. They can resume editing from there.
    if as_draft:
        request.session["flash"] = [{
            "kind": "info",
            "message": f"Draft saved as {name}. Resume from your roster anytime.",
        }]
        return RedirectResponse(url="/characters", status_code=303)

    # When sheet wasn't collected during creation, drop the player on
    # the Sheet tab. The character is staged as a draft (above) so they
    # can keep editing freely; the explicit "Submit for Review" button
    # on the detail page is what finally sends it to staff.
    if not require_sheet:
        request.session["flash"] = [{
            "kind": "info",
            "message": f"{name} saved. Fill in your sheet here, then press Submit for Review when you're ready.",
        }]
        return RedirectResponse(url=f"/characters/{char['id']}?tab=sheet",
                                status_code=303)
    # Full-wizard submission — make it obvious the form went through.
    request.session["flash"] = [{
        "kind": "success",
        "message": f"{name} submitted for staff review. You'll be notified when staff acts on it.",
    }]
    return RedirectResponse(url=f"/characters/{char['id']}", status_code=303)


@router.get("/characters/{character_id}/resume-draft", response_class=HTMLResponse)
async def character_resume_draft(
    request: Request,
    character_id: int,
    user: dict = Depends(require_auth),
):
    """Re-open the creation wizard with all the saved draft data loaded.
    Owner-only; refuses for non-draft characters."""
    with get_db() as conn:
        char = get_character_for_player(conn, character_id, user["id"])
    if not char or not char.get("is_draft"):
        raise HTTPException(status_code=404)

    sheet = dict(char.get("sheet_json") or {})

    # Flatten the character + sheet into the form-shaped dict the wizard
    # expects so `initialForm` populates Alpine state on load.
    form = {
        "draft_id":         str(character_id),
        "name":             char.get("name") or "",
        "clan":             char.get("clan") or "",
        "predator_type":    char.get("predator_type") or "",
        "covenant":         char.get("covenant") or "",
        "sire":             char.get("sire") or "",
        "concept":          char.get("concept") or "",
        "profile_blurb":    char.get("profile_blurb") or "",
        "submission_notes": char.get("submission_notes") or "",
        "return_reason":    (char.get("rejection_reason") or "") if char.get("rejected_at") else "",
        "has_ingrained_flaw": "on" if char.get("has_ingrained_flaw") else "",
        "ingrained_discipline": char.get("ingrained_discipline") or "",
        "character_type":   char.get("character_type") or "kindred",
        "ghoul_regnant":    char.get("ghoul_regnant") or "",
        "character_tier":   char.get("character_tier") or "neonate",
        "ancilla_mode":     char.get("ancilla_mode") or "",
        "in_memoriam":      char.get("in_memoriam") or {},
        # Phase 5 metadata
        "ambition":         char.get("ambition") or "",
        "desire":           char.get("desire") or "",
        "profession":       char.get("profession") or "",
        "true_age":         char.get("true_age"),
        "apparent_age":     char.get("apparent_age"),
        "pronouns":         char.get("pronouns") or "",
        "backstory":        char.get("backstory") or "",
        # Chargen build picks — the wizard reads these at the TOP level of
        # initialForm (not nested in sheet), so surface them here or the
        # predator-grant pickers / spread selections come back blank and the
        # player has to re-choose everything on the Hunt step.
        "predator_choices":  sheet.get("predator_choices") or {},
        "mystic_powers":     sheet.get("mystic_powers") or [],
        "sheet_damaged":     bool(char.get("sheet_corrupt") or char.get("sheet_backup")),
        "discipline_access_picks": sheet.get("discipline_access_picks") or {},
        "skill_spread":      sheet.get("skill_spread") or "",
        "discipline_spread": sheet.get("discipline_spread") or "",
        "bane_choice":       sheet.get("bane_choice") or "standard",
        "bane_flaw_pool":    sheet.get("bane_flaw_pool") or {},
        # Sheet data — wizard reads these from initialForm.sheet
        "sheet":            sheet,
    }
    return templates.TemplateResponse(
        request, "player/character_create.html",
        _ctx(request, clans=_CLANS, predator_types=_available_predator_types(),
             covenants=_COVENANTS,
             v5_attributes=_V5_ATTRIBUTES, v5_skills=_V5_SKILLS,
             v5_disciplines=_V5_DISCIPLINES,
             clan_disciplines=_CLAN_DISCIPLINES,
             errors=[], form=form,
             **_wizard_extras()),
    )



_ALLOWED_IMAGE_TYPES = {
    "image/jpeg": "jpg",
    "image/png":  "png",
    "image/webp": "webp",
    "image/gif":  "gif",
}
_MAX_IMAGE_BYTES = 2 * 1024 * 1024  # 2 MB
_UPLOADS_DIR = Path(__file__).parent.parent / "static" / "uploads"


def _safe_image_return(raw, character_id: int) -> str:
    """Validate a posted `next` return path for the image routes. Only the
    character's own sheet or edit page are allowed; anything else (external
    URLs, other characters, protocol-relative) falls back to the sheet."""
    allowed = {f"/characters/{character_id}", f"/characters/{character_id}/edit"}
    dest = str(raw or "").strip()
    return dest if dest in allowed else f"/characters/{character_id}"


async def _persist_uploaded_image(upload, character_id: int) -> tuple[str | None, str | None]:
    """Validate and write an uploaded image to /static/uploads/.

    Returns (url, error). On success, the character row should be updated
    with the returned url. On failure, error is a user-facing message and
    the file is not written.
    """
    if upload is None or not hasattr(upload, "filename") or not upload.filename:
        return None, "Please choose a file to upload."
    ext = _ALLOWED_IMAGE_TYPES.get(upload.content_type or "")
    if not ext:
        return None, "Unsupported file type — use JPG, PNG, WebP, or GIF."
    data = await upload.read()
    if len(data) > _MAX_IMAGE_BYTES:
        return None, f"File is too large ({len(data) // 1024} KB) — max 2 MB."

    if not _looks_like(data, ext):
        return None, "That file isn't a real image of that type."
    with get_db() as conn:
        conn.execute("INSERT INTO character_images (character_id, content_type, data) VALUES (?,?,?) "
                     "ON CONFLICT(character_id) DO UPDATE SET content_type=excluded.content_type, data=excluded.data, "
                     "updated_at=strftime('%Y-%m-%dT%H:%M:%SZ','now')", (character_id, upload.content_type, data))
    return f"/characters/{character_id}/image", None


def _looks_like(data: bytes, ext: str) -> bool:
    heads = {"jpg": (b"\xff\xd8\xff",), "jpeg": (b"\xff\xd8\xff",), "png": (b"\x89PNG\r\n\x1a\n",),
             "gif": (b"GIF87a", b"GIF89a"), "webp": (b"RIFF",)}
    return any(data.startswith(h) for h in heads.get(ext, ())) and (ext != "webp" or data[8:12] == b"WEBP")


@router.get("/characters/{character_id}/image")
async def character_image(request: Request, character_id: int, user: dict = Depends(require_auth)):
    """Only the owner or staff can see a character's picture."""
    from fastapi.responses import Response
    is_staff = bool(request.session.get("is_staff") or request.session.get("is_dev"))
    with get_db() as conn:
        row = conn.execute("SELECT i.content_type, i.data, c.discord_id FROM character_images i JOIN characters c ON c.id=i.character_id "
                           "WHERE i.character_id=?", (character_id,)).fetchone()
    if not row or (row["discord_id"] != str(user["id"]) and not is_staff):
        raise HTTPException(status_code=404)
    return Response(content=bytes(row["data"]), media_type=row["content_type"],
                    headers={"Cache-Control": "private, no-store", "Content-Disposition": "inline"})






def _xp_errors(sheet: dict, *, clan: str, character_type: str, character_tier: str,
               settings: dict, in_memoriam: bool, enforce_unspent: bool = False, legacy_xp: int = 0) -> list[str]:
    """Starting XP can't be overspent. Rebuild the cost of the posted purchases on
    the server (don't trust the client's totals) and hold them to the tier's pool."""
    from ..db import tier_budget
    from ..v5_traits import effective_clan_disciplines, trait_names
    errors: list[str] = []
    buys = [b for b in (sheet.get("xp_buys") or []) if isinstance(b, dict)]
    if not buys:
        sheet.pop("xp_spent", None)
        errors += _unspent_errors(0, character_type, character_tier, settings, in_memoriam, enforce_unspent, legacy_xp)
        return errors
    try:
        costs = [int(b.get("cost", 0) or 0) for b in buys]
    except (TypeError, ValueError):
        return ["Starting XP purchases are malformed."]
    if any(c < 0 for c in costs):
        return ["Starting XP purchases can't have a negative cost."]
    spent = sum(costs)
    # Per-dot purchases: the n-th bought dot of a trait costs (its new level) x multiplier.
    from ..v5_traits import loresheet_access
    inclan = effective_clan_disciplines(clan, trait_names(sheet),
                                        loresheet_access(sheet, clan, _db_low_clans(settings)))
    def mult(cat, key):
        if cat == "attr":
            return 5
        if cat == "skill":
            return 3
        if cat == "disc":
            if inclan is not None and key in inclan:
                return 5
            return 6 if inclan is None else 7
        return None
    per_key: dict[tuple, list[int]] = {}
    for b, c in zip(buys, costs):
        m = mult(b.get("cat"), b.get("key"))
        if m is not None:
            per_key.setdefault((b["cat"], b["key"]), []).append(c)
    for (cat, key), got in per_key.items():
        base = int(sheet.get(key, 0) or 0) - len(got)
        expected = sum((base + i + 1) * mult(cat, key) for i in range(len(got)))
        if sum(got) < expected:
            errors.append(f"The XP cost recorded for {key.replace('_', ' ')} is lower than the rules allow.")
    # Ingrained powers cost level x the Discipline's multiplier.
    ing = [p for p in sheet.get("powers") or [] if isinstance(p, dict) and p.get("ingrained")]
    if ing:
        exp = sum(int(p.get("level", 1)) * mult("disc", p.get("discipline")) for p in ing)
        got = sum(c for b, c in zip(buys, costs) if b.get("cat") == "ingrained")
        if got < exp:
            errors.append("The XP cost recorded for Ingrained powers is lower than the rules allow.")
    if not in_memoriam:   # In Memoriam builds its pool era by era (checked in the Era flow)
        tier = character_tier if character_type == "kindred" else character_type
        pool = int(tier_budget(settings, tier).get("xp", 0) or 0) + legacy_xp
        if spent > pool:
            errors.append(f"You've spent {spent} Starting XP but your tier only has {pool}.")
    sheet["xp_spent"] = spent          # store the recomputed total, not the client's
    if not errors:
        errors += _unspent_errors(spent, character_type, character_tier, settings, in_memoriam, enforce_unspent, legacy_xp)
    return errors


def _unspent_errors(spent: int, character_type: str, character_tier: str, settings: dict,
                    in_memoriam: bool, enforce: bool, legacy_xp: int = 0) -> list[str]:
    """A character may carry at most MAX_BANKED_XP unspent Starting XP out of creation."""
    from ..db import MAX_BANKED_XP, tier_budget
    if not enforce or in_memoriam:
        return []
    tier = character_tier if character_type == "kindred" else character_type
    pool = int(tier_budget(settings, tier).get("xp", 0) or 0) + legacy_xp
    if pool - spent > MAX_BANKED_XP:
        return [f"You have {pool - spent} Starting XP unspent. Spend at least "
                f"{pool - spent - MAX_BANKED_XP} more — you can carry {MAX_BANKED_XP} out of creation."]
    return []


# ── Sheet payload parsing (shared by create + edit) ──────────────────────────

_RATED_LIST_KEYS = {
    "merits":      "dots",
    "advantages":  "dots",
    "backgrounds": "dots",
    "flaws":       "dots",
    "rituals":     "level",
    "ceremonies":  "level",
    "formulae":    "level",
}
_FREE_LIST_KEYS = ("convictions",)  # touchstones are paired now — handled below
_DAMAGE_KEYS = (
    "damage_health_sup", "damage_health_agg",
    "damage_willpower_sup", "damage_willpower_agg",
)


def _parse_sheet_from_form(form, base: dict | None = None) -> dict:
    """Build a sheet_json dict from a posted form. Used by both the
    initial creation wizard and the per-character sheet save."""
    sheet = dict(base or {})

    # Numeric traits (attributes + skills + disciplines + humanity/BP/hunger)
    for key in _SHEET_TRAIT_KEYS:
        raw = form.get(key)
        if raw is None or raw == "":
            sheet.pop(key, None)
            continue
        try:
            val = int(raw)
        except ValueError:
            continue
        max_dots = _SHEET_LIMITS.get(key, 5)
        sheet[key] = max(0, min(max_dots, val))

    # Rated lists: merits/flaws/rituals/ceremonies/formulae
    for list_key, rating_field in _RATED_LIST_KEYS.items():
        raw = form.get(list_key)
        if raw is None:
            continue
        try:
            items = json.loads(raw)
        except (ValueError, TypeError):
            continue
        if not isinstance(items, list):
            continue
        cleaned: list[dict] = []
        for it in items:
            if not isinstance(it, dict):
                continue
            name = str(it.get("name", "")).strip()[:80]
            if not name:
                continue
            try:
                rating = int(it.get(rating_field, 0))
            except (ValueError, TypeError):
                rating = 0
            entry = {"name": name, rating_field: max(0, min(5, rating))}
            # Preserve provenance (e.g. src='predator') so resume-draft can
            # tell auto-granted entries from player-added ones and reconcile
            # them instead of duplicating.
            src = str(it.get("src", "")).strip()[:20]
            if src:
                entry["src"] = src
            # Some traits name a target (Contacts of whom, Folkloric Bane object,
            # …) — keep the player's free-text specifics.
            detail = str(it.get("detail", "")).strip()[:60]
            if detail:
                entry["detail"] = detail
            # Extra narrative flaws (added in the Advance step) ride in the
            # flaws list with a bonus flag so they round-trip on edit/save.
            if it.get("bonus") is True:
                entry["bonus"] = True
            # A granted trait upgraded with creation dots (Beautiful → Stunning)
            # keeps its src but records how many dots are the free granted base;
            # dots above that count against the Advantages pool.
            if entry.get("src"):
                try:
                    gd = int(it.get("granted_dots"))
                    if gd > 0:
                        entry["granted_dots"] = min(5, gd)
                except (TypeError, ValueError):
                    pass
            if not entry.get("src"):
                bo = [str(x)[:60] for x in (it.get("boosts") or []) if isinstance(x, str)][:4] if isinstance(it.get("boosts"), list) else []
                if bo:
                    entry["boosts"] = bo
            # Loresheet grants keep the dot they came from (gkey) and, for Marconius
            # flaws, the ceremony they belong to — the wizard and the rule checks match on these.
            if entry.get("src"):
                gk = str(it.get("gkey", "")).strip()[:60]
                if gk:
                    entry["gkey"] = gk
                cer = str(it.get("ceremony", "")).strip()[:80]
                if cer:
                    entry["ceremony"] = cer
            cleaned.append(entry)
        sheet[list_key] = cleaned

    # Extra "narrative" flaws added in the Advance step — optional, no XP, and
    # beyond the 2-dot creation cap (house rule). They live in the same flaws
    # list with a bonus flag so they display together but are excluded from the
    # creation-flaw count. The wizard posts them in a separate `bonus_flaws`
    # field; the per-character edit page keeps them inline (no such field), so
    # only re-merge when the field is actually present.
    raw = form.get("bonus_flaws")
    if raw is not None:
        try:
            items = json.loads(raw)
        except (ValueError, TypeError):
            items = None
        if isinstance(items, list):
            flaws = sheet.setdefault("flaws", [])
            # Idempotent: drop any prior bonus flaws before re-merging.
            flaws[:] = [f for f in flaws
                        if not (isinstance(f, dict) and f.get("bonus"))]
            for it in items:
                if not isinstance(it, dict):
                    continue
                name = str(it.get("name", "")).strip()[:80]
                if not name:
                    continue
                try:
                    dots = int(it.get("dots", 1))
                except (ValueError, TypeError):
                    dots = 1
                entry = {"name": name, "dots": max(1, min(5, dots)), "bonus": True}
                detail = str(it.get("detail", "")).strip()[:60]
                if detail:
                    entry["detail"] = detail
                flaws.append(entry)

    # Thin-blood merit grants — the player's Discipline-Affinity / Alchemist
    # choices, kept so a resumed draft can reconstruct which dot/formula a merit
    # granted (the granted dots themselves ride in the disc/formulae fields).
    raw = form.get("merit_grants")
    if raw is not None:
        try:
            mg = json.loads(raw)
        except (ValueError, TypeError):
            mg = None
        if isinstance(mg, dict):
            clean = {}
            aff = str(mg.get("affinity", "")).strip()[:40]
            alch = str(mg.get("alchemist", "")).strip()[:80]
            if aff:
                clean["affinity"] = aff
            if alch:
                clean["alchemist"] = alch
            sheet["merit_grants"] = clean

    cult = (form.get("cult") or "").strip()
    if cult in CULTS:
        sheet["cult"] = cult
    else:
        sheet.pop("cult", None)

    # Optional literal generation (flavour/reference; the tier drives BP/XP).
    raw = form.get("generation")
    if raw not in (None, ""):
        try:
            g = int(raw)
            if 1 <= g <= 16:
                sheet["generation"] = g
        except (ValueError, TypeError):
            pass

    # Discipline powers — {discipline: 'disc_auspex', name: 'Heightened Senses', level: 1}
    raw = form.get("powers")
    if raw is not None:
        try:
            items = json.loads(raw)
        except (ValueError, TypeError):
            items = None
        if isinstance(items, list):
            valid_disc = {key for key, _ in _V5_DISCIPLINES}
            cleaned_pow: list[dict] = []
            for it in items:
                if not isinstance(it, dict):
                    continue
                disc = str(it.get("discipline", "")).strip()
                name = str(it.get("name", "")).strip()[:80]
                if not disc or not name or disc not in valid_disc:
                    continue
                try:
                    level = int(it.get("level", 1))
                except (ValueError, TypeError):
                    level = 1
                entry = {"discipline": disc, "name": name, "level": max(1, min(5, level))}
                if it.get("ingrained"):
                    entry["ingrained"] = True
                cleaned_pow.append(entry)
            sheet["powers"] = cleaned_pow

    # Loresheets — {id, name, dots}; validated against the catalog. Names are
    # canonicalized from the catalog; unknown ids and duplicates are dropped.
    raw = form.get("loresheets")
    if raw is not None:
        try:
            items = json.loads(raw)
        except (ValueError, TypeError):
            items = None
        if isinstance(items, list):
            cleaned_ls: list[dict] = []
            seen_ls: set[tuple] = set()
            for it in items:
                if not isinstance(it, dict):
                    continue
                lid = str(it.get("id", "")).strip()
                ls = _get_loresheet(lid)
                if not ls:
                    continue
                # A loresheet may appear twice — a creation entry and an
                # XP-bought (src='xp') entry — so dedupe on (id, src), not id.
                src = str(it.get("src", "")).strip()[:20]
                if (lid, src) in seen_ls:
                    continue
                seen_ls.add((lid, src))
                # Loresheet entries are independent picks, each costing its own
                # level (non-cumulative). Validate each selected level against
                # the catalog. Fall back to a legacy {dots:N} rating = levels 1..N.
                valid_levels = {int(d["dot"]) for d in ls.get("dots", [])}
                raw_levels = it.get("levels")
                if raw_levels is None and it.get("dots"):
                    try:
                        raw_levels = list(range(1, int(it["dots"]) + 1))
                    except (ValueError, TypeError):
                        raw_levels = []
                levels = sorted({
                    int(x) for x in (raw_levels or [])
                    if isinstance(x, (int, float)) and int(x) in valid_levels
                })
                if not levels:          # no entries selected → nothing to store
                    continue
                entry = {"id": lid, "name": ls["name"], "levels": levels}
                if src:   # src='xp' → bought with XP, not the creation pool
                    entry["src"] = src
                cleaned_ls.append(entry)
            sheet["loresheets"] = cleaned_ls

    # Free-text lists: touchstones, convictions
    for list_key in _FREE_LIST_KEYS:
        raw = form.get(list_key)
        if raw is None:
            continue
        try:
            items = json.loads(raw)
        except (ValueError, TypeError):
            continue
        if not isinstance(items, list):
            continue
        cleaned_free: list[str] = []
        for it in items:
            s = str(it).strip()[:120]
            if s:
                cleaned_free.append(s)
        sheet[list_key] = cleaned_free

    # Damage tracks (only relevant on edit; wizard skips these)
    for dmg_key in _DAMAGE_KEYS:
        raw_val = form.get(dmg_key)
        if raw_val is None or raw_val == "":
            sheet.pop(dmg_key, None)
            continue
        try:
            n = int(raw_val)
        except ValueError:
            continue
        sheet[dmg_key] = max(0, min(15, n))

    # Touchstones now paired with Convictions: each entry is
    # {name: <touchstone>, conviction: <text>}. Backward-compat: also
    # accept plain strings and treat them as touchstone-only entries.
    raw = form.get("touchstones")
    if raw is not None:
        try:
            items = json.loads(raw)
        except (ValueError, TypeError):
            items = None
        if isinstance(items, list):
            cleaned_t: list[dict] = []
            for it in items:
                if isinstance(it, dict):
                    name = str(it.get("name", "")).strip()[:120]
                    conv = str(it.get("conviction", "")).strip()[:200]
                    if name or conv:
                        cleaned_t.append({"name": name, "conviction": conv})
                elif isinstance(it, str):
                    s = it.strip()[:120]
                    if s:
                        cleaned_t.append({"name": s, "conviction": ""})
            sheet["touchstones"] = cleaned_t

    # Free first dots a loresheet gives in place of a specialty: {skill, gkey, sid}
    raw = form.get("lore_dots")
    if raw is not None:
        try:
            items = json.loads(raw)
        except (ValueError, TypeError):
            items = None
        if isinstance(items, list):
            valid_skills = {key for _, traits in _V5_SKILLS for key, _ in traits}
            sheet["lore_dots"] = [
                {"skill": str(it.get("skill", "")), "gkey": str(it.get("gkey", ""))[:60], "sid": str(it.get("sid", ""))[:12]}
                for it in items if isinstance(it, dict) and str(it.get("skill", "")) in valid_skills][:6]

    # Free-text answers a loresheet dot asks for (Vienna Zero's grimoire and rituals): {gkey: [text, …]}
    raw = form.get("lore_notes")
    if raw is not None:
        try:
            obj = json.loads(raw)
        except (ValueError, TypeError):
            obj = None
        if isinstance(obj, dict):
            sheet["lore_notes"] = {str(k)[:60]: [str(x).strip()[:80] for x in v][:8]
                                   for k, v in list(obj.items())[:20] if isinstance(v, list)}

    # Specialties: pairs of {skill: skill_key, name: str}
    raw = form.get("specialties")
    if raw is not None:
        try:
            items = json.loads(raw)
        except (ValueError, TypeError):
            items = None
        if isinstance(items, list):
            valid_skills = {key for _, traits in _V5_SKILLS for key, _ in traits}
            cleaned_spec: list[dict] = []
            for it in items:
                if not isinstance(it, dict):
                    continue
                skill = str(it.get("skill", "")).strip()
                name  = str(it.get("name", "")).strip()[:80]
                if not skill or not name or skill not in valid_skills:
                    continue
                spec = {"skill": skill, "name": name}
                src = str(it.get("src", "")).strip()[:20]
                if src:
                    spec["src"] = src
                if src == "loresheet":      # which loresheet dot / grant slot this fills
                    spec["gkey"] = str(it.get("gkey", ""))[:60]
                    spec["sid"] = str(it.get("sid", ""))[:12]
                cleaned_spec.append(spec)
            sheet["specialties"] = cleaned_spec

    # Chargen build metadata: the spreads the player followed + the resolved
    # predator picks (provenance — the granted traits themselves already live
    # in specialties/backgrounds/flaws/disc_* via the blocks above).
    skill_spread = (form.get("skill_spread") or "").strip()[:40]
    if skill_spread:
        sheet["skill_spread"] = skill_spread
    disc_spread = (form.get("discipline_spread") or "").strip()[:40]
    if disc_spread:
        sheet["discipline_spread"] = disc_spread
    raw = form.get("mystic_powers")
    if raw:
        try:
            mp = json.loads(raw)
            if isinstance(mp, list):
                sheet["mystic_powers"] = [str(n)[:80] for n in mp][:3]
        except (ValueError, TypeError):
            pass
    raw = form.get("discipline_access_picks")
    if raw:
        try:
            ap = json.loads(raw)
            if isinstance(ap, dict):
                sheet["discipline_access_picks"] = {
                    str(k)[:40]: str(v)[:40] for k, v in ap.items() if str(v).startswith("disc_")}
        except (ValueError, TypeError):
            pass
    raw = form.get("predator_choices")
    if raw:
        try:
            pc = json.loads(raw)
            if isinstance(pc, dict):
                sheet["predator_choices"] = pc
        except (ValueError, TypeError):
            pass

    # Starting-XP allocator: the bought dots are already folded into the trait
    # values above; keep the purchase ledger + totals for staff review.
    raw = form.get("xp_buys")
    if raw:
        try:
            buys = json.loads(raw)
            if isinstance(buys, list):
                sheet["xp_buys"] = buys
        except (ValueError, TypeError):
            pass
    xp_spent = form_int(form.get("xp_spent"))
    if xp_spent:
        sheet["xp_spent"] = xp_spent
    xp_pool = form_int(form.get("xp_pool"))
    if xp_pool:
        sheet["starting_xp_pool"] = xp_pool

    return sheet


# ── Character sheet save ──────────────────────────────────────────────────────


@router.post("/characters/{character_id}/withdraw", response_class=HTMLResponse)
async def character_withdraw(
    request: Request,
    character_id: int,
    user: dict = Depends(require_auth),
    _: None = Depends(csrf_protect),
):
    """Player withdraws a pending (unapproved) character — hard delete."""
    with get_db() as conn:
        char = get_character_for_player(conn, character_id, user["id"])
        if not char:
            raise HTTPException(status_code=404)
        if char["is_approved"]:
            raise HTTPException(status_code=400, detail="Cannot withdraw an approved character")
        name = char["name"]
        delete_character(conn, character_id)

    request.session["flash"] = [{"kind": "info", "message": f"\"{name}\" has been withdrawn."}]
    return RedirectResponse(url="/characters", status_code=303)


@router.post("/characters/{character_id}/submit-for-review", response_class=HTMLResponse)
async def character_submit_for_review(
    request: Request,
    character_id: int,
    user: dict = Depends(require_auth),
    _: None = Depends(csrf_protect),
):
    """Flip a draft character into the staff review queue.

    Short-form chargen stages submissions as drafts so the player can
    fill the external sheet on the detail page before staff sees it.
    This route is the explicit "I'm done — review me" signal that lands
    the character in the staff pending list."""
    with get_db() as conn:
        char = get_character_for_player(conn, character_id, user["id"])
        if not char:
            raise HTTPException(status_code=404)
        if char["is_approved"]:
            raise HTTPException(status_code=400, detail="Already approved")
        if not char.get("is_draft"):
            # Already in the staff queue — no-op with a soft flash so the
            # double-click doesn't error out the player.
            request.session["flash"] = [{
                "kind": "info",
                "message": f"{char['name']} is already with staff for review.",
            }]
            return RedirectResponse(url=f"/characters/{character_id}",
                                    status_code=303)
        update_character(conn, character_id, is_draft=0)

    request.session["flash"] = [{
        "kind": "success",
        "message": f"{char['name']} submitted for staff review. You'll be notified when staff acts on it.",
    }]
    return RedirectResponse(url=f"/characters/{character_id}", status_code=303)



# ══ New in this project: dashboard, wizard entry (with dev preview), detail ═══

templates.env.globals["v5_attributes"] = _V5_ATTRIBUTES
templates.env.globals["v5_skills"] = _V5_SKILLS
templates.env.globals["v5_disciplines"] = _V5_DISCIPLINES
templates.env.globals["clan_names"] = dict(_CLANS)


def char_state(c: dict) -> str:
    """One word for where a character is in the pipeline."""
    if c.get("is_approved"):
        return "approved"
    if c.get("rejected_at"):
        return "returned"
    if c.get("is_draft"):
        return "filling_sheet" if c.get("post_wizard") else "draft"
    return "in_review" if c.get("review_started_at") else "submitted"


templates.env.globals["char_state"] = char_state
STATE_LABELS = {
    "draft": "Draft", "filling_sheet": "Filling sheet", "submitted": "Submitted",
    "in_review": "Under review", "returned": "Returned", "approved": "Approved",
}
templates.env.globals["state_labels"] = STATE_LABELS


@router.get("/characters", response_class=HTMLResponse)
async def dashboard(request: Request, user: dict = Depends(require_auth)):
    """Player dashboard — every character grouped by pipeline state, plus the
    current creation rules so players know what the wizard will enforce."""
    with get_db() as conn:
        chars = list_player_characters(conn, user["id"])
        have = count_active_player_characters(conn, str(user["id"]))
        from .. import boons as _boons, staff_tools as _st
        needs = []
        for c in chars:
            if c.get("is_approved") and c.get("status", "active") == "active":
                for it in _st.outstanding(conn, c):
                    if it["level"] == "todo":
                        needs.append({"text": f"{c.get('name') or 'Unnamed'}: {it['text']}", "link": f"/characters/{c['id']}"})
        for bn in _boons.for_player(conn, str(user["id"]))["proposed_to_me"]:
            needs.append({"text": "A boon was proposed to you — please answer it", "link": "/boons"})
    groups: dict[str, list] = {k: [] for k in STATE_LABELS}
    for c in chars:
        groups[char_state(c)].append(c)
    cap = int((_chronicle_settings().get("max_chars_per_player") or 0))
    return templates.TemplateResponse(request, "player/dashboard.html", _ctx(
        request, needs=needs, groups=groups, characters=chars, slots_used=have, slot_cap=cap,
        at_cap=bool(cap and have >= cap)))


@router.get("/characters/new", response_class=HTMLResponse)
async def character_new(request: Request, user: dict = Depends(require_auth)):
    preview = None
    if request.session.get("is_dev") and request.query_params.get("preview"):
        q = request.query_params
        preview = {}
        if q.get("im") in ("on", "off"):
            preview["in_memoriam_enabled"] = 1 if q["im"] == "on" else 0
        if q.get("ruleset") in ("standard", "homebrew"):
            preview["active_ruleset"] = q["ruleset"]
        if q.get("mode") in ("guided", "open"):
            preview["creation_mode"] = q["mode"]
        if q.get("sheet") in ("full", "short"):
            preview["require_sheet_on_create"] = 1 if q["sheet"] == "full" else 0
        _preview.set(preview)
    elif not request.session.get("is_dev"):
        capped = _player_at_cap(str(user["id"]))
        if capped:
            request.session["flash"] = [{"kind": "error",
                "message": f"You've reached the {capped}-character limit for this chronicle."}]
            return RedirectResponse(url="/characters", status_code=303)
    return templates.TemplateResponse(request, "player/character_create.html", _ctx(
        request, clans=_CLANS, predator_types=_available_predator_types(),
        covenants=_COVENANTS, v5_attributes=_V5_ATTRIBUTES, v5_skills=_V5_SKILLS,
        v5_disciplines=_V5_DISCIPLINES, clan_disciplines=_CLAN_DISCIPLINES,
        errors=[], form={}, preview=preview, **_wizard_extras()))


def _people(char):
    from .. import companions as cp
    with get_db() as conn:
        seen, people = set(), []
        for k in (cp.list_for(conn, char["id"]) if char.get("is_approved") else []):
            if k.get("group_name"):
                if k["group_name"] in seen:
                    continue
                seen.add(k["group_name"])
            people.append(k)
        return {"people": people, "to_build": cp.to_build(conn, char)}


def _bg_blanks(char):
    from .. import blanking
    with get_db() as conn:
        return blanking.character_backgrounds(conn, char) if char.get("is_approved") else []


@router.get("/characters/{character_id}", response_class=HTMLResponse)
async def character_detail(request: Request, character_id: int,
                           user: dict = Depends(require_auth)):
    with get_db() as conn:
        char = get_character_for_player(conn, character_id, user["id"])
    if not char:
        raise HTTPException(status_code=404)
    return templates.TemplateResponse(request, "player/character_detail.html", _ctx(
        request, c=char, state=char_state(char), sheet=char.get("sheet_json") or {}, bg_blanks=_bg_blanks(char), **_people(char),
        today=__import__('chargen.predator', fromlist=['today']).today(),
        curse_bane=next(((e.get('detail') + (' (half severity)' if 'Caitiff' in e.get('name', '') else ''), (_v5.V5_CLAN_INFO.get(_v5.clan_slug(e.get('detail') or '')) or {}).get('bane'))
                         for e in (char.get('sheet_json') or {}).get('flaws', []) if isinstance(e, dict) and str(e.get('name', '')).startswith('Clan Curse') and e.get('detail')), None),
        clan_bane=(_v5.V5_CLAN_INFO.get(_v5.clan_slug(char.get("clan") or "")) or {}).get("bane")))


@router.post("/characters/{character_id}/backgrounds/blank")
async def blank_background(request: Request, character_id: int, user: dict = Depends(require_auth),
                           _: None = Depends(csrf_protect)):
    from .. import blanking
    form = await request.form()
    with get_db() as conn:
        char = get_character_for_player(conn, character_id, user["id"])
        if not char:
            raise HTTPException(status_code=404)
        try:
            msg, kind = blanking.blank_character(conn, char, form.get("name") or "", int(form.get("dots") or 1), str(user["id"])), "success"
        except (ValueError, TypeError) as e:
            msg, kind = str(e) or "Check the number of dots.", "error"
    request.session["flash"] = [{"kind": kind, "message": msg}]
    return RedirectResponse(url=f"/characters/{character_id}", status_code=303)


# ── After creation: narrative edits only (stats move via approved XP spends) ──

# Fields a player may edit at any time. Traits, disciplines, merits/flaws, XP and
# clan/tier are deliberately NOT here: once a character is approved those change
# only through an approved XP spend (handled by the XP tracker, not this project).
ABOUT_FIELDS = ("concept", "sire", "covenant", "ambition", "desire", "profession",
                "pronouns", "backstory", "profile_blurb")
ABOUT_INT_FIELDS = ("true_age", "apparent_age")
_ABOUT_MAX = {"pronouns": 60, "profession": 80}


@router.post("/characters/{character_id}/about", response_class=HTMLResponse)
async def character_about_save(request: Request, character_id: int,
                               user: dict = Depends(require_auth),
                               _: None = Depends(csrf_protect)):
    with get_db() as conn:
        char = get_character_for_player(conn, character_id, user["id"])
    if not char:
        raise HTTPException(status_code=404)
    if not char.get("is_approved") and char.get("review_started_at"):
        request.session["flash"] = [{"kind": "error",
            "message": "Staff is reviewing this character — edits are locked until they finish."}]
        return RedirectResponse(url=f"/characters/{character_id}", status_code=303)
    form = await request.form()
    updates: dict = {f: ((form.get(f) or "").strip()[:_ABOUT_MAX.get(f, 5000)] or None)
                     for f in ABOUT_FIELDS}
    for f in ABOUT_INT_FIELDS:
        updates[f] = form_int(form.get(f), 0, lo=0, hi=100000) or None
    with get_db() as conn:
        update_character(conn, character_id, **updates)
    request.session["flash"] = [{"kind": "success", "message": "Character details updated."}]
    return RedirectResponse(url=f"/characters/{character_id}", status_code=303)


# ── Printing: print-optimised page + the official V5 fillable PDF ─────────────

def pdf_response(char: dict):
    from fastapi.responses import Response
    from ..pdf_sheet import fill_character_pdf
    safe = "".join(c for c in (char.get("name") or "character")
                   if c.isalnum() or c in " -_").strip() or "character"
    return Response(content=fill_character_pdf(char), media_type="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="{safe}.pdf"'})


@router.get("/characters/{character_id}/print", response_class=HTMLResponse)
async def character_print(request: Request, character_id: int, user: dict = Depends(require_auth)):
    with get_db() as conn:
        char = get_character_for_player(conn, character_id, user["id"])
    if not char:
        raise HTTPException(status_code=404)
    return templates.TemplateResponse(request, "player/character_print.html", _ctx(
        request, char=char, v5_attributes=_V5_ATTRIBUTES, v5_skills=_V5_SKILLS,
        v5_disciplines=_V5_DISCIPLINES, back_url=f"/characters/{character_id}"))


def export_response(char: dict, kind: str):
    import json
    from fastapi.responses import Response
    from ..exports import foundry_json, inconnu_json, safe_filename
    data = inconnu_json(char) if kind == "inconnu" else foundry_json(char)
    suffix = "inconnu" if kind == "inconnu" else "foundry"
    return Response(content=json.dumps(data, indent=2), media_type="application/json",
                    headers={"Content-Disposition": f'attachment; filename="{safe_filename(char)}-{suffix}.json"'})


@router.get("/characters/{character_id}/export/{kind}.json")
async def character_export(character_id: int, kind: str, user: dict = Depends(require_auth)):
    if kind not in ("inconnu", "foundry"):
        raise HTTPException(status_code=404)
    with get_db() as conn:
        char = get_character_for_player(conn, character_id, user["id"])
    if not char:
        raise HTTPException(status_code=404)
    return export_response(char, kind)


@router.get("/characters/{character_id}/sheet.pdf")
async def character_sheet_pdf(character_id: int, user: dict = Depends(require_auth)):
    with get_db() as conn:
        char = get_character_for_player(conn, character_id, user["id"])
    if not char:
        raise HTTPException(status_code=404)
    return pdf_response(char)
