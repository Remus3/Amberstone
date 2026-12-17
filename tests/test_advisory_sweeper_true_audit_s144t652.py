"""Second true-audit pass (s144 lane true-audit cycle 652, S144-T-2650) of
agents/agent4_coach_mentor/advisory_sweeper.py.

First pass: s144 cycle 152 (RM-1893..RM-1899,
tests/test_advisory_sweeper_true_audit_s144t152.py). The module promises
the sweep "never raises on a junk task, argument or scheduler result".
Each defect below had a test RED against the pre-pass module:

1. an int ``max_age_hours`` too large for a float (10**400) raised
   OverflowError out of ``math.isfinite`` - out of the supervisor's analyze
   pass; a huge int now means "sweep nothing" like a huge float does;
2. an ``ops`` iterable that raises while being iterated escaped the sweep,
   and an endless one hung the analyze thread; ops now read at most
   ``_MAX_OPS`` elements and a raising iterable falls back to
   ``ADVISORY_OPS`` with a warning;
3. a junk argument or task id was echoed whole with ``%r`` into the log -
   unbounded for a long value, and a repr that raises (an int past the str
   digit limit) broke the log record; echoes are now at most
   ``_ECHO_MAX`` chars and never raise;
4. the re-read and the ``complete`` were two separate scheduler calls, so a
   dispatcher could take the task between them and the sweeper overwrote an
   in-progress task to COMPLETED; both now run under the scheduler's own
   ``_lock`` (an RLock in ``agents/agent1_lead/scheduler.py``) when it has
   one.
"""
from __future__ import annotations

import itertools
import logging
import threading
from datetime import datetime, timedelta, timezone

import agents.agent4_coach_mentor.advisory_sweeper as sw


