"""S144-P-1366: a queue record with a field of the wrong type costs that record only.

``Scheduler._validate_task_dict`` refused a wrong-typed ``priority`` and
nothing else. A list as ``id`` or ``status`` is not hashable, a null
``blocked_by`` cannot be walked, and a number as ``updated_at`` has no
``endswith``, so one such record raised at start-up, on every dispatch tick or
on every reconcile pass.

``compact()`` drops a line once a later record replaces it. A refused record
replaces nothing, because ``_load()`` skips it. It is kept itself only when its
status is text: that is all the disk check in ``next_ready()`` reads of it.

All tests use ``tmp_path``, never the live queue log.
"""
from __future__ import annotations

import json
import logging
import math
from typing import TYPE_CHECKING, Any

import pytest

from agents.agent1_lead.scheduler import Scheduler, TaskStatus

if TYPE_CHECKING:
    from pathlib import Path

_OLD = "2026-01-01T00:00:00+00:00"

# field -> a value of the wrong type. The id stays readable in all of these.
WRONG: dict[str, tuple[str, Any]] = {
    "op_null": ("op", None),
    "owner_agent_number": ("owner_agent", 6),
    "status_list": ("status", ["ready"]),
    "status_object": ("status", {"now": "ready"}),
    "status_null": ("status", None),
    "categories_null": ("categories", None),
    "payload_null": ("payload", None),
    "payload_list": ("payload", []),
    "blocked_by_null": ("blocked_by", None),
    "blocked_by_text": ("blocked_by", "t-1"),
    "blocked_by_holds_a_list": ("blocked_by", [["t-1"]]),
    "created_at_number": ("created_at", 5),
    "updated_at_number": ("updated_at", 1767225600),
    "user_override_text": ("user_override", "false"),
    "retry_count_text": ("retry_count", "0"),
    "priority_text": ("priority", "90"),
    "priority_nan": ("priority", math.nan),
}
each_wrong = pytest.mark.parametrize(("name", "value"), WRONG.values(), ids=WRONG.keys())

BAD_IDS = {"list": ["t-bad"], "object": {"a": 1}, "number": 7, "true": True}
each_bad_id = pytest.mark.parametrize("bad_id", BAD_IDS.values(), ids=BAD_IDS.keys())


def _line(tid: Any, **fields: Any) -> bytes:
    task = {"id": tid, "op": "op", "owner_agent": "6", "priority": 50,
            "status": TaskStatus.READY, "created_at": _OLD, "updated_at": _OLD, **fields}
    rec = {"event": "filed", "ts": _OLD, "task": task}
    return json.dumps(rec, separators=(",", ":")).encode("ascii") + b"\n"


def _append(log: Path, *lines: bytes) -> None:
    with log.open("ab") as f:
        f.write(b"".join(lines))


def _scheduler(log: Path) -> Scheduler:
    return Scheduler(queue_log=log, compact_interval_s=0)


def _drain(s: Scheduler) -> list[str]:
    """Ids in dispatch order; the bound keeps a fault from looping forever."""
    out = []
    for _ in range(10):
        t = s.next_ready()
        if t is None:
            return out
        out.append(t.id)
    pytest.fail(f"next_ready() never ran dry: {out}")


@pytest.fixture
def log(tmp_path: Path) -> Path:
    return tmp_path / "q.jsonl"


@pytest.fixture
def running(log: Path) -> Scheduler:
    """A scheduler built while the log was still healthy."""
    _append(log, _line("t-1"))
    return _scheduler(log)


# ----- a wrong field on a task nobody knows yet -------------------------
@each_wrong
def test_start_up_skips_the_record(log: Path, name: str, value: object) -> None:
    _append(log, _line("t-1"), _line("t-bad", **{name: value}), _line("t-2"))
    s = _scheduler(log)
    assert s.get("t-bad") is None
    assert _drain(s) == ["t-1", "t-2"]


@each_wrong
def test_a_running_scheduler_skips_the_record(
    log: Path, running: Scheduler, name: str, value: object,
) -> None:
    _append(log, _line("t-bad", **{name: value}), _line("t-2"))
    assert running.refresh() == 1
    assert running.get("t-bad") is None
    assert running._log_offset == log.stat().st_size
    assert _drain(running) == ["t-1", "t-2"]


