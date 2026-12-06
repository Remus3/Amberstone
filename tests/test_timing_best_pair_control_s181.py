"""s181 positive control for the cost-ratio bars in tests/_timing_budget.py.

The stop_claim_gate cost tests (q283a, q283c, q262) read a 3x size step as a
time ratio and require it under 5.0: about 3 for a linear cost, about 9 for
a quadratic one. That 9 was measured once and lived only in a docstring.
This file measures it every run: best_pair over a synthetic linear and a
synthetic quadratic workload at the same 300 / 900 sizes the real tests
use must land on either side of the 5.0 bar, with the denominator floor of
scaling_ratio refusing a near-zero small run instead of letting a noise
ratio pass. Kept well under 2 s (best of 3, interleaved).
"""
from __future__ import annotations

import pytest

from tests._timing_budget import best_pair, scaling_ratio

_BAR = 5.0  # the bar the real cost tests use
_SMALL, _BIG = 300, 900  # their unit counts
_LINEAR_STEPS = 1500  # steps per unit: about 10-30 ms at 300 units


def _linear(n):
    def run():
        acc = 0
        for i in range(n * _LINEAR_STEPS):
            acc ^= i
        return acc
    return run


def _quadratic(n):
    def run():
        acc = 0
        for i in range(n):
            for j in range(n):
                acc ^= i + j
        return acc
    return run


def test_a_linear_workload_reads_under_the_bar():
    t_small, t_big = best_pair(_linear(_SMALL), _linear(_BIG))
    ratio = scaling_ratio(t_small, t_big)
    assert ratio < _BAR, (t_small, t_big, ratio)


def test_a_quadratic_workload_reads_at_or_over_the_bar():
    t_small, t_big = best_pair(_quadratic(_SMALL), _quadratic(_BIG))
    ratio = scaling_ratio(t_small, t_big)
    assert ratio >= _BAR, (t_small, t_big, ratio)


@pytest.mark.parametrize("t_small", [0.0, 1e-7, 0.0009])
def test_a_near_zero_denominator_fails_instead_of_passing(t_small):
    # 1.0 / 1e-7 would clear any ">= bar" check; 0.0 would divide by zero.
    with pytest.raises(AssertionError, match="under the"):
        scaling_ratio(t_small, 1.0)


def test_the_floor_admits_a_real_small_run():
    assert scaling_ratio(0.002, 0.006) == pytest.approx(3.0)
