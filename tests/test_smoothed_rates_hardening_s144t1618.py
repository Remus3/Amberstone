"""tests/test_smoothed_rates_hardening_s144t1618.py - lane 8 true-audit.

`core/smoothed_rates.py` promises three pure functions that "never raise"
and return a rate in [0, 1] (laplace_rate), a weight in [0, 1) (shrink)
and a convex blend (blend). Measured before this change:

  S144-T-1618  NaN / Infinity in -> NaN out. laplace_rate(nan, 4) and
               shrink(inf) returned NaN, which json.dumps writes as the
               bare token NaN (invalid JSON for the dashboard's
               JSON.parse) and which breaks every sort it is keyed on;
               laplace_rate(1, inf) returned a confident 0.0.
  S144-T-1619  "never raise" was false: an int too large for a float
               raised OverflowError and None / a str raised TypeError.
  S144-T-1620  laplace_rate left [0, 1] on impossible counts:
               laplace_rate(9, 2) == 2.5, laplace_rate(-5, 2) == -1.0,
               laplace_rate(3, -1) == 4.0.
  S144-T-1621  shrink left [0, 1]: shrink(-1, 5) == -0.25 and
               shrink(1, -0.5) == 2.0.
  S144-T-1622  blend extrapolated on an out-of-range weight
               (blend(0.5, 0.4, 2.0) == 0.6) and returned NaN for a NaN
               weight, own or prior.

Every in-range result must stay byte-identical to the original formulas
(the parity block at the bottom), because augment_recommender and a dozen
WPA / hygiene modules depend on the exact numbers.
"""
from __future__ import annotations

import json
import math

import pytest

from core import smoothed_rates as S

NAN = float("nan")
INF = float("inf")
HUGE = 10 ** 400  # an int no float can hold


def _strict_json(value: float) -> str:
    return json.dumps(value, allow_nan=False)


# --- S144-T-1618: non-finite input never yields a non-finite result -------

@pytest.mark.parametrize("args", [
    (NAN, 4), (1, NAN), (NAN, NAN), (1, 4, NAN),
    (INF, 4), (1, INF), (INF, INF), (-INF, 4), (1, 4, INF),
])
def test_laplace_rate_non_finite_input_is_neutral_half(args):
    assert S.laplace_rate(*args) == 0.5


@pytest.mark.parametrize("args", [(INF,), (INF, 5), (-INF, 5), (5, INF), (NAN,), (5, NAN)])
def test_shrink_non_finite_input_is_zero_weight(args):
    assert S.shrink(*args) == 0.0


def test_shrink_infinite_n_was_nan_now_zero():
    # inf / (inf + 5) is inf / inf == NaN before the fix.
    value = S.shrink(INF)
    assert value == 0.0
    _strict_json(value)


def test_laplace_rate_overflowing_arithmetic_is_neutral_half():
    # Every argument is finite, but wins + alpha and games + 2*alpha both
    # overflow to +inf, and inf / inf is NaN.
    assert S.laplace_rate(1e308, 1e308, 1e308) == 0.5


def test_non_finite_results_serialize_as_strict_json():
    for value in (S.laplace_rate(NAN, 4), S.shrink(INF), S.blend(0.5, 0.4, NAN)):
        _strict_json(value)  # raises ValueError on NaN / Infinity


def test_non_finite_result_is_ordered_in_a_sort():
    rates = [S.laplace_rate(3, 4), S.laplace_rate(NAN, 4), S.laplace_rate(1, 4)]
    assert all(math.isfinite(r) for r in rates)
    assert sorted(rates) == [S.laplace_rate(1, 4), 0.5, S.laplace_rate(3, 4)]


# --- S144-T-1619: never raises ------------------------------------------

@pytest.mark.parametrize("args", [
    (HUGE, HUGE), (1, HUGE), (HUGE, 4), (1, 4, HUGE),
    (None, 4), (1, None), ("3", 4), (1, "4"), ([1], 4), (1, 4, "1"),
    (True, 4), (1, False),
])
def test_laplace_rate_junk_never_raises_and_is_neutral(args):
    assert S.laplace_rate(*args) == 0.5


@pytest.mark.parametrize("args", [
    (HUGE,), (HUGE, 5), (5, HUGE), (None,), ("5",), (5, None), (True,), (5, True),
])
def test_shrink_junk_never_raises_and_is_zero(args):
    assert S.shrink(*args) == 0.0


@pytest.mark.parametrize("args", [
    (HUGE, 0.4, 0.5), (0.5, HUGE, 0.5), (0.5, 0.4, HUGE),
    (None, 0.4, 0.5), (0.5, None, 0.5), (0.5, 0.4, None), ("0.5", 0.4, 0.5),
])
def test_blend_junk_never_raises(args):
    value = S.blend(*args)
    assert math.isfinite(value)
    assert 0.0 <= value <= 1.0


