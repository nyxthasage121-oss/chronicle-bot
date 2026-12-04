"""db.py — chargen database layer (extracted from Enoch's db.py).

Local SQLite files use the stdlib sqlite3 driver; only a Turso URL
(libsql:// or https://) uses libsql-experimental. We keep local files on
stdlib sqlite3 on purpose: libsql's Connection is a compiled type that
rejects a custom row_factory on some Python builds, which crash-loops boot.
"""
import json
import logging
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

import sqlite3  # stdlib — drives local SQLite files (reliable row_factory)

try:
    import libsql_experimental as libsql
except ModuleNotFoundError:
    libsql = sqlite3  # type: ignore[assignment]  # libsql only used for Turso URLs

from .config import settings

log = logging.getLogger(__name__)

MIGRATIONS_DIR = Path(__file__).parent.parent / "migrations"



# ── Utilities ─────────────────────────────────────────────────────────────────

def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _row_factory(cursor, row):
    """Convert libsql tuple rows to plain dicts keyed by column name."""
    return {col[0]: row[idx] for idx, col in enumerate(cursor.description)}


def _j(value) -> str:
    """Serialize value to compact JSON string."""
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _parse(row: dict | None, *fields: str) -> dict | None:
    """In-place parse JSON string fields; return row unchanged if None."""
    if row is None:
        return None
    for f in fields:
        if isinstance(row.get(f), str):
            try:
                row[f] = json.loads(row[f])
            except (json.JSONDecodeError, TypeError):
                pass
    return row


# ── Connection ────────────────────────────────────────────────────────────────

def _connect():
    url   = settings.DATABASE_URL
    token = settings.TURSO_AUTH_TOKEN
    if url.startswith("libsql") or url.startswith("https://"):
        # Turso (remote) — the only path that needs libsql-experimental.
        conn = libsql.connect(database=url, auth_token=token)
    else:
        # Local SQLite file → stdlib sqlite3. libsql's Connection rejects
        # `conn.row_factory = ...` on some Python builds (a compiled type with
        # no __dict__), which crash-loops the app on boot. stdlib sqlite3
        # supports the custom row_factory and is correct for local files.
        conn = sqlite3.connect(url)
    conn.row_factory = _row_factory
    return conn


@contextmanager
def get_db():
    """Yield a libsql connection; commit on success, rollback on error."""
    conn = _connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        raise
    finally:
        conn.close()


# ── Migrations ────────────────────────────────────────────────────────────────


from .settings_enums import CREATION_MODES, RULESETS  # noqa: E402


# ── Migrations ────────────────────────────────────────────────────────────────

def _statements(sql: str):
    """Split a SQL script on statement boundaries (sqlite3.complete_statement
    copes with semicolons inside strings / JSON, unlike a naive split)."""
    buf = ""
    for line in sql.splitlines(keepends=True):
        if not buf and (not line.strip() or line.lstrip().startswith("--")):
            continue
        buf += line
        if sqlite3.complete_statement(buf):
            yield buf.strip()
            buf = ""
    if buf.strip():
        yield buf.strip()


def run_migrations() -> None:
    """Apply pending numbered *.sql files; each file + its bookkeeping row
    commit together or roll back together."""
    with get_db() as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS _migrations ("
                     "filename TEXT PRIMARY KEY, "
                     "applied_at TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')))")
    with get_db() as conn:
        applied = {r["filename"] for r in conn.execute("SELECT filename FROM _migrations").fetchall()}
    for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
        if path.name in applied:
            continue
        log.info("Applying migration: %s", path.name)
        try:
            with get_db() as conn:
                conn.execute("BEGIN")
                for stmt in _statements(path.read_text(encoding="utf-8")):
                    conn.execute(stmt)
                conn.execute("INSERT INTO _migrations (filename) VALUES (?)", (path.name,))
        except Exception:
            log.exception("Migration %s failed and was rolled back", path.name)
            raise


# ── Players ───────────────────────────────────────────────────────────────────

def get_player(conn, discord_id: str) -> dict | None:
    return conn.execute("SELECT * FROM player_profiles WHERE discord_id=?",
                        (str(discord_id),)).fetchone()


def upsert_player(conn, discord_id: str, username: str) -> dict:
    now = _now()
    conn.execute("""
        INSERT INTO player_profiles (discord_id, username, created_at, updated_at)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(discord_id) DO UPDATE SET
            username = excluded.username, updated_at = excluded.updated_at
    """, (str(discord_id), username, now, now))
    return get_player(conn, discord_id)


