"""RM-2249 (a) to (c): agents.supervisor's running work stays in_progress in the queue file.

The watcher in ``ops/rc_supervisor.py`` waits to kill a stale-code Phase 3
only while ``task_queue.jsonl`` shows a task that process is running. Three
paths hid running work from it: the reconciler closed a task before its own
time limit, a dismiss completed a running task, and the idle analyzer had no
row at all.
"""
from __future__ import annotations

import asyncio
import json
import threading
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

import agents.supervisor as sup_mod
from agents._supervisor_http import TASK_FAILED_ERROR, _QuietHandler
from agents.agent1_lead.scheduler import Scheduler, TaskStatus
from ops import rc_supervisor as watcher_mod
from tests._asyncio_isolation import run_coro

STARTED = datetime.now(timezone.utc) - timedelta(hours=6)


@pytest.fixture
def sched(tmp_path):
    return Scheduler(queue_log=tmp_path / "task_queue.jsonl", compact_interval_s=0)


def _running(sched: Scheduler, *, age_s: float = 0.0, **payload):
    sched.file_task(op="edit-code", owner_agent="2", payload=payload)
    task = sched.next_ready()   # the first read of a new log replaces the filed object
    _backdate(task, age_s)
    return task


def _backdate(task, age_s: float) -> None:
    task.updated_at = (datetime.now(timezone.utc) - timedelta(seconds=age_s)).isoformat()


def _watcher_sees(sched: Scheduler) -> str | None:
    """Return the task the real watcher would wait for."""
    root = sched._queue_log.parent
    watcher = watcher_mod._Phase3Watcher(
        project_root=root, runtime_dir=root, log_fn=lambda _line: None,
        lockfile_path=root / "lockfile", restarter=MagicMock(),
    )
    return watcher._find_running_task(STARTED.timestamp())


# ------------------------------------------------------------ (a) the reconciler


def _reconcile(sched: Scheduler, monkeypatch) -> list[str]:
    """Run one pass of the supervisor's own loop and return the ids it closed."""
    before = {t.id for t in sched.list_by_status(TaskStatus.IN_PROGRESS)}
    sup = sup_mod.Supervisor()
    sup._scheduler = sched
    gated = sched.reconcile_stale_gated

    def last_step(**kw):
        sup._stop.set()
        return gated(**kw)

    monkeypatch.setattr(sup_mod, "_RECONCILE_INTERVAL_S", 0.0)
    monkeypatch.setattr(sched, "reconcile_stale_gated", last_step)
    run_coro(sup._task_queue_reconciler_loop())
    return sorted(before - {t.id for t in sched.list_by_status(TaskStatus.IN_PROGRESS)})


@pytest.mark.parametrize(("limit_s", "age_s"), [
    (1700, 1800), (1800, 2000), (2400, 2500), (3600, 3500), ("3600", 3800),
])
def test_a_task_inside_its_own_time_limit_is_not_closed(sched, monkeypatch, limit_s, age_s):
    task = _running(sched, age_s=age_s, spawn_timeout_sec=limit_s)
    assert _reconcile(sched, monkeypatch) == []
    assert _watcher_sees(sched) == task.id


# These hold without the fix too: a longer limit for one task must not leave
# a lost task open.
@pytest.mark.parametrize(("payload", "age_s"), [
    ({"spawn_timeout_sec": 3600}, 3900), ({}, 1800), ({"spawn_timeout_sec": 60}, 1800),
    ({"spawn_timeout_sec": "junk"}, 1800), ({"spawn_timeout_sec": 0.5}, 1800),
    ({"spawn_timeout_sec": 3601}, 1800),
])
def test_a_lost_task_is_still_closed(sched, monkeypatch, payload, age_s):
    task = _running(sched, age_s=age_s, **payload)
    assert _reconcile(sched, monkeypatch) == [task.id]
    assert _watcher_sees(sched) is None


def test_one_pass_judges_each_task_by_its_own_limit(sched, monkeypatch):
    long_task = _running(sched, spawn_timeout_sec=3600)
    lost = _running(sched)
    for task in (long_task, lost):
        _backdate(task, 3500)
    assert _reconcile(sched, monkeypatch) == [lost.id]


# ------------------------------------------------------------ (b) dismiss


def _dismiss(sched, task_id: str) -> tuple[int, dict]:
    replies: list[tuple[int, dict]] = []
    handler = SimpleNamespace(
        path=f"/api/task/{task_id}/dismiss",
        server=SimpleNamespace(supervisor=SimpleNamespace(scheduler=sched)),
        _send_json=lambda status, body: replies.append((status, body)),
    )
    _QuietHandler._handle_task_dismiss(handler)
    assert len(replies) == 1
    return replies[0]


def test_dismissing_a_running_task_is_refused(sched):
    task = _running(sched)
    status, body = _dismiss(sched, task.id)
    assert status == 409
    assert body["status"] == "in_progress"
    assert _watcher_sees(sched) == task.id
    sched.complete(task.id, result={"ok": True})
    assert task.result == {"ok": True}


def test_a_task_dispatched_during_the_dismiss_is_not_completed(sched, monkeypatch):
    task = sched.file_task(op="edit-code", owner_agent="2")
    real = sched.get

    def get_then_dispatch(task_id):
        # The handler reads a ready task; the dispatcher takes it right after.
        found = SimpleNamespace(**vars(real(task_id)))
        sched.next_ready()
        return found

    monkeypatch.setattr(sched, "get", get_then_dispatch)
    assert _dismiss(sched, task.id)[0] == 409
    assert real(task.id).status == TaskStatus.IN_PROGRESS


