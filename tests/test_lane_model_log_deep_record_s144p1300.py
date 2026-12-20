"""S144-P-1300: the lane model change log skips a too-deep JSONL line instead of raising.

ops/loop/lane_model_log.py read_ledger and usage_rows caught ValueError around
json.loads, but not RecursionError. Measured on CPython 3.14:
json.loads("[" * 200000 + "]" * 200000) raises RecursionError. So ONE too-deep line in
the kit usage ledger made usage_rows raise, check_cycle raised with it, and the driver's
catch-all dropped that cycle's change line (model_log_error); one in the change ledger
made read_ledger raise, so stamp failed on EVERY cycle until someone removed the line.
Now the line is skipped like any other junk line and the rows around it survive. A
plain RuntimeError from the parse still surfaces (the catch is RecursionError only).
Paths are tmp; no live file is read.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from ops.loop import lane_model_log as ML

OPUS = "claude-opus-5-5"
SONNET = "claude-sonnet-5-5"
DEEP = "[" * 200000 + "]" * 200000


def _row(ts, model, note="lane-s144-ds"):
    return {"ts": ts, "note": note, "model": model, "rc": 0}


def _write_lines(path: Path, lines) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes("".join(ln + "\n" for ln in lines).encode("ascii"))
    return path


def test_premise_a_too_deep_line_raises_recursion_error():
    with pytest.raises(RecursionError):
        json.loads(DEEP)


def test_usage_rows_skips_a_too_deep_line_and_keeps_its_neighbours(tmp_path):
    a, b = _row("2026-11-01T10:00:00", OPUS), _row("2026-11-01T11:00:00", SONNET)
    usage = _write_lines(tmp_path / "usage.jsonl", [json.dumps(a), DEEP, json.dumps(b)])
    assert ML.usage_rows(usage) == [a, b]


def test_read_ledger_skips_a_too_deep_line_and_keeps_its_neighbours(tmp_path):
    a = {"lane": "ds", "ts": "2026-11-01T11:00:00", "old": OPUS, "new": SONNET}
    b = {"lane": "repo", "ts": "2026-11-02T11:00:00", "old": OPUS, "new": SONNET}
    ledger = _write_lines(tmp_path / "changes.jsonl", [json.dumps(a), DEEP, json.dumps(b)])
    assert ML.read_ledger(ledger) == [a, b]


def test_check_cycle_still_writes_the_change_past_a_too_deep_usage_line(tmp_path):
    prev, cur = _row("2026-11-01T10:00:00", OPUS), _row("2026-11-01T11:00:00", SONNET)
    usage = _write_lines(tmp_path / "usage.jsonl",
                         [json.dumps(prev), DEEP, json.dumps(cur)])
    ledger = tmp_path / "changes.jsonl"
    change = ML.check_cycle(tmp_path, "ds", {}, cur, usage_path=usage, ledger_path=ledger)
    assert change is not None
    assert (change["old"], change["new"], change["prev_ts"]) == (OPUS, SONNET, prev["ts"])
    assert ML.read_ledger(ledger) == [change]


def test_stamp_merges_the_change_lines_past_a_too_deep_ledger_line(tmp_path):
    a = {"lane": "ds", "ts": "2026-11-01T11:00:00", "date": "2026-11-01", "old": OPUS,
         "new": SONNET, "reason": "r"}
    ledger = _write_lines(tmp_path / "changes.jsonl", [DEEP, json.dumps(a)])
    status = tmp_path / "status.json"
    status.write_bytes(b'{"lanes": []}')
    block = ML.stamp(tmp_path, status_path=status, ledger_path=ledger)
    assert block["count"] == 1
    assert block["lines"] == [ML.format_line(a)]
    assert json.loads(status.read_bytes())["model_changes"] == block


def _raise_runtime(*_a, **_k):
    raise RuntimeError("not a parse fault")


def test_a_plain_runtime_error_from_the_usage_parse_still_surfaces(tmp_path, monkeypatch):
    usage = _write_lines(tmp_path / "usage.jsonl", [json.dumps(_row("2026-11-01T10:00:00",
                                                                     OPUS))])
    monkeypatch.setattr(ML.json, "loads", _raise_runtime)
    with pytest.raises(RuntimeError):
        ML.usage_rows(usage)


def test_a_plain_runtime_error_from_the_ledger_parse_still_surfaces(tmp_path, monkeypatch):
    ledger = _write_lines(tmp_path / "changes.jsonl", ['{"lane": "ds"}'])
    monkeypatch.setattr(ML.json, "loads", _raise_runtime)
    with pytest.raises(RuntimeError):
        ML.read_ledger(ledger)
