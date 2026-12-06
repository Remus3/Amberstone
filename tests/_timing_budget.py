"""One handle on the kit's ``fleet_test_guard`` for wall-clock tests (MAIN
ORDER 2026-10-26 0300, U5 item 1).

A timing test writes its upper bound for an idle box and scales it:

    from tests._timing_budget import fleet_test_guard
    assert elapsed < fleet_test_guard.budget(2.0)

``budget(seconds)`` is seconds x the live suite-gate slot holders (1..4,
kit v16), so the bound widens only while other suites share the CPU. Lower
bounds stay raw. Where the unfixed code path takes a FINITE time that a
widened bound would admit, cap it below that time,
``min(fleet_test_guard.budget(x), cap)``, so the test still tells fixed from
broken. ``tests/test_timing_bounds_use_budget_u5.py`` fails on any raw bound.

The module is the one ``tests/conftest.py`` already loaded by file path (kept
in ``sys.modules["fleet_test_guard"]``), so ``ops/fleet_kit`` never goes on
``sys.path``; loaded the same way here if this is imported first.
"""
from __future__ import annotations

import importlib.util
import sys
import time
from pathlib import Path

_KIT_FILE = Path(__file__).resolve().parent.parent / "ops" / "fleet_kit" / "fleet_test_guard.py"


def _load():
    cached = sys.modules.get("fleet_test_guard")
    if cached is not None:
        return cached
    spec = importlib.util.spec_from_file_location("fleet_test_guard", _KIT_FILE)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["fleet_test_guard"] = mod
    spec.loader.exec_module(mod)
    return mod


fleet_test_guard = _load()


def best_pair(small, big, repeats=3):
    """Min wall time of SMALL() and of BIG(), runs interleaved.

    For a cost-SCALING check (s181): ``big / small`` is unitless, so it holds
    on a fast idle box and on a loaded CI runner alike, where a seconds bar
    tracks the machine (the stop_claim_gate linear-cost tests passed at
    0.9-1.5 s locally and failed at 1.6-2.4 s on hosted runners, CI runs
    47227470619 / 47497669412). Interleaving puts a load spike on both
    sides; the min drops one-off stalls. A linear cost tripled in size reads
    about 3, a quadratic one about 9 (measured control: 9.06).
    """
    t_small, t_big = [], []
    for _ in range(repeats):
        start = time.perf_counter()
        small()
        t_small.append(time.perf_counter() - start)
        start = time.perf_counter()
        big()
        t_big.append(time.perf_counter() - start)
    return min(t_small), min(t_big)


def scaling_ratio(t_small, t_big, floor_s=0.001):
    """``t_big / t_small``, refusing a denominator under FLOOR_S seconds.

    A near-zero small run is timer noise, and its ratio is noise too: large
    enough to "prove" a quadratic, or a ZeroDivisionError. Refused loudly
    (AssertionError) so a control can never pass on it.
    """
    assert t_small >= floor_s, (
        f"small run {t_small!r} s is under the {floor_s} s floor; the ratio would be noise")
    return t_big / t_small
