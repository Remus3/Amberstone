"""S144-P-1378: four more logs keep the record after a half-written line.

A write the disk cut short leaves half a record and no newline. The next append
went straight after it, so both became one line no reader could use. These four
writers still did that: the stop-claim gate's history, the landing sampler's
samples, the responder's metrics archive and the Phase 3 agent logs.

All tests use ``tmp_path``.
"""
from __future__ import annotations

import json

import pytest

from agents import _supervisor_common
from tools import inbox_responder_runner as runner
from tools import landing_sampler, stop_claim_gate

HALF = b'{"session_id": "half", "ro'


def _history(path, tag):
    stop_claim_gate.append_history({"session_id": tag}, path)


def _sample(path, tag):
    landing_sampler._append(path, {"session_id": tag})


def _agent(path, tag):
    _supervisor_common.append_agent_log(path, json.dumps({"session_id": tag}) + "\n")


WRITERS = pytest.mark.parametrize(
    "write", [_history, _sample, _agent], ids=lambda fn: fn.__name__.strip("_"))


def _tags(path):
    """The tag of each readable row, None for a line that is not JSON."""
    out = []
    for line in path.read_bytes().split(b"\n")[:-1]:
        try:
            out.append(json.loads(line)["session_id"])
        except ValueError:
            out.append(None)
    return out


@WRITERS
def test_the_record_after_the_half_is_read_back(tmp_path, write):
    log = tmp_path / "log.jsonl"
    write(log, "one")
    with log.open("ab") as fh:
        fh.write(HALF)
    write(log, "two")
    assert _tags(log) == ["one", None, "two"]
    assert log.read_bytes().split(b"\n")[1] == HALF, "the half stays, on its own line"


@WRITERS
def test_a_healthy_log_gets_no_blank_line(tmp_path, write):
    log = tmp_path / "log.jsonl"
    log.touch()
    write(log, "one")
    write(log, "two")
    data = log.read_bytes()
    assert _tags(log) == ["one", "two"]
    assert (data.count(b"\n"), data.count(b"\r")) == (2, 0)


def test_the_history_rolls_past_a_half_row(tmp_path):
    log = tmp_path / "history.jsonl"
    log.write_bytes(HALF)
    for tag in ("one", "two", "three"):
        stop_claim_gate.append_history({"session_id": tag}, log, cap=3)
    assert _tags(log) == ["one", "two", "three"]


def test_the_refused_rotation_note_starts_its_own_line(tmp_path, monkeypatch):
    log = tmp_path / "agent6.log"
    log.write_bytes(HALF)
    monkeypatch.setattr(_supervisor_common, "AGENT_LOG_MAX_BYTES", 1)
    monkeypatch.setattr(_supervisor_common.log_rotation, "try_rotate",
                        lambda *_a, **_k: PermissionError(32, "held"))
    _agent(log, "two")
    lines = log.read_bytes().split(b"\n")
    assert lines[0] == HALF
    assert len(lines) == 4, "the half, the note, the row and the end of the file"
    assert json.loads(lines[2])["session_id"] == "two"


def test_the_metrics_archive_keeps_the_first_row_after_a_half(tmp_path, monkeypatch):
    """An archive write cut short leaves the half; the next rotation repeats the rows."""
    path = runner.metrics_path(tmp_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = [{"ts": "2026-12-19T00:00:00", "session_id": f"r{i}"} for i in range(4)]
    path.write_bytes(b"".join(json.dumps(row).encode() + b"\n" for row in rows))
    monkeypatch.setattr(runner, "METRICS_ROTATE_BYTES", 1)
    monkeypatch.setattr(runner, "METRICS_CARRY_ROWS", 1)
    monkeypatch.setattr(runner, "_recorded_agreement_id", lambda _path: (True, None))
    stamp = runner._archive_stamp(json.dumps(rows[2]))
    archive = path.with_name(f"{path.stem}.{stamp}{path.suffix}")
    archive.write_bytes(HALF)
    runner._rotate_metrics(path)
    assert _tags(archive) == [None, "r0", "r1", "r2"]
    assert _tags(path) == ["r3"]
