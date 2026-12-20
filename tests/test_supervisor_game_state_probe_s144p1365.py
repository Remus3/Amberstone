r"""S144-P-1365: a health file that cannot be read does not mean "no game".

``Supervisor._game_state_probe`` answered "NONE" for a torn
``ops/runtime/health.json``, so Agent 0 let a forwarder restart through. Any
other damage raised, and Agent 0 takes that as an active match. Now every kind
of damage raises. Only a missing file still means RC never ran, so no game.

Each case goes through the real probe and the real evaluator. The file is under
``tmp_path``, never the live one.
"""
from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest

import agents.supervisor as supervisor_mod
from agents.agent0_gatekeeper import Evaluator, Task

if TYPE_CHECKING:
    from pathlib import Path

    from agents.agent0_gatekeeper.evaluator import Decision

_FWD = "\\\\192.0.2.237\\RCClient\\forwarder\\"

DAMAGED = {
    "torn": b'{"alive": true, "mode": "ga',
    "empty": b"",
    "nul_bytes": b"\x00" * 64,
    "not_utf8": b'{"mode": "\xff"}',
    "too_deep": b"[" * 100_000,
    "too_many_digits": b'{"pid": ' + b"9" * 5000 + b"}",
    "a_list": b"[]",
    "null": b"null",
}


@pytest.fixture
def health(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(supervisor_mod, "_PROJECT_ROOT", tmp_path)
    path = tmp_path / "ops" / "runtime" / "health.json"
    path.parent.mkdir(parents=True)
    return path


def _restart() -> Decision:
    """Ask Agent 0 for a forwarder restart, with the supervisor's own probe."""
    sup = object.__new__(supervisor_mod.Supervisor)
    return Evaluator(game_state_probe=sup._game_state_probe).evaluate(
        Task(op="trigger-forwarder-restart", originating_agent="2",
             remote_path=_FWD + "restart_trigger.txt",
             payload_ext=".txt", tag="restart-forwarder"),
    )


@pytest.mark.parametrize("body", DAMAGED.values(), ids=DAMAGED.keys())
def test_a_damaged_health_file_blocks_the_restart(health: Path, body: bytes) -> None:
    health.write_bytes(body)
    decision = _restart()
    assert decision.accepted is False
    assert decision.rejection.reason_label == "active_match_protected"
    assert decision.rejection.disposition == "retry_once"


def test_a_missing_health_file_still_means_no_game(health: Path) -> None:
    assert not health.exists()
    assert _restart().accepted


@pytest.mark.parametrize(("record", "accepted"), [
    ({"game_state": "IN_PROGRESS", "mode": "lobby"}, False),
    ({"mode": "game"}, False),
    ({"game_state": None, "mode": "lobby"}, True),
    ({}, True),
])
def test_a_good_health_file_is_read_as_before(
    health: Path, record: dict[str, object], accepted: bool,
) -> None:
    health.write_text(json.dumps(record), encoding="utf-8")
    assert _restart().accepted is accepted