@each_bad_id
def test_an_id_that_is_not_text_is_skipped(log: Path, running: Scheduler, bad_id: object) -> None:
    _append(log, _line(bad_id), _line("t-2"))
    assert running.refresh() == 1
    assert _drain(_scheduler(log)) == ["t-1", "t-2"]


# ----- a wrong field on a task that is already known --------------------
@each_wrong
def test_a_known_task_keeps_its_good_values(
    log: Path, running: Scheduler, name: str, value: object,
) -> None:
    good = getattr(running.get("t-1"), name)
    _append(log, _line("t-1", **{name: value}))
    assert running.refresh() == 0
    assert getattr(running.get("t-1"), name) == good
    assert getattr(_scheduler(log).get("t-1"), name) == good


@pytest.mark.parametrize("name", ["op", "owner_agent", "priority"])
def test_a_record_without_a_required_field_is_refused_on_both_paths(
    log: Path, running: Scheduler, name: str,
) -> None:
    rec = json.loads(_line("t-1", status=TaskStatus.COMPLETED))
    del rec["task"][name]
    _append(log, json.dumps(rec).encode("ascii") + b"\n")
    assert running.refresh() == 0
    assert running.get("t-1").status == TaskStatus.READY
    assert _scheduler(log).get("t-1").status == TaskStatus.READY


@pytest.mark.parametrize("status", [["completed"], {"a": 1}, 3])
def test_the_disk_check_does_not_take_a_status_that_is_not_text(
    log: Path, running: Scheduler, status: object,
) -> None:
    _append(log, _line("t-1", status=status))
    assert running._latest_status_from_log("t-1") == TaskStatus.READY
    assert _drain(running) == ["t-1"]


# ----- a priority that is a number but has no order (S144-P-1367) -------
@pytest.mark.parametrize("phase", ["start_up", "refresh"])
def test_a_nan_priority_does_not_put_the_dispatch_order_wrong(log: Path, phase: str) -> None:
    """NaN is neither above nor below any number, so the heap cannot place it."""
    _append(log, _line("t-nan-a", priority=math.nan))
    s = _scheduler(log)
    _append(log, *(_line(f"t-{p}", priority=p) for p in (30, 10)),
            _line("t-nan-b", priority=math.nan),
            *(_line(f"t-{p}", priority=p) for p in (20, 5)))
    if phase == "start_up":
        s = _scheduler(log)
    else:
        assert s.refresh() == 4
    assert _drain(s) == ["t-5", "t-10", "t-20", "t-30"]


def test_an_infinite_or_very_large_priority_is_still_read_in_order(log: Path) -> None:
    """These do have an order. float(10**400) raises, so the check must not convert."""
    _append(log, _line("t-inf", priority=math.inf), _line("t-big", priority=10**400),
            _line("t-1", priority=1.5), _line("t-neg", priority=-math.inf))
    assert _drain(_scheduler(log)) == ["t-neg", "t-1", "t-big", "t-inf"]


# ----- the reconcilers --------------------------------------------------
@pytest.mark.parametrize("stamp", [1767225600, ["x"], None], ids=["number", "list", "null"])
def test_both_reconcilers_still_close_the_good_stale_tasks(
    log: Path, stamp: object,
) -> None:
    _append(
        log,
        _line("t-bad-run", status=TaskStatus.IN_PROGRESS, updated_at=stamp),
        _line("t-run", status=TaskStatus.IN_PROGRESS),
        _line("t-bad-gate", status=TaskStatus.NEEDS_APPROVAL, updated_at=stamp),
        _line("t-gate", status=TaskStatus.NEEDS_APPROVAL),
    )
    s = _scheduler(log)
    assert s.reconcile_stale_in_progress() == ["t-run"]
    assert s.reconcile_stale_gated() == ["t-gate"]


# ----- the log line -----------------------------------------------------
@pytest.mark.parametrize("phase", ["start_up", "refresh"])
def test_the_record_and_its_field_are_named_in_the_log(
    log: Path, running: Scheduler, caplog: pytest.LogCaptureFixture, phase: str,
) -> None:
    _append(log, _line("t-bad", blocked_by="x" * 5000))
    with caplog.at_level(logging.ERROR, logger="agent1.scheduler"):
        if phase == "start_up":
            _scheduler(log)
        else:
            running.refresh()
    hits = [r.getMessage() for r in caplog.records if "'t-bad'" in r.getMessage()]
    assert len(hits) == 1
    assert "blocked_by" in hits[0]
    assert len(hits[0]) < 400, "the whole value went into the log"