# --- S144-T-1620: laplace_rate stays a rate --------------------------------

def test_laplace_rate_wins_above_games_clamps_to_one():
    assert S.laplace_rate(9, 2) == 1.0


def test_laplace_rate_negative_wins_is_neutral():
    assert S.laplace_rate(-5, 2) == 0.5


def test_laplace_rate_negative_games_is_neutral():
    # Before: denom = -1 + 2 = 1 -> (3 + 1) / 1 == 4.0. A negative game
    # count is impossible, so it reads as "no evidence", like the existing
    # non-positive denominator guard.
    assert S.laplace_rate(3, -1) == 0.5


def test_laplace_rate_negative_alpha_clamps_to_zero():
    # (0 - 0.5) / (10 - 1) < 0 before the clamp.
    assert S.laplace_rate(0, 10, -0.5) == 0.0


def test_laplace_rate_existing_guard_kept():
    assert S.laplace_rate(0, 0, 0.0) == 0.5
    assert S.laplace_rate(3, -10, 1.0) == 0.5


# --- S144-T-1621: shrink stays a weight ------------------------------------

def test_shrink_negative_n_is_zero():
    assert S.shrink(-1, 5) == 0.0


def test_shrink_negative_k_clamps_to_one():
    assert S.shrink(1, -0.5) == 1.0


def test_shrink_negative_zero_is_plain_zero():
    value = S.shrink(-0.0, 5)
    assert value == 0.0 and math.copysign(1.0, value) == 1.0


# --- S144-T-1622: blend stays convex ---------------------------------------

def test_blend_weight_above_one_is_pure_own():
    assert S.blend(0.5, 0.4, 2.0) == 0.5


def test_blend_weight_below_zero_is_pure_prior():
    assert S.blend(0.5, 0.4, -1.0) == 0.4


def test_blend_nan_weight_is_pure_prior():
    assert S.blend(0.5, 0.4, NAN) == 0.4


def test_blend_non_finite_own_falls_back_to_prior():
    assert S.blend(NAN, 0.4, 0.7) == 0.4
    assert S.blend(INF, 0.4, 0.7) == 0.4


def test_blend_non_finite_prior_falls_back_to_own():
    assert S.blend(0.5, NAN, 0.7) == 0.5
    assert S.blend(0.5, -INF, 0.7) == 0.5


def test_blend_both_non_finite_is_neutral_half():
    assert S.blend(NAN, INF, 0.7) == 0.5


# --- parity: every in-range result is byte-identical to the original ------

def _old_laplace(wins, games, alpha=1.0):
    denom = games + 2.0 * alpha
    if denom <= 0:
        return 0.5
    return (wins + alpha) / denom


def _old_shrink(n, k=5.0):
    denom = n + k
    if denom > 0:
        return n / denom
    return 0.0


def _old_blend(own, prior, weight):
    return weight * own + (1.0 - weight) * prior


def test_laplace_rate_parity_on_valid_counts():
    for alpha in (0.5, 1.0, 2.0, 7.5):
        for games in range(0, 60):
            for wins in range(0, games + 1):
                assert S.laplace_rate(wins, games, alpha) == _old_laplace(wins, games, alpha)
        for games in (0.25, 3.7, 1234.5):
            for frac in (0.0, 0.3, 1.0):
                wins = games * frac
                assert S.laplace_rate(wins, games, alpha) == _old_laplace(wins, games, alpha)


def test_shrink_parity_on_valid_counts():
    for k in (0.5, 1.0, 5.0, 20.0):
        for n in list(range(0, 200)) + [0.5, 3.25, 1e6, 2 ** 52]:
            assert S.shrink(n, k) == _old_shrink(n, k)


def test_blend_parity_on_valid_inputs():
    for own in (0.0, 0.1, 6 / 7, 1.0):
        for prior in (0.0, 0.4, 0.5, 1.0):
            for weight in (0.0, 0.25, 0.5, 2 / 7, 1.0):
                assert S.blend(own, prior, weight) == _old_blend(own, prior, weight)


def test_blend_parity_on_signed_values_in_range_weight():
    # blend is not only a rate mixer: a caller may blend signed deltas.
    # In-range weight keeps the exact original arithmetic.
    assert S.blend(-0.2, 0.3, 0.25) == _old_blend(-0.2, 0.3, 0.25)


def test_numpy_scalars_accepted_when_available():
    np = pytest.importorskip("numpy")
    assert S.laplace_rate(np.int64(2), np.int64(4)) == _old_laplace(2, 4)
    assert S.shrink(np.float64(2.0)) == _old_shrink(2.0)
