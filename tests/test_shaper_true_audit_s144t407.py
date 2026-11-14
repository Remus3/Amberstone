"""True-audit regressions for core/shaper.py (s144 true-audit cycle 407).

``core.shaper.apply_shaper`` is the transform behind the live
``GET /api/ds-shape`` preview (``dashboard/routes_ds_shape.py`` ``_shape``).
Each section pins one finding:

  * S144-T-1401 - the degenerate guard snapped back to the BASELINE whenever
    the post-clamp weights were merely all IDENTICAL. A uniform distribution
    is a valid answer, so a knob press that happened to land on it was
    thrown away: Darius-class 0.65 / 0.35 with damage -2 and survivability
    +2 came back 0.65 / 0.35, while survivability +1 gave 0.46 - raising a
    knob LOWERED its own axis, on the live route too (utility held at -2).
  * S144-T-1402 - a weight was coerced with ``float()`` and never checked: a
    NaN or inf weight became WEIGHT_MAX (0.9, a fabricated weight), a
    negative weight on an unshifted key came back negative, a bool read as
    1.0 and a numeric string was silently accepted. A wrong type is now a
    TypeError, a non-finite / negative / overflowing value a ValueError.
  * S144-T-1403 - a non-str key raised AttributeError out of the axis
    classifier instead of passing through as the docstring promises.
  * S144-T-1404 - the WEIGHT_MAX ceiling was applied to UNSHIFTED keys too,
    so all-zero knobs were not the identity for a weight above 0.9
    (0.95 / 0.05 came back 0.947 / 0.053).
  * S144-T-1405 - a non-mapping ``weights`` or a non-ShaperState ``shaper``
    failed deep inside with an unrelated error; both are a TypeError now.
"""
from __future__ import annotations

import itertools
import logging
import math
from types import MappingProxyType

import pytest

from core.shaper import (
    NUDGE_STEP,
    WEIGHT_MAX,
    ShaperState,
    apply_shaper,
)
from dashboard.routes_ds_shape import _shape

_AXES = ("damage", "survivability", "utility")
_GRID = list(itertools.product(range(-2, 3), repeat=3))

# The live archetype_weights.json pairs (measured this cycle) plus the
# balanced default. Every value sits inside [0.2, 0.75], so no knob combo
# reaches the WEIGHT_MIN floor or the WEIGHT_MAX ceiling on these dicts.
_LIVE_PAIRS = [(0.55, 0.45), (0.65, 0.35), (0.6, 0.4), (0.5, 0.5), (0.7, 0.3)]


# ---------------------------------------------------------------------------
# S144-T-1401: an identical post-clamp distribution is renormalized, never
# reverted to baseline
# ---------------------------------------------------------------------------


def test_knob_landing_on_uniform_is_not_reverted_to_baseline():
    out = apply_shaper({"damage": 0.65, "survivability": 0.35},
                       ShaperState(-2, 2, 0))
    assert out["damage"] == pytest.approx(0.5)
    assert out["survivability"] == pytest.approx(0.5)


def test_identical_input_is_renormalized_to_uniform():
    out = apply_shaper({"damage": 0.33, "survivability": 0.33, "utility": 0.33},
                       ShaperState(0, 0, 0))
    for v in out.values():
        assert v == pytest.approx(1.0 / 3.0)
    assert sum(out.values()) == pytest.approx(1.0)


@pytest.mark.parametrize("pair", _LIVE_PAIRS)
def test_raising_a_knob_never_lowers_its_axis_off_the_clamps(pair):
    base = {"damage": pair[0], "survivability": pair[1]}
    for knobs in _GRID:
        for i, axis in enumerate(_AXES[:2]):
            if knobs[i] == 2:
                continue
            up = list(knobs)
            up[i] += 1
            lo = apply_shaper(base, ShaperState(*knobs))[axis]
            hi = apply_shaper(base, ShaperState(*up))[axis]
            assert hi > lo, (pair, knobs, axis, lo, hi)


@pytest.mark.parametrize("pair", _LIVE_PAIRS)
def test_route_shape_never_lowers_an_axis_when_its_knob_rises(pair):
    base = {"damage": pair[0], "survivability": pair[1], "utility": 0.0}
    for knobs in _GRID:
        for i, axis in enumerate(_AXES):
            if knobs[i] == 2:
                continue
            up = list(knobs)
            up[i] += 1
            lo = _shape(base, dict(zip(_AXES, knobs)))[axis]
            hi = _shape(base, dict(zip(_AXES, up)))[axis]
            assert hi >= lo - 1e-12, (pair, knobs, axis, lo, hi)


def test_route_survivability_plus_two_beats_plus_one_for_065_035():
    base = {"damage": 0.65, "survivability": 0.35, "utility": 0.0}
    plus1 = _shape(base, {"damage": -2, "survivability": 1, "utility": -2})
    plus2 = _shape(base, {"damage": -2, "survivability": 2, "utility": -2})
    assert plus2["survivability"] > plus1["survivability"]


def test_all_zero_still_snaps_back_with_a_warning(caplog):
    inp = {"damage": 0.0, "survivability": 0.0, "utility": 0.0}
    with caplog.at_level(logging.WARNING, logger="core.shaper"):
        out = apply_shaper(inp, ShaperState(0, 0, 0))
    assert out == inp
    assert out is not inp
    assert any("degenerate" in r.message.lower() for r in caplog.records)


# ---------------------------------------------------------------------------
# S144-T-1402: a weight must be a finite, non-negative real number
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("bad", [
    float("nan"), float("inf"), float("-inf"), -0.1, -1,
    pytest.param(10 ** 400, id="int-overflow"),
])
@pytest.mark.parametrize("key", ["damage", "other"])
def test_bad_weight_value_raises_value_error_naming_the_key(bad, key):
    inp = {key: bad, "survivability": 0.5}
    with pytest.raises(ValueError, match=key):
        apply_shaper(inp, ShaperState(1, 0, 0))


