"""S144-P-1378: a --log-file run starts on its own line after a half-written one.

Four command line tools append their output to a log that outlives the run. When
the run before was killed, or the disk filled, the log ends in half a line, and
the first line of the next run was joined to it. Under the scheduled task that
first line is the run's time stamp. All four now open the log through
``core.jsonl_append.open_log_sink``, which ends the half first.

Each tool is stopped right after it has opened its log, before any Riot call.
All logs are in ``tmp_path``.
"""
from __future__ import annotations

import logging
import sys

import pytest

from core import jsonl_append, log_rotation
from tools import (
    build_rank_baselines,
    ladder_role_scout,
    replay_roster_pull,
    timeline_ingest,
)

HALF = b"2026-01-01 00:00:00,000 INFO half a li"


def _refuse(*_args, **_kwargs):
    raise OSError("stop here")


def _roster(monkeypatch, tmp_path):
    missing = str(tmp_path / "no-roster.json")
    return replay_roster_pull.main, ["--roster", missing], b"--- roster pull "


def _scout(monkeypatch, tmp_path):
    monkeypatch.setattr(ladder_role_scout, "_ladder", lambda tier: None)
    return ladder_role_scout.main, [], b"ABORT challenger: "


def _ingest(monkeypatch, tmp_path):
    def accounts(source):
        print("no accounts")

    monkeypatch.setattr(timeline_ingest, "_accounts", accounts)
    return timeline_ingest.main, [], b"no accounts"


def _baselines(monkeypatch, tmp_path):
    monkeypatch.setattr(build_rank_baselines, "_existing_cohorts", _refuse)
    return build_rank_baselines.main, [], b"nothing sampled, cannot read "


TOOLS = pytest.mark.parametrize(
    "tool", [_roster, _scout, _ingest, _baselines],
    ids=lambda fn: fn.__name__.strip("_"))


@pytest.fixture
def run(tmp_path, monkeypatch):
    """Run one tool up to its first output; return (log bytes, first output)."""
    # main() replaces both streams for the life of the process: put them back.
    monkeypatch.setattr(sys, "stdout", sys.stdout)
    monkeypatch.setattr(sys, "stderr", sys.stderr)
    monkeypatch.setattr(logging, "basicConfig", lambda **_kwargs: None)

    def _run(tool, log):
        main, argv, first = tool(monkeypatch, tmp_path)
        before = sys.stdout
        try:
            assert main([*argv, "--log-file", str(log)]) == 1
        finally:
            if sys.stdout is not before:
                sys.stdout.close()
        return log.read_bytes(), first

    return _run


@TOOLS
def test_first_line_of_a_run_is_not_joined_to_a_half_line(tool, run, tmp_path):
    log = tmp_path / "run.log"
    log.write_bytes(b"an old line\n" + HALF)
    raw, first = run(tool, log)
    assert raw.startswith(b"an old line\n" + HALF + b"\n" + first)
    assert raw.endswith(b"\n")


@TOOLS
def test_a_whole_last_line_gets_no_blank_line_after_it(tool, run, tmp_path):
    log = tmp_path / "run.log"
    log.write_bytes(b"an old line\n")
    raw, first = run(tool, log)
    assert raw.startswith(b"an old line\n" + first)


@TOOLS
def test_a_new_log_is_made_with_its_folder(tool, run, tmp_path):
    raw, first = run(tool, tmp_path / "logs" / "sub" / "run.log")
    assert raw.startswith(first)
    assert b"\r" not in raw


def test_the_rotation_refusal_note_is_on_its_own_line(tmp_path, monkeypatch):
    log = tmp_path / "run.log"
    log.write_bytes(HALF)
    monkeypatch.setattr(replay_roster_pull, "_LOG_SINK_MAX_BYTES", 1)
    monkeypatch.setattr(log_rotation, "try_rotate",
                        lambda *_args: PermissionError("held open"))
    replay_roster_pull._open_log_sink(log).close()
    half, note, end = log.read_bytes().split(b"\n")
    assert half == HALF
    assert b"log rotation refused for run.log" in note
    assert end == b""


def test_a_sink_whose_last_byte_cannot_be_read_still_opens(tmp_path, monkeypatch):
    # A pipe or a terminal has no last line to end, and is still a valid sink.
    monkeypatch.setattr(jsonl_append, "append_lines", _refuse)
    log = tmp_path / "run.log"
    with jsonl_append.open_log_sink(log) as stream:
        stream.write("a line\n")
        assert log.read_bytes() == b"a line\n", "a whole line must not wait in memory"


def test_a_log_that_cannot_be_opened_still_raises(tmp_path):
    # A folder: Windows refuses it with the first error, Linux with the second.
    with pytest.raises((PermissionError, IsADirectoryError)):
        jsonl_append.open_log_sink(tmp_path)
