"""True-audit s144 cycle 660: coach_integration.enemy_stats second pass.

The first pass (0ef89b20f4, S144-T-167) made every junk scalar fail soft. This
pass found two weaknesses it left, each pinned below and RED before the fix:

- S144-T-2665: the AD/AP split promised "always a split in [0, 1] that sums
  to 1", but two finite factor counts whose sum overflows a float (1e308 +
  1e308) made the total ``inf`` and handed DS ``ad_share = ap_share = 0.0``.
  The counts are now scaled by their largest before they are summed, so the
  ratio survives and nothing overflows.
- S144-T-2666: ``enemy_champions`` and ``enemy_levels`` were read with an
  unbounded ``list(...)``, so a runaway iterable (a generator over a broken
  feed) was drained in full on the coach tick, and every drained name paid an
  archetype lookup. At most ``MAX_ROSTER_ENTRIES`` entries are now read.
"""
from __future__ import annotations

import math

import pytest

import coach_integration.enemy_stats as es_mod
from coach_integration.enemy_stats import compute_enemy_stats


def _patch_factors(monkeypatch, factors):
    import core.aram_comp_verdict as acv

    monkeypatch.setattr(acv, "compute_factors", lambda names: dict(factors))


# ---- S144-T-2665: the split never overflows --------------------------------

@pytest.mark.parametrize(
    ("factors", "expected"),
    [
        ({"n": 2, "ad_count": 1e308, "ap_count": 1e308, "hybrid_count": 0},
         (0.5, 0.5)),
        ({"n": 2, "ad_count": 1.5e308, "ap_count": 0.5e308,
          "hybrid_count": 0}, (0.75, 0.25)),
        ({"n": 2, "ad_count": 0, "ap_count": 0, "hybrid_count": 1.7e308},
         (0.5, 0.5)),
        ({"n": 2, "ad_count": 1.7e308, "ap_count": 0,
          "hybrid_count": 1.7e308}, (0.75, 0.25)),
    ],
)
def test_overflowing_factor_counts_still_split_to_one(
    monkeypatch, factors, expected,
):
    _patch_factors(monkeypatch, factors)
    s = compute_enemy_stats("sr", level=11, enemy_champions=["Zed", "Lux"])
    assert (s.ad_share, s.ap_share) == expected
    assert math.isclose(s.ad_share + s.ap_share, 1.0)


def test_ordinary_counts_split_unchanged(monkeypatch):
    # Characterization: the scaling must not move an ordinary comp's split.
    _patch_factors(
        monkeypatch,
        {"n": 5, "ad_count": 2, "ap_count": 2, "hybrid_count": 1},
    )
    s = compute_enemy_stats("sr", level=11, enemy_champions=["A"] * 5)
    assert (s.ad_share, s.ap_share) == (0.5, 0.5)
    _patch_factors(
        monkeypatch,
        {"n": 5, "ad_count": 3, "ap_count": 1, "hybrid_count": 1},
    )
    s = compute_enemy_stats("sr", level=11, enemy_champions=["A"] * 5)
    assert (s.ad_share, s.ap_share) == (0.7, 0.3)


# ---- S144-T-2666: a runaway iterable is read only up to the cap -------------

class _Counted:
    """An iterable that records how many entries were pulled from it."""

    def __init__(self, value, total):
        self.value = value
        self.total = total
        self.pulled = 0

    def __iter__(self):
        for _ in range(self.total):
            self.pulled += 1
            yield self.value


def test_cap_is_a_small_positive_int():
    cap = es_mod.MAX_ROSTER_ENTRIES
    assert isinstance(cap, int)
    assert 10 <= cap <= 32


def test_runaway_comp_is_read_only_up_to_the_cap(monkeypatch):
    seen = []
    import core.aram_comp_verdict as acv

    def _factors(names):
        seen.append(len(names))
        return {"n": len(names), "ad_count": len(names), "ap_count": 0,
                "hybrid_count": 0}

    monkeypatch.setattr(acv, "compute_factors", _factors)
    comp = _Counted("Zed", 5000)
    s = compute_enemy_stats("sr", level=11, enemy_champions=comp)
    assert comp.pulled <= es_mod.MAX_ROSTER_ENTRIES + 1
    assert seen == [es_mod.MAX_ROSTER_ENTRIES]
    assert s.ad_share == 1.0


def test_runaway_comp_tank_count_is_bounded():
    comp = _Counted("Malphite", 5000)
    s = compute_enemy_stats("sr", level=11, enemy_champions=comp,
                            comp_hp_lean=True)
    assert comp.pulled <= es_mod.MAX_ROSTER_ENTRIES + 1
    assert s.tanky_count <= es_mod.MAX_ROSTER_ENTRIES
    assert s.hp_scale == 1.3


def test_runaway_enemy_levels_read_only_up_to_the_cap():
    levels = _Counted(10, 5000)
    s = compute_enemy_stats("sr", level=1, enemy_levels=levels)
    assert levels.pulled <= es_mod.MAX_ROSTER_ENTRIES + 1
    assert s == compute_enemy_stats("sr", level=10)


def test_entries_past_the_cap_are_ignored_not_averaged():
    cap = es_mod.MAX_ROSTER_ENTRIES
    levels = [10] * cap + [18] * 50
    assert compute_enemy_stats("sr", enemy_levels=levels) == (
        compute_enemy_stats("sr", level=10)
    )


def test_a_real_comp_under_the_cap_is_read_whole():
    # Characterization: a 5-name comp (the live shape) and a 14-enemy Arena
    # lobby both fit under the cap and are read in full.
    names = ["Malphite", "Ornn", "Sion", "Zac", "Garen"]
    assert compute_enemy_stats("sr", level=11, enemy_champions=iter(names),
                               comp_hp_lean=True) == compute_enemy_stats(
        "sr", level=11, enemy_champions=list(names), comp_hp_lean=True,
    )
    assert len(es_mod._enemy_level_list([5] * 14)) == 14
