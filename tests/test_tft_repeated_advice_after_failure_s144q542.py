"""S144-Q-542: repeated TFT advice returns to the panel after a failure.

``TftCoachEngine._write_fields`` skips a reply equal to the last one. It used
to remember a reply before the write had landed, and ``_write_status`` did not
forget it. After a failed call or a failed write, the same advice was skipped
as unchanged and the panel stayed on the error status.

The same fault in the vision writer is S144-T-3258 (lane/true-audit).
"""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from tft import tft_coach_engine as eng

_STATE = {"stage": 4, "round": 2, "stage_round": "4-2", "health": 20}
_ROLL = "Action: ROLL DOWN NOW\nBoard: Jinx D7\n"
_HOLD = "Action: HOLD GOLD\nBoard: Jinx D7\n"


@pytest.fixture
def engine(monkeypatch, tmp_path):
    """An engine off live state; ``engine.replies`` feeds its model calls."""
    stamps: list = []
    monkeypatch.setattr("core.cost_tracker.get_tracker",
                        lambda: SimpleNamespace(gate_disabled=lambda _m: False))
    monkeypatch.setattr("core.cost_tracker.record_anthropic_response",
                        lambda *_a, **_k: None)
    monkeypatch.setattr("core.coaching_timestamps.write_coaching_ts", stamps.append)
    monkeypatch.setattr(eng, "_LIVE_DATA_FILE", tmp_path / "no_live_data.json")
    monkeypatch.setattr(eng.anthropic_key, "read_anthropic_key", lambda: "")
    made = eng.TftCoachEngine(tmp_path / "tft_coaching_data.json")
    made.replies = []
    made.stamps = stamps

    def _create(**_kwargs):
        reply = made.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=reply)])

    made._client = SimpleNamespace(messages=SimpleNamespace(create=_create))
    return made


def _coach(engine, *replies):
    """Run one coach pass per reply, through the path the thread runs."""
    for reply in replies:
        engine.replies.append(reply)
        engine._run_safe(dict(_STATE))


def _action(engine):
    return json.loads(engine._data_file.read_text(encoding="utf-8"))["action"]


def _fail_next_write(monkeypatch):
    """Make the next data-file write raise, then write normally again."""
    real, failed = eng.atomic_write_json, []

    def _write(path, payload):
        if not failed:
            failed.append(payload)
            raise PermissionError("held by a reader")
        real(path, payload)

    monkeypatch.setattr(eng, "atomic_write_json", _write)
    return failed


def test_the_same_advice_returns_after_a_failed_call(engine):
    _coach(engine, _ROLL, RuntimeError("upstream"))
    assert _action(engine) == "ERROR"
    _coach(engine, _ROLL)
    assert _action(engine) == "ROLL DOWN NOW"
    assert engine.stamps == ["tft", "tft"]


def test_the_same_advice_is_written_after_a_failed_write(engine, monkeypatch):
    _coach(engine, RuntimeError("upstream"))
    failed = _fail_next_write(monkeypatch)
    _coach(engine, _ROLL)
    assert [p["action"] for p in failed] == ["ROLL DOWN NOW"]
    assert _action(engine) == "ERROR"
    _coach(engine, _ROLL)
    assert _action(engine) == "ROLL DOWN NOW"
    assert engine.stamps == ["tft"]


def test_a_failed_write_keeps_the_advice_still_on_the_panel(engine, monkeypatch):
    """What is remembered is what the file holds, not what was last tried."""
    _coach(engine, _ROLL)
    _fail_next_write(monkeypatch)
    _coach(engine, _HOLD)
    assert _action(engine) == "ROLL DOWN NOW"
    _coach(engine, _HOLD)
    assert _action(engine) == "HOLD GOLD"


def test_unchanged_advice_is_still_written_once(engine):
    """Control: the skip itself stays."""
    _coach(engine, _ROLL, _ROLL, _ROLL)
    assert engine.stamps == ["tft"]
    _coach(engine, _HOLD)
    assert _action(engine) == "HOLD GOLD"
    assert engine.stamps == ["tft", "tft"]
