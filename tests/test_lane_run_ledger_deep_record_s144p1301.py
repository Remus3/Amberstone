"""S144-P-1301: the lane run ledger reads a too-deep JSON record as junk instead of raising.

ops/loop/lane_run_ledger.py caught only ValueError around json.loads at three sites.
Measured on CPython 3.14: json.loads("[" * 200000 + "]" * 200000) raises RecursionError,
which is not a ValueError. So:
- read_jsonl: ONE too-deep line in the kit usage ledger, a cycles file or the rotator
  events file made the whole read raise, so today_daily, the daily line, the trial
  measures, recent_starts (the rotator's hourly pace seed) and tools/rc_lane_cost.py all
  failed until someone removed the line. Now the line is skipped like any other junk line
  and the rows around it survive.
- read_daily promises the "daily" block or None; a too-deep status file raised instead.
  Now it is None.
- stamp_daily documents "Raises OSError / ValueError"; a too-deep status file raised
  RecursionError. Now it raises ValueError, chained to the RecursionError, and writes
  nothing.
A plain RuntimeError from the parse still surfaces (the catch is RecursionError only).
Paths are tmp; no live file is read.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from ops.loop import lane_run_ledger as RL

DAY = "2026-11-01"
DEEP = "[" * 200000 + "]" * 200000


def _row(ts, note="lane-s144-ds", cost=1.0):
    return {"ts": ts, "note": note, "rc": 0, "subtype": "success", "is_error": False,
            "cost_usd": cost}


def _write_lines(path: Path, lines) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes("".join(ln + "\n" for ln in lines).encode("ascii"))
    return path


def test_premise_a_too_deep_line_raises_recursion_error():
    with pytest.raises(RecursionError):
        json.loads(DEEP)


def test_read_jsonl_skips_a_too_deep_line_and_keeps_its_neighbours(tmp_path):
    a, b = _row(f"{DAY}T10:00:00"), _row(f"{DAY}T11:00:00")
    path = _write_lines(tmp_path / "x.jsonl", [json.dumps(a), DEEP, json.dumps(b)])
    assert RL.read_jsonl(path) == [a, b]


def test_today_daily_counts_past_a_too_deep_usage_and_cycles_line(tmp_path):
    a, b = _row(f"{DAY}T10:00:00", cost=1.5), _row(f"{DAY}T11:00:00", cost=2.5)
    _write_lines(tmp_path / RL.USAGE_REL, [json.dumps(a), DEEP, json.dumps(b)])
    cyc = {"ended": f"{DAY}T12:00:00", "own_commits": 2}
    _write_lines(tmp_path / RL.CYCLES_REL / "s144_ds_cycles.jsonl",
                 [DEEP, json.dumps(cyc)])
    fig = RL.today_daily(tmp_path, DAY)
    assert (fig["lane_runs"], fig["lane_usd"], fig["lane_commits"]) == (2, 4.0, 2)


def test_recent_starts_reads_past_a_too_deep_event_line(tmp_path):
    start = {"kind": "start", "at": "2026-11-01T10:30:00"}
    _write_lines(tmp_path / RL.EVENTS_REL, [DEEP, json.dumps(start)])
    now = RL.datetime.datetime.fromisoformat("2026-11-01T11:00:00").timestamp()
    assert len(RL.recent_starts(tmp_path, now=now)) == 1


def test_read_daily_is_none_for_a_too_deep_status_file(tmp_path):
    status = tmp_path / "status.json"
    status.write_bytes(DEEP.encode("ascii"))
    assert RL.read_daily(tmp_path, status_path=status) is None


def test_stamp_daily_raises_value_error_for_a_too_deep_status_file(tmp_path):
    status = tmp_path / "status.json"
    status.write_bytes(DEEP.encode("ascii"))
    with pytest.raises(ValueError, match="too deep") as info:
        RL.stamp_daily(tmp_path, DAY, status_path=status)
    assert isinstance(info.value.__cause__, RecursionError)
    assert status.read_bytes() == DEEP.encode("ascii")  # nothing written


def test_a_plain_runtime_error_from_the_parse_still_surfaces(tmp_path, monkeypatch):
    path = _write_lines(tmp_path / "x.jsonl", ["{}"])

    def boom(*_a, **_k):
        raise RuntimeError("not a depth fault")

    monkeypatch.setattr(RL.json, "loads", boom)
    with pytest.raises(RuntimeError, match="not a depth fault"):
        RL.read_jsonl(path)