@pytest.mark.parametrize("bad", [True, False, "0.5", None, [0.5]])
@pytest.mark.parametrize("key", ["damage", "other"])
def test_wrong_type_weight_raises_type_error_naming_the_key(bad, key):
    inp = {key: bad, "survivability": 0.5}
    with pytest.raises(TypeError, match=key):
        apply_shaper(inp, ShaperState(1, 0, 0))


def test_nan_weight_is_never_fabricated_into_weight_max():
    with pytest.raises(ValueError):
        apply_shaper({"damage": float("nan"), "survivability": 0.5},
                     ShaperState(0, 0, 0))


def test_weights_whose_sum_overflows_still_renormalize():
    out = apply_shaper({"damage": 1e308, "survivability": 1e308},
                       ShaperState(0, 0, 0))
    assert out["damage"] == pytest.approx(0.5)
    assert out["survivability"] == pytest.approx(0.5)


def test_error_message_caps_a_huge_key():
    key = "k" * 100_000
    with pytest.raises(ValueError) as info:
        apply_shaper({key: float("nan")}, ShaperState(0, 0, 0))
    assert len(str(info.value)) < 300
    assert "kkk" in str(info.value)


def test_int_weights_are_accepted():
    out = apply_shaper({"damage": 1, "survivability": 0}, ShaperState(0, 0, 0))
    assert out == {"damage": 1.0, "survivability": 0.0}


def test_bad_weight_leaves_input_unmutated():
    inp = {"damage": float("inf"), "survivability": 0.5}
    snapshot = dict(inp)
    with pytest.raises(ValueError):
        apply_shaper(inp, ShaperState(0, 0, 0))
    assert inp == snapshot


# ---------------------------------------------------------------------------
# S144-T-1403: a non-str key is a non-axis key, passed through
# ---------------------------------------------------------------------------


def test_non_str_key_passes_through_as_non_axis():
    out = apply_shaper({1: 0.2, "damage": 0.8}, ShaperState(0, 0, 0))
    assert out[1] == pytest.approx(0.2)
    assert out["damage"] == pytest.approx(0.8)


def test_non_str_key_is_not_nudged():
    out = apply_shaper({1: 0.5, "damage": 0.5}, ShaperState(1, 0, 0))
    d = 0.5 + NUDGE_STEP
    assert out["damage"] == pytest.approx(d / (d + 0.5))
    assert out[1] == pytest.approx(0.5 / (d + 0.5))


# ---------------------------------------------------------------------------
# S144-T-1404: zero knobs are the identity even above WEIGHT_MAX; the
# ceiling still binds a SHIFTED key
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("inp", [
    {"damage": 0.95, "survivability": 0.05},
    {"damage": 1.0, "survivability": 0.0, "utility": 0.0},
    {"damage_alpha": 0.04, "survivability_beta": 0.96, "utility_gamma": 0.0},
])
def test_zero_knobs_are_the_identity_above_the_ceiling(inp):
    out = apply_shaper(inp, ShaperState(0, 0, 0))
    assert out.keys() == inp.keys()
    for k, v in inp.items():
        assert out[k] == pytest.approx(v)


def test_unshifted_key_above_ceiling_is_not_clamped_when_another_knob_moves():
    out = apply_shaper({"damage": 0.95, "survivability": 0.05},
                       ShaperState(0, 1, 0))
    s = 0.05 + NUDGE_STEP
    assert out["damage"] == pytest.approx(0.95 / (0.95 + s))


def test_ceiling_still_binds_a_shifted_key():
    out = apply_shaper({"damage": 0.88, "survivability": 0.12},
                       ShaperState(1, 0, 0))
    assert out["damage"] == pytest.approx(WEIGHT_MAX / (WEIGHT_MAX + 0.12))


# ---------------------------------------------------------------------------
# S144-T-1405: wrong-type arguments are a TypeError at the boundary
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("bad", [None, [("damage", 0.5)], "damage", 0.5])
def test_non_mapping_weights_is_a_type_error(bad):
    with pytest.raises(TypeError, match="weights"):
        apply_shaper(bad, ShaperState(0, 0, 0))


def test_read_only_mapping_is_accepted():
    out = apply_shaper(MappingProxyType({"damage": 0.6, "survivability": 0.4}),
                       ShaperState(0, 0, 0))
    assert isinstance(out, dict)
    assert out == pytest.approx({"damage": 0.6, "survivability": 0.4})


@pytest.mark.parametrize("bad", [None, (1, 0, 0), {"damage_nudge": 1}])
def test_non_shaper_state_is_a_type_error(bad):
    with pytest.raises(TypeError, match="ShaperState"):
        apply_shaper({"damage": 0.5, "survivability": 0.5}, bad)


def test_empty_mapping_still_returns_empty_dict():
    assert apply_shaper({}, ShaperState(0, 0, 0)) == {}
    out = apply_shaper(MappingProxyType({}), ShaperState(0, 0, 0))
    assert out == {}
    assert isinstance(out, dict)


def test_valid_live_pair_output_is_finite_and_sums_to_one():
    for pair in _LIVE_PAIRS:
        base = {"damage": pair[0], "survivability": pair[1], "utility": 0.0}
        for knobs in _GRID:
            out = apply_shaper(base, ShaperState(*knobs))
            assert all(math.isfinite(v) and v >= 0.0 for v in out.values())
            assert sum(out.values()) == pytest.approx(1.0)
