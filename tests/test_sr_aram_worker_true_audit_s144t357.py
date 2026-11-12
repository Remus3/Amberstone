"""True-audit (s144 cycle 357) of core/sr_aram_worker.py.

Each test drives ``SrAramWorker._run`` synchronously against a scripted
reader (the tests/test_sr_aram_worker_edge_p24.py harness) and pins one
finding:

- F1 a state whose ``game_mode`` is not a str (the Live Client wire value is
  passed through verbatim by game_reader/snapshot_normalizer.py) raised
  AttributeError on ``.upper()`` after the tick had already been counted as a
  success, so no WorkerResult was ever enqueued for that game.
- F2 a truthy state that is not a dict was treated as a live game: it set
  the in-game flag and the success clock, then raised, and the following
  None reads emitted a game-end for a game that never existed.
- F3 a disallow verdict from the feature policy fell through to
  ``submit_state`` when writing the disabled placeholder raised.
- F4 a ``dead_enemies`` value that is not a list or tuple raised TypeError
  (None) or was counted per character (a str), so the coach either lost the
  tick or saw a false kill window.
- F5 a reader without the tracking dicts skipped the per-game subresource
  counter reset.
- F6 a read error was logged at DEBUG only, so a persistent failure was
  invisible at the default level.
"""
from __future__ import annotations

import logging
import queue

import pytest

import core.feature_policy as fp
import core.sr_aram_worker as srw
import game_reader.snapshot_normalizer as sn
from core.sr_aram_worker import SrAramWorker
from tests.fixtures.state_dicts import SR_STATE

_S = dict(SR_STATE, game_mode="CLASSIC")


class _ScriptReader:
    """read_game() replays a script; an exception instance is raised. Stops
    the worker when the script is exhausted."""

    def __init__(self, worker, script):
        self._w = worker
        self._script = list(script)

    def read_game(self):
        if not self._script:
            self._w._stop_event.set()
            return None
        item = self._script.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item


class _Coach:
    def __init__(self):
        self.submitted = []

    def submit_state(self, swd):
        self.submitted.append(swd)


@pytest.fixture(autouse=True)
def _fast_backoff(monkeypatch):
    monkeypatch.setattr(srw, "BACKOFF_MIN_S", 0.0)
    monkeypatch.setattr(srw, "BACKOFF_MAX_S", 0.0)


@pytest.fixture
def allow_policy(monkeypatch):
    monkeypatch.setattr(fp, "is_allowed", lambda mode, feature: True)
    monkeypatch.setattr(
        fp, "write_disabled_placeholder",
        lambda *a, **k: pytest.fail("placeholder written under an allow"),
    )


def _drive(script, coach=None):
    rq = queue.Queue(maxsize=256)
    w = SrAramWorker(result_queue=rq, coach=coach)
    w._reader = _ScriptReader(w, script)
    w._run(w._generation)
    out = []
    while True:
        try:
            out.append(rq.get_nowait())
        except queue.Empty:
            return w, out


def _states(results):
    return [r for r in results if r.state is not None]


def _ends(results):
    return [r for r in results if r.end_signal]


# -- F1: non-str game_mode never loses the tick ----------------------------

@pytest.mark.parametrize("bad", [None, 5, ["CLASSIC"], b"CLASSIC", {"m": 1}])
def test_non_str_game_mode_still_enqueues_the_state(bad, allow_policy):
    st = dict(_S, game_mode=bad)
    coach = _Coach()
    _w, out = _drive([None, st, st], coach=coach)
    got = _states(out)
    assert len(got) == 2
    assert got[0].state is st
    # the ABSENT -> PRESENT edge still fires on the first good read
    assert [r.is_first for r in got] == [True, False]
    # the module's documented fallback canon mode
    assert got[0].canon_mode == "SR"
    # an unknown mode is not an SR mode: no SR coaching for it
    assert coach.submitted == []


def test_non_str_game_mode_then_game_end_is_signalled(allow_policy):
    st = dict(_S, game_mode=None)
    _w, out = _drive([st] + [None] * srw.NONE_STREAK_END)
    assert len(_ends(out)) == 1


def test_missing_game_mode_still_defaults_to_classic(allow_policy):
    st = {k: v for k, v in _S.items() if k != "game_mode"}
    coach = _Coach()
    _w, out = _drive([st], coach=coach)
    assert len(_states(out)) == 1
    assert len(coach.submitted) == 1


@pytest.mark.parametrize("gm", ["CLASSIC", "ranked", "PracticeTool", "JADE"])
def test_str_sr_modes_still_submit(gm, allow_policy):
    coach = _Coach()
    _w, out = _drive([dict(_S, game_mode=gm)], coach=coach)
    assert len(_states(out)) == 1
    assert len(coach.submitted) == 1


def test_aram_session_start_canon_mode_still_resolved(allow_policy):
    from core.game_snapshot import mode_from_game_mode_string
    coach = _Coach()
    _w, out = _drive([None, dict(_S, game_mode="ARAM")], coach=coach)
    got = _states(out)
    assert got[0].canon_mode == mode_from_game_mode_string("ARAM")
    assert coach.submitted == []


# -- F2: a non-dict truthy state is not a game ------------------------------

@pytest.mark.parametrize("junk", [["x"], "CLASSIC", 7, (1, 2)])
def test_non_dict_state_is_not_a_game(junk, allow_policy):
    w, out = _drive([None, junk] + [None] * (srw.NONE_STREAK_END + 1))
    assert _states(out) == []
    assert _ends(out) == [], "game-end emitted for a game that never existed"
    assert w.last_success_ts == 0.0