# ----- compact ----------------------------------------------------------
@each_wrong
def test_compact_does_not_lose_the_task_behind_a_refused_record(
    log: Path, running: Scheduler, name: str, value: object,
) -> None:
    good, refused = _line("t-1", op="newest-good"), _line("t-1", **{name: value})
    _append(log, good, refused)
    kept = good if name == "status" else good + refused
    assert running.compact() == (3, kept.count(b"\n"))
    assert log.read_bytes() == kept
    assert _scheduler(log).get("t-1").op == "newest-good"


@pytest.mark.parametrize("status", [None, "", 7, ["ready"]])
def test_compact_keeps_the_status_that_is_still_in_force(
    log: Path, running: Scheduler, status: object,
) -> None:
    """A later refused record without a status says nothing about the task."""
    done = _line("t-1", status=TaskStatus.COMPLETED, blocked_by=None)
    _append(log, done, _line("t-1", status=status, blocked_by=None))
    assert running._latest_status_from_log("t-1") == TaskStatus.COMPLETED
    assert running.compact() == (3, 2)
    assert log.read_bytes() == _line("t-1") + done
    assert running._latest_status_from_log("t-1") == TaskStatus.COMPLETED
    assert _drain(_scheduler(log)) == []


def test_compact_keeps_the_task_behind_a_record_from_a_newer_build(
    log: Path, running: Scheduler,
) -> None:
    newer = _line("t-1", deadline_at=_OLD)
    _append(log, _line("t-2"), newer, newer)
    assert running.compact() == (4, 3)
    assert log.read_bytes() == _line("t-1") + _line("t-2") + newer
    assert _drain(_scheduler(log)) == ["t-1", "t-2"]


def test_compact_drops_a_refused_record_that_a_good_one_replaces(
    log: Path, running: Scheduler,
) -> None:
    done = _line("t-1", status=TaskStatus.COMPLETED)
    _append(log, _line("t-1", blocked_by=None), done)
    assert running.compact() == (3, 1)
    assert log.read_bytes() == done


@each_bad_id
def test_compact_drops_a_record_whose_id_is_not_text(
    log: Path, running: Scheduler, bad_id: object,
) -> None:
    _append(log, _line(bad_id))
    assert running.compact() == (2, 1)
    assert log.read_bytes() == _line("t-1")


def test_compact_does_not_bring_back_a_task_the_disk_says_is_done(
    log: Path, running: Scheduler,
) -> None:
    """The finishing record is refused, but its status is still the newest word."""
    _append(log, _line("t-1", status=TaskStatus.COMPLETED, blocked_by=None))
    running.compact()
    assert _drain(running) == []
    assert _drain(_scheduler(log)) == []


# ----- what must still be read ------------------------------------------
def test_every_record_the_scheduler_writes_is_read_back(log: Path) -> None:
    s = _scheduler(log)
    s.file_task("a", "6", task_id="t-a", payload={"k": [1]}, priority=0)
    s.file_task("b", "6", task_id="t-b", blocked_by=["t-a"], blocks=["t-c"], user_override=True)
    s.file_task("c", "6", task_id="t-c", categories=[1])
    s.file_task("d", "6", task_id="t-d", categories=[5])
    s.deny("t-c", reason="no")
    s.complete("t-a", result=["any", "shape"])
    s.fail("t-d", error="late")
    again = _scheduler(log)
    assert {i: again.get(i) for i in ("t-a", "t-b", "t-c", "t-d")} == {
        i: s.get(i) for i in ("t-a", "t-b", "t-c", "t-d")}


def test_a_record_with_only_the_required_fields_is_read(log: Path) -> None:
    rec = {"task": {"id": "t-min", "op": "op", "owner_agent": "6", "priority": 1.5}}
    _append(log, json.dumps(rec).encode("ascii") + b"\n")
    assert _scheduler(log).get("t-min").status == TaskStatus.PENDING
