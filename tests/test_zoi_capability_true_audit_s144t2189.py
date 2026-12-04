"""True-audit regressions for core/zoi_capability.py (S144-T-2189).

Pins four findings of the lane-8 audit:

1. An int past float range (10**400) as level or game_time raised OverflowError
   out of capability_weight / team_mean_weight, breaking the module's "NEVER
   raises" contract. It now reads as a bad number (scalar 0.0, like inf).
2. ``_num`` promised "None if not a real number" but rejected real numbers that
   are not builtin int / float (numpy integers, Fraction). They now coerce.
3. ``archetype_of`` checked emptiness on the stripped name but looked up the
   unstripped one, so " Ahri" read as neutral. It now looks up the stripped name.
4. ``get_archetype_for`` returns the dispatcher-only primary "onhit" for the
   on-hit-AP roster (Gwen / Kayle / Kog'Maw) with the role-based archetype as
   the secondary (core/archetype_picks.py default_for_champion). The curve table
   has no "onhit" row, so three REAL champions read as neutral 1.0, which the
   module reserves for unknown names. A primary outside the curve now falls back
   to the secondary when the secondary has a curve.
"""
from __future__ import annotations

import math
from fractions import Fraction

import pytest

from core import zoi_capability as zc

_HUGE = (10**400, -(10**400))
_HUGE_IDS = ["pos-past-float", "neg-past-float"]


def _force_archetype(monkeypatch, primary):
    monkeypatch.setattr(zc, "archetype_of", lambda champ: primary)


# --- 1. int past float range never raises ----------------------------------


@pytest.mark.parametrize("huge", _HUGE, ids=_HUGE_IDS)
def test_num_reads_int_past_float_range_as_bad(huge):
    assert zc._num(huge) is None


@pytest.mark.parametrize("huge", _HUGE, ids=_HUGE_IDS)
def test_capability_weight_huge_level_reads_as_bad(monkeypatch, huge):
    _force_archetype(monkeypatch, "assassin")
    got = zc.capability_weight("X", level=huge, game_time_s=600)
    assert got == zc.capability_weight("X", level=None, game_time_s=600)
    assert math.isfinite(got)


@pytest.mark.parametrize("huge", _HUGE, ids=_HUGE_IDS)
def test_capability_weight_huge_time_reads_as_bad(monkeypatch, huge):
    _force_archetype(monkeypatch, "assassin")
    got = zc.capability_weight("X", level=9, game_time_s=huge)
    assert got == zc.capability_weight("X", level=9, game_time_s=None)


@pytest.mark.parametrize("huge", _HUGE, ids=_HUGE_IDS)
def test_team_mean_weight_huge_inputs_never_raise(monkeypatch, huge):
    _force_archetype(monkeypatch, "carry")
    got = zc.team_mean_weight(["X", "Y"], level=huge, game_time_s=huge)
    assert got == zc.team_mean_weight(["X", "Y"], level=None, game_time_s=None)


# --- 2. real numbers that are not builtin int / float ------------------------


def test_num_accepts_fraction():
    assert zc._num(Fraction(18, 1)) == 18.0


def test_num_accepts_numpy_integer_and_float():
    np = pytest.importorskip("numpy")
    assert zc._num(np.int64(18)) == 18.0
    assert zc._num(np.float32(600.0)) == 600.0
    assert zc._num(np.float64("nan")) is None


def test_numpy_level_scales_like_int(monkeypatch):
    np = pytest.importorskip("numpy")
    _force_archetype(monkeypatch, "assassin")
    assert zc.capability_weight("X", np.int64(18), np.int64(1200)) == (
        zc.capability_weight("X", 18, 1200)
    )


@pytest.mark.parametrize("bad", [True, False, "18", None, [18], {"a": 1}])
def test_num_still_rejects_bool_and_non_numbers(bad):
    assert zc._num(bad) is None


# --- 3. padded champion name looks up the stripped name --------------------


def test_archetype_of_looks_up_stripped_name(monkeypatch):
    seen = []
    monkeypatch.setattr(zc, "_is_known_champion", lambda c: seen.append(c) or True)
    monkeypatch.setattr(
        zc, "get_archetype_for",
        lambda c: seen.append(c) or {"primary": "mage", "secondary": "assassin"},
    )
    assert zc.archetype_of("  Ahri \t") == "mage"
    assert seen == ["Ahri", "Ahri"]


def test_archetype_of_padded_real_name_matches_bare():
    bare = zc.archetype_of("Ahri")
    if bare is None:
        pytest.skip("DDragon champion tags absent in this checkout")
    assert zc.archetype_of(" Ahri ") == bare


# --- 4. dispatcher-only primary falls back to the role-based secondary ------


def _fake_pick(monkeypatch, primary, secondary):
    monkeypatch.setattr(zc, "_is_known_champion", lambda c: True)
    monkeypatch.setattr(
        zc, "get_archetype_for",
        lambda c: {"primary": primary, "secondary": secondary},
    )


def test_onhit_primary_falls_back_to_secondary(monkeypatch):
    _fake_pick(monkeypatch, "onhit", "mage")
    assert zc.archetype_of("Kayle") == "mage"
    w = zc.capability_weight("Kayle", level=18, game_time_s=1200)
    assert w != zc.CAP_NEUTRAL
    assert zc.CAP_MIN <= w <= zc.CAP_MAX


def test_curve_primary_wins_over_secondary(monkeypatch):
    _fake_pick(monkeypatch, "tank", "mage")
    assert zc.archetype_of("Leona") == "tank"


@pytest.mark.parametrize("secondary", ["onhit", None, "", 7, ["mage"]])
def test_no_curve_in_either_slot_is_neutral(monkeypatch, secondary):
    _fake_pick(monkeypatch, "onhit", secondary)
    assert zc.archetype_of("Kayle") is None
    assert zc.capability_weight("Kayle", 18, 1200) == zc.CAP_NEUTRAL


def test_unhashable_primary_never_raises(monkeypatch):
    _fake_pick(monkeypatch, ["carry"], "mage")
    assert zc.archetype_of("X") == "mage"


def test_every_tagged_ddragon_champion_resolves_to_a_curve():
    """Only an unknown name is neutral: every champion with DDragon tags has a curve."""
    tags = zc._load_champion_tags()
    tagged = sorted(k for k, v in tags.items() if v)
    if not tagged:
        pytest.skip("DDragon champion tags absent in this checkout")
    unresolved = [k for k in tagged if zc.archetype_of(k) is None]
    assert unresolved == []
