"""S144-T-3263: a round whose planning window passed while _loop was busy.

_loop starts a round's one planning scan 1.5 to 3.5 s in. A scan still running
from the round before held the thread past that, so the round got no scan. It
now starts late, up to _LATE_PLANNING_SCAN_S, and only when no scan has started
since the round did.

The real _loop and _apply_round run on a fake clock: sleeping and scanning both
advance it, and a round change lands at its own time, mid-scan included.
"""
from __future__ import annotations

import types

import pytest

from tft import tft_live_analysis as tla

_T0 = 1000.0
_LATEST_S = getattr(tla.TftLiveAnalysis, "_LATE_PLANNING_SCAN_S", (0.0, 0.0))[1]
# Shortest planning phase measured in three live TFT.log files (63 phases:
# about 18, 32 or 54 s).
_SHORTEST_PLANNING_S = 18.0


class _Run:
    def __init__(self, monkeypatch, scan_s=0.0):
        self.now, self.end, self.events = _T0, _T0, []
        self.scans = []       # (start time, round on the board at the start)
        self.scan_s = scan_s  # seconds, or a callable(scan index) -> seconds
        obj = self.obj = tla.TftLiveAnalysis.__new__(tla.TftLiveAnalysis)
        obj._last_round, obj._last_vision = (0, 0), 0.0
        obj._round_start_time, obj._scanned_planning = 0.0, False
        obj._force_flag, obj._running, obj._coach_state = False, True, {}
        monkeypatch.setattr(obj, "_is_god_round", lambda _sr: False)
        monkeypatch.setattr(obj, "_run_cycle", self._scan)
        monkeypatch.setattr(tla, "time", types.SimpleNamespace(
            time=lambda: self.now, sleep=self._advance))

    def _advance(self, seconds):
        until = self.now + seconds
        while self.events and self.events[0][0] <= until:
            self.now, action = self.events.pop(0)
            action()
        self.now = until
        if self.now >= self.end:
            self.obj._running = False

    def _scan(self):
        self.scans.append((self.now - _T0, self.obj._last_round))
        held = self.scan_s
        self._advance(held(len(self.scans) - 1) if callable(held) else held)

    def round_at(self, at, stage, rnd, revert=False):
        view = {"stage": stage, "round": rnd}
        self.events.append((_T0 + at, lambda: self.obj._apply_round(view, revert)))

    def force_at(self, at):
        self.events.append((_T0 + at, lambda: setattr(self.obj, "_force_flag", True)))

    def play(self, seconds):
        self.events.sort(key=lambda e: e[0])
        self.end = _T0 + seconds
        self.obj._loop()
        assert not self.events, "the run ended before every event landed"
        return self.scans


def _first_scan_takes(seconds):
    return lambda index: seconds if index == 0 else 0.0


def test_an_idle_loop_scans_once_inside_the_window(monkeypatch):
    run = _Run(monkeypatch)
    run.round_at(0.0, 2, 2)
    scans = run.play(30.0)
    assert [r for _, r in scans] == [(2, 2)]
    assert 1.5 <= scans[0][0] < 3.5


def test_a_forced_scan_over_the_round_start_does_not_cost_the_round(monkeypatch):
    run = _Run(monkeypatch, _first_scan_takes(12.0))
    run.force_at(0.0)
    run.round_at(5.0, 2, 3)
    scans = run.play(40.0)
    assert [r for _, r in scans] == [(0, 0), (2, 3)]
    assert scans[1][0] - 5.0 > 3.5


def test_a_slow_planning_scan_does_not_cost_the_next_round(monkeypatch):
    run = _Run(monkeypatch, _first_scan_takes(30.0))
    run.round_at(0.0, 2, 2)
    run.round_at(25.0, 2, 3)
    assert [r for _, r in run.play(70.0)] == [(2, 2), (2, 3)]


@pytest.mark.parametrize("held", [0.0, 4.0, 8.0, 12.0, 16.0, 20.0, 45.0, 60.0])
def test_no_scan_starts_in_combat_and_none_repeats(monkeypatch, held):
    run = _Run(monkeypatch, _first_scan_takes(held))
    run.force_at(0.0)
    run.round_at(3.0, 2, 3)
    late = [at - 3.0 for at, r in run.play(120.0) if r == (2, 3)]
    assert len(late) <= 1
    assert all(at < _LATEST_S for at in late)


@pytest.mark.parametrize("into_round", [0.5, 1.0, 2.0, 3.5, 5.0, 6.5, 8.0, 10.0, 11.5])
def test_the_owed_scan_starts_on_the_first_free_tick(monkeypatch, into_round):
    """The forced scan starts at 1.5 and holds 12 s, so _loop is free at 15.0."""
    run = _Run(monkeypatch, _first_scan_takes(12.0))
    run.force_at(0.0)
    run.round_at(15.0 - into_round, 2, 3)
    scans = run.play(60.0)
    assert [r for _, r in scans] == [(0, 0), (2, 3)]
    started = scans[1][0] - (15.0 - into_round)
    assert started == (into_round if into_round >= 1.5 else into_round + 1.5)


def test_the_bound_leaves_room_before_the_shortest_planning_phase_ends():
    # The round is seen late: one 1.5 s poll, and up to two more while the
    # stage gate confirms the read.
    assert 3.5 < _LATEST_S <= _SHORTEST_PLANNING_S - 3 * 1.5


def test_a_forced_scan_inside_the_round_is_that_rounds_scan(monkeypatch):
    """It started after the round did, so nothing is owed when it ends late."""
    run = _Run(monkeypatch, _first_scan_takes(6.0))
    run.round_at(0.0, 2, 2)
    run.force_at(1.0)
    assert [r for _, r in run.play(40.0)] == [(2, 2)]


def test_a_reverted_flicker_already_scanned_buys_no_second_scan(monkeypatch):
    """2-2 is scanned, 2-3 flickers in and back: still one scan."""
    run = _Run(monkeypatch)
    run.round_at(0.0, 2, 2)
    run.round_at(5.0, 2, 3)
    run.round_at(6.0, 2, 2, revert=True)
    assert len(run.play(40.0)) == 1


def test_a_flicker_scanned_as_the_wrong_round_buys_no_second_scan(monkeypatch):
    """The misread round was scanned; the board read was the real round's."""
    run = _Run(monkeypatch)
    run.round_at(0.0, 2, 2)
    run.round_at(1.0, 2, 3)
    run.round_at(5.0, 2, 2, revert=True)
    assert len(run.play(40.0)) == 1


def test_no_round_yet_never_scans(monkeypatch):
    assert _Run(monkeypatch).play(40.0) == []
