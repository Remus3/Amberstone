"""S144-P-1368: ``Scheduler.file_task`` refuses what the next load would refuse.

The load skips a record with a wrong-typed or NaN field. ``file_task`` wrote one
anyway, so the task ran out of order, or broke the heap, until a restart and was
lost after it. It now raises ``ValueError`` before anything is stored.

All tests use ``tmp_path``, never the live queue log.
"""
from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any

import pytest

from agents.agent1_lead.scheduler import Scheduler

if TYPE_CHECKING:
    from pathlib import Path

BAD: dict[str, tuple[str, dict[str, Any]]] = {
    "priority_nan": ("priority", {"priority": math.nan}),
    "priority_text": ("priority", {"priority": "90"}),
    "priority_null": ("priority", {"priority": None}),
    "priority_true": ("priority", {"priority": True}),
    "op_null": ("op", {"op": None}),
    "user_override_text": ("user_override", {"user_override": "false"}),
    "task_id_number": ("id", {"task_id": 7}),
}


def _scheduler(log: Path) -> Scheduler:
    return Scheduler(queue_log=log, compact_interval_s=0)


@pytest.mark.parametrize(("name", "fields"), BAD.values(), ids=BAD.keys())
def test_a_bad_field_is_refused_before_anything_is_stored(tmp_path, name, fields):
    log = tmp_path / "q.jsonl"
    s = _scheduler(log)
    s.file_task("op", "6", priority=50, task_id="t-good")
    before = log.read_bytes()
    with pytest.raises(ValueError, match=rf"\b{name}\b"):
        s.file_task(**{"op": "op", "owner_agent": "6", **fields})
    assert log.read_bytes() == before
    assert s.snapshot()["total"] == 1
    assert s.next_ready().id == "t-good"
    assert s.next_ready() is None


@pytest.mark.parametrize("priority", [0, -5, 2.5, math.inf, 10**400],
                         ids=["zero", "negative", "float", "infinity", "very_large"])
def test_a_usable_priority_is_filed_and_survives_a_restart(tmp_path, priority):
    log = tmp_path / "q.jsonl"
    _scheduler(log).file_task("op", "6", priority=priority, task_id="t-1")
    assert _scheduler(log).get("t-1").priority == priority


def test_the_arguments_file_task_converts_are_still_taken(tmp_path):
    log = tmp_path / "q.jsonl"
    _scheduler(log).file_task("op", 6, categories=(2,), blocked_by=("t-gone",), task_id="t-1")
    t = _scheduler(log).get("t-1")
    assert (t.owner_agent, t.categories, t.blocked_by) == ("6", [2], [])