def _ago(hours: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()


class FakeTask:
    def __init__(self, tid="t1", op="cold-streak-advisory", age=100.0,
                 status="ready") -> None:
        self.id = tid
        self.op = op
        self.created_at = _ago(age)
        self.updated_at = _ago(age)
        self.status = status


class FakeScheduler:
    def __init__(self, tasks=()) -> None:
        self.tasks = {t.id: t for t in tasks}

    def list_by_status(self, status):
        return [t for t in self.tasks.values() if t.status == status]

    def get(self, tid):
        return self.tasks.get(tid)

    def complete(self, tid, result=None):
        t = self.tasks.get(tid)
        if t is None:
            return None
        t.status = "completed"
        t.result = result
        return t


# -- 1. int max_age_hours past float range ---------------------------

def test_bigint_max_age_sweeps_nothing_without_raising() -> None:
    s = FakeScheduler([FakeTask(age=100000)])
    out = sw.sweep_stale(s, max_age_hours=10 ** 400)
    assert out["dismissed"] == []
    assert out["inspected"] == 1


def test_bigint_negative_max_age_falls_back_to_default() -> None:
    fresh = FakeTask("fresh", age=10)
    stale = FakeTask("stale", age=100)
    s = FakeScheduler([fresh, stale])
    out = sw.sweep_stale(s, max_age_hours=-(10 ** 400))
    assert [d["task_id"] for d in out["dismissed"]] == ["stale"]


def test_ordinary_int_max_age_still_honoured() -> None:
    s = FakeScheduler([FakeTask(age=5)])
    assert sw.sweep_stale(s, max_age_hours=6)["dismissed"] == []
    assert len(sw.sweep_stale(s, max_age_hours=4)["dismissed"]) == 1


# -- 2. ops iterable that raises or never ends -----------------------

def test_raising_ops_iterable_uses_default_set(caplog) -> None:
    def ops():
        yield "other-op"
        raise RuntimeError("boom")
    s = FakeScheduler([FakeTask("c")])
    with caplog.at_level(logging.WARNING, logger="agent4.advisory_sweeper"):
        out = sw.sweep_stale(s, ops=ops())
    assert [d["task_id"] for d in out["dismissed"]] == ["c"]
    assert "invalid ops" in caplog.text


def test_endless_ops_iterable_is_bounded() -> None:
    endless = itertools.chain(["cold-streak-advisory"], itertools.repeat("x"))
    s = FakeScheduler([FakeTask("c")])
    out = sw.sweep_stale(s, ops=endless)
    assert [d["task_id"] for d in out["dismissed"]] == ["c"]


def test_ops_list_within_cap_is_exact() -> None:
    s = FakeScheduler([FakeTask("c"), FakeTask("i", op="coaching-insight-advisory")])
    out = sw.sweep_stale(s, ops=["coaching-insight-advisory"])
    assert [d["task_id"] for d in out["dismissed"]] == ["i"]


# -- 3. bounded, non-raising log echoes ------------------------------

def test_long_junk_max_age_echo_is_bounded(caplog) -> None:
    junk = "9" * 100_000
    with caplog.at_level(logging.WARNING, logger="agent4.advisory_sweeper"):
        sw.sweep_stale(FakeScheduler(), max_age_hours=junk)
    msgs = [r.getMessage() for r in caplog.records]
    assert msgs and all(len(m) < 400 for m in msgs)


def test_unreprable_junk_echo_does_not_break_the_record(caplog) -> None:
    class BadRepr:
        def __repr__(self):
            raise ValueError("no repr")
    with caplog.at_level(logging.WARNING, logger="agent4.advisory_sweeper"):
        sw.sweep_stale(FakeScheduler(), max_age_hours=BadRepr())
    # getMessage() would raise if the %r argument reached the record.
    msgs = [r.getMessage() for r in caplog.records]
    assert any("invalid max_age_hours" in m for m in msgs)


def test_long_task_id_echo_is_bounded(caplog) -> None:
    long_tid = ["x" * 100_000]  # unhashable: the lookup raises

    class T(FakeTask):
        pass
    t = T()
    t.id = long_tid

    class S(FakeScheduler):
        def list_by_status(self, status):
            return [t]
    with caplog.at_level(logging.WARNING, logger="agent4.advisory_sweeper"):
        out = sw.sweep_stale(S())
    assert out["dismissed"] == []
    msgs = [r.getMessage() for r in caplog.records]
    assert any("auto-dismiss" in m for m in msgs)
    assert all(len(m) < 400 for m in msgs)


def test_echo_helper_bounds_and_never_raises() -> None:
    assert len(sw._echo("a" * 10_000)) <= sw._ECHO_MAX
    assert sw._echo(5) == "5"

    class BadRepr:
        def __repr__(self):
            raise ValueError("x")
    assert isinstance(sw._echo(BadRepr()), str)


# -- 4. re-read and complete under the scheduler lock -----------------

class LockedScheduler(FakeScheduler):
    def __init__(self, tasks=()) -> None:
        super().__init__(tasks)
        self._lock = threading.RLock()
        self.unlocked_calls: list[str] = []

    def _held(self) -> bool:
        return self._lock._is_owned()

    def get(self, tid):
        if not self._held():
            self.unlocked_calls.append("get")
        return super().get(tid)

    def complete(self, tid, result=None):
        if not self._held():
            self.unlocked_calls.append("complete")
        return super().complete(tid, result)


def test_reread_and_complete_run_under_scheduler_lock() -> None:
    s = LockedScheduler([FakeTask("c")])
    out = sw.sweep_stale(s)
    assert [d["task_id"] for d in out["dismissed"]] == ["c"]
    assert s.unlocked_calls == []


def test_real_scheduler_lock_is_used(tmp_path) -> None:
    from agents.agent1_lead import Scheduler
    s = Scheduler(queue_log=tmp_path / "q.jsonl")
    t = s.file_task(op="cold-streak-advisory", owner_agent="1", priority=70,
                    payload={"mode": "aram"}, user_override=True)
    s.get(t.id).created_at = _ago(100)
    seen: list[bool] = []
    orig = s.complete

    def spy(tid, result=None):
        seen.append(s._lock._is_owned())
        return orig(tid, result=result)
    s.complete = spy
    out = sw.sweep_stale(s)
    assert [d["task_id"] for d in out["dismissed"]] == [t.id]
    assert seen == [True]


def test_scheduler_without_lock_still_swept() -> None:
    s = FakeScheduler([FakeTask("c")])
    assert len(sw.sweep_stale(s)["dismissed"]) == 1


def test_scheduler_with_junk_lock_attr_still_swept() -> None:
    s = FakeScheduler([FakeTask("c")])
    s._lock = "not a lock"
    assert len(sw.sweep_stale(s)["dismissed"]) == 1