# ── Dev-site members (owner-invited) ──────────────────────────────────────────

def list_dev_members(conn) -> list[dict]:
    return conn.execute("""
        SELECT d.*, pp.username FROM dev_members d
        LEFT JOIN player_profiles pp ON pp.discord_id = d.discord_id
        ORDER BY d.created_at
    """).fetchall()


def is_dev_member(conn, discord_id: str) -> bool:
    return conn.execute("SELECT 1 FROM dev_members WHERE discord_id=?",
                        (str(discord_id),)).fetchone() is not None


def add_dev_member(conn, discord_id: str, label: str | None, invited_by: str) -> None:
    discord_id = str(discord_id).strip()
    if not discord_id.isdigit():
        raise ValueError("Enter a numeric Discord user ID.")
    conn.execute("INSERT OR REPLACE INTO dev_members (discord_id, label, invited_by) VALUES (?,?,?)",
                 (discord_id, (label or "").strip() or None, str(invited_by)))
    write_audit(conn, invited_by, "dev_invite", "dev_member", None, after={"discord_id": discord_id})


def remove_dev_member(conn, discord_id: str, actor_id: str) -> None:
    conn.execute("DELETE FROM dev_members WHERE discord_id=?", (str(discord_id),))
    write_audit(conn, actor_id, "dev_remove", "dev_member", None, after={"discord_id": str(discord_id)})


# ── Characters ────────────────────────────────────────────────────────────────

def _enrich_char(row: dict | None) -> dict | None:
    row = _parse(row, "sheet_json", "in_memoriam")
    if row and isinstance(row.get("sheet_json"), str) and row["sheet_json"].strip():
        # Stored sheet isn't valid JSON: show an empty sheet, but keep the text so a
        # save can't silently destroy it (see update_character).
        row["sheet_corrupt"] = True
        row["sheet_raw"] = row["sheet_json"]
    if row:
        # Lazy schema migration — bumps legacy sheets up to the current
        # version on every read. Lives in sheet_migrations.py to keep
        # the chain isolated and individually testable.
        from .sheet_migrations import migrate_sheet
        row["sheet_json"] = migrate_sheet(row.get("sheet_json") or {})
        row["xp_available"] = row["xp_total"] - row["xp_spent"]
    return row


def get_character(conn, character_id: int) -> dict | None:
    return _enrich_char(
        conn.execute("SELECT * FROM characters WHERE id=?", (character_id,)).fetchone()
    )


def get_character_for_player(conn, character_id: int, discord_id: str) -> dict | None:
    """Ownership-gated fetch — returns None if character belongs to someone else."""
    return _enrich_char(
        conn.execute(
            "SELECT * FROM characters WHERE id=? AND discord_id=?",
            (character_id, discord_id)
        ).fetchone()
    )


def list_player_characters(conn, discord_id: str, *, include_mawla: bool = False) -> list[dict]:
    """A player's own characters. Mawla sheets (built for a Retainer/Mawla entry) are left out unless asked for."""
    rows = conn.execute(
        "SELECT * FROM characters WHERE discord_id=?" + ("" if include_mawla else " AND mawla_of_character_id IS NULL")
        + " ORDER BY name", (discord_id,)
    ).fetchall()
    return [_enrich_char(r) for r in rows]


def count_active_player_characters(conn, discord_id: str) -> int:
    """Count a player's characters that occupy a 'slot' for the per-player
    cap: active + pending (awaiting approval). Drafts, retired, and Final
    Death characters don't count."""
    row = conn.execute("""
        SELECT COUNT(*) AS n FROM characters
        WHERE discord_id=? AND COALESCE(is_draft, 0)=0 AND mawla_of_character_id IS NULL
          AND status NOT IN ('retired', 'dead')
    """, (str(discord_id),)).fetchone()
    return int(row["n"]) if row else 0


