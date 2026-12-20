"""core/decision_detector.py: an answered prompt stays answered.

S144-T-3362, S144-T-3367 and S144-T-3368. Measured before the fix:

1. An answer recorded between the loop's two reads of the pending list was
   undone: reconcile added the prompt back, and as a pending id it then passed
   the cap on every tick, so it could be answered and logged twice.
2. A restarted loop forgot which prompts were answered, so the question came
   back for the rest of its detector's window.
3. A vision read that overlapped the writer's replace read as "nobody is
   missing", which evicted a live prompt; the min-gap then kept it away.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

import core.decision_detector as dd
from core.decision_detector import Decision, DecisionLoop, DecisionStore

ID = "objective_contest:Dragon:1800"


def _decision(id_: str = ID, game_time: float = 1750.0, *,
              started: float = 10_000.0) -> Decision:
    """Build a prompt seen at `game_time` in a match that began at `started`."""
    return Decision(id=id_, type="t", title="t", subtitle="s",
                    options=["a", "b"], created_at_unix=started + game_time,
                    created_at_game_time=game_time, expires_at_game_time=9000.0)


@pytest.fixture
def mono(monkeypatch) -> list[float]:
    now = [1000.0]
    monkeypatch.setattr(dd.time, "monotonic", lambda: now[0])
    return now


@pytest.fixture
def store(tmp_path, monkeypatch) -> DecisionStore:
    monkeypatch.setattr(dd, "_LOCK_PATH", tmp_path / "d.lock")
    monkeypatch.setattr(dd, "_HEARTBEAT_PATH", tmp_path / "hb.json")
    monkeypatch.setattr(dd, "_VISION_STATE", tmp_path / "vision.json")
    return DecisionStore(tmp_path / "p.json", tmp_path / "l.jsonl")


def _ids(store) -> list[str]:
    return [d["id"] for d in store.list_pending()]


def _log_ids(store) -> list[str]:
    if not store._log_path.exists():
        return []
    return [json.loads(x)["id"] for x in
            store._log_path.read_text(encoding="utf-8").splitlines()]


def _answer_after_cap(loop, store, monkeypatch, id_: str) -> None:
    """Answer `id_` from the dashboard right after the next cap pass."""
    real = loop._apply_rate_cap

    def _cap(fresh):
        kept = real(fresh)
        monkeypatch.setattr(loop, "_apply_rate_cap", real)
        dashboard = DecisionStore(store._pending_path, store._log_path)
        assert dashboard.record_choice(id_, "a")
        return kept
    monkeypatch.setattr(loop, "_apply_rate_cap", _cap)


class TestAnswerBetweenTheTwoReads:

    def test_the_answered_prompt_is_not_written_back(
            self, store, mono, monkeypatch):
        loop = DecisionLoop(store=store)
        loop._publish([_decision()], 1750.0)
        assert _ids(store) == [ID]
        _answer_after_cap(loop, store, monkeypatch, ID)
        loop._publish([_decision(game_time=1751.0)], 1751.0)
        assert _ids(store) == []

    def test_it_stays_away_and_is_logged_once(self, store, mono, monkeypatch):
        loop = DecisionLoop(store=store)
        loop._publish([_decision()], 1750.0)
        _answer_after_cap(loop, store, monkeypatch, ID)
        for n in range(1, 4):
            mono[0] += 35.0
            loop._publish([_decision(game_time=1750.0 + n)], 1750.0 + n)
            assert store.record_choice(ID, "b") is None
        assert _log_ids(store) == [ID]
        assert loop._game_decisions == 1

    def test_another_prompt_in_the_same_tick_is_kept(
            self, store, mono, monkeypatch):
        loop = DecisionLoop(store=store)
        loop._publish([_decision()], 1750.0)
        mono[0] += 35.0
        loop._publish([_decision(), _decision("other")], 1751.0)
        _answer_after_cap(loop, store, monkeypatch, ID)
        loop._publish([_decision(), _decision("other")], 1752.0)
        assert _ids(store) == ["other"]

    def test_a_prompt_inherited_from_the_last_process(
            self, store, mono, monkeypatch):
        store.reconcile([_decision()], 1750.0)
        loop = DecisionLoop(store=store)         # never emitted ID itself
        _answer_after_cap(loop, store, monkeypatch, ID)
        loop._publish([_decision(game_time=1751.0)], 1751.0)
        assert _ids(store) == []

    def test_an_unanswered_prompt_lost_from_the_file_returns(self, store, mono):
        loop = DecisionLoop(store=store)
        loop._publish([_decision()], 1750.0)
        real = loop._apply_rate_cap

        def _cap(fresh):
            kept = real(fresh)
            store._pending_path.unlink()
            return kept
        loop._apply_rate_cap = _cap
        loop._publish([_decision(game_time=1751.0)], 1751.0)
        assert _ids(store) == [ID]


class TestRestartedLoop:

    def test_an_answer_from_before_the_restart_holds(self, store, mono):
        DecisionLoop(store=store)._publish([_decision()], 1750.0)
        assert store.record_choice(ID, "a")
        loop = DecisionLoop(store=store)
        loop._publish([_decision(game_time=1760.0)], 1760.0)
        assert _ids(store) == []
        assert (loop._game_decisions, loop._last_new_m) == (0, None)

    def test_an_answer_from_an_earlier_match_does_not(self, store, mono):
        store.reconcile([_decision(started=5000.0)], 1750.0)
        assert store.record_choice(ID, "a")
        DecisionLoop(store=store)._publish([_decision()], 1750.0)
        assert _ids(store) == [ID]

    def test_a_skipped_ahead_clock_does_not_reach_the_last_match(
            self, store, mono, monkeypatch):
        # Practice Tool can skip the clock ahead, so "now minus game time" can
        # land inside the last match. The loop saw the clock restart at 9000.
        loop = DecisionLoop(store=store)
        wall = [8000.0]
        monkeypatch.setattr(dd.time, "time", lambda: wall[0])
        loop._observe_clock({"gameData": {"gameTime": 1750.0}})
        loop._publish([_decision(started=8000.0 - 1750.0)], 1750.0)
        assert store.record_choice(ID, "a")
        wall[0] = 9000.0
        loop._observe_clock({"gameData": {"gameTime": 1.0}})
        mono[0] += 35.0
        loop._publish([_decision(started=9100.0 - 1750.0)], 1750.0)
        assert _ids(store) == [ID]


class TestVisionReadOverlappingAReplace:

    def _fail(self, monkeypatch, times: int) -> list[int]:
        real, calls = Path.read_text, [0]

        def _read(self, *a, **k):
            if self == dd._VISION_STATE:
                calls[0] += 1
                if calls[0] <= times:
                    raise PermissionError(13, "Permission denied", str(self))
            return real(self, *a, **k)
        monkeypatch.setattr(Path, "read_text", _read)
        monkeypatch.setattr(dd.time, "sleep", lambda _s: None)
        return calls

    def test_it_is_read_again(self, store, monkeypatch):
        doc = {"t_now": time.time(), "enemies": {"A": {"missing_for_s": 30}}}
        dd._VISION_STATE.write_text(json.dumps(doc), encoding="utf-8")
        self._fail(monkeypatch, 1)
        assert DecisionLoop(store=store)._read_vision_state() == doc

    def test_a_file_that_stays_locked_is_no_vision(self, store, monkeypatch):
        dd._VISION_STATE.write_text("{}", encoding="utf-8")
        calls = self._fail(monkeypatch, 10 ** 9)
        assert DecisionLoop(store=store)._read_vision_state() == {}
        assert 2 <= calls[0] <= 5
