"""ops/loop/lane_status_landdue.py true-audit (s144 lane 8, S144-T-1595..1600).

The module stamps LAND DUE lines into the s144 rotator's lane status file. These
tests pin the hardening: the git counting runs BEFORE the status read (no lost
update of a rewrite made while git ran), one total time budget across lanes (a
wedged git cannot stall the rotator for lanes x 60 s), a junk count reads as
unavailable, a backward or infinite clock never freezes the cache, a bare str is
one lane, and the CLI prints its lines and names a stamp failure in one line.
Paths are under tmp_path; git is faked."""
from __future__ import annotations

import json
import subprocess

import pytest

from ops.loop import lane_status_landdue as LD


def _ok(n="3"):
    def run(args, **kw):
        return subprocess.CompletedProcess(args, 0, stdout=f"{n}\n", stderr="")
    return run


# S144-T-1595: counting happens before the read, so a rewrite made while git
# runs is merged, not reverted.
def test_stamp_keeps_a_rewrite_made_while_git_counts(tmp_path):
    status = tmp_path / "s144-lanes.json"
    status.write_bytes(json.dumps({"pct": 1, "step": "old"}).encode())

    def run(args, **kw):
        # the kit's write_progress rewrites the file whole while git is counting
        status.write_bytes(json.dumps({"pct": 2, "step": "new"}).encode())
        return subprocess.CompletedProcess(args, 0, stdout="5\n", stderr="")

    LD.stamp(tmp_path, ("queue",), status_path=status, run=run, cache={})
    doc = json.loads(status.read_text(encoding="ascii"))
    assert doc["step"] == "new" and doc["pct"] == 2
    assert doc["land_due"]["lanes"]["queue"]["ahead"] == 5


# S144-T-1596: one total budget across lanes.
def test_a_timed_out_lane_spends_the_budget_and_skips_the_rest(tmp_path):
    calls = []

    def clock():  # a frozen clock: only the timeout itself may spend the budget
        return 0.0

    def run(args, **kw):
        calls.append((args[-1], kw["timeout"]))
        raise subprocess.TimeoutExpired(args, kw["timeout"])

    counts = LD.ahead_counts(tmp_path, ("a", "b", "c"), run=run, clock=clock)
    assert counts == {"a": None, "b": None, "c": None}
    assert len(calls) == 1
    assert calls[0][1] <= LD.BUDGET_S


def test_each_call_timeout_is_capped_by_the_remaining_budget(tmp_path):
    seen = []
    t = {"now": 0.0}

    def clock():
        return t["now"]

    def run(args, **kw):
        seen.append(kw["timeout"])
        t["now"] += 25.0
        return subprocess.CompletedProcess(args, 0, stdout="1\n", stderr="")

    counts = LD.ahead_counts(tmp_path, ("a", "b", "c"), run=run, clock=clock,
                             budget_s=60.0)
    assert counts == {"a": 1, "b": 1, "c": 1}
    assert seen[0] <= 60.0 and seen[1] <= 35.0 + 1e-9 and seen[2] <= 10.0 + 1e-9


def test_the_default_budget_is_bounded():
    assert 0 < LD.BUDGET_S <= 60


# S144-T-1597: a junk count is unavailable, never printed as a number or raised.
@pytest.mark.parametrize("junk", [True, False, "5", -3, 2.5, float("nan"), None, [1]])
def test_junk_count_reads_as_unavailable(junk):
    lines = LD.land_due_lines({"queue": junk})
    assert lines == ["queue ? ahead of main (count unavailable)"]
    block = LD.land_due_block({"queue": junk})
    assert block["lanes"]["queue"] == {"ahead": None, "land_due": False}
    assert block["due"] == []


def test_non_ascii_digit_git_output_is_unavailable(tmp_path):
    counts = LD.ahead_counts(tmp_path, ("q",), run=_ok(chr(0x0663)))
    assert counts == {"q": None}


def test_valid_counts_are_unchanged():
    block = LD.land_due_block({"a": 0, "b": 100, "c": 101})
    assert block["due"] == ["c"]
    assert block["lanes"]["a"] == {"ahead": 0, "land_due": False}


# S144-T-1598: a backward or infinite clock step never pins the cache.
def test_a_backward_clock_step_expires_the_cache(tmp_path):
    calls = []

    def run(args, **kw):
        calls.append(args)
        return subprocess.CompletedProcess(args, 0, stdout="1\n", stderr="")

    cache: dict = {}
    LD.cached_counts(tmp_path, ("q",), run=run, cache=cache, now=10000.0)
    LD.cached_counts(tmp_path, ("q",), run=run, cache=cache, now=10000.0 - 3600)
    assert len(calls) == 2


def test_an_infinite_now_never_pins_the_cache(tmp_path):
    calls = []

    def run(args, **kw):
        calls.append(args)
        return subprocess.CompletedProcess(args, 0, stdout="1\n", stderr="")

    cache: dict = {}
    LD.cached_counts(tmp_path, ("q",), run=run, cache=cache, now=float("inf"))
    LD.cached_counts(tmp_path, ("q",), run=run, cache=cache, now=500.0)
    LD.cached_counts(tmp_path, ("q",), run=run, cache=cache, now=510.0)
    assert len(calls) == 2


# S144-T-1599: a bare str is ONE lane, never one lane per character.
def test_a_bare_str_lanes_is_one_lane(tmp_path):
    seen = []

    def run(args, **kw):
        seen.append(args[-1])
        return subprocess.CompletedProcess(args, 0, stdout="4\n", stderr="")

    assert LD.ahead_counts(tmp_path, "queue", run=run) == {"queue": 4}
    assert seen == ["main..lane/queue"]
    status = tmp_path / "s.json"
    status.write_bytes(b"{}")
    block = LD.stamp(tmp_path, "repo", status_path=status, run=run, cache={})
    assert list(block["lanes"]) == ["repo"]


# S144-T-1600: the CLI prints its lines, and a --stamp failure is one stderr line
# with exit 1, never a traceback.
def test_cli_stamp_failure_prints_lines_and_one_error(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(LD, "ahead_counts", lambda root, lanes, **kw: {"queue": 101})
    rc = LD.main(["--root", str(tmp_path), "--stamp"])
    out, err = capsys.readouterr()
    assert rc == 1
    assert "queue 101 ahead of main LAND DUE" in out
    assert err.count("\n") == 1 and "stamp failed" in err and "Traceback" not in err


def test_cli_stamp_ok_exits_zero(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(LD, "ahead_counts", lambda root, lanes, **kw: {"queue": 2})
    status = tmp_path / LD.STATUS_REL
    status.parent.mkdir(parents=True)
    status.write_bytes(b'{"pct": 1}')
    rc = LD.main(["--root", str(tmp_path), "--stamp"])
    out, err = capsys.readouterr()
    assert rc == 0 and err == "" and "queue 2 ahead of main" in out
    assert json.loads(status.read_text(encoding="ascii"))["land_due"]["lanes"]["queue"][
        "ahead"] == 2