def test_non_dict_state_does_not_fire_the_start_edge(allow_policy):
    _w, out = _drive([None, ["x"], _S])
    # the junk read is a read failure: the next good read re-primes
    assert [r.is_first for r in _states(out)] == [False]


# -- F3: a disallow verdict never submits ----------------------------------

def test_disallow_with_failing_placeholder_never_submits(monkeypatch):
    monkeypatch.setattr(fp, "is_allowed", lambda mode, feature: False)

    def _boom(*a, **k):
        raise OSError("disk full")

    monkeypatch.setattr(fp, "write_disabled_placeholder", _boom)
    coach = _Coach()
    _w, out = _drive([_S], coach=coach)
    assert coach.submitted == []
    assert len(_states(out)) == 1


def test_disallow_writes_the_placeholder_and_never_submits(monkeypatch):
    written = []
    monkeypatch.setattr(fp, "is_allowed", lambda mode, feature: False)
    monkeypatch.setattr(fp, "write_disabled_placeholder",
                        lambda mode, *a, **k: written.append(mode))
    coach = _Coach()
    _drive([_S], coach=coach)
    assert coach.submitted == []
    assert written == ["sr"]


def test_policy_error_still_allows_by_default(monkeypatch):
    def _boom(mode, feature):
        raise RuntimeError("policy broken")

    monkeypatch.setattr(fp, "is_allowed", _boom)
    coach = _Coach()
    _drive([_S], coach=coach)
    assert len(coach.submitted) == 1


# -- F4: dead_enemies shape -------------------------------------------------

@pytest.mark.parametrize("bad", [None, "AhriZed", 3, {"a": 1, "b": 2}])
def test_bad_dead_enemies_counts_zero_and_still_submits(bad, allow_policy):
    coach = _Coach()
    _drive([dict(_S, dead_enemies=bad)], coach=coach)
    assert len(coach.submitted) == 1
    assert coach.submitted[0]["dead_count"] == 0
    assert coach.submitted[0]["kill_window"] is False


@pytest.mark.parametrize("dead,count,window", [
    ([], 0, False), (["Ahri"], 1, False), (["Ahri", "Zed"], 2, True),
    (("Ahri", "Zed", "Lux"), 3, True),
])
def test_dead_enemies_list_counts(dead, count, window, allow_policy):
    coach = _Coach()
    _drive([dict(_S, dead_enemies=dead)], coach=coach)
    assert coach.submitted[0]["dead_count"] == count
    assert coach.submitted[0]["kill_window"] is window


# -- F5: the per-game counter reset always runs -----------------------------

def test_reset_runs_counter_reset_without_tracking_dicts(monkeypatch, caplog):
    caplog.set_level(logging.DEBUG, logger="rc.worker")
    calls = []
    monkeypatch.setattr(sn, "reset_liveclient_subresource_failures",
                        lambda: calls.append(1))
    w = SrAramWorker(result_queue=queue.Queue(), coach=None)
    w.reset_reader_state("new game")
    w._apply_pending_reset(object())
    assert calls == [1]
    assert w._reset_pending is False
    # a reader without the dicts has nothing to clear: not a failure
    assert _warnings(caplog) == []


def test_reset_failing_clear_still_clears_the_rest(monkeypatch):
    calls = []
    monkeypatch.setattr(sn, "reset_liveclient_subresource_failures",
                        lambda: calls.append(1))

    class _BadDict(dict):
        def clear(self):
            raise RuntimeError("clear failed")

    class _R:
        def __init__(self):
            self._enemy_last_seen = _BadDict(Ahri=1.0)
            self._enemy_death_time = {"Zed": 2.0}

    r = _R()
    w = SrAramWorker(result_queue=queue.Queue(), coach=None)
    w.reset_reader_state("new game")
    w._apply_pending_reset(r)
    assert r._enemy_death_time == {}
    assert calls == [1]


def test_reset_clears_tracking_dicts_and_counters(monkeypatch):
    calls = []
    monkeypatch.setattr(sn, "reset_liveclient_subresource_failures",
                        lambda: calls.append(1))

    class _R:
        def __init__(self):
            self._enemy_last_seen = {"Ahri": 1.0}
            self._enemy_death_time = {"Zed": 2.0}

    r = _R()
    w = SrAramWorker(result_queue=queue.Queue(), coach=None)
    w.reset_reader_state("new game")
    w._apply_pending_reset(r)
    assert r._enemy_last_seen == {} and r._enemy_death_time == {}
    assert calls == [1]


def test_counter_reset_failure_does_not_raise(monkeypatch):
    def _boom():
        raise RuntimeError("x")

    monkeypatch.setattr(sn, "reset_liveclient_subresource_failures", _boom)
    w = SrAramWorker(result_queue=queue.Queue(), coach=None)
    w.reset_reader_state("new game")
    w._apply_pending_reset(object())
    assert w._reset_pending is False


# -- F6: a read-error streak is visible at WARNING once ---------------------

def _warnings(caplog):
    return [r for r in caplog.records
            if r.name == "rc.worker" and r.levelno == logging.WARNING]


def test_read_error_streak_warns_once_per_streak(caplog, allow_policy):
    caplog.set_level(logging.DEBUG, logger="rc.worker")
    _drive([RuntimeError("a"), RuntimeError("b"), RuntimeError("c"),
            _S, RuntimeError("d")])
    warns = _warnings(caplog)
    assert len(warns) == 2
    assert all("RuntimeError" in r.getMessage() for r in warns)


def test_read_error_warning_carries_no_exception_text(caplog, allow_policy):
    caplog.set_level(logging.DEBUG, logger="rc.worker")
    _drive([RuntimeError("payload-text-xyz")])
    warns = _warnings(caplog)
    assert len(warns) == 1
    assert "payload-text-xyz" not in warns[0].getMessage()