def create_character(
    conn,
    discord_id: str,
    name: str,
    clan: str,
    predator_type: str | None = None,
    concept: str | None = None,
    sire: str | None = None,
    covenant: str | None = None,
    sheet_json: dict | None = None,
    has_ingrained_flaw: bool = False,
    character_type: str = "kindred",
    ghoul_regnant: str | None = None,
) -> dict:
    now = _now()
    if character_type not in ("kindred", "mortal", "ghoul"):
        character_type = "kindred"
    cur = conn.execute("""
        INSERT INTO characters
            (discord_id, name, clan, predator_type, concept, sire, covenant,
             sheet_json, has_ingrained_flaw,
             character_type, ghoul_regnant,
             created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        discord_id, name, clan, predator_type, concept, sire, covenant,
        _j(sheet_json or {}), int(has_ingrained_flaw),
        character_type, ghoul_regnant,
        now, now,
    ))
    return get_character(conn, cur.lastrowid)


def update_character(conn, character_id: int, **fields) -> dict:
    """Update whitelisted character fields."""
    ALLOWED = {
        "name", "clan", "predator_type", "concept", "sire", "covenant",
        "sheet_json", "status", "is_approved", "approved_by", "approved_at",
        "retirement_eligible_at", "retirement_warned_at", "has_ingrained_flaw", "ingrained_xp_used",
        "profile_image_url", "profile_blurb", "rejection_reason", "rejected_at",
        "character_type", "ghoul_regnant", "domitor_clan", "predator_available_at",
        "is_draft", "submission_notes", "mawla_of_character_id",
        "character_tier", "ancilla_mode",
        "im_generation", "im_discipline_spread", "in_memoriam",
        "ambition", "desire", "profession",
        "true_age", "apparent_age", "pronouns", "backstory",
        "st_notes", "retired_at",
        # Migration 018 — profile lock + ingrained discipline tracking
        "profile_locked", "ingrained_discipline",
        # Migration 026 — post-wizard sheet-completion flag (replaces the
        # old `_post_wizard` sentinel that lived inside sheet_json)
        "post_wizard",
        # Migration 059 — hide a character from the public directory
        "directory_hidden", "sheet_backup",
    }
    # JSON-serialize the in-memoriam blob before persistence
    if "in_memoriam" in fields and isinstance(fields["in_memoriam"], (dict, list)):
        fields = dict(fields)
        fields["in_memoriam"] = _j(fields["in_memoriam"])
    safe = {k: v for k, v in fields.items() if k in ALLOWED}
    if not safe:
        return get_character(conn, character_id)
    if "sheet_json" in safe and isinstance(safe["sheet_json"], dict):
        safe["sheet_json"] = _j(safe["sheet_json"])
    if "sheet_json" in safe:
        old = conn.execute("SELECT sheet_json, sheet_backup FROM characters WHERE id=?",
                           (character_id,)).fetchone()
        if old and old["sheet_json"] and not old["sheet_backup"]:
            try:
                ok = isinstance(json.loads(old["sheet_json"]), dict)
            except (ValueError, TypeError):
                ok = False
            if not ok:      # about to overwrite damaged data — keep a copy
                safe["sheet_backup"] = old["sheet_json"]
    safe["updated_at"] = _now()
    sets   = ", ".join(f"{k}=?" for k in safe)
    params = list(safe.values()) + [character_id]
    conn.execute(f"UPDATE characters SET {sets} WHERE id=?", params)
    return get_character(conn, character_id)


def delete_character(conn, character_id: int) -> None:
    conn.execute("DELETE FROM characters WHERE id=?", (character_id,))


def list_characters(conn, *, queue: str | None = None) -> list[dict]:
    """Staff/dev listing with the owner's username. queue: 'pending' (submitted,
    awaiting review), 'drafts', 'approved', or None for everything."""
    where = {
        "pending":  "WHERE COALESCE(c.is_draft,0)=0 AND c.is_approved=0",
        "drafts":   "WHERE COALESCE(c.is_draft,0)=1 AND c.is_approved=0",
        "approved": "WHERE c.is_approved=1",
    }.get(queue or "", "")
    rows = conn.execute(f"""
        SELECT c.*, pp.username AS player_username
        FROM characters c LEFT JOIN player_profiles pp ON pp.discord_id = c.discord_id
        {where} ORDER BY c.updated_at DESC
    """).fetchall()
    return [_enrich_char(r) for r in rows]


def chargen_stats(conn) -> dict:
    """Counts for the staff / dev dashboards."""
    def n(sql, *a):
        return int(conn.execute(sql, a).fetchone()["n"])
    by_tier = {r["t"]: r["n"] for r in conn.execute(
        "SELECT COALESCE(character_tier,'—') AS t, COUNT(*) AS n FROM characters "
        "WHERE COALESCE(is_draft,0)=0 GROUP BY 1").fetchall()}
    return {
        "pending":  n("SELECT COUNT(*) AS n FROM characters WHERE COALESCE(is_draft,0)=0 AND is_approved=0"),
        "returned": n("SELECT COUNT(*) AS n FROM characters WHERE is_approved=0 AND rejected_at IS NOT NULL"),
        "drafts":   n("SELECT COUNT(*) AS n FROM characters WHERE COALESCE(is_draft,0)=1 AND rejected_at IS NULL AND is_approved=0"),
        "approved": n("SELECT COUNT(*) AS n FROM characters WHERE is_approved=1"),
        "players":  n("SELECT COUNT(*) AS n FROM player_profiles"),
        "im_characters": n("SELECT COUNT(*) AS n FROM characters WHERE ancilla_mode='in_memoriam'"),
        "by_tier":  by_tier,
    }


def start_review(conn, character_id: int, reviewer_id: str) -> None:
    conn.execute("UPDATE characters SET review_started_at=?, review_started_by=? WHERE id=? AND review_started_at IS NULL",
                 (_now(), reviewer_id, character_id))


def approve_character(conn, character_id: int, reviewer_id: str) -> dict:
    """Approve a character. Leftover starting XP (pool − spent) is recorded on
    the character as creation_xp so a downstream XP tracker can carry it over."""
    now = _now()
    conn.execute("""
        UPDATE characters SET is_approved=1, status='active', approved_by=?, approved_at=?,
            updated_at=?, review_started_at=NULL, review_started_by=NULL,
            rejection_reason=NULL, rejected_at=NULL
        WHERE id=?
    """, (reviewer_id, now, now, character_id))
    char = get_character(conn, character_id)
    sheet = char.get("sheet_json") if isinstance(char.get("sheet_json"), dict) else {}
    try:
        spent = int(sheet.get("xp_spent") or 0)
        pool = sheet.get("starting_xp_pool")
        tier_pool = (tier_budget(get_settings(conn), char.get("character_tier")) or {}).get("xp", 0) \
            if char.get("character_type") == "kindred" else 0
        bonus = conn.execute("SELECT COALESCE(SUM(amount),0) AS n FROM legacy_bonuses WHERE reserved_for_character_id=? AND status='reserved'",
                             (character_id,)).fetchone()["n"]
        if pool is None:
            pool = tier_pool + bonus
        elif char.get("ancilla_mode") != "in_memoriam" and char.get("character_type") == "kindred":
            pool = min(int(pool), int(tier_pool) + int(bonus))      # never trust a larger pool than the rules give
        left = max(0, int(pool or 0) - spent)
    except (TypeError, ValueError):
        left = 0
    try:
        from .legacy import consume
        consume(conn, character_id, reviewer_id)
    except Exception as exc:                            # noqa: BLE001 — never block an approval on bookkeeping,
        from .system import record_error                # but make sure staff see it on the Errors page
        record_error(exc, f"approve character {character_id}: retirement bonus", "INTERNAL")
    conn.execute("UPDATE characters SET creation_xp=? WHERE id=?", (left, character_id))
    write_audit(conn, reviewer_id, "approve_character", "character", character_id,
                after={"is_approved": 1, "creation_xp": left})
    from . import notify
    notify.send(conn, char["discord_id"], f"✅ {char['name']} approved",
                "Your Mawla sheet is approved." if char.get("mawla_of_character_id") else "Staff approved your character. It's now active.",
                f"/characters/{character_id}")
    return get_character(conn, character_id)


def reject_character(conn, character_id: int, reviewer_id: str, reason: str) -> dict:
    now = _now()
    conn.execute("""
        UPDATE characters SET status='pending', is_approved=0, is_draft=1, approved_by=NULL, approved_at=NULL,
            review_started_at=NULL, review_started_by=NULL,
            rejection_reason=?, rejected_at=?, updated_at=? WHERE id=?
    """, (reason, now, now, character_id))
    write_audit(conn, reviewer_id, "reject_character", "character", character_id,
                after={"status": "pending", "reason": reason})
    from . import notify
    ch = get_character(conn, character_id)
    notify.send(conn, ch["discord_id"], f"📋 {ch['name']} sent back", f"Staff returned it with a note: {reason}", f"/characters/{character_id}")
    return ch


def list_audit(conn, limit: int = 40) -> list[dict]:
    return conn.execute("SELECT * FROM audit_log ORDER BY id DESC LIMIT ?", (limit,)).fetchall()


# ── Chronicle settings ────────────────────────────────────────────────────────

# Per-tier budget defaults used when the chronicle is on the standard
# ruleset or hasn't customized that tier yet. Values reflect V5 RAW
# starting allotments for each character archetype.
#
# Kindred tiers map to V5's Sea of Time (Corebook p.130). The "xp" here is the
# STANDARD-ruleset finishing-touches pool the wizard hands the player — and the
# SINGLE source of truth: the wizard no longer layers any bonus on top, so the
# Sea-of-Time advantage of an older Kindred is baked straight into this number.
#   fledgling — Childer, embraced last 15 yr. Baseline: 0 finishing XP. BP 1.
#   thinblood — variant of Fledgling. 14th-16th gen, BP 0, no clan disciplines
#               (uses Alchemy instead). Plus 1-3 Thin-Blood Merits + matching
#               Thin-Blood Flaws on top of the standard 7 advantage / 2 flaw
#               allocation — Steward verifies at approval. Same 0 baseline.
#   neonate   — embraced 1940 to a decade ago. BP 1. 15 XP (V5 RAW finishing
#               touches — the standard starting vampire).
#   ancilla   — embraced 1780-1940. BP 2. 35 XP (Sea-of-Time bonus for age),
#               plus +2 advantages / +2 flaws / -1 Humanity over baseline.
#   mortal / ghoul — non-Kindred archetypes: 0 finishing XP.
#
# The "merits + advantages + backgrounds" total is the V5 RAW pool of
# 7 advantage points; the split into three buckets is for the wizard
# sidebar (combined-pool admin override since Steward UX revision).
def _load_cc_xp() -> dict:
    import json
    from pathlib import Path
    return json.loads((Path(__file__).parent.parent / "packages" / "rules" / "cc_xp.json")
                      .read_text(encoding="utf-8"))


_CC_XP = _load_cc_xp()
# Most unspent Starting XP a character may carry out of creation.
MAX_BANKED_XP: int = int(_CC_XP["max_banked_xp"])

_TIER_DEFAULTS = {
    "mortal":    {"xp": _CC_XP["budgets"]["mortal"],  "merits": 2, "advantages": 2, "backgrounds": 3, "flaw_cap": 2},
    "ghoul":     {"xp": _CC_XP["budgets"]["ghoul"],  "merits": 2, "advantages": 2, "backgrounds": 3, "flaw_cap": 2},
    # Childer / Fledgling — baseline Kindred, no Sea of Time XP bonus.
    "fledgling": {"xp": _CC_XP["budgets"]["fledgling"],  "merits": 2, "advantages": 2, "backgrounds": 3, "flaw_cap": 2},
    # Thin-Blood — same XP as Fledgling but uses Alchemy instead of
    # in-clan Disciplines. Steward verifies the 1-3 Thin-Blood
    # Merits/Flaws at approval — they don't eat the standard pool.
    "thinblood": {"xp": _CC_XP["budgets"]["thinblood"],  "merits": 2, "advantages": 2, "backgrounds": 3, "flaw_cap": 2},
    "neonate":   {"xp": _CC_XP["budgets"]["neonate"], "merits": 2, "advantages": 2, "backgrounds": 3, "flaw_cap": 2},
    # Standard Ancilla take 3 Flaw dots (no Archaic requirement is enforced).
    "ancilla":   {"xp": _CC_XP["budgets"]["ancilla"], "merits": 3, "advantages": 3, "backgrounds": 3, "flaw_cap": 3},
}


def tier_budget(settings: dict | None, tier: str) -> dict:
    """Return the active budget for a tier.

    Per-tier overrides in homebrew_tier_budgets apply ONLY under the
    'homebrew' ruleset. Under 'standard' the function returns pure V5 RAW
    defaults and ignores any stored overrides — flipping to Standard is the
    "reset to RAW" switch. In Memoriam is orthogonal to budgets (it only adds
    the Ancilla Era-Builder choice), so it does NOT cause overrides to apply:
    a Standard + In Memoriam chronicle still gets RAW defaults here. Falls
    back to defaults for partial or missing overrides.

    NOTE: the staff admin per-tier-budget table is shown only under Homebrew
    for exactly this reason — keep that x-show in sync with this gating."""
    tier_key = (tier or "neonate").lower()
    defaults = dict(_TIER_DEFAULTS.get(tier_key, _TIER_DEFAULTS["neonate"]))
    if not settings:
        return defaults
    # Standard ruleset = pure V5 RAW — ignore any stored overrides
    # entirely so chronicles can "reset" by flipping to standard.
    ruleset = settings.get("active_ruleset") or "standard"
    if ruleset == "standard":
        return defaults
    overrides = settings.get("homebrew_tier_budgets") or {}
    tier_overrides = overrides.get(tier_key) if isinstance(overrides, dict) else None
    if not isinstance(tier_overrides, dict):
        return defaults
    # Merge each field separately so a partial override (only xp set,
    # everything else from defaults) works cleanly.
    out = dict(defaults)
    for key in ("xp", "merits", "advantages", "backgrounds", "flaw_cap"):
        if key in tier_overrides:
            try:
                out[key] = int(tier_overrides[key])
            except (TypeError, ValueError):
                pass
    return out


# Which clans are "Low" varies by domain (Core, Low Clan loresheet). Caitiff and
# thin-bloods are clanless and are never High or Low. Staff can change the list.
DEFAULT_LOW_CLANS = ["gangrel", "nosferatu", "ministry", "banu-haqim",
                     "tremere", "ravnos", "salubri", "malkavian"]
LOW_HIGH_CLANS = ["banu-haqim", "brujah", "gangrel", "hecata", "lasombra", "malkavian",
                  "ministry", "nosferatu", "ravnos", "salubri", "toreador", "tremere",
                  "tzimisce", "ventrue"]


def creation_max_dots(settings: dict | None) -> int:
    """Highest rating allowed in any trait at creation (default 4, range 1-5)."""
    try:
        return max(1, min(5, int((settings or {}).get("creation_max_dots", 4))))
    except (TypeError, ValueError):
        return 4


def creation_max_disc(settings: dict | None) -> int:
    """Highest Discipline rating at creation (default 4, range 1-5)."""
    try:
        return max(1, min(5, int((settings or {}).get("creation_max_disc", 4))))
    except (TypeError, ValueError):
        return 4


def low_clans(settings: dict | None) -> list[str]:
    """Slugs of the clans staff count as Low (default list when unset)."""
    val = (settings or {}).get("low_clans")
    if isinstance(val, list):
        return [c for c in val if c in LOW_HIGH_CLANS]
    return list(DEFAULT_LOW_CLANS)


def low_clans_from_form(form) -> list[str] | None:
    """Read the staff checkbox group; None when the form didn't include it."""
    if form.get("low_clans_present") != "1":
        return None
    return [c for c in LOW_HIGH_CLANS if form.get(f"low_clan_{c}") == "on"]


