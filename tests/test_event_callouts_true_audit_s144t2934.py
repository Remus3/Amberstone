"""S144-T-2934..2937: true-audit of core/event_callouts.py.

2934  an unhashable ``killer_team`` raised TypeError out of next_callouts and
      dragon_soul_callout (``side in counts`` hashes its operand).
2935  a NaN gold or NaN cost passed every ``<`` / ``<=`` guard of
      recall_callout, so "Back now" fired on an amount nobody could read.
2936  an Elder take proves Dragon Soul is secured, yet a game whose killers were
      not all resolved still served an elemental-drake row and a "next drake is
      SOUL" row after it.
2937  a kill stamped after the game clock (the clock is missing, so the caller
      passes 0.0) produced a countdown longer than the buff or respawn itself.
"""
from __future__ import annotations

import pytest

from core import event_callouts as ec

NAN = float("nan")
INF = float("inf")


def _drake(side, t, dtype="Fire"):
    return {"name": "dragon", "killer_team": side, "dragon_type": dtype,
            "down_at_s": t}


def _tags(rows):
    return {r["tag"] for r in rows}


def _sr(t, **kw):
    return ec.next_callouts("sr", t, 10, 1, max_n=99, **kw)


# -- 2934 ------------------------------------------------------------------
@pytest.mark.parametrize("side", [["ally"], {"a": 1}, {"ally"}, None, 7, NAN])
def test_odd_killer_team_is_an_unresolved_killer(side):
    odd = [_drake(side, t) for t in (300.0, 700.0, 1100.0, 1500.0)]
    unknown = [_drake("unknown", t) for t in (300.0, 700.0, 1100.0, 1500.0)]
    assert _sr(2110.0, objective_events=odd) == _sr(2110.0, objective_events=unknown)
    assert ec.dragon_soul_callout(odd) is None


def test_odd_killer_team_does_not_cost_the_good_rows():
    evs = [_drake(["x"], 300.0)] + [_drake("ally", t) for t in (700.0, 1100.0, 1500.0)]
    assert ec.dragon_soul_callout(evs)["tag"] == "soul_point_ally"


# -- 2935 ------------------------------------------------------------------
@pytest.mark.parametrize(("gold", "cost"), [
    (NAN, 3000), (5000, NAN), (NAN, NAN), (INF, 3000), (-INF, 3000), (5000, -INF),
])
def test_recall_needs_finite_gold_and_cost(gold, cost):
    assert ec.recall_callout(gold, "Trinity Force", cost) is None


def test_recall_still_fires_on_real_numbers_only():
    assert ec.recall_callout(3000, "Trinity Force", 3000.0)["tag"] == "recall"
    assert ec.recall_callout(2999.9, "Trinity Force", 3000) is None
    assert ec.recall_callout("5000", "Trinity Force", 3000) is None
    assert ec.recall_callout(5000, "Trinity Force", "3000") is None


# -- 2936 ------------------------------------------------------------------
def _elder_game():
    """Ally soul with one drake unattributed, then an Elder take."""
    return [_drake("ally", 300.0), _drake("unknown", 700.0),
            _drake("ally", 1100.0), _drake("ally", 1500.0),
            _drake("ally", 2000.0, "Elder")]


def test_no_elemental_drake_row_after_an_elder_take():
    tags = _tags(_sr(2100.0, objective_events=_elder_game()))
    assert "dragon" not in tags
    assert "elder" in tags


def test_no_soul_point_after_an_elder_take():
    assert ec.dragon_soul_callout(_elder_game()) is None
    # The same game before the Elder take keeps its soul-point row.
    assert ec.dragon_soul_callout(_elder_game()[:-1])["tag"] == "soul_point_ally"


def test_no_soul_race_after_an_elder_take():
    evs = [_drake("enemy", 300.0), _drake("enemy", 700.0)]
    assert ec.dragon_soul_callout(evs)["tag"] == "soul_race_enemy"
    assert ec.dragon_soul_callout([*evs, _drake("ally", 2000.0, "Elder")]) is None


def test_secured_soul_still_shows_after_an_elder_take():
    evs = [_drake("enemy", t) for t in (300.0, 700.0, 1100.0, 1500.0)]
    evs.append(_drake("ally", 2000.0, "Elder"))
    assert ec.dragon_soul_callout(evs)["tag"] == "soul_secured_enemy"


# -- 2937 ------------------------------------------------------------------
BARON = {"name": "baron", "killer_team": "ally", "down_at_s": 1300.0}
INHIB = {"name": "Barracks_T2_L1", "down_at_s": 1300.0}


@pytest.mark.parametrize("clock", [0.0, None, NAN, 1200.0])
def test_kill_after_the_clock_gives_no_countdown(clock):
    assert ec.epic_buff_callouts([BARON], clock) == []
    assert ec.inhibitor_callouts([INHIB], clock) == []
    rows = _sr(clock, objective_events=[BARON, _drake("ally", 1290.0)],
               inhib_events=[INHIB])
    assert not _tags(rows) & {"baron", "dragon", "baron_buff_ally", "inhib_top"}


def test_elder_rows_need_a_clock_at_or_past_their_anchor():
    soul = [_drake("ally", t) for t in (300.0, 700.0, 1100.0, 1500.0)]
    assert "elder" not in _tags(_sr(0.0, objective_events=soul))
    elder = [*soul, _drake("ally", 2000.0, "Elder")]
    assert "elder" not in _tags(_sr(0.0, objective_events=elder))


def test_a_whole_second_clock_keeps_a_fresh_kill():
    # dashboard/_liveclient.py serves a whole-second clock, so a kill can be
    # stamped up to a second ahead of it.
    baron = {**BARON, "down_at_s": 1300.9}
    inhib = {**INHIB, "down_at_s": 1300.9}
    tags = _tags(_sr(1300.0, objective_events=[baron, _drake("ally", 1300.9)],
                     inhib_events=[inhib]))
    assert {"baron", "dragon", "baron_buff_ally", "inhib_top"} <= tags
