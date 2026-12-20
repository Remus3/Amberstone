"""S144-R-100: a clock SOURCE change inside one TFT game is not a new game.

Before the first per-round write that matches the game, the standalone source
serves the TFT process age as the game clock. After it, the file's own game
length plus its age. The process age includes the load screen, so the served
clock falls by about a minute at the switch (56 s and 67 s in two games
measured 2026-12-13). The stage gate read the fall as a restarted game and the
live analysis cleared the known augments partway through the match.

Synthetic ids only (RM-906).
"""
from __future__ import annotations

import pytest

from core import tft_stage_gate as g
from tft import tft_live_analysis as tla
from tft import tft_standalone as ts
from tft import tft_state_reader as reader

GAME, OTHER = "1000000100", "1000000101"
NOW = 1_700_000_000.0
AGE, FILE = "process_age", "round_file"
AUGMENTS = ["Pandora's Items", "Cybernetic Uplink"]


@pytest.fixture(autouse=True)
def _clear_caches():
    ts._reset_caches_for_tests()
    yield
    ts._reset_caches_for_tests()


def _raw(monkeypatch, *, length=None, file_game=GAME, age=62.4):
    """Synthesize one read of a game whose process is `age` seconds old."""
    monkeypatch.setattr(ts, "_game_create_time", lambda: NOW - age)
    eog = None
    if length is not None:
        eog = {"gameId": int(file_game), "gameMode": "TFT", "queueId": 1090,
               "_mtime": NOW, "statsBlock": {
                   "gameLengthSeconds": length, "setCoreName": "TFTSet18",
                   "players": [{"health": 90, "ffaStanding": 1, "boardPieces": []}]}}
    lcu = {"phase": "InProgress", "game_queue_mode": "TFT", "game_id": GAME}
    return ts.synth_allgamedata(lcu=lcu, running=True, eog=eog, now=NOW)


def _analysis():
    """Build a TftLiveAnalysis without an SDK client or a vision reader."""
    la = tla.TftLiveAnalysis.__new__(tla.TftLiveAnalysis)
    la._last_round = (0, 0)
    la._coach_state = {}
    la._known_augments = list(AUGMENTS)
    la._round_start_time = 0.0
    la._scanned_planning = False
    return la


def _st(sr, t, basis=None, game=GAME):
    state = {"stage": sr[0], "round": sr[1], "stage_round": f"{sr[0]}-{sr[1]}",
             "game_time_s": t, "variant": "standard"}
    if basis is not None:
        state.update(clock_basis=basis, game_id=game)
    return state


def _feed(la, states):
    """Hand each state to the analysis; return the gate's verdicts."""
    gate, seen = la._gate(), []
    observe = gate.observe

    def spy(*args):
        seen.append(observe(*args))
        return seen[-1]
    gate.observe = spy
    for state in states:
        la.notify_coach_state(state)
    del gate.observe
    return seen


def _kinds(la, states):
    return [v.kind for v in _feed(la, states)]


def _opening(game=GAME):
    """The second measured game up to the switch: process age, every 3.5 s."""
    out, t = [], 62.4
    while t <= 146.5:
        sr = (1, 2) if t < 82.4 else (1, 3) if t < 144.1 else (2, 1)
        out.append(_st(sr, round(t, 1), AGE, game))
        t += 3.5
    return out


def _switched(game=GAME):
    return [_st((1, 3), t, FILE, game) for t in (88.0, 91.5, 95.0)]


# -- the source names the clock it served --------------------------------------

def test_no_matching_file_is_the_process_age(monkeypatch):
    raw = _raw(monkeypatch)
    assert raw["gameData"]["gameTime"] == 62.4
    assert raw["rc_standalone"]["clock_basis"] == AGE


def test_a_matching_file_is_the_round_file(monkeypatch):
    raw = _raw(monkeypatch, length=80)
    assert raw["gameData"]["gameTime"] == 80.0
    assert raw["rc_standalone"]["clock_basis"] == FILE


@pytest.mark.parametrize(("length", "file_game"), [(80, OTHER), ("junk", GAME)])
def test_a_file_that_gives_no_clock_is_the_process_age(monkeypatch, length, file_game):
    raw = _raw(monkeypatch, length=length, file_game=file_game)
    assert raw["gameData"]["gameTime"] == 62.4
    assert raw["rc_standalone"]["clock_basis"] == AGE


@pytest.mark.parametrize(("length", "basis"), [(None, AGE), (80, FILE)])
def test_the_reader_carries_the_basis_and_the_game(monkeypatch, length, basis):
    r = reader.TftStateReader.__new__(reader.TftStateReader)
    r._last_level, r._my_name = 1, ""
    r._confirmed_stage, r._confirmed_round = 1, 1
    monkeypatch.setattr(r, "_ocr_data", dict, raising=False)
    state = r._parse(_raw(monkeypatch, length=length))
    assert (state["clock_basis"], state["game_id"]) == (basis, GAME)


def test_a_live_client_read_names_no_basis():
    out = {}
    reader._apply_standalone(out, {"gameData": {"gameTime": 80.0}})
    assert out == {}


# -- the switch inside one game ------------------------------------------------

def test_the_measured_switch_is_not_a_new_game():
    la = _analysis()
    kinds = _kinds(la, _opening() + _switched())
    assert g.NEW_GAME not in kinds
    assert la._known_augments == AUGMENTS


