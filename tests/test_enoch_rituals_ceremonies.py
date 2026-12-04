"""Ported from the Enoch repo's tests (same rules code). Tests for features this app dropped were left out."""
"""Blood Sorcery Rituals + Oblivion Ceremonies catalog
(packages/rules/rituals_ceremonies.json), lifted V5-generic from the friend's
data set on 2026-06-17. Validates the shape, loader, and wizard embedding."""
from chargen.v5_traits import RITUAL_CATALOG, CEREMONY_CATALOG




def test_entry_shape_is_well_formed():
    for cat in (RITUAL_CATALOG, CEREMONY_CATALOG):
        for e in cat:
            assert e["name"] and isinstance(e["name"], str)
            assert 1 <= e["level"] <= 5, (e["name"], e["level"])
            assert isinstance(e["summary"], str)
            assert isinstance(e["dice_pool"], str)
            assert isinstance(e["rouse_checks"], int) and e["rouse_checks"] >= 0


def test_sorted_by_level_then_name():
    for cat in (RITUAL_CATALOG, CEREMONY_CATALOG):
        keys = [(e["level"], e["name"].lower()) for e in cat]
        assert keys == sorted(keys)


def test_known_entries_present():
    assert "Astromancy" in {r["name"] for r in RITUAL_CATALOG}
    assert "Summon Spirit" in {c["name"] for c in CEREMONY_CATALOG}


