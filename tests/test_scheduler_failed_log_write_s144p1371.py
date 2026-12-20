"""S144-P-1371: a failed queue-log write leaves every task as it was.

``Scheduler`` changed the task first and wrote the log after, so a write that
failed (a full disk, a file held by another program) left memory ahead of the
log. ``next_ready()`` had taken the task off the heap and had set the blocked
ones aside, so all of them were lost until the next restart.

All tests use ``tmp_path`` and a fake spawn, never the live queue log.
"""
from __future__ import annotations

import asyncio
import json
from dataclasses import asdict
from types import SimpleNamespace
from typing import TYPE_CHECKING

import pytest

import agents.supervisor as sup_mod
from agents.agent1_lead.scheduler import Scheduler
from tests._asyncio_isolation import run_coro

if TYPE_CHECKING:
    from pathlib import Path

OLD = "2020-01-01T00:00:00+00:00"


class _FullDisk:
    """While ``on``, every append to the scheduler's log raises ENOSPC."""

    def __init__(self, monkeypatch, sched: Scheduler) -> None:
        self.on = False
        self.hits = 0
        real = sched._queue_lock

        def lock():
            if self.on:
                self.hits += 1
                raise OSError(28, "No space left on device")
            return real()

        monkeypatch.setattr(sched, "_queue_lock", lock)


def _decision(accepted: bool, disposition: str = "") -> SimpleNamespace:
    rej = SimpleNamespace(reason_code="r1", reason_label="label", message="msg",
                          disposition=disposition)
    return SimpleNamespace(accepted=accepted, criteria_passed=[], rejection=rej)


def _scheduler(log: Path, decision: SimpleNamespace | None = None) -> Scheduler:
    evaluate = None if decision is None else (lambda _task: decision)
    return Scheduler(queue_log=log, compact_interval_s=0, agent0_evaluate=evaluate)


@pytest.fixture
def log(tmp_path: Path) -> Path:
    return tmp_path / "q.jsonl"


def _order(s: Scheduler) -> list[str]:
    return [t.id for t in iter(s.next_ready, None)]


def test_a_task_whose_dispatch_was_not_logged_is_dispatched_later(log, monkeypatch):
    s = _scheduler(log)
    for tid in ("t-1", "t-2"):
        s.file_task("op", "6", priority=5, task_id=tid)
    before = asdict(s.get("t-1"))
    disk = _FullDisk(monkeypatch, s)
    disk.on = True
    for _ in range(3):
        with pytest.raises(OSError, match="No space"):
            s.next_ready()
        assert asdict(s.get("t-1")) == before
    disk.on = False
    assert _order(s) == ["t-1", "t-2"]  # still first of its priority
    assert _scheduler(log).get("t-1").status == "in_progress"


def test_a_blocked_task_set_aside_by_a_failed_dispatch_is_kept(log, monkeypatch):
    s = _scheduler(log)
    s.file_task("op", "6", priority=5, task_id="t-dep")
    s.file_task("op", "6", priority=1, blocked_by=["t-dep"], task_id="t-blocked")
    disk = _FullDisk(monkeypatch, s)
    disk.on = True
    with pytest.raises(OSError, match="No space"):
        s.next_ready()
    disk.on = False
    assert _order(s) == ["t-dep"]
    s.complete("t-dep")
    assert _order(s) == ["t-blocked"]


def test_a_task_the_log_can_never_hold_does_not_starve_the_rest(log):
    s = _scheduler(log)
    s.file_task("op", "6", priority=1, task_id="t-bad")
    s.file_task("op", "6", priority=2, task_id="t-next")
    s.refresh()  # or the next call reads the good payload back from the log
    s.get("t-bad").payload = {(1, 2): "no JSON form"}
    with pytest.raises(TypeError):
        s.next_ready()
    assert _order(s) == ["t-next"]


@pytest.mark.parametrize("make_ready", [
    lambda s: s.approve("t-bad"),
    lambda s: s._agent0_review(s.get("t-bad")),
], ids=["approve", "agent0"])
def test_a_task_made_ready_stays_on_the_heap_when_the_log_can_never_hold_it(log, make_ready):
    s = _scheduler(log, _decision(accepted=True))
    s.file_task("op", "6", categories=[1], task_id="t-bad")
    s.file_task("op", "6", priority=200, task_id="t-next")
    s.refresh()
    s.get("t-bad").payload = {(1, 2): "no JSON form"}
    with pytest.raises(TypeError):
        make_ready(s)
    assert s.get("t-bad").status == "ready"
    assert "t-bad" in [tid for _prio, _seq, tid in s._heap]
    assert _order(s) == ["t-next"]  # the log still says not approved


