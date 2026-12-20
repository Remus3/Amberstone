"""S144-P-1372: half a record at the end of the queue log costs that record only.

A write the disk cut short leaves half a record and no newline. The next append
went straight after it, so both became one line no reader could use: a task
completed at that moment was ready again after a restart, and would run twice.

All tests use ``tmp_path``, never the live queue log.
"""
from __future__ import annotations

import json
import logging
import pathlib

import pytest

from agents.agent1_lead.scheduler import Scheduler

TORN = b'{"event":"filed","task":{"id":"t-torn","op'


def _scheduler(log: pathlib.Path) -> Scheduler:
    return Scheduler(queue_log=log, compact_interval_s=0)


def _tear(log: pathlib.Path, half: bytes = TORN) -> None:
    with log.open("ab") as f:
        f.write(half)


def _corrupt(caplog) -> list[str]:
    """Return the per-line corruption reports, not the closing total."""
    return [r.getMessage() for r in caplog.records
            if "corrupt (" in r.getMessage()]


@pytest.fixture
def log(tmp_path: pathlib.Path) -> pathlib.Path:
    return tmp_path / "q.jsonl"


@pytest.fixture
def running(log: pathlib.Path) -> Scheduler:
    s = _scheduler(log)
    s.file_task("op", "6", task_id="t-1")
    return s


def test_the_next_task_loads_and_the_half_is_one_corrupt_line(log, running, caplog):
    _tear(log)
    running.file_task("op", "6", task_id="t-2")
    caplog.set_level(logging.ERROR)
    reloaded = _scheduler(log)
    assert {t.id for t in (reloaded.get("t-1"), reloaded.get("t-2")) if t} == {"t-1", "t-2"}
    assert len(_corrupt(caplog)) == 1
    assert "t-torn" in _corrupt(caplog)[0]


def test_a_task_completed_after_the_half_does_not_run_again(log, running):
    assert running.next_ready().id == "t-1"
    _tear(log)
    running.complete("t-1", result={"ok": True})
    reloaded = _scheduler(log)
    assert reloaded.get("t-1").status == "completed"
    assert reloaded.next_ready() is None


def test_a_running_scheduler_reports_the_half_once(log, running, caplog):
    running.refresh()
    _tear(log)
    caplog.set_level(logging.ERROR)
    assert running.refresh() == 0
    assert _corrupt(caplog) == []  # it could still be a write in progress
    _scheduler(log).file_task("op", "6", task_id="t-2")
    assert running.refresh() == 1
    assert running.get("t-2").status == "ready"
    running.refresh()
    assert len(_corrupt(caplog)) == 1


def test_the_half_is_closed_when_the_lock_times_out(log, running, monkeypatch):
    _tear(log)
    monkeypatch.setattr(running, "_lock_file_exclusive", lambda _f: False)
    running.file_task("op", "6", task_id="t-2")
    assert _scheduler(log).get("t-2").status == "ready"


def test_a_record_that_lacks_only_its_newline_is_kept(log, running):
    log.write_bytes(log.read_bytes().rstrip(b"\n"))
    running.file_task("op", "6", task_id="t-2")
    reloaded = _scheduler(log)
    assert (reloaded.get("t-1").status, reloaded.get("t-2").status) == ("ready", "ready")


def test_a_healthy_log_gets_no_blank_line(log, running):
    running.file_task("op", "6", task_id="t-2")
    log.with_name("empty.jsonl").touch()
    _scheduler(log.with_name("empty.jsonl")).file_task("op", "6", task_id="t-1")
    for path, count in ((log, 2), (log.with_name("empty.jsonl"), 1)):
        lines = path.read_bytes().split(b"\n")
        assert lines.pop() == b""
        assert len([json.loads(line) for line in lines]) == count


class _CutShort:
    """A file handle whose first write stores half and then finds the disk full."""

    def __init__(self, handle) -> None:
        self._handle = handle

    def __getattr__(self, name: str):
        return getattr(self._handle, name)

    def __enter__(self):
        return self

    def __exit__(self, *_exc: object) -> None:
        self._handle.close()

    def write(self, data) -> None:
        self._handle.write(data[: len(data) // 2])
        raise OSError(28, "No space left on device")


def test_a_change_made_again_after_a_cut_write_survives_a_restart(log, running, monkeypatch):
    assert running.next_ready().id == "t-1"
    real = pathlib.Path.open

    def cut(self, mode="r", *args, **kwargs):
        handle = real(self, mode, *args, **kwargs)
        return _CutShort(handle) if self == log and "a" in mode else handle

    with monkeypatch.context() as m:
        m.setattr(pathlib.Path, "open", cut)
        with pytest.raises(OSError, match="No space"):
            running.complete("t-1")
    assert not log.read_bytes().endswith(b"\n")
    assert running.get("t-1").status == "in_progress"
    running.complete("t-1")
    assert _scheduler(log).get("t-1").status == "completed"
