"""S144-P-1378: the hook log and the responder logs keep the row after a half row.

A write the disk cut short leaves half a row and no newline. The next append
went straight after it, so both became one line no reader could use.
``rc_facts._append_atomic`` writes the hook log, its skipped-fires file and the
responder's invocation, metrics and delivery logs.

The responder dry cycle judges every byte added to the hook log, so it has to
allow the newline that ends an old half row, and the blank line left when two
fires end the same half. All tests use ``tmp_path``.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import types
from pathlib import Path

import pytest

from tests._timing_budget import fleet_test_guard
from tools import inbox_responder_runner as runner
from tools import rc_facts

ROOT = Path(__file__).resolve().parent.parent
HALF = b'{"ts":"2026-12-19T00:00:00","event":"Sess'
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _hook(path, tag):
    rc_facts.record_invocation("SessionStart", {"session_id": tag}, path=path)


def _skipped(path, tag):
    # The sidecar's path is derived from the log's, so name the log that maps to it.
    log = path.with_name(path.name.replace(".skipped", ""))
    rc_facts.record_invocation(tag, None, path=log, stdin_state="tty")


def _responder(path, tag):
    runner._append_line(path, {"session": tag})


WRITERS = pytest.mark.parametrize(
    "write", [_hook, _skipped, _responder], ids=lambda fn: fn.__name__.strip("_"))


def _tags(path):
    """The tag of each readable row, None for a line that is not JSON."""
    out = []
    for line in path.read_bytes().split(b"\n")[:-1]:
        try:
            row = json.loads(line)
        except ValueError:
            out.append(None)
        else:
            out.append(row.get("session") or row["event"])
    return out


@WRITERS
def test_the_row_after_the_half_is_read_back(tmp_path, write):
    log = tmp_path / "log.skipped.jsonl"
    write(log, "one")
    with log.open("ab") as fh:
        fh.write(HALF)
    write(log, "two")
    assert _tags(log) == ["one", None, "two"]
    assert log.read_bytes().split(b"\n")[1] == HALF, "the half stays, on its own line"


@WRITERS
def test_a_healthy_log_gets_no_blank_line(tmp_path, write):
    log = tmp_path / "log.skipped.jsonl"
    log.touch()
    write(log, "one")
    write(log, "two")
    data = log.read_bytes()
    assert _tags(log) == ["one", "two"]
    assert (data.count(b"\n"), data.count(b"\r")) == (2, 0)


def test_the_posix_path_ends_the_half_too(tmp_path, monkeypatch):
    """Run on Windows as well: there os.open needs O_BINARY to leave LF alone."""
    posix = types.SimpleNamespace(**vars(os))
    posix.name = "posix"
    posix.open = lambda p, flags, mode: os.open(p, flags | getattr(os, "O_BINARY", 0), mode)
    monkeypatch.setattr(rc_facts, "os", posix)
    log = tmp_path / "log.jsonl"
    _responder(log, "one")
    _responder(log, "two")
    with log.open("ab") as fh:
        fh.write(HALF)
    _responder(log, "three")
    assert _tags(log) == ["one", "two", None, "three"]
    assert log.read_bytes().count(b"\n") == 4


def test_the_first_row_creates_the_log(tmp_path):
    log = tmp_path / "log.jsonl"
    _hook(log, "one")
    assert _tags(log) == ["one"]


# Every hook fire is its own process, so the append has to hold across processes.
_FIRE = """
import sys
from pathlib import Path
from tools.rc_facts import _append_atomic
sys.stdout.write("r")
sys.stdout.flush()
sys.stdin.read(1)
for i in range(200):
    _append_atomic(Path(sys.argv[1]), (f'{{"session":"{sys.argv[2]}-{i}"}}' + chr(10)).encode())
"""


def test_processes_appending_after_a_half_lose_no_row(tmp_path):
    log = tmp_path / "log.jsonl"
    log.write_bytes(HALF)
    procs = [subprocess.Popen([sys.executable, "-c", _FIRE, str(log), f"p{n}"], cwd=ROOT,
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              creationflags=NO_WINDOW) for n in range(4)]
    try:
        for proc in procs:
            assert proc.stdout.read(1) == b"r"
        for proc in procs:
            proc.stdin.write(b"g")
            proc.stdin.flush()
        for proc in procs:
            proc.communicate(timeout=fleet_test_guard.budget(120))
    finally:
        for proc in procs:
            if proc.poll() is None:
                proc.kill()
                proc.communicate()
    assert [proc.returncode for proc in procs] == [0] * 4
    lines = log.read_bytes().split(b"\n")
    assert lines[0] == HALF
    got = [json.loads(line)["session"] for line in lines[1:] if line]
    assert sorted(got) == sorted(f"p{n}-{i}" for n in range(4) for i in range(200))


# --- the dry cycle's judge of the hook log ------------------------------------


def _row(tag, pid=4242):
    rec = {"ts": "2026-12-19T00:00:01", "event": "SessionStart", "session": tag, "pid": pid}
    return json.dumps(rec, separators=(",", ":")).encode() + b"\n"


def _judge(before, after, sessions=frozenset()):
    return runner.hook_log_violations(before, after, {os.getpid()}, sessions)


def test_the_judge_allows_a_foreign_fire_that_ends_an_old_half(tmp_path):
    log = tmp_path / "hook_invocations.jsonl"
    log.write_bytes(_row("old") + HALF)
    before = log.read_bytes()
    rc_facts._append_atomic(log, _row("foreign"))
    assert _judge(before, log.read_bytes()) == []
    assert _judge(before, log.read_bytes(), frozenset({"child"})) == []


def test_the_judge_allows_the_blank_line_two_fires_leave():
    before = _row("old") + HALF
    after = before + b"\n" + _row("a") + b"\n" + _row("b")
    assert _judge(before, after) == []


def test_the_judge_allows_a_trim_that_drops_a_blank_line():
    rows = [_row(f"s{i}") for i in range(rc_facts._LOG_KEEP)]
    before = b"".join(rows[:500]) + b"\n" + b"".join(rows[500:])
    assert _judge(before, b"".join(rows[1:]) + _row("new")) == []


@pytest.mark.parametrize("sessions", [frozenset({"child"}), None], ids=["known", "unknown"])
def test_the_judge_still_names_the_childs_row_after_an_old_half(sessions):
    before = _row("old") + HALF
    assert len(_judge(before, before + b"\n" + _row("child"), sessions)) == 1


def test_the_judge_still_names_a_broken_line_that_was_not_there_before():
    before = _row("old") + HALF
    ended = before + b"\n"
    assert len(_judge(_row("old"), ended)) == 1, "a half written in the window"
    assert len(_judge(before, ended + HALF + b"\n")) == 1, "a second copy of the half"
    assert len(_judge(before, before + b"x\n")) == 1, "a half that grew into another line"
    assert len(_judge(_row("old"), _row("old") + b" \n")) == 1, "only an empty line is allowed"
