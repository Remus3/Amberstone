"""S144-P-1376: a damaged line in a log costs that line only.

A write the disk cut short leaves half a record and no newline. The next append
went straight after it, so both became one line no reader could use. Writers:
the steer log, the coach trace and the two vision shadow logs.

The steer log had a second way to lose a steer: one byte that is not UTF-8 made
the whole log read as empty, so the next steer got id 1 again, which is behind
the cursor, and no session ever saw it. All tests use ``tmp_path``.
"""
from __future__ import annotations

import importlib
import json

import pytest

from core import coach_trace, vision_routing

steer = importlib.import_module("ops.loop.steer")

HALF = b'{"id": 7, "ts": 1.0, "field": "cs", "text": "ha'


@pytest.fixture
def logs(tmp_path, monkeypatch):
    monkeypatch.setattr(steer, "CONTROL_DIR", tmp_path)
    monkeypatch.setattr(steer, "STEER_LOG", tmp_path / "steer.jsonl")
    monkeypatch.setattr(steer, "STEER_CURSOR", tmp_path / "steer.cursor")
    monkeypatch.setattr(coach_trace, "_TRACE_FILE", tmp_path / "trace.jsonl")
    monkeypatch.setenv("RC_OCR_SHADOW_PATH", str(tmp_path / "ocr.jsonl"))
    monkeypatch.setenv("RC_VISION_MERGE_SHADOW_PATH", str(tmp_path / "merge.jsonl"))
    return tmp_path


def _steer(tag):
    steer.append(tag, source="test")


def _trace(tag):
    coach_trace.append(mode="ARAM", model="synthetic", response=tag)


def _ocr(tag):
    vision_routing._log_ocr_shadow({"cs": tag}, {"cs": tag}, {"cs"})


def _merge(tag):
    vision_routing._log_merge_drops(["cs"], {"gold": tag}, {"gold": tag}, strict=False)


WRITERS = pytest.mark.parametrize(
    ("write", "name"),
    [(_steer, "steer.jsonl"), (_trace, "trace.jsonl"),
     (_ocr, "ocr.jsonl"), (_merge, "merge.jsonl")])


def _tags(path):
    """The tag of each readable row, None for a line that is not JSON."""
    out = []
    for line in path.read_bytes().split(b"\n")[:-1]:
        try:
            row = json.loads(line)
        except ValueError:
            out.append(None)
            continue
        out.append(row.get("text") or row.get("response") or row.get("ocr_val")
                   or row.get("dropped", {}).get("gold"))
    return out


@WRITERS
def test_the_record_after_the_half_is_read_back(logs, write, name):
    log = logs / name
    write("one")
    with log.open("ab") as fh:
        fh.write(HALF)
    write("two")
    assert _tags(log) == ["one", None, "two"]
    assert log.read_bytes().split(b"\n")[1] == HALF, "the half stays, on its own line"


@WRITERS
def test_a_record_that_lacks_only_its_newline_is_kept(logs, write, name):
    log = logs / name
    write("one")
    log.write_bytes(log.read_bytes().rstrip(b"\n"))
    write("two")
    assert _tags(log) == ["one", "two"]


@WRITERS
def test_a_healthy_log_gets_no_blank_line(logs, write, name):
    log = logs / name
    log.touch()
    write("one")
    write("two")
    data = log.read_bytes()
    assert _tags(log) == ["one", "two"]
    assert (data.count(b"\n"), data.count(b"\r")) == (2, 0)


def test_a_steer_after_the_half_reaches_the_session(logs):
    _steer("one")
    assert [r["text"] for r in steer.drain()] == ["one"]
    with steer.STEER_LOG.open("ab") as fh:
        fh.write(HALF)
    _steer("two")
    assert [r["text"] for r in steer.drain()] == ["two"]


def test_one_bad_byte_does_not_hide_the_steer_log(logs):
    _steer("one")
    _steer("two")
    assert len(steer.drain()) == 2
    with steer.STEER_LOG.open("ab") as fh:
        fh.write(b'{"id": 3, "text": "\xff\n')
    _steer("three")
    assert [(r["id"], r["text"]) for r in steer.pending()] == [(3, "three")]
    assert [r["text"] for r in steer.audit_trail()] == ["one", "two", "three"]
