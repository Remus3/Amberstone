"""s144 true-audit pass on tft/engine/solver.py (S144-T-2738..2741).

The Comp Book's UNTESTED "s-" rows come from solver.solve(); stage boards
and trait targets come from solver.trait_targets(). This file pins the
input contracts the first audit pass found the code and its docstrings
disagreeing on:

- S144-T-2738: trait_targets() is annotated `units: Iterable` but answered
  [] for any iterable that was not a list or tuple (a set, a generator), so
  a caller handing it a set of apis silently lost every target. Any non-text,
  non-mapping iterable is read now; a str, bytes or a mapping still answers
  [] (a str would otherwise iterate its characters).
- S144-T-2739: solve() returned [] for limit=0 but RAISED TypeError for a
  board_size or limit of "8" or None, and took True as a board size of 1.
  Both must be a positive int (not a bool); anything else answers [].
- S144-T-2740: has_trait_data() and solve() answer False / [] for an object
  that is not a SetData, but trait_tiers() and trait_targets() raised
  AttributeError on one. They answer {} / [] now.
- S144-T-2741 (closes S144-R-70): the ALGORITHM docstring said the seed goes
  "up to T's highest breakpoint reachable" and the tie-break favours "the
  unit that adds to more traits already on the board"; the code may stop the
  seed between breakpoints when the top-cost cap refuses a holder, and the
  tie-break counts only board traits still below their top breakpoint. The
  behaviour is pinned here and the prose now says what the code does.
"""
from __future__ import annotations

import pytest

from tft.engine import comps, solver


def _sd(units, traits) -> comps.SetData:
    return comps.SetData.from_cdragon({"units": units, "traits": traits})


def _unit(api, cost, traits):
    return {"apiName": api, "name": api, "cost": cost, "traits": list(traits)}


@pytest.fixture
def pair():
    return _sd([_unit("A", 1, ["T"]), _unit("B", 2, ["T"])],
               [{"name": "T", "breakpoints": [2]}])


EXPECTED_PAIR = [{"trait": "T", "count": 2, "breakpoint": 2}]


# ------------------------------------------------------ S144-T-2738

def test_trait_targets_reads_a_list_and_a_tuple(pair):
    assert solver.trait_targets(["A", "B"], pair) == EXPECTED_PAIR
    assert solver.trait_targets(("A", "B"), pair) == EXPECTED_PAIR


@pytest.mark.parametrize("make", [
    lambda: {"A", "B"},
    lambda: frozenset({"A", "B"}),
    lambda: (x for x in ["A", "B"]),
    lambda: iter(["B", "A"]),
])
def test_trait_targets_reads_any_iterable_of_apis(pair, make):
    assert solver.trait_targets(make(), pair) == EXPECTED_PAIR


@pytest.mark.parametrize("bad", ["AB", b"AB", {"A": 1, "B": 2}, None, 7])
def test_trait_targets_refuses_text_mappings_and_scalars(pair, bad):
    assert solver.trait_targets(bad, pair) == []


# ------------------------------------------------------ S144-T-2739

@pytest.mark.parametrize("kw", [
    {"board_size": "8"}, {"board_size": None}, {"board_size": 2.0},
    {"board_size": True}, {"limit": "8"}, {"limit": None}, {"limit": 1.5},
    {"limit": True}, {"board_size": 0}, {"limit": -1},
])
def test_solve_answers_empty_for_a_non_count_size_or_limit(pair, kw):
    # Base call solves one comp, so an [] below is the guard, not the fixture.
    base = {"board_size": 2, "limit": 8}
    assert len(solver.solve(pair, **base)) == 1
    assert solver.solve(pair, **{**base, **kw}) == []


def test_solve_still_takes_a_positive_int_size_and_limit(pair):
    out = solver.solve(pair, board_size=2, limit=1)
    assert len(out) == 1
    assert sorted(out[0]["units"]) == ["A", "B"]


# ------------------------------------------------------ S144-T-2740

@pytest.mark.parametrize("bad", [None, "set", {}, 18])
def test_public_readers_answer_empty_for_a_non_setdata(bad):
    assert solver.trait_tiers(bad) == {}
    assert solver.trait_targets(["A"], bad) == []
    assert solver.has_trait_data(bad) is False
    assert solver.solve(bad) == []


# ------------------------------------------------------ S144-T-2741

def test_seed_may_stop_between_breakpoints_when_the_top_cost_cap_refuses():
    # T tiers (2, 4). Holders: three cost-5 units (cap 2) and one cost-1, so
    # four families make 4 look reachable, but the cap refuses the third
    # cost-5 and the seed ends on 3 holders - between the breakpoints.
    units = [_unit(f"A{i}", 5, ["T"]) for i in range(3)]
    units += [_unit("B0", 1, ["T"])]
    units += [_unit(f"F{i}", 2, []) for i in range(4)]
    sd = _sd(units, [{"name": "T", "breakpoints": [2, 4]}])
    roster = solver._roster(sd)
    board = solver._Board(solver.trait_tiers(sd))
    solver._seed("T", roster, board, 5)
    assert sorted(c.api for c in board.units) == ["A0", "A1", "B0"]
    assert board.counts["T"] == 3
    assert solver._reached(board.tiers["T"], board.counts["T"]) == 1


def test_tie_break_counts_only_board_traits_below_their_top_breakpoint():
    # X is on the board at its TOP breakpoint (2 of (2,)); Y is on the board
    # below its top (1 of (2, 3)); Z is absent. A candidate adding to X alone
    # gains nothing and must score no progress, exactly like one adding to Z,
    # although X is "a trait already on the board".
    tiers = {"X": (2,), "Y": (2, 3), "Z": (2,)}
    board = solver._Board(tiers)
    for api, tr in (("x1", "X"), ("x2", "X"), ("y1", "Y")):
        board.add(solver._Cand(api=api, family=api, cost=1, traits=frozenset({tr})))
    on_topped = solver._Cand(api="a", family="a", cost=1, traits=frozenset({"X"}))
    on_absent = solver._Cand(api="b", family="b", cost=1, traits=frozenset({"Z"}))
    on_below = solver._Cand(api="c", family="c", cost=1, traits=frozenset({"Y", "X"}))
    # X at its top does not count as progress: same key shape as an absent trait.
    assert board.gain_key(on_topped)[:2] == board.gain_key(on_absent)[:2] == (0, 0)
    # Y below its top counts (and its gain 1 ranks it first).
    assert board.gain_key(on_below)[:2] == (-1, -1)


def test_algorithm_docstring_states_the_seed_stop_and_the_tie_break_scope():
    doc = solver.__doc__
    assert "between breakpoints" in doc
    assert "below their top breakpoint" in doc
