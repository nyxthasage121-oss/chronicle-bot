"""Ported from the Enoch repo's tests (same rules code). Tests for features this app dropped were left out."""
"""Discipline powers catalog (packages/rules/discipline_powers.json), lifted
V5-generic from the friend's data set on 2026-06-17. Validates the catalog
shape and the v5_traits loader/helper."""
from chargen.v5_traits import DISCIPLINE_POWERS, discipline_powers, V5_DISCIPLINES

_DISC_KEYS = {k for k, _ in V5_DISCIPLINES}




def test_power_shape_is_well_formed():
    for disc, powers in DISCIPLINE_POWERS.items():
        for p in powers:
            assert p["name"] and isinstance(p["name"], str)
            assert 1 <= p["level"] <= 5, (disc, p["name"], p["level"])
            assert isinstance(p["summary"], str)
            assert isinstance(p["dice_pool"], str)
            assert isinstance(p["rouse_checks"], int) and p["rouse_checks"] >= 0
            for a in p.get("amalgam", []):       # amalgam refs are valid keys
                assert a["discipline"] in _DISC_KEYS, (disc, p["name"], a)
                assert 1 <= a["level"] <= 5


def test_powers_sorted_by_level_then_name():
    for disc, powers in DISCIPLINE_POWERS.items():
        keys = [(p["level"], p["name"].lower()) for p in powers]
        assert keys == sorted(keys), disc




def test_known_powers_present():
    names = {p["name"] for p in discipline_powers("disc_animalism")}
    assert {"Bond Famulus", "Feral Whispers", "Sense the Beast"} <= names