def test_the_switch_goes_back_to_the_round_the_file_clock_gives():
    """The process age ran ahead onto 2-1; the window still says 1-3."""
    la = _analysis()
    _feed(la, _opening())
    assert la._gate().accepted == (2, 1)
    assert _kinds(la, _switched()) == [g.REVERT, g.SAME, g.SAME]
    assert la._gate().accepted == (1, 3)


def test_a_file_lost_and_found_again_is_not_a_new_game():
    """One unread file serves one process-age read, a minute ahead."""
    la = _analysis()
    states = [_st((3, 1), 600.0 + 1.5 * i, FILE) for i in range(4)]
    states += [_st((3, 1), 660.0 + 1.5 * i, AGE) for i in range(3)]
    states += [_st((3, 1), 609.0 + 1.5 * i, FILE) for i in range(4)]
    assert g.NEW_GAME not in _kinds(la, states)
    assert la._known_augments == AUGMENTS


def test_a_game_named_only_at_the_switch_is_the_same_game():
    la = _analysis()
    assert g.NEW_GAME not in _kinds(la, _opening(game="") + _switched())
    assert la._known_augments == AUGMENTS


def test_an_unnamed_gap_does_not_forget_the_game():
    la = _analysis()
    states = [_st((3, 1), 600.0 + 1.5 * i, FILE) for i in range(4)]
    states += [_st((3, 1), 660.0 + 1.5 * i, AGE, "") for i in range(3)]
    states += [_st((3, 1), 609.0 + 1.5 * i, FILE) for i in range(4)]
    assert g.NEW_GAME not in _kinds(la, states)


# -- a real restart still resets -----------------------------------------------

def _late(basis, game=GAME):
    return [_st((5, 2), 1500.0 + 1.5 * i, basis, game) for i in range(4)]


@pytest.mark.parametrize("basis", [FILE, AGE, None])
def test_a_restart_on_one_basis_is_a_new_game(basis):
    la = _analysis()
    _feed(la, _late(basis))
    seen = _feed(la, [_st((1, 1), t, basis) for t in (3.0, 4.5)])
    assert (seen[-1].kind, seen[-1].reason) == (g.NEW_GAME, "clock_reset")
    assert la._known_augments == []


@pytest.mark.parametrize("new_id", [OTHER, ""])
def test_the_next_game_starting_on_the_process_age_is_a_new_game(new_id):
    """The basis changes here too, but another (or an unnamed) game runs."""
    la = _analysis()
    _feed(la, _late(FILE))
    seen = _feed(la, [_st((1, 1), t, AGE, new_id) for t in (3.0, 4.5)])
    assert (seen[-1].kind, seen[-1].reason) == (g.NEW_GAME, "clock_reset")


def test_the_next_game_after_a_live_client_game_is_a_new_game():
    la = _analysis()
    _feed(la, _late(None))
    assert _kinds(la, [_st((1, 1), t, AGE) for t in (3.0, 4.5)])[-1] == g.NEW_GAME


def test_a_live_client_game_after_an_unnamed_one_is_a_new_game():
    la = _analysis()
    _feed(la, _late(AGE, ""))
    assert _kinds(la, [_st((1, 1), t) for t in (3.0, 4.5)])[-1] == g.NEW_GAME


def test_one_unnamed_read_between_two_games_does_not_join_them():
    la = _analysis()
    _feed(la, _late(FILE))
    seen = _feed(la, [_st((1, 1), 3.0, AGE, ""), _st((1, 1), 4.5, FILE, OTHER)])
    assert (seen[-1].kind, seen[-1].reason) == (g.NEW_GAME, "clock_reset")


def test_the_switch_in_the_game_after_a_restart_is_not_another_new_game():
    """The old game's id must not outlive it: the next game may be unnamed
    until its own first file."""
    la = _analysis()
    _feed(la, _late(FILE, OTHER))
    kinds = _kinds(la, [_st((1, 1), 3.0 + 3.5 * i, AGE, "") for i in range(30)])
    assert kinds.count(g.NEW_GAME) == 1
    assert g.NEW_GAME not in _kinds(la, _switched())


# -- StageGate.rebase_clock ----------------------------------------------------

def test_rebase_clock_forgets_the_clock_and_nothing_else():
    gate = g.StageGate("standard", min_round_s=20.0)
    for i in range(4):
        gate.observe(3, 1, 600.0 + 1.5 * i)
    assert gate.observe(3, 1, 400.0).reason == "clock_reset_pending"
    window = list(gate._window)
    gate.rebase_clock()
    assert gate.accepted == (3, 1)
    assert list(gate._window) == window
    assert gate.rate == 20.0
    assert gate.observe(3, 1, 401.5).kind == g.SAME
    assert gate.observe(3, 1, 403.0).kind == g.SAME


def test_the_old_clock_is_no_mark_for_the_new_one():
    gate = g.StageGate("standard", min_round_s=20.0)
    for i in range(4):
        gate.observe(3, 1, 600.0 + 1.5 * i)
    gate.rebase_clock()
    gate.observe(3, 1, 700.0)              # one value ahead of the new clock
    assert gate.observe(3, 1, 590.0).kind == g.SAME


def test_a_restart_after_a_rebase_still_takes_two_reads():
    gate = g.StageGate("standard", min_round_s=20.0)
    for i in range(4):
        gate.observe(3, 1, 600.0 + 1.5 * i)
    gate.observe(3, 1, 400.0)              # one pending read before the rebase
    gate.rebase_clock()
    for i in range(3):
        gate.observe(3, 1, 500.0 + 1.5 * i)
    assert gate.observe(1, 1, 3.0).reason == "clock_reset_pending"
    assert gate.observe(1, 1, 4.5).kind == g.NEW_GAME