def get_settings(conn) -> dict | None:
    row = conn.execute("SELECT * FROM chronicle_settings WHERE id=1").fetchone()
    return _parse(row, "revenant_families", "homebrew_tier_budgets",
                  "unlocked_predator_types", "low_clans", "disabled_books", "banned_items")


def upsert_settings(conn, actor_id: str | None = None, **kwargs) -> dict:
    ALLOWED = {
        "require_sheet_on_create", "revenants_enabled", "revenant_families",
        "active_ruleset", "homebrew_tier_budgets", "unlocked_predator_types",
        "max_chars_per_player", "in_memoriam_enabled", "creation_mode",
        "optional_occult_rules", "low_clans", "creation_max_dots", "creation_max_disc",
        "disabled_books", "banned_items", "xp_cap_enabled", "xp_cap_amount", "coterie_max_members", "coterie_free_dots_per_member", "coterie_small_group_bonus", "coterie_bonus_pool", "coterie_flaw_cap", "coterie_domain_creation_cap", "coterie_personal_dots_cap", "coterie_donation_cap", "coterie_multi_allowed", "predator_delay_days", "loresheet_limit_enabled", "loresheet_limit", "homebrew_animals_enabled", "mawlai_group_size", "notify_enabled", "notify_dm", "retirement_forced_days", "legacy_mode", "legacy_amount", "legacy_percent", "legacy_nights", "legacy_max", "legacy_per_night", "legacy_night_cap", "site_mode", "rack_enabled", "claim_reminder_hours", "coterie_min_members",
    }
    # Back-compat: 'in_memoriam' was a discrete active_ruleset value before
    # migration 040. It's now an orthogonal flag — translate a legacy POST
    # (Standard base + In Memoriam on) so old callers and stored rows don't error.
    if kwargs.get("active_ruleset") == "in_memoriam":
        kwargs = dict(kwargs)
        kwargs["active_ruleset"] = "standard"
        kwargs.setdefault("in_memoriam_enabled", 1)
    # Validate ruleset before persisting — guard against typo'd POSTs.
    if "active_ruleset" in kwargs and kwargs["active_ruleset"] not in RULESETS:
        raise ValueError(f"Unknown ruleset: {kwargs['active_ruleset']!r}")
    if "creation_mode" in kwargs and kwargs["creation_mode"] not in CREATION_MODES:
        raise ValueError(f"Unknown creation_mode: {kwargs['creation_mode']!r}")
    # Serialize lists/dicts before insert (revenant_families is a JSON column)
    safe_raw = {k: v for k, v in kwargs.items() if k in ALLOWED}
    if "revenant_families" in safe_raw and isinstance(safe_raw["revenant_families"], (list, dict)):
        safe_raw["revenant_families"] = _j(safe_raw["revenant_families"])
    if "homebrew_tier_budgets" in safe_raw and isinstance(safe_raw["homebrew_tier_budgets"], (list, dict)):
        safe_raw["homebrew_tier_budgets"] = _j(safe_raw["homebrew_tier_budgets"])
    for _k in ("disabled_books", "banned_items"):
        if _k in safe_raw and isinstance(safe_raw[_k], (list, dict)):
            safe_raw[_k] = _j(safe_raw[_k])
    if "low_clans" in safe_raw and isinstance(safe_raw["low_clans"], (list, dict)):
        safe_raw["low_clans"] = _j(safe_raw["low_clans"])
    if "unlocked_predator_types" in safe_raw and isinstance(safe_raw["unlocked_predator_types"], (list, dict)):
        safe_raw["unlocked_predator_types"] = _j(safe_raw["unlocked_predator_types"])
    kwargs = safe_raw
    safe = {k: v for k, v in kwargs.items() if k in ALLOWED}
    if not safe:
        return get_settings(conn)
    safe["updated_at"] = _now()
    before = get_settings(conn) or {}
    if not before:
        safe.setdefault("server_start_date", _now()[:10])
        cols         = ", ".join(["id"] + list(safe.keys()))
        placeholders = "1, " + ", ".join("?" * len(safe))
        conn.execute(
            f"INSERT INTO chronicle_settings ({cols}) VALUES ({placeholders})",
            list(safe.values())
        )
    else:
        sets = ", ".join(f"{k}=?" for k in safe)
        conn.execute(
            f"UPDATE chronicle_settings SET {sets} WHERE id=1", list(safe.values())
        )
    after = get_settings(conn)
    # Audit chronicle setting changes — only log fields that actually
    # changed so the audit row stays compact + searchable.
    if actor_id and after is not None:
        changed = {k: after.get(k) for k in safe.keys()
                   if k != "updated_at" and before.get(k) != after.get(k)}
        if changed:
            write_audit(conn, actor_id, "upsert_settings", "chronicle_settings", 1,
                        after=changed)
    return after


