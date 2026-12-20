"""S144-P-1370: a value the queue log cannot hold never stops the dispatch loop.

``Scheduler._append_log`` copies the task with ``asdict()``, which recurses in
Python, while ``json.loads`` takes far deeper input. A deeply nested result made
``complete()`` raise, then ``fail()`` too, inside the except block of
``Supervisor._dispatch_loop``, so the loop ended. A deeply nested payload left a
task in memory that was on no log and never ran.

All tests use ``tmp_path`` and a fake spawn, never the live queue log.
"""
from __future__ import annotations

import asyncio
import json
from typing import TYPE_CHECKING, Any

import pytest

import agents.supervisor as sup_mod
from agents.agent1_lead.scheduler import Scheduler
from tests._asyncio_isolation import run_coro

if TYPE_CHECKING:
    from pathlib import Path


def _nested(levels: int) -> dict[str, Any]:
    return json.loads('{"a":' * levels + "1" + "}" * levels)


def _loop(value: Any) -> Any:
    value["self"] = value
    return value


UNWRITABLE = {
    "nested_1500": lambda: _nested(1500),
    "nested_5000": lambda: _nested(5000),
    "holds_itself": lambda: _loop({}),
    "tuple_key": lambda: {(1, 2): "x"},
}
each_unwritable = pytest.mark.parametrize("make", UNWRITABLE.values(), ids=UNWRITABLE.keys())


def _scheduler(log: Path) -> Scheduler:
    return Scheduler(queue_log=log, compact_interval_s=0)


def _run_loop(monkeypatch, sched: Scheduler, spawn) -> None:
    """Drive the real ``_dispatch_loop`` until the queue has no ready task."""
    monkeypatch.setattr(sup_mod, "spawn_ephemeral_llm", spawn)
    sup = sup_mod.Supervisor.__new__(sup_mod.Supervisor)
    sup._stop = asyncio.Event()
    sup._scheduler = sched
    real_next = sched.next_ready

    def next_or_stop():
        task = real_next()
        if task is None:
            sup._stop.set()
        return task

    monkeypatch.setattr(sched, "next_ready", next_or_stop)
    run_coro(asyncio.wait_for(sup._dispatch_loop(), timeout=60))


@each_unwritable
def test_complete_stores_a_note_for_a_result_the_log_cannot_hold(tmp_path, make):
    log = tmp_path / "q.jsonl"
    s = _scheduler(log)
    s.file_task("op", "6", task_id="t-1")
    s.next_ready()
    done = s.complete("t-1", result=make())
    reloaded = _scheduler(log).get("t-1")
    assert [done.status, reloaded.status] == ["completed", "completed"]
    assert list(done.result) == ["result_not_stored"]
    assert reloaded.result == done.result


def test_a_result_the_log_can_hold_is_stored_as_it_is(tmp_path):
    log = tmp_path / "q.jsonl"
    s = _scheduler(log)
    s.file_task("op", "6", task_id="t-1")
    result = _nested(200)
    s.complete("t-1", result=result)
    assert _scheduler(log).get("t-1").result == result
    assert len(log.read_bytes().splitlines()) == 2


def test_a_log_write_error_is_not_taken_for_a_bad_result(tmp_path, monkeypatch):
    s = _scheduler(tmp_path / "q.jsonl")
    s.file_task("op", "6", task_id="t-1")

    def no_space(*_a, **_k):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(s, "_append_log", no_space)
    with pytest.raises(OSError, match="No space"):
        s.complete("t-1", result={"ok": True})
    assert s.get("t-1").result is None  # undone, with no note (S144-P-1371)


@each_unwritable
def test_file_task_stores_nothing_when_the_payload_cannot_be_written(tmp_path, make):
    log = tmp_path / "q.jsonl"
    s = _scheduler(log)
    s.file_task("op", "6", task_id="t-good")
    before = log.read_bytes()
    with pytest.raises((RecursionError, TypeError, ValueError)):
        s.file_task("op", "6", payload={"p": make()}, task_id="t-bad")
    assert log.read_bytes() == before
    assert s.get("t-bad") is None
    assert s.snapshot()["total"] == 1
    assert s.next_ready().id == "t-good"
    assert s.next_ready() is None


def test_a_deep_result_does_not_end_the_dispatch_loop(tmp_path, monkeypatch):
    log = tmp_path / "q.jsonl"
    s = _scheduler(log)
    s.file_task("op", "6", priority=1, task_id="t-deep")
    s.file_task("op", "6", priority=2, task_id="t-next")
    results = {"t-deep": _nested(1500), "t-next": {"ok": True}}
    _run_loop(monkeypatch, s, lambda _agent, tid, _op, _payload: results[tid])
    after = _scheduler(log)
    assert [after.get(t).status for t in results] == ["completed", "completed"]
    assert after.get("t-next").result == {"ok": True}


def test_an_error_from_fail_does_not_end_the_dispatch_loop(tmp_path, monkeypatch):
    log = tmp_path / "q.jsonl"
    s = _scheduler(log)
    s.file_task("op", "6", priority=1, task_id="t-bad")
    s.file_task("op", "6", priority=2, task_id="t-next")

    def spawn(_agent, tid, _op, _payload):
        if tid == "t-bad":
            msg = "the run failed"
            raise RuntimeError(msg)
        return {"ok": True}

    def fail(_task_id, error):
        raise OSError(28, "No space left on device", error)

    monkeypatch.setattr(s, "fail", fail)
    logged: list[str] = []
    for level in ("error", "exception"):
        monkeypatch.setattr(sup_mod.log, level,
                            lambda fmt, *args: logged.append(fmt % args))
    _run_loop(monkeypatch, s, spawn)
    assert _scheduler(log).get("t-next").status == "completed"
    assert len(logged) == 2
    assert "t-bad failed: RuntimeError: the run failed" in logged[0]
    assert logged[1] == "task t-bad could not be marked failed"
