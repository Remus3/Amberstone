"""core/decision_detector.py loop failures are visible and cost nothing extra.

S144-T-3345 and S144-T-3358..3361. Measured before the fix:

1. A tick that failed as a whole, or a heartbeat that could not be written,
   was logged at DEBUG only, so the pill went dead with no reason in the log.
2. A detector error whose text changed every tick logged a WARNING every tick.
3. A read that overlapped an atomic replace raised PermissionError (124 of
   115725 reads in a tight loop) and read as "nothing pending" / "dead".
4. JSON nested too deep raised RecursionError out of all three readers.
5. A pending write that failed still spent a per-game slot and the min-gap.
"""
from __future__ import annotations

import json
import logging
import time
from pathlib import Path

import pytest

import core.decision_detector as dd
from core.decision_detector import Decision, DecisionLoop, DecisionStore

DEEP = "[" * 200_000
SNAP = {"gameData": {"gameTime": 900.0, "gameMode": "CLASSIC"}}


def _decision(id_: str = "d1") -> Decision:
    return Decision(id=id_, type="t", title="t", subtitle="s",
                    options=["a", "b"], created_at_unix=time.time(),
                    created_at_game_time=900.0, expires_at_game_time=9000.0)


@pytest.fixture
def store(tmp_path, monkeypatch) -> DecisionStore:
    monkeypatch.setattr(dd, "_LOCK_PATH", tmp_path / "d.lock")
    monkeypatch.setattr(dd, "_HEARTBEAT_PATH", tmp_path / "hb.json")
    monkeypatch.setattr(dd, "_VISION_STATE", tmp_path / "none.json")
    monkeypatch.setattr(dd, "DECISION_REGISTRY", [])
    return DecisionStore(tmp_path / "p.json", tmp_path / "l.jsonl")


def _run(store, ticks: int, before_tick=lambda n: None) -> DecisionLoop:
    """Run exactly `ticks` live ticks on this thread, then one idle tick."""
    loop = DecisionLoop(store=store, poll_interval_s=0.0)
    seen = [0]

    def _fetch():
        seen[0] += 1
        if seen[0] > ticks:
            loop._stop.set()
            return None, 0.0
        before_tick(seen[0])
        return SNAP, 0.0
    loop._fetch_snapshot = _fetch
    loop._loop()
    return loop


def _warnings(caplog) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.levelno >= logging.WARNING]


@pytest.fixture
def log(caplog):
    caplog.set_level(logging.INFO, logger="rc.decision_detector")
    return caplog


class TestTickFailureIsLogged:

    def test_persistent_failure_warns_once_and_names_the_type(
            self, store, monkeypatch, log):
        calls = [0]

        def _boom(*_a):
            calls[0] += 1
            raise RuntimeError(f"disk {calls[0]}")  # the text varies
        monkeypatch.setattr(store, "reconcile", _boom)
        _run(store, 6)
        assert calls[0] == 6
        assert len(_warnings(log)) == 1
        assert "RuntimeError: disk 1" in _warnings(log)[0]

    def test_warns_again_after_a_minute(self, store, monkeypatch, log):
        mono = [1000.0]
        monkeypatch.setattr(dd.time, "monotonic", lambda: mono[0])

        def _boom(*_a):
            raise RuntimeError("disk")
        monkeypatch.setattr(store, "_write_pending", _boom)

        def _clock(n):
            mono[0] = {1: 1000.0, 2: 1059.5, 3: 1060.0}[n]
            counts.append(len(_warnings(log)))
        counts = []
        _run(store, 3, _clock)
        assert [*counts, len(_warnings(log))] == [0, 1, 1, 2]

    def test_a_different_failure_warns_at_once(self, store, monkeypatch, log):
        errs = iter([RuntimeError("a"), RuntimeError("a"), KeyError("b")])

        def _boom(*_a):
            raise next(errs)
        monkeypatch.setattr(store, "reconcile", _boom)
        _run(store, 3)
        assert [("KeyError" in w) for w in _warnings(log)] == [False, True]

    def test_recovery_is_logged_and_rearms(self, store, monkeypatch, log):
        real = store.reconcile
        tick = [0]

        def _flaky(*a):
            tick[0] += 1
            if tick[0] in (1, 3):
                raise RuntimeError("disk")
            return real(*a)
        monkeypatch.setattr(store, "reconcile", _flaky)
        loop = _run(store, 4)
        assert len(_warnings(log)) == 2
        assert sum("recovered" in r.getMessage() for r in log.records) == 2
        assert loop.heartbeat()["counter"] == 2

    def test_message_is_length_capped(self, store, monkeypatch, log):
        def _boom(*_a):
            raise RuntimeError("x" * 5000)
        monkeypatch.setattr(store, "reconcile", _boom)
        _run(store, 1)
        assert len(_warnings(log)[0]) < dd._MAX_ERR_CHARS + 100

    def test_healthy_loop_logs_nothing(self, store, log):
        _run(store, 5)
        assert log.records == []


