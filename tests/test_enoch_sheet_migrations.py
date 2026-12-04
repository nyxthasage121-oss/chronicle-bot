"""Ported from the Enoch repo's tests (same rules code). Tests for features this app dropped were left out."""
"""Regression tests for the in-blob sheet_json migration chain.

Each version bump gets a test here. The chain must be:
  * idempotent on already-current sheets
  * safe on None / empty / wrong-shape input
  * non-destructive of existing data
"""
from chargen.sheet_migrations import (
    CURRENT_SHEET_VERSION,
    migrate_sheet,
    sheet_version,
    _VERSION_KEY,
)


def test_legacy_sheet_is_treated_as_v0():
    sheet = {"strength": 3, "auspex": 2}
    assert sheet_version(sheet) == 0


def test_migrate_stamps_current_version_on_legacy():
    sheet = {"strength": 3, "auspex": 2}
    migrated = migrate_sheet(sheet)
    assert migrated[_VERSION_KEY] == CURRENT_SHEET_VERSION
    # Data preserved
    assert migrated["strength"] == 3
    assert migrated["auspex"] == 2


def test_migrate_is_idempotent():
    sheet = {"strength": 3, _VERSION_KEY: CURRENT_SHEET_VERSION}
    once  = migrate_sheet(sheet)
    twice = migrate_sheet(once)
    assert once == twice
    assert twice[_VERSION_KEY] == CURRENT_SHEET_VERSION


def test_migrate_handles_none():
    out = migrate_sheet(None)
    assert isinstance(out, dict)
    assert out[_VERSION_KEY] == CURRENT_SHEET_VERSION


def test_migrate_handles_empty_dict():
    out = migrate_sheet({})
    assert out[_VERSION_KEY] == CURRENT_SHEET_VERSION


def test_migrate_handles_non_dict():
    # Defensive: a list or string shouldn't blow up the read path.
    assert migrate_sheet([1, 2, 3])[_VERSION_KEY] == CURRENT_SHEET_VERSION  # type: ignore[arg-type]


def test_migrate_handles_bogus_version_field():
    # If _schema_version is something unparseable, fall back to 0.
    sheet = {"strength": 3, _VERSION_KEY: "not-a-number"}
    assert sheet_version(sheet) == 0
    migrated = migrate_sheet(sheet)
    assert migrated[_VERSION_KEY] == CURRENT_SHEET_VERSION




def test_v2_strips_post_wizard_sentinel():
    """v1 -> v2 removes the legacy `_post_wizard` routing sentinel (it now
    lives in the characters.post_wizard column). Real sheet data is kept."""
    sheet = {"strength": 3, "_post_wizard": True, _VERSION_KEY: 1}
    migrated = migrate_sheet(sheet)
    assert "_post_wizard" not in migrated
    assert migrated[_VERSION_KEY] == CURRENT_SHEET_VERSION
    assert migrated["strength"] == 3


def test_v2_strips_post_wizard_from_legacy_sheet():
    """A legacy (v0) sheet carrying the sentinel is migrated AND stripped in
    one pass — proves the full chain runs, not just the last hop."""
    sheet = {"auspex": 2, "_post_wizard": True}  # no version field = v0
    migrated = migrate_sheet(sheet)
    assert "_post_wizard" not in migrated
    assert migrated[_VERSION_KEY] == CURRENT_SHEET_VERSION
    assert migrated["auspex"] == 2
