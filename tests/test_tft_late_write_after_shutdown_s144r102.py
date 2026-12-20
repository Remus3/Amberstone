"""S144-R-102, engine half: a TFT coach call that outlives its game writes nothing.

At game end the facade (coaches/tft_coach.py ``Coach.shutdown``) blanks
tft_coaching_data.json first, then the worker shuts the engine down. The
engine's ``TftCoach`` thread can still be inside the model call, for up to its
20 s timeout, and used to write the finished game's advice over the blank.

The vision half of the row (tft/tft_live_analysis.py ``TftLiveAnalysis``) is
lane/true-audit 40a2af4916 (S144-T-3257) and is not tested here.
"""
from __future__ import annotations

import json
import threading
from types import SimpleNamespace

import pytest

from coaches.tft_coach import Coach
from core.coaching_payload import tft_advice_payload
from tests._timing_budget import fleet_test_guard
from tft import tft_coach_engine as eng

_WAIT_S = 30.0   # upper bound only: every wait ends on an event
_STATE = {"stage": 4, "round": 2, "stage_round": "4-2", "health": 20}
_REPLY = "Action: ROLL DOWN NOW\nBoard: Jinx D7\n"


class _Client:
    """A model client whose call holds until ``release`` is set."""

    def __init__(self, error: Exception | None = None) -> None:
        self.entered = threading.Event()
        self.release = threading.Event()
        self.calls = 0
        self._error = error
        self.messages = SimpleNamespace(create=self._create)

    def _create(self, **_kwargs):
        self.calls += 1
        self.entered.set()
        assert self.release.wait(fleet_test_guard.budget(_WAIT_S))
        if self._error is not None:
            raise self._error
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=_REPLY)])


@pytest.fixture
def stamps(monkeypatch, tmp_path):
    """Keep the engine off live state; returns the coaching stamps it writes."""
    seen: list = []
    monkeypatch.setattr("core.cost_tracker.get_tracker",
                        lambda: SimpleNamespace(gate_disabled=lambda _m: False))
    monkeypatch.setattr("core.cost_tracker.record_anthropic_response",
                        lambda *_a, **_k: None)
    monkeypatch.setattr("core.coaching_timestamps.write_coaching_ts", seen.append)
    monkeypatch.setattr(eng, "_LIVE_DATA_FILE", tmp_path / "no_live_data.json")
    monkeypatch.setattr(eng.anthropic_key, "read_anthropic_key", lambda: "")
    return seen


def _engine(tmp_path, client):
    engine = eng.TftCoachEngine(tmp_path / "tft_coaching_data.json")
    engine._client = client
    return engine


def _read(tmp_path):
    return json.loads((tmp_path / "tft_coaching_data.json").read_text(encoding="utf-8"))


def _coach_threads():
    return [t for t in threading.enumerate() if t.name == "TftCoach"]


def _submit(engine, client):
    """Submit one state and return its coach thread, now inside the model call."""
    before = _coach_threads()
    engine.submit(dict(_STATE))
    assert client.entered.wait(fleet_test_guard.budget(_WAIT_S))
    (thread,) = [t for t in _coach_threads() if t not in before]
    return thread


def _finish(thread, client):
    client.release.set()
    thread.join(fleet_test_guard.budget(_WAIT_S))
    assert not thread.is_alive()


@pytest.mark.parametrize("error", [None, RuntimeError("upstream")],
                         ids=["reply", "failed-call"])
def test_a_call_that_outlives_the_game_leaves_the_blank(tmp_path, stamps, error):
    client = _Client(error)
    facade = Coach(tmp_path / "tft_coaching_data.json")
    engine = _engine(tmp_path, client)
    thread = _submit(engine, client)
    # The frozen order: app/_game_lifecycle.py blanks, then stops the worker.
    assert facade.shutdown() is True
    blank = _read(tmp_path)
    engine.shutdown()
    _finish(thread, client)
    assert _read(tmp_path) == blank
    assert blank["action"] == ""
    assert stamps == []


@pytest.mark.parametrize(("error", "action"), [(None, "ROLL DOWN NOW"),
                                               (RuntimeError("upstream"), "ERROR")],
                         ids=["reply", "failed-call"])
def test_a_call_that_returns_in_time_still_lands(tmp_path, stamps, error, action):
    client = _Client(error)
    engine = _engine(tmp_path, client)
    _finish(_submit(engine, client), client)
    assert _read(tmp_path)["action"] == action
    assert stamps == ([] if error else ["tft"])


def test_advice_written_between_the_blank_and_the_stop_is_cleared(tmp_path, stamps):
    client = _Client()
    facade = Coach(tmp_path / "tft_coaching_data.json")
    engine = _engine(tmp_path, client)
    thread = _submit(engine, client)
    assert facade.shutdown() is True
    _finish(thread, client)
    assert _read(tmp_path)["action"] == "ROLL DOWN NOW"   # the gap is real
    engine.shutdown()
    assert _read(tmp_path) == tft_advice_payload()


def test_a_write_already_under_way_is_cleared(tmp_path, stamps, monkeypatch):
    real_write = eng.atomic_write_json
    writing, go_on = threading.Event(), threading.Event()

    def _slow_first_write(path, payload):
        if payload.get("action"):
            writing.set()
            assert go_on.wait(fleet_test_guard.budget(_WAIT_S))
        real_write(path, payload)

    monkeypatch.setattr(eng, "atomic_write_json", _slow_first_write)
    client = _Client()
    engine = _engine(tmp_path, client)
    thread = _submit(engine, client)
    client.release.set()
    assert writing.wait(fleet_test_guard.budget(_WAIT_S))
    stopper = threading.Thread(target=engine.shutdown)
    stopper.start()
    # Without the lock shutdown finishes here, before the write lands.
    stopper.join(0.3)
    go_on.set()
    for t in (stopper, thread):
        t.join(fleet_test_guard.budget(_WAIT_S))
        assert not t.is_alive()
    assert _read(tmp_path)["action"] == ""


def test_an_engine_that_wrote_nothing_leaves_the_file_alone(tmp_path, stamps):
    # A worker whose init outlived its game is torn down late, when the next
    # game may already be writing this file.
    engine = _engine(tmp_path, _Client())
    target = tmp_path / "tft_coaching_data.json"
    target.write_bytes(b'{"mode": "tft", "action": "the next game"}')
    engine.shutdown()
    assert _read(tmp_path)["action"] == "the next game"


def test_a_stopped_engine_starts_no_paid_call(tmp_path, stamps):
    client = _Client()
    client.release.set()
    engine = _engine(tmp_path, client)
    before = _coach_threads()
    engine.shutdown()
    engine.submit(dict(_STATE))
    for t in _coach_threads():
        if t not in before:
            t.join(_WAIT_S)
    assert client.calls == 0
