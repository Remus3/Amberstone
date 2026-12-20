"""S144-P-1302: the steer log, the interrupt controller lock and the lane lock read a
too-deep JSON record as unreadable instead of raising.

Measured on CPython 3.14: json.loads("[" * 200000 + "]" * 200000) raises RecursionError,
which is not a ValueError. Three readers in ops/loop/ caught only ValueError:
- ops/loop/steer.py _read_all promises "A malformed line is SKIPPED, never fatal". One
  too-deep line in STEER.jsonl made pending, drain, audit_trail, summary and even append
  (through _next_id) raise, so the whole operator steer channel went dark.
- ops/loop/interrupt.py _read_json reads the controller RUNNING.lock for _holders. A
  too-deep lock made _holders raise, so the interrupt could not list a single victim.
- ops/loop/lanes.py _read_payload reads a lane lock. release_lane documents "never
  raises" and repoint_lane_pid documents "Returns False rather than raising"; a too-deep
  lock raised out of both.
Each now reads such a record as unreadable. A plain RuntimeError still surfaces (the
catch is RecursionError only). Paths are tmp; no live file is read.
"""
from __future__ import annotations

import importlib
import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
DEEP = "[" * 200000 + "]" * 200000

steer = importlib.import_module("ops.loop.steer")
interrupt = importlib.import_module("ops.loop.interrupt")


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


lanes = _load("rc_loop_lanes_deep_record_s144p1302_test", ROOT / "ops" / "loop" / "lanes.py")


@pytest.fixture
def chan(tmp_path, monkeypatch):
    ctl = tmp_path / "control"
    ctl.mkdir()
    monkeypatch.setattr(steer, "CONTROL_DIR", ctl)
    monkeypatch.setattr(steer, "STEER_LOG", ctl / "STEER.jsonl")
    monkeypatch.setattr(steer, "STEER_CURSOR", ctl / "STEER.cursor")
    return ctl


def _rec(i, text):
    return {"id": i, "tier": "note", "text": text, "key": None, "source": "test", "ts": 1.0}


def test_premise_a_too_deep_record_raises_recursion_error():
    with pytest.raises(RecursionError):
        json.loads(DEEP)


# ---- steer ------------------------------------------------------------------

def test_steer_skips_a_too_deep_line_and_keeps_its_neighbours(chan):
    a, b = _rec(1, "first"), _rec(2, "second")
    steer.STEER_LOG.write_bytes(
        (json.dumps(a) + "\n" + DEEP + "\n" + json.dumps(b) + "\n").encode("ascii"))
    assert [r["id"] for r in steer.audit_trail()] == [1, 2]
    assert [r["text"] for r in steer.pending()] == ["first", "second"]


def test_steer_append_still_works_past_a_too_deep_line(chan):
    steer.STEER_LOG.write_bytes(
        (json.dumps(_rec(1, "first")) + "\n" + DEEP + "\n").encode("ascii"))
    rec = steer.append("after", tier="note", source="test")
    assert rec["id"] == 2
    assert [r["text"] for r in steer.drain()] == ["first", "after"]


def test_steer_a_plain_runtime_error_still_surfaces(chan, monkeypatch):
    steer.STEER_LOG.write_bytes((json.dumps(_rec(1, "x")) + "\n").encode("ascii"))

    def boom(_s):
        raise RuntimeError("not a depth fault")

    monkeypatch.setattr(steer.json, "loads", boom)
    with pytest.raises(RuntimeError):
        steer.audit_trail()


# ---- interrupt ----------------------------------------------------------------

def test_interrupt_holders_read_a_too_deep_controller_lock_as_no_holder(tmp_path, monkeypatch):
    lock = tmp_path / "RUNNING.lock"
    lock.write_bytes(DEEP.encode("ascii"))
    monkeypatch.setattr(interrupt, "CONTROLLER_LOCK", lock)
    monkeypatch.setattr(interrupt.lanes, "lanes_state", lambda root=None: [])
    assert interrupt._holders() == []
    assert interrupt._read_json(lock) == {}


# ---- lanes --------------------------------------------------------------------

def test_lanes_release_lane_does_not_raise_on_a_too_deep_lock(tmp_path):
    lock = tmp_path / "0.lock"
    lock.write_bytes(DEEP.encode("ascii"))
    assert lanes.release_lane(str(lock)) is False
    assert lock.read_bytes() == DEEP.encode("ascii")


def test_lanes_repoint_lane_pid_returns_false_on_a_too_deep_lock(tmp_path):
    lock = tmp_path / "0.lock"
    lock.write_bytes(DEEP.encode("ascii"))
    assert lanes.repoint_lane_pid(str(lock), 4242) is False
    assert lock.read_bytes() == DEEP.encode("ascii")


def test_lanes_a_plain_runtime_error_still_surfaces(tmp_path, monkeypatch):
    lock = tmp_path / "0.lock"
    lock.write_bytes(b"{}")

    def boom(_s):
        raise RuntimeError("not a depth fault")

    monkeypatch.setattr(lanes.json, "loads", boom)
    with pytest.raises(RuntimeError):
        lanes._read_payload(lock)
