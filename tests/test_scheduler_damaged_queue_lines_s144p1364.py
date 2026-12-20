"""S144-P-1364: one damaged line in the task queue log costs that line only.

Five methods of ``Scheduler`` read ``task_queue.jsonl`` and each caught only
``json.JSONDecodeError`` per line. A line nested too deep raises
``RecursionError`` and a number with too many digits raises a plain
``ValueError``, so either one left the method: the scheduler could not be
built, and a running one raised on every dispatch tick because the tail offset
never moved past the line. Three of the five also decoded the file as strict
UTF-8, so one bad byte raised ``UnicodeDecodeError`` from the read itself.

``compact()`` rewrites the file, so it has two promises of its own: it keeps
the exact bytes of every line it keeps, and it ends a line where ``_load()``
ends it, at LF only.

All tests use ``tmp_path``, never the live queue log.
"""
from __future__ import annotations

import json
import logging
import sys
from typing import TYPE_CHECKING

import pytest

from agents.agent1_lead.scheduler import Scheduler, TaskStatus

if TYPE_CHECKING:
    from pathlib import Path

_DEEP = sys.getrecursionlimit() * 200

# None of these is readable by any reader, so each costs exactly one line.
DAMAGED = {
    "torn": b'{"event":"filed","task":{"id":"t-bad"',
    "too_deep": b"[" * _DEEP + b"]" * _DEEP,
    "too_deep_in_task": b'{"task":{"id":"t-bad","payload":' + b"[" * _DEEP + b"]" * _DEEP + b"}}",
    "too_many_digits": b'{"task":{"id":"t-bad","priority":' + b"9" * 5000 + b"}}",
    "bad_byte": b"\xff\xfe\x80",
    "not_an_object": b'["task"]',
}

each_damage = pytest.mark.parametrize("bad", DAMAGED.values(), ids=DAMAGED.keys())


def _line(tid: str, status: str = TaskStatus.READY, op: str = "op", priority: int = 50) -> bytes:
    rec = {"event": "filed", "ts": "2026-12-18T00:00:00+00:00",
           "task": {"id": tid, "op": op, "owner_agent": "6", "priority": priority,
                    "status": status}}
    return json.dumps(rec, separators=(",", ":")).encode("ascii")


def _write(log: Path, *lines: bytes) -> None:
    log.write_bytes(b"".join(line + b"\n" for line in lines))


def _append(log: Path, *lines: bytes) -> None:
    with log.open("ab") as f:
        f.write(b"".join(line + b"\n" for line in lines))


def _scheduler(log: Path) -> Scheduler:
    return Scheduler(queue_log=log, compact_interval_s=0)


@pytest.fixture
def log(tmp_path: Path) -> Path:
    return tmp_path / "q.jsonl"


@pytest.fixture
def running(log: Path) -> Scheduler:
    """A scheduler built while the log was still healthy."""
    _write(log, _line("t-1"))
    return _scheduler(log)


@each_damage
def test_start_up_keeps_the_good_lines(log: Path, bad: bytes) -> None:
    _write(log, _line("t-1"), bad, _line("t-2"))
    s = _scheduler(log)
    assert {t.id for t in s.list_by_status(TaskStatus.READY)} == {"t-1", "t-2"}


@each_damage
def test_refresh_moves_past_the_line_and_keeps_the_good_ones(
    log: Path, running: Scheduler, bad: bytes,
) -> None:
    _append(log, bad, _line("t-2"))
    assert running.refresh() == 1
    assert running.get("t-2") is not None
    assert running._log_offset == log.stat().st_size
    assert running.refresh() == 0


@each_damage
def test_dispatch_goes_on(log: Path, running: Scheduler, bad: bytes) -> None:
    _append(log, bad, _line("t-2", priority=10))
    picked = [running.next_ready(), running.next_ready(), running.next_ready()]
    assert [t and t.id for t in picked] == ["t-2", "t-1", None]


@each_damage
def test_latest_status_reads_past_the_line(log: Path, running: Scheduler, bad: bytes) -> None:
    _append(log, bad, _line("t-1", TaskStatus.COMPLETED))
    assert running._latest_status_from_log("t-1") == TaskStatus.COMPLETED


@each_damage
def test_recent_events_lists_the_good_lines(log: Path, running: Scheduler, bad: bytes) -> None:
    _append(log, bad, _line("t-2"))
    assert [e["task_id"] for e in running.recent_events()] == ["t-2", "t-1"]


@each_damage
def test_compact_drops_only_the_damaged_line(log: Path, running: Scheduler, bad: bytes) -> None:
    newest = _line("t-1", TaskStatus.COMPLETED)
    _append(log, bad, _line("t-2"), newest)
    assert running.compact() == (4, 2)
    assert log.read_bytes() == _line("t-2") + b"\n" + newest + b"\n"


@pytest.mark.parametrize("name", ["too_deep", "too_many_digits"])
@pytest.mark.parametrize("phase", ["start_up", "refresh"])
def test_the_line_is_named_in_the_log_as_corrupt(
    log: Path, caplog: pytest.LogCaptureFixture, name: str, phase: str,
) -> None:
    bad = DAMAGED[name]
    with caplog.at_level(logging.ERROR, logger="agent1.scheduler"):
        if phase == "start_up":
            _write(log, _line("t-1"), bad)
            _scheduler(log)
        else:
            _write(log, _line("t-1"))
            s = _scheduler(log)
            _append(log, bad)
            s.refresh()
    hits = [r.getMessage() for r in caplog.records if "corrupt (" in r.getMessage()]
    assert len(hits) == 1
    assert len(hits[0]) < 600, "the whole damaged line went into the log"


# ----- a readable record that holds an odd byte or character -----------
def _record_holding(raw: bytes) -> bytes:
    line = _line("t-1", op="MARK")
    assert line.count(b"MARK") == 1
    return line.replace(b"MARK", raw)


@pytest.mark.parametrize("raw", [b"caf\xe9", "a\u2028b\u0085c".encode()],
                         ids=["bad_byte", "line_separator_characters"])
def test_compact_keeps_the_bytes_of_a_record_every_reader_can_read(
    log: Path, raw: bytes,
) -> None:
    kept = _record_holding(raw)
    _write(log, _line("t-1"), kept, _line("t-2"))
    s = _scheduler(log)
    before = s.get("t-1").op
    assert s.compact() == (3, 2)
    assert log.read_bytes() == kept + b"\n" + _line("t-2") + b"\n"
    assert _scheduler(log).get("t-1").op == before


def test_a_bad_byte_inside_a_record_does_not_hide_it(log: Path) -> None:
    done = _record_holding(b"caf\xe9").replace(b'"ready"', b'"completed"')
    _write(log, _line("t-1"), done)
    s = _scheduler(log)
    assert s.get("t-1").status == TaskStatus.COMPLETED
    assert s._latest_status_from_log("t-1") == TaskStatus.COMPLETED
    assert [e["status"] for e in s.recent_events()] == ["completed", "ready"]
