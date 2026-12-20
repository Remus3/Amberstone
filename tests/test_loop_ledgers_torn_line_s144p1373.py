"""S144-P-1373: half a line at the end of a loop ledger costs that line only.

A write the disk cut short leaves half a record and no newline. The next append
went straight after it, so both became one line no reader could use: a cycle or
a delivery left no record, and an order that was closed stayed open.

The kit writes the done row and does not end a torn line itself, so close() in
ops/loop/inbox_tick.py ends it first. All tests use ``tmp_path``.
"""
from __future__ import annotations

import contextlib
import importlib
from pathlib import Path

import pytest

qloop = importlib.import_module("ops.loop.queue_loop")
tick_mod = importlib.import_module("ops.loop.inbox_tick")
kit = tick_mod.fleet_inbox

HALF = b'{"ts": "2026-12-19T01:00:00", "note": "half'
ORDER = "2026-12-19-0100-from-MAIN-ORDER-to-RC-do-a-thing.md"
REPLY = "2026-12-19-0200-from-RC-ANSWER-to-SS-topic-TERMINAL.md"


def _tear(path: Path, half: bytes = HALF) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("ab") as fh:
        fh.write(half)


def _cycle(path: Path, number: int) -> None:
    qloop.append_record({"cycle": number}, path, hold=contextlib.nullcontext)


def _cycle_unlocked(path: Path, number: int) -> None:
    def busy():
        raise qloop.winmutex.MutexTimeout("held")

    qloop.append_record({"cycle": number}, path, hold=busy)


def _row(path: Path, number: int) -> None:
    tick_mod._append(path, {"cycle": number})


WRITERS = pytest.mark.parametrize("write", [_cycle, _cycle_unlocked, _row])


@WRITERS
def test_the_record_after_the_half_is_read_back(tmp_path, write):
    log = tmp_path / "l.jsonl"
    write(log, 1)
    _tear(log)
    write(log, 2)
    assert tick_mod._jsonl(log) == [{"cycle": 1}, {"cycle": 2}]
    assert log.read_bytes().split(b"\n")[1] == HALF, "the half stays, on its own line"


@WRITERS
def test_a_record_that_lacks_only_its_newline_is_kept(tmp_path, write):
    log = tmp_path / "l.jsonl"
    _tear(log, b'{"cycle": 1}')
    write(log, 2)
    assert tick_mod._jsonl(log) == [{"cycle": 1}, {"cycle": 2}]


@WRITERS
def test_a_healthy_ledger_gets_no_blank_line(tmp_path, write):
    log = tmp_path / "l.jsonl"
    log.touch()
    write(log, 1)
    write(log, 2)
    assert log.read_bytes() == b'{"cycle": 1}\n{"cycle": 2}\n'


def test_a_delivery_after_the_half_is_on_record(tmp_path):
    _tear(tmp_path / tick_mod.DELIVERIES_REL)
    note = tmp_path / REPLY
    note.write_bytes(b"# answer\n\nHOP: 2\n")
    inbox = tmp_path / "sib"
    inbox.mkdir()
    assert tick_mod.send_note(tmp_path, note, participants={"SS": inbox})["reached"] == "1/1"
    (row,) = tick_mod._jsonl(tmp_path / tick_mod.DELIVERIES_REL)
    assert (row["note"], row["reached"]) == (REPLY, "1/1")


def test_an_order_closed_after_the_half_stays_closed(tmp_path):
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    (inbox / ORDER).write_bytes(b"# From MAIN - ORDER to RC\n\nHOP: 1\n")
    tick_mod.tick(tmp_path, inbox=inbox, participants={}, retired=set(), agreement=None)
    assert len(tick_mod.pending(tmp_path)) == 1
    _tear(tmp_path / tick_mod.WORK_REL)
    assert len(tick_mod.close(tmp_path, ORDER)) == 1
    assert tick_mod.pending(tmp_path) == []


def test_ending_a_line_takes_the_kit_lock_and_makes_no_file(tmp_path, monkeypatch):
    work = tmp_path / tick_mod.WORK_REL
    tick_mod._end_torn_line(work)
    assert not work.exists()
    _tear(work)
    seen = []

    @contextlib.contextmanager
    def lock(path):
        seen.append((path, work.read_bytes()))
        yield
        seen.append((path, work.read_bytes()))

    monkeypatch.setattr(kit, "ledger_lock", lock)
    tick_mod._end_torn_line(work)
    assert seen == [(work, HALF), (work, HALF + b"\n")]