# ── Restrictions + audit ─────────────────────────────────────────────────────

def get_restriction(conn, component_type: str, component_id: str,
                    mode: str) -> dict | None:
    return conn.execute(
        "SELECT * FROM chronicle_restrictions "
        "WHERE component_type=? AND component_id=? AND mode=?",
        (component_type, component_id, mode),
    ).fetchone()


def is_component_allowed(conn, component_type: str, component_id: str,
                         default_restricted: set[str] | None = None) -> bool:
    """Decide whether a component is allowed in this chronicle.

    For components in `default_restricted` (per-type Python constants):
        allowed iff there's an 'unlocked' row.
    Otherwise:
        allowed iff there's NO 'banned' row.

    This dual model lets the same table express both "ban this normally-
    allowed thing" and "unlock this normally-banned thing"."""
    default_restricted = default_restricted or set()
    if component_id in default_restricted:
        return get_restriction(conn, component_type, component_id, "unlocked") is not None
    return get_restriction(conn, component_type, component_id, "banned") is None


def set_restriction(conn, component_type: str, component_id: str, mode: str,
                    reason: str | None = None, updated_by: str | None = None) -> None:
    """Upsert a chronicle_restrictions row; mode is 'banned' or 'unlocked'."""
    if mode not in ("banned", "unlocked"):
        raise ValueError(f"mode must be 'banned' or 'unlocked', got {mode!r}")
    now = _now()
    if get_restriction(conn, component_type, component_id, mode):
        conn.execute(
            "UPDATE chronicle_restrictions SET reason=?, updated_by=?, updated_at=? "
            "WHERE component_type=? AND component_id=? AND mode=?",
            (reason, updated_by, now, component_type, component_id, mode))
    else:
        conn.execute(
            "INSERT INTO chronicle_restrictions "
            "(component_type, component_id, mode, reason, updated_by, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (component_type, component_id, mode, reason, updated_by, now))
        write_audit(conn, updated_by, "set_restriction", "chronicle_restriction", None,
                    after={"component_type": component_type, "component_id": component_id, "mode": mode})


def clear_restriction(conn, component_type: str, component_id: str, mode: str,
                      actor_id: str | None = None) -> None:
    if not get_restriction(conn, component_type, component_id, mode):
        return
    conn.execute(
        "DELETE FROM chronicle_restrictions WHERE component_type=? AND component_id=? AND mode=?",
        (component_type, component_id, mode))
    write_audit(conn, actor_id, "clear_restriction", "chronicle_restriction", None,
                before={"component_type": component_type, "component_id": component_id, "mode": mode})


def predator_locks(conn) -> list[dict]:
    """Restricted predator types and whether this chronicle has unlocked each."""
    from .v5_traits import V5_RESTRICTED_PREDATOR_TYPES
    return [{"name": n, "unlocked": get_restriction(conn, "predator_type", n, "unlocked") is not None}
            for n in V5_RESTRICTED_PREDATOR_TYPES]


def apply_predator_unlocks(conn, form, actor_id: str) -> None:
    """Apply the `unlock_predator_<name>` checkboxes from a settings form."""
    from .v5_traits import V5_RESTRICTED_PREDATOR_TYPES
    for name in V5_RESTRICTED_PREDATOR_TYPES:
        if form.get(f"unlock_predator_{name}") == "on":
            set_restriction(conn, "predator_type", name, "unlocked",
                            reason="Staff unlock", updated_by=actor_id)
        else:
            clear_restriction(conn, "predator_type", name, "unlocked", actor_id=actor_id)


def write_audit(
    conn,
    actor_id: str,
    action: str,
    target_type: str,
    target_id: int | None = None,
    before: dict | None = None,
    after: dict | None = None,
) -> None:
    conn.execute("""
        INSERT INTO audit_log
            (actor_id, action, target_type, target_id, before_json, after_json, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
    """, (
        actor_id, action, target_type, target_id,
        _j(before) if before else None,
        _j(after)  if after  else None,
        _now(),
    ))




def purge_character(conn, character_id: int) -> None:
    """Delete a character and everything that hangs off it (foreign keys aren't enforced, so do it by hand).
    Any other character that was a Mawla sheet for this one goes too."""
    ids = [character_id] + [r["id"] for r in conn.execute("SELECT id FROM characters WHERE mawla_of_character_id=?", (character_id,))]
    tables = [r["name"] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
    marks = ",".join("?" * len(ids))
    for t in tables:
        if t in ("audit_log", "characters", "_migrations"):
            continue
        cols = {r["name"] for r in conn.execute(f"PRAGMA table_info({t})")}
        for col in ("character_id", "parent_character_id", "creditor_character_id", "debtor_character_id", "sheet_character_id", "sire_character_id"):
            if col in cols:
                if col in ("sheet_character_id", "sire_character_id"):
                    conn.execute(f"UPDATE {t} SET {col}=NULL WHERE {col} IN ({marks})", ids)
                else:
                    conn.execute(f"DELETE FROM {t} WHERE {col} IN ({marks})", ids)
    conn.execute(f"UPDATE legacy_bonuses SET status='available', reserved_for_character_id=NULL WHERE reserved_for_character_id IN ({marks}) AND status='reserved'", ids)
    conn.execute(f"DELETE FROM legacy_bonuses WHERE source_character_id IN ({marks}) AND status!='used'", ids)
    conn.execute(f"DELETE FROM characters WHERE id IN ({marks})", ids)
