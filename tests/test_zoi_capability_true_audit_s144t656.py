"""Second true-audit pass regressions for core/zoi_capability.py (S144-T-2654..2656).

First pass: tests/test_zoi_capability_true_audit_s144t2189.py (S144-T-2189).

1. team_mean_weight tested ``not roster`` BEFORE the list / tuple type check,
   so a roster whose truth value raises (a numpy array of names: "truth value
   of an array is ambiguous"; any object whose __bool__ / __len__ raises)
   escaped the module's "garbage roster -> 1.0" fail-soft contract. The type
   is now checked first and emptiness is read from the iteration itself, never
   from truthiness (S144-T-2654).
2. team_mean_weight resolved every entry TWICE - archetype_of to admit it,
   then capability_weight, which calls archetype_of again. When the second
   lookup disagreed with the first (the archetype pick store or the DDragon
   tags gate changing between the two calls), an ADMITTED entry was weighted
   as the neutral 1.0 or by a different curve than the one that admitted it.
   Each entry is now resolved once and weighted from that one answer
   (S144-T-2655).
3. team_mean_weight walked the whole roster with no bound. A team is at most
   5 champions; the roster is now read at most MAX_ROSTER_ENTRIES entries
   (S144-T-2656).
"""
from __future__ import annotations

import math

import pytest

from core import zoi_capability as zc

# --- 1. truthiness is never consulted --------------------------------------


class _RaisingBool(list):
    def __bool__(self):
        raise ValueError("ambiguous")

    def __len__(self):
        raise ValueError("ambiguous")


class _RaisingBoolObj:
    def __bool__(self):
        raise ValueError("ambiguous")


def test_list_whose_truth_value_raises_never_raises(monkeypatch):
    monkeypatch.setattr(zc, "archetype_of", lambda c: "tank")
    roster = _RaisingBool(["A", "B"])
    got = zc.team_mean_weight(roster, level=1, game_time_s=0)
    assert got == pytest.approx(zc._weight_for_archetype("tank", 1, 0))


def test_non_sequence_whose_truth_value_raises_is_neutral():
    assert zc.team_mean_weight(_RaisingBoolObj()) == zc.CAP_NEUTRAL


def test_numpy_array_roster_is_neutral_not_raising():
    np = pytest.importorskip("numpy")
    roster = np.array(["Ahri", "Garen"])
    assert zc.team_mean_weight(roster) == zc.CAP_NEUTRAL


@pytest.mark.parametrize("empty", [[], ()])
def test_empty_roster_still_neutral(empty):
    assert zc.team_mean_weight(empty) == zc.CAP_NEUTRAL


@pytest.mark.parametrize("bad", [None, "Ahri", {"Ahri": 1}, {"Ahri"}, 5, b"x"])
def test_non_list_roster_still_neutral(bad):
    assert zc.team_mean_weight(bad) == zc.CAP_NEUTRAL


# --- 2. each entry is resolved once ----------------------------------------


def test_each_entry_resolved_exactly_once(monkeypatch):
    calls = []

    def fake(champ):
        calls.append(champ)
        return "tank"

    monkeypatch.setattr(zc, "archetype_of", fake)
    zc.team_mean_weight(["A", "B", "C"], level=5, game_time_s=300)
    assert calls == ["A", "B", "C"]


def test_admitted_entry_weighted_by_the_archetype_that_admitted_it(monkeypatch):
    # First lookup admits "tank"; a second lookup (the old double resolution)
    # would read None and weight the admitted entry as neutral 1.0.
    answers = iter(["tank", None, "tank", None])
    monkeypatch.setattr(zc, "archetype_of", lambda c: next(answers))
    got = zc.team_mean_weight(["A"], level=1, game_time_s=0)
    assert got == pytest.approx(1.24)


def test_admitted_entry_not_reweighted_by_a_different_curve(monkeypatch):
    answers = iter(["tank", "assassin"])
    monkeypatch.setattr(zc, "archetype_of", lambda c: next(answers))
    got = zc.team_mean_weight(["A"], level=18, game_time_s=1200)
    assert got == pytest.approx(1.24 - 0.26 - 0.06)


def test_capability_weight_matches_shared_curve(monkeypatch):
    for arch in ("assassin", "carry", "mage", "bruiser", "tank", "enchanter"):
        monkeypatch.setattr(zc, "archetype_of", lambda c, a=arch: a)
        for lv, t in ((1, 0), (9, 600), (18, 1200), (None, None)):
            assert zc.capability_weight("X", lv, t) == zc._weight_for_archetype(arch, lv, t)


@pytest.mark.parametrize("bad", [None, "", "onhit", 7, ["tank"], "TANK"])
def test_weight_for_unknown_archetype_is_neutral(bad):
    assert zc._weight_for_archetype(bad, 18, 1200) == zc.CAP_NEUTRAL


def test_mixed_roster_mean_unchanged(monkeypatch):
    table = {"A": "tank", "B": None, "C": "assassin"}
    monkeypatch.setattr(zc, "archetype_of", lambda c: table.get(c))
    got = zc.team_mean_weight(["A", "B", "C"], level=1, game_time_s=0)
    assert got == pytest.approx((1.24 + 0.78) / 2)
    assert math.isfinite(got)


# --- 3. bounded roster ------------------------------------------------------


def test_roster_read_at_most_cap_entries(monkeypatch):
    calls = []

    def fake(champ):
        calls.append(champ)
        return "tank" if champ == "early" else "assassin"

    monkeypatch.setattr(zc, "archetype_of", fake)
    cap = zc.MAX_ROSTER_ENTRIES
    roster = ["early"] * cap + ["late"] * 10_000
    got = zc.team_mean_weight(roster, level=1, game_time_s=0)
    assert len(calls) == cap
    assert got == pytest.approx(1.24)


def test_cap_covers_a_full_team():
    assert zc.MAX_ROSTER_ENTRIES >= 10


def test_roster_at_cap_reads_every_entry(monkeypatch):
    calls = []
    monkeypatch.setattr(zc, "archetype_of", lambda c: calls.append(c) or "tank")
    roster = tuple(str(i) for i in range(zc.MAX_ROSTER_ENTRIES))
    zc.team_mean_weight(roster)
    assert len(calls) == zc.MAX_ROSTER_ENTRIES