CHANGES = {
    "approve": ("needs_explicit_approval", "ready", lambda s: s.approve("t-1")),
    "deny": ("needs_explicit_approval", "dead_letter", lambda s: s.deny("t-1")),
    "complete": ("in_progress", "completed", lambda s: s.complete("t-1", result={"ok": True})),
    "fail": ("in_progress", "failed", lambda s: s.fail("t-1", error="boom")),
    "stale_run": ("in_progress", "failed", lambda s: s.reconcile_stale_in_progress()),
    "stale_gate": ("needs_explicit_approval", "dead_letter", lambda s: s.reconcile_stale_gated()),
}


@pytest.mark.parametrize(("start", "end", "change"), CHANGES.values(), ids=CHANGES.keys())
def test_a_change_that_was_not_logged_is_undone_and_can_be_made_again(
    log, monkeypatch, start, end, change,
):
    s = _scheduler(log)
    gated = start == "needs_explicit_approval"
    s.file_task("op", "6", categories=[1] if gated else [], task_id="t-1")
    if not gated:
        s.next_ready()
    s.get("t-1").updated_at = OLD
    before = asdict(s.get("t-1"))
    assert before["status"] == start
    disk = _FullDisk(monkeypatch, s)
    disk.on = True
    with pytest.raises(OSError, match="No space"):
        change(s)
    assert asdict(s.get("t-1")) == before
    disk.on = False
    change(s)
    assert s.get("t-1").status == _scheduler(log).get("t-1").status == end
    assert _order(s) == (["t-1"] if end == "ready" else [])


@pytest.mark.parametrize(("decision", "override", "end"), [
    (_decision(accepted=True), False, "ready"),
    (_decision(accepted=False), True, "ready"),
    (_decision(accepted=False, disposition="retry_once"), False, "dead_letter"),
], ids=["accepted", "overridden", "dead"])
def test_an_agent0_verdict_that_was_not_logged_is_undone(
    log, monkeypatch, decision, override, end,
):
    s = _scheduler(log, _decision(accepted=False, disposition="retry_once"))
    s.file_task("op", "6", categories=[5], task_id="t-1")
    task = s.get("t-1")
    assert (task.status, task.retry_count) == ("retry_pending", 1)
    task.user_override = override
    before = asdict(task)
    s._agent0_evaluate = lambda _task: decision
    disk = _FullDisk(monkeypatch, s)
    disk.on = True
    with pytest.raises(OSError, match="No space"):
        s.promote_retry("t-1")
    assert asdict(task) == before
    disk.on = False
    s.promote_retry("t-1")
    assert s.get("t-1").status == _scheduler(log).get("t-1").status == end
    assert _order(s) == (["t-1"] if end == "ready" else [])


def test_the_one_retry_is_not_used_up_by_a_failed_write(log, monkeypatch):
    s = _scheduler(log)
    s.file_task("op", "6", categories=[5], task_id="t-1")
    s._agent0_evaluate = lambda _task: _decision(accepted=False, disposition="retry_once")
    disk = _FullDisk(monkeypatch, s)
    disk.on = True
    with pytest.raises(OSError, match="No space"):
        s._agent0_review(s.get("t-1"))
    task = s.get("t-1")
    assert (task.status, task.retry_count, task.last_error) == ("agent0_review", 0, None)
    disk.on = False
    s._agent0_review(task)
    assert (task.status, task.retry_count) == ("retry_pending", 1)


def test_the_dispatch_loop_waits_between_failed_writes_then_runs_the_task(log, monkeypatch):
    s = _scheduler(log)
    s.file_task("op", "6", task_id="t-1")
    disk = _FullDisk(monkeypatch, s)
    disk.on = True
    sup = sup_mod.Supervisor.__new__(sup_mod.Supervisor)
    sup._stop = asyncio.Event()
    sup._scheduler = s
    waits: list[float] = []

    async def sleep(seconds):
        waits.append(seconds)
        if len(waits) == 3:
            disk.on = False
        elif len(waits) > 3:
            sup._stop.set()

    monkeypatch.setattr(sup_mod, "asyncio", SimpleNamespace(
        sleep=sleep, to_thread=asyncio.to_thread))
    monkeypatch.setattr(sup_mod, "spawn_ephemeral_llm", lambda *_a: {"ok": True})
    run_coro(asyncio.wait_for(sup._dispatch_loop(), timeout=60))
    assert disk.hits == 3
    assert waits == [5.0, 5.0, 5.0, 0.5]
    last = json.loads(log.read_text(encoding="utf-8").splitlines()[-1])
    assert (last["event"], last["task"]["result"]) == ("completed", {"ok": True})
