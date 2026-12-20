"""S144-R-93: the stage gate screens a read against the round TABLE.

The RM-615 clock screen took one uniform pace floor: half of the table's
fastest step. Both shipped tables hold one short step (Set 18: 1-1 to 1-2 in
25 s; legacy: 2-6 to 3-1 in 51 s, two rounds), so the floor was about 12.5 s a
round and the screen admitted every legal round from about 550 s on. A stage 6
misread at minute 8 was taken as a first read, and by majority when it
repeated. The rule tests missed it because they run at a hand-picked 20 s.

These tests use the reader's own tables and synthetic clocks only.
"""
from __future__ import annotations

import pytest

from core import tft_stage_gate as g
from tft import tft_live_analysis as tla
from tft import tft_state_reader as reader

POLL = 1.5           # core/tft_worker.py POLL_INTERVAL_S
TABLES = {"set18": reader._TIME_TO_ROUND_SET18, "legacy": reader._TIME_TO_ROUND}


def _gate(table, queue="standard"):
    """A gate armed the way production arms it: pace and table from one source."""
    return g.StageGate(queue, min_round_s=g.pace_floor_from_table(table), table=table)


def _table_round(table, t):
    sr = table[0][1:]
    for ms, s, r in table:
        if t < ms:
            break
        sr = (s, r)
    return sr


# -- the screen at the production pace ----------------------------------------

@pytest.mark.parametrize("name", list(TABLES))
def test_a_repeated_stage6_misread_at_minute_8_never_takes_the_gate(name):
    gate = _gate(TABLES[name])
    t = 500.0
    for _ in range(g.WINDOW_READS):
        gate.observe(3, 2, t)
        t += POLL
    for _ in range(g.WINDOW_READS + 3):
        v = gate.observe(6, 1, t)
        assert (v.kind, v.reason) == (g.REJECT, "implausible_at_clock")
        t += POLL
    assert gate.accepted == (3, 2)


@pytest.mark.parametrize("name", list(TABLES))
def test_a_first_read_of_stage6_at_minute_8_is_held(name):
    gate = _gate(TABLES[name])
    v = gate.observe(6, 1, 480.0)
    assert (v.kind, v.reason) == (g.REJECT, "implausible_at_clock")
    assert gate.accepted is None


@pytest.mark.parametrize("queue", ["standard", "double_up"])
@pytest.mark.parametrize("name", list(TABLES))
def test_the_table_stream_is_taken_on_the_poll_it_appears(name, queue):
    table = TABLES[name]
    gate = _gate(table, queue)
    t, seen = 0.7, set()
    while t <= table[-1][0] + POLL:
        sr = _table_round(table, t)
        v = gate.observe(*sr, t)
        assert v.kind in (g.ACCEPT, g.SAME), (t, sr, v)
        assert (v.stage, v.rnd) == sr
        seen.add(sr)
        t += POLL
    assert seen == {row[1:] for row in table}


@pytest.mark.parametrize("queue", ["hyper_roll", None])
def test_an_unrated_queue_is_never_screened_by_the_table(queue):
    gate = _gate(TABLES["set18"], queue)
    assert gate.observe(6, 1, 480.0).reason == "first"


def test_no_clock_is_never_screened_by_the_table():
    assert _gate(TABLES["set18"]).observe(6, 1, None).reason == "first"


def test_without_a_table_the_pace_floor_still_screens():
    gate = g.StageGate("standard", min_round_s=20.0)
    assert gate.observe(6, 1, 480.0).reason == "implausible_at_clock"
    assert gate.observe(5, 1, 480.0).reason == "first"


def test_an_unreadable_table_falls_back_to_the_pace_floor():
    gate = _gate(TABLES["set18"])
    assert gate.observe(6, 1, 480.0).reason == "implausible_at_clock"
    gate.set_table("unreadable")
    assert gate.observe(6, 1, 481.5).reason == "first"      # the 12.5 s floor


def test_the_gate_keeps_its_own_copy_of_the_table():
    table = list(TABLES["set18"])
    gate = _gate(table)
    table.clear()
    assert gate.observe(6, 1, 480.0).reason == "implausible_at_clock"


# -- reachable_ordinal ---------------------------------------------------------

SYNTH = [(0, 1, 1), (60, 1, 2), (120, 1, 3), (240, 2, 1)]


@pytest.mark.parametrize(("t", "want"), [
    (1.0, 1), (29.9, 1), (30.0, 2), (59.9, 2), (60.0, 3),
    (119.9, 3), (120.0, 5),             # the last row, 2-1 (ordinal 5), at twice the pace
])
def test_reachable_is_the_table_round_at_twice_its_pace(t, want):
    assert g.reachable_ordinal(SYNTH, t) == want + g.FORWARD_SLACK_ROUNDS