class TestHeartbeatWriteFailureIsLogged:

    def test_persistent_failure_warns_once(self, store, monkeypatch, log):
        real = dd.atomic_write_json

        def _write(path, data):
            if path == dd._HEARTBEAT_PATH:
                raise PermissionError("held")
            real(path, data)
        monkeypatch.setattr(dd, "atomic_write_json", _write)
        _run(store, 5)
        assert len(_warnings(log)) == 1
        assert "heartbeat" in _warnings(log)[0]

    def test_a_good_write_rearms_the_warning(self, store, monkeypatch, log):
        real = dd.atomic_write_json
        writes = [0]

        def _write(path, data):
            if path == dd._HEARTBEAT_PATH:
                writes[0] += 1
                if writes[0] != 2:
                    raise PermissionError("held")
            real(path, data)
        monkeypatch.setattr(dd, "atomic_write_json", _write)
        _run(store, 3)
        assert len(_warnings(log)) == 2


class TestDetectorWarningRateLimit:

    def test_varying_text_is_one_signature(self, store, monkeypatch, log):
        n = [0]

        def _boom(_snap, _vs):
            n[0] += 1
            raise KeyError(f"row {n[0]}")
        monkeypatch.setattr(dd, "DECISION_REGISTRY", [_boom])
        loop = _run(store, 6)
        assert n[0] == 6
        assert len(_warnings(log)) == 1
        assert "row 6" in loop.heartbeat()["last_detector_error"]

    def test_a_second_failing_detector_warns_at_once(self, store, monkeypatch, log):
        tick = [0]

        def _first(_snap, _vs):
            tick[0] += 1
            if tick[0] > 1:
                raise KeyError("a")

        def _last(_snap, _vs):
            raise KeyError("b")
        monkeypatch.setattr(dd, "DECISION_REGISTRY", [_first, _last])
        _run(store, 3)
        assert [w.split()[0] for w in _warnings(log)] == ["1/2", "2/2"]


def _fail_reads(monkeypatch, path: Path, times: int) -> list[int]:
    """Make the next `times` reads of `path` fail as an atomic replace does."""
    real = Path.read_text
    calls = [0]

    def _read(self, *a, **k):
        if self == path:
            calls[0] += 1
            if calls[0] <= times:
                raise PermissionError(13, "Permission denied", str(self))
        return real(self, *a, **k)
    monkeypatch.setattr(Path, "read_text", _read)
    monkeypatch.setattr(dd.time, "sleep", lambda _s: None)
    return calls


class TestReadOverlappingAReplace:

    def test_pending_is_not_read_as_empty(self, store, monkeypatch):
        store._write_pending([{"id": "a"}])
        _fail_reads(monkeypatch, store._pending_path, 1)
        assert store.list_pending() == [{"id": "a"}]

    def test_heartbeat_is_not_read_as_dead(self, store, monkeypatch):
        _run(store, 1)
        _fail_reads(monkeypatch, dd._HEARTBEAT_PATH, 1)
        assert dd.read_heartbeat()["alive"] is True

    def test_retries_are_bounded(self, store, monkeypatch):
        store._write_pending([{"id": "a"}])
        calls = _fail_reads(monkeypatch, store._pending_path, 10 ** 9)
        assert store.list_pending() == []
        assert 2 <= calls[0] <= 5

    def test_missing_file_is_not_retried(self, store, monkeypatch):
        calls = _fail_reads(monkeypatch, store._pending_path, 0)
        assert store.list_pending() == []
        assert calls[0] == 1


class TestTooDeepJson:

    def test_pending_is_repaired(self, store):
        store._pending_path.write_text(DEEP, encoding="utf-8")
        assert store.list_pending() == []
        store.reconcile([_decision()], 900.0)
        assert [d["id"] for d in store.list_pending()] == ["d1"]

    def test_heartbeat_reads_dead(self, store):
        dd._HEARTBEAT_PATH.write_text(DEEP, encoding="utf-8")
        assert dd.read_heartbeat()["alive"] is False

    def test_bad_log_line_does_not_hide_an_answer(self, store):
        good = json.dumps({"id": "d1", "created_at_unix": 50.0})
        store._log_path.write_text(
            '{"id": "d1", "x": ' + DEEP + "\n" + good + "\n", encoding="utf-8")
        assert store.answered_since("d1", 10.0) is True


class TestFailedPendingWriteIsRefunded:

    def _loop(self, store, monkeypatch, outcomes):
        real = store._write_pending
        feed = iter(outcomes)

        def _write(items):
            out = next(feed, True)
            if isinstance(out, Exception):
                raise out
            return real(items) if out else False
        monkeypatch.setattr(store, "_write_pending", _write)
        monkeypatch.setattr(dd, "DECISION_REGISTRY", [lambda _s, _v: _decision()])
        return _run(store, 2)

    @pytest.mark.parametrize("bad", [False, RuntimeError("x")])
    def test_prompt_shows_on_the_next_tick_for_one_slot(
            self, store, monkeypatch, bad):
        seen = []
        real = DecisionStore.reconcile

        def _spy(fresh, *rest):
            seen.append([d.id for d in fresh])
            return real(store, fresh, *rest)
        monkeypatch.setattr(store, "reconcile", _spy)
        loop = self._loop(store, monkeypatch, [bad])
        assert seen[:2] == [["d1"], ["d1"]]
        assert loop._game_decisions == 1

    def test_a_good_write_spends_one_slot(self, store, monkeypatch):
        loop = self._loop(store, monkeypatch, [])
        assert loop._game_decisions == 1
        assert loop._last_new_m is not None
