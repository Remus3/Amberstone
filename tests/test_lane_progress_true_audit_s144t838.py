#!/usr/bin/env python
"""ops/loop/lane_progress.py keeps its own promise: NEVER FAILS A LANE.

Audit s144t838. `launch_lane` calls start() before the try that releases its
lane, and the loop controller calls complete() / set_state() bare in main(),
so any raise from this module leaked a lane lock or ended the loop.
"""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def _load():
    name = "rc_loop_lane_progress_t838_test"
    spec = importlib.util.spec_from_file_location(
        name, ROOT / "ops" / "loop" / "lane_progress.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


lp = _load()
TWO = [("T1", "Task 1"), ("T2", "Task 2")]


def _doc(main: Path) -> dict:
    return json.loads((main / "ops/loop/control/progress/loop.json")
                      .read_text(encoding="ascii"))


def _prog(tmp_path, items=TWO, emit=None):
    return lp.LaneProgress("loop", 1, items, root=tmp_path, emit=emit)


FAULTS = [OSError, ValueError, TypeError, OverflowError, KeyError,
          AttributeError, RuntimeError, AssertionError, EOFError, ImportError,
          Exception]


@pytest.mark.parametrize("fault", FAULTS)
def test_any_sink_fault_stays_out_of_the_fire(tmp_path, fault):
    def sink(_line):
        raise fault("sink")

    p = _prog(tmp_path, emit=sink)
    p.start()
    p.complete("T1")
    assert _doc(tmp_path)["step"] == "T1 done"
    p.fail("x")
    assert _doc(tmp_path)["status"] == "failed"


@pytest.mark.parametrize("fault", FAULTS)
def test_any_write_fault_is_reported_and_stays_out_of_the_fire(
        tmp_path, monkeypatch, fault):
    def boom(*_a, **_k):
        raise fault("no write")

    monkeypatch.setattr(lp.fleet_headless, "write_progress", boom)
    seen = []
    p = _prog(tmp_path, emit=seen.append)
    p.start()
    p.set_state("T1", "running")
    p.complete("T1")
    p.fail("x")
    assert sum("progress write failed" in s for s in seen) == 4


def test_an_unprintable_checklist_still_reaches_the_file(tmp_path, monkeypatch):
    """A render fault (a finish time past the platform clock) costs the print."""
    def boom(*_a, **_k):
        raise OverflowError("timestamp out of range")

    seen = []
    items = [(f"T{i}", f"Task {i}") for i in range(1, 7)]
    p = _prog(tmp_path, items, seen.append)
    monkeypatch.setattr(lp.fleet_checklist, "render", boom)
    assert p.start() == ""
    assert _doc(tmp_path)["step"] == "fire start"
    for i in range(1, 5):
        assert p.complete(f"T{i}") is None
    doc = _doc(tmp_path)
    assert doc["step"] == "T4 done"
    assert [r["id"] for r in doc["checklist"]] == ["T5", "T6"]
    assert sum("timestamp out of range" in s for s in seen) == 2


@pytest.mark.parametrize("fault", [Exception, AssertionError])
def test_any_checklist_fault_stays_out_of_the_fire(tmp_path, monkeypatch, fault):
    def boom(*_a, **_k):
        raise fault("kit")

    seen = []
    p = _prog(tmp_path, emit=seen.append)
    for name in ("start", "set_state", "complete"):
        monkeypatch.setattr(p.cl, name, boom)
    assert p.start() == ""
    p.set_state("T1", "running")
    assert p.complete("T1") is None
    assert len(seen) == 3 and all("kit" in s for s in seen)


def test_a_real_far_future_eta_does_not_end_the_fire(tmp_path):
    """No stub: cycle_deadline_sec accepts any positive finite number."""
    p = _prog(tmp_path, [("T1", "Task 1", "running", 1e300)], lambda _s: None)
    assert p.start() == ""
    assert _doc(tmp_path)["status"] == "running"


@pytest.mark.parametrize("eta", ["abc", float("nan"), float("inf"), [1]])
def test_a_junk_eta_is_reported_and_changes_nothing(tmp_path, eta):
    seen = []
    p = _prog(tmp_path, emit=seen.append)
    p.start()
    before = _doc(tmp_path)
    p.set_state("T1", "running", eta)
    assert _doc(tmp_path) == before
    assert "T1" in seen[-1] and "not recorded" in seen[-1]


def test_an_unknown_id_is_reported_and_claims_no_progress(tmp_path):
    seen = []
    p = _prog(tmp_path, emit=seen.append)
    p.start()
    before = _doc(tmp_path)
    p.set_state("NOPE", "running")
    assert p.complete("NOPE") is None
    assert _doc(tmp_path) == before
    assert sum("NOPE" in s and "not recorded" in s for s in seen) == 2


def test_a_long_or_multi_line_state_is_clipped_not_refused(tmp_path):
    p = _prog(tmp_path)
    p.start()
    p.set_state("T1", "waiting\non " + "x" * 80)
    state = _doc(tmp_path)["checklist"][0]["state"]
    assert state.startswith("waiting on x") and state.endswith("...")
    assert len(state) == lp.fleet_checklist.STATE_MAX


def test_a_failed_fire_stays_failed_until_the_next_start(tmp_path):
    p = _prog(tmp_path)
    p.start()
    p.fail("worker died")
    p.set_state("T1", "running")
    assert _doc(tmp_path)["status"] == "failed"
    p.complete("T1")
    p.complete("T2")
    assert _doc(tmp_path)["status"] == "failed"
    p.start()
    assert _doc(tmp_path)["status"] != "failed"


def test_a_restarted_fire_records_running_again(tmp_path):
    p = _prog(tmp_path)
    p.start()
    p.fail("worker died")
    p.start()
    p.set_state("T1", "running")
    assert _doc(tmp_path)["status"] == "running"


def test_a_late_state_does_not_reopen_a_finished_fire(tmp_path):
    p = _prog(tmp_path)
    p.start()
    p.complete("T1")
    assert _doc(tmp_path)["status"] == "running"
    p.complete("T2")
    p.set_state("T2", "running")
    assert _doc(tmp_path)["status"] == "done"


def test_a_multi_line_failure_is_one_line_in_the_log_and_the_file(tmp_path):
    seen = []
    p = _prog(tmp_path, emit=seen.append)
    p.start()
    p.fail("git failed:\r\nfatal: bad ref\n")
    assert seen[-1] == "loop: failed - git failed: fatal: bad ref"
    assert _doc(tmp_path)["step"] == "failed: git failed: fatal: bad ref"


def test_a_kit_module_that_fails_to_load_is_not_kept_half_built(
        tmp_path, monkeypatch):
    monkeypatch.setattr(lp, "_KIT", tmp_path)
    src = tmp_path / "t838_kit.py"
    src.write_bytes(b"A = 1\nraise RuntimeError('half')\n")
    modname = "rc_fleet_kit_t838_kit"
    for _ in range(2):  # the second bind used to answer the half-built module
        with pytest.raises(RuntimeError):
            lp._bind_kit("t838_kit")
        assert modname not in sys.modules
    (tmp_path / "t838_good.py").write_bytes(b"A = 1\n")
    try:
        good = lp._bind_kit("t838_good")
        assert good.A == 1 and lp._bind_kit("t838_good") is good
    finally:
        sys.modules.pop("rc_fleet_kit_t838_good", None)