def test_past_the_last_row_the_reach_grows_at_the_fastest_step():
    # fastest step 60 s, so one more round per 30 s of real clock past 120 s
    assert g.reachable_ordinal(SYNTH, 149.9) == 5 + g.FORWARD_SLACK_ROUNDS
    assert g.reachable_ordinal(SYNTH, 150.0) == 6 + g.FORWARD_SLACK_ROUNDS
    assert g.reachable_ordinal(SYNTH, g.MAX_GAME_S) == g.MAX_ORDINAL


def test_a_round_the_legacy_table_does_not_list_is_still_taken():
    """The legacy table ends at 7-4. Rounds 7-5 to 7-7 are legal, so a long
    game must not be held at 7-5 for lack of a row."""
    gate = _gate(TABLES["legacy"])
    assert TABLES["legacy"][-1][1:] == (7, 4)
    t = float(TABLES["legacy"][-1][0])
    for rnd in (4, 5, 6, 7):
        for i in range(g.WINDOW_READS):
            v = gate.observe(7, rnd, t)
            assert v.kind == (g.SAME if i else g.ACCEPT), (rnd, i, v)
            t += POLL
        t += 40.0


def test_before_the_first_row_the_reach_is_the_first_row():
    assert g.reachable_ordinal([(100, 2, 1), (160, 2, 2)], 10.0) == 5 + g.FORWARD_SLACK_ROUNDS


@pytest.mark.parametrize("bad", [
    None, [], [(0, 1, 1)], "table", [(0, 1, 1), (30, 1, 1)], [(30, 1, 2), (0, 1, 3)],
    [(0, 1, 1), (30, 9, 9)], [(0, 1, 1), (30, 1)], [(0, 1, 1), ("x", 1, 2)],
    [(0, 1, 2), (30, 1, 1)], [(0, 1, 1), (float("nan"), 1, 2)],
    [(-100, 1, 1), (-50, 1, 2)], [(0, 1, 1), (g.MAX_GAME_S + 1, 1, 2)],
    [(0.0, 1, 1), (1e-310, 1, 2)], [(0, 1, 1), (10 ** 400, 1, 2)], [(0, 1, 1), (True, 1, 2)],
])
def test_reachable_is_none_for_every_table_the_pace_refuses(bad):
    assert g.pace_floor_from_table(bad) is None
    assert g.reachable_ordinal(bad, 300.0) is None


@pytest.mark.parametrize("t", [None, 0, -5.0, float("nan"), float("inf"), "300", True,
                               g.MAX_GAME_S + 1])
def test_reachable_is_none_without_a_usable_clock(t):
    assert g.reachable_ordinal(SYNTH, t) is None


# -- the live caller -------------------------------------------------------------

def _live():
    la = tla.TftLiveAnalysis.__new__(tla.TftLiveAnalysis)
    la._last_round = (0, 0)
    la._coach_state = {}
    la._known_augments = []
    la._round_start_time = 0.0
    la._scanned_planning = False
    return la


def _st(stage, rnd, t):
    return {"stage": stage, "round": rnd, "stage_round": f"{stage}-{rnd}",
            "game_time_s": t, "variant": "standard", "round_event": "pvp"}


@pytest.mark.parametrize("name", list(TABLES))
def test_the_live_analysis_holds_a_stage6_misread_at_minute_8(monkeypatch, name):
    monkeypatch.setattr(reader, "time_table", lambda *a, **k: TABLES[name])
    la = _live()
    la.notify_round(_st(3, 2, 500.0))
    for i in range(g.WINDOW_READS + 3):
        la.notify_round(_st(6, 1, 501.5 + i * POLL))
    assert la._last_round == (3, 2)
    assert la._coach_state["stage_round"] == "3-2"


def test_a_new_game_takes_the_table_in_force_then(monkeypatch):
    slow = [(300.0 * i, *g.stage_round_of(i + 1)) for i in range(20)]
    monkeypatch.setattr(reader, "time_table", lambda *a, **k: TABLES["set18"])
    la = _live()
    for i in range(3):
        la.notify_round(_st(5, 3, 1650.0 + i * POLL))
    monkeypatch.setattr(reader, "time_table", lambda *a, **k: slow)
    la.notify_round(_st(1, 1, 5.0))
    la.notify_round(_st(1, 1, 6.5))                       # new game
    for i in range(g.WINDOW_READS + 3):                   # repeated, so only the table holds it
        la.notify_round(_st(2, 1, 160.0 + i * POLL))      # the Set 18 table is at 2-1, this one at 1-1
    assert la._last_round == (1, 1)


def test_an_unreadable_reader_table_leaves_the_live_gate_unrated(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("no table")
    monkeypatch.setattr(reader, "time_table", boom)
    la = _live()
    la.notify_round(_st(6, 1, 480.0))
    assert la._last_round == (6, 1)