@pytest.mark.parametrize("state", [TaskStatus.READY, TaskStatus.NEEDS_APPROVAL, TaskStatus.FAILED])
def test_every_other_task_can_still_be_dismissed(sched, state):
    task = sched.file_task(op="edit-code", owner_agent="2")
    task.status = state
    assert _dismiss(sched, task.id)[0] == 200
    assert task.status == TaskStatus.COMPLETED
    assert task.result["prior_status"] == state


# ------------------------------------------------------------ (c) the idle analyzer


@pytest.fixture
def analyzer(sched, monkeypatch):
    """A supervisor whose analyzer steps are fakes; ``steps`` replaces one by name."""
    from agents import agent4_coach_mentor as mentor
    from agents.agent2_backend import win_reconcile
    from agents.agent4_coach_mentor import (advisory_sweeper, cold_streak_detector,
                                            insight_detector)

    steps = {"reconcile": dict, "analyze": dict}
    monkeypatch.setattr(sup_mod, "IDLE_ANALYZE_SEC", 0)
    monkeypatch.setattr(win_reconcile, "reconcile_all", lambda: steps["reconcile"]())
    monkeypatch.setattr(mentor, "analyze_all", lambda: steps["analyze"]())
    monkeypatch.setattr(cold_streak_detector, "detect_and_file", lambda _s: {})
    monkeypatch.setattr(insight_detector, "detect_insights_and_file", lambda _s: {})
    monkeypatch.setattr(advisory_sweeper, "sweep_stale", lambda _s: {})
    sup = sup_mod.Supervisor()
    sup._scheduler = sched
    return SimpleNamespace(sup=sup, sched=sched, steps=steps)


def _rows(sched: Scheduler) -> list[dict]:
    if not sched._queue_log.exists():
        return []
    return [json.loads(line)["task"] for line in sched._queue_log.read_text("utf-8").splitlines()]


def test_the_analyzer_has_a_running_row_until_it_ends(analyzer):
    seen = []
    for name in analyzer.steps:
        analyzer.steps[name] = lambda: seen.append(_watcher_sees(analyzer.sched)) or {}
    run_coro(analyzer.sup._auto_analyze_after_idle())
    rows = _rows(analyzer.sched)
    assert [(r["op"], r["status"]) for r in rows] == [
        ("auto-analyze", "in_progress"), ("auto-analyze", "completed")]
    assert seen == [rows[0]["id"]] * 2
    assert _watcher_sees(analyzer.sched) is None


def test_the_analyzer_row_is_never_dispatched(analyzer):
    dispatched = []
    analyzer.steps["analyze"] = lambda: dispatched.append(
        (analyzer.sched.next_ready(), Scheduler(
            queue_log=analyzer.sched._queue_log, compact_interval_s=0).next_ready())) or {}
    run_coro(analyzer.sup._auto_analyze_after_idle())
    assert dispatched == [(None, None)]


def test_a_failed_analyzer_run_closes_its_row_with_the_fixed_line(analyzer):
    def boom():
        raise OSError("private detail")

    analyzer.steps["analyze"] = boom
    run_coro(analyzer.sup._auto_analyze_after_idle())
    last = _rows(analyzer.sched)[-1]
    assert (last["status"], last["last_error"]) == ("failed", TASK_FAILED_ERROR)


@pytest.mark.timeout(20)
@pytest.mark.parametrize(("error", "status", "result"), [
    (None, "completed", {"outcome": "cancelled"}),
    (OSError("private detail"), "failed", None),
])
def test_a_cancelled_run_is_closed_by_how_its_step_thread_ends(
        analyzer, monkeypatch, error, status, result):
    entered, release = threading.Event(), threading.Event()

    def step():
        entered.set()
        release.wait(10)
        if error is not None:
            raise error
        return {}

    analyzer.steps["reconcile"] = step

    async def drive():
        closed = asyncio.Event()
        append = analyzer.sched._append_log

        def append_and_tell(event, task, extra=None):
            append(event, task, extra)
            if event != "dispatched":
                closed.set()

        monkeypatch.setattr(analyzer.sched, "_append_log", append_and_tell)
        run = asyncio.ensure_future(analyzer.sup._auto_analyze_after_idle())
        try:
            assert await asyncio.to_thread(entered.wait, 10)
            run.cancel()
            await asyncio.gather(run, return_exceptions=True)
            assert run.cancelled()
            assert _watcher_sees(analyzer.sched) is not None
        finally:
            release.set()
        await asyncio.wait_for(closed.wait(), 10)

    run_coro(drive())
    last = _rows(analyzer.sched)[-1]
    assert (last["status"], last["result"]) == (status, result)
    assert last["last_error"] == (TASK_FAILED_ERROR if error else None)


def test_a_run_cancelled_while_waiting_for_idle_has_no_row(analyzer, monkeypatch):
    monkeypatch.setattr(sup_mod, "IDLE_ANALYZE_SEC", 60)

    async def drive():
        run = asyncio.ensure_future(analyzer.sup._auto_analyze_after_idle())
        await asyncio.sleep(0)
        run.cancel()
        await asyncio.gather(run, return_exceptions=True)

    run_coro(drive())
    assert _rows(analyzer.sched) == []


def test_the_analyzer_still_runs_when_the_queue_refuses_the_write(analyzer, monkeypatch):
    ran = []
    analyzer.steps["analyze"] = lambda: ran.append(1) or {}
    monkeypatch.setattr(analyzer.sched, "_append_log", MagicMock(side_effect=OSError("disk full")))
    run_coro(analyzer.sup._auto_analyze_after_idle())
    assert ran == [1]
    assert "error" not in analyzer.sup._auto_analyze_last_summary
