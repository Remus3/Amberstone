"""S144-P-1283: the lane model change log and the lane ledger read a BOM file whole.

ops/loop/lane_model_log.py decoded the kit usage ledger and its own change ledger as
plain UTF-8, and json.loads refuses a str that starts with U+FEFF, so a BOM-prefixed
first line was dropped as junk (the sibling read_jsonl was fixed by S144-P-1282). A lost
first change line also broke check_cycle's (lane, ts) dedupe, so the same change was
written twice. stamp / stamp_daily / read_daily read the lane status file the same way,
and read_daily returned a non-object "daily" value although it promises the block or
None. Paths are tmp; no live file is read.
"""
from __future__ import annotations

import codecs
import json
from pathlib import Path

import pytest

from ops.loop import lane_model_log as ML
from ops.loop import lane_run_ledger as RL

OPUS = "claude-opus-5-5"
SONNET = "claude-sonnet-5-5"
BOM = codecs.BOM_UTF8


def _row(ts, model, note="lane-s144-ds"):
    return {"ts": ts, "note": note, "model": model, "rc": 0}


def _write_jsonl(path: Path, rows, *, bom: bool) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    body = "".join(json.dumps(r) + "\n" for r in rows).encode("ascii")
    path.write_bytes((BOM if bom else b"") + body)
    return path


def test_usage_rows_keeps_the_first_row_of_a_bom_file(tmp_path):
    rows = [_row("2026-11-01T10:00:00", OPUS), _row("2026-11-01T11:00:00", SONNET)]
    usage = _write_jsonl(tmp_path / "usage.jsonl", rows, bom=True)
    assert ML.usage_rows(usage) == rows


def test_read_ledger_keeps_the_first_line_of_a_bom_file(tmp_path):
    recs = [{"lane": "ds", "ts": "2026-11-01T11:00:00", "old": OPUS, "new": SONNET},
            {"lane": "repo", "ts": "2026-11-02T11:00:00", "old": OPUS, "new": SONNET}]
    ledger = _write_jsonl(tmp_path / "changes.jsonl", recs, bom=True)
    assert ML.read_ledger(ledger) == recs


def test_read_ledger_still_drops_a_non_utf8_line(tmp_path):
    ledger = tmp_path / "changes.jsonl"
    good = {"lane": "ds", "ts": "2026-11-01T11:00:00"}
    ledger.write_bytes(BOM + b'{"lane": "\xff"}\n' + json.dumps(good).encode("ascii") + b"\n")
    assert ML.read_ledger(ledger) == [good]


def test_check_cycle_sees_the_previous_run_on_a_bom_first_line(tmp_path):
    prev, cur = _row("2026-11-01T10:00:00", OPUS), _row("2026-11-01T11:00:00", SONNET)
    usage = _write_jsonl(tmp_path / "usage.jsonl", [prev, cur], bom=True)
    ledger = tmp_path / "changes.jsonl"
    change = ML.check_cycle(tmp_path, "ds", {}, cur, usage_path=usage, ledger_path=ledger)
    assert change is not None
    assert (change["old"], change["new"], change["prev_ts"]) == (OPUS, SONNET, prev["ts"])


def test_check_cycle_does_not_rewrite_a_change_held_on_a_bom_first_line(tmp_path):
    prev, cur = _row("2026-11-01T10:00:00", OPUS), _row("2026-11-01T11:00:00", SONNET)
    usage = _write_jsonl(tmp_path / "usage.jsonl", [prev, cur], bom=False)
    held = {"lane": "ds", "ts": cur["ts"], "old": OPUS, "new": SONNET}
    ledger = _write_jsonl(tmp_path / "changes.jsonl", [held], bom=True)
    assert ML.check_cycle(tmp_path, "ds", {}, cur, usage_path=usage,
                          ledger_path=ledger) is None
    assert len(ledger.read_bytes().splitlines()) == 1


def test_backfill_does_not_rewrite_a_change_held_on_a_bom_first_line(tmp_path):
    prev, cur = _row("2026-11-01T10:00:00", OPUS), _row("2026-11-01T11:00:00", SONNET)
    usage = _write_jsonl(tmp_path / "usage.jsonl", [prev, cur], bom=False)
    held = {"lane": "ds", "ts": cur["ts"], "old": OPUS, "new": SONNET}
    ledger = _write_jsonl(tmp_path / "changes.jsonl", [held], bom=True)
    assert ML.backfill(usage, ledger) == []
    assert len(ledger.read_bytes().splitlines()) == 1


def test_stamp_reads_a_bom_status_file_and_writes_it_back_without_one(tmp_path):
    status = tmp_path / "status.json"
    status.write_bytes(BOM + json.dumps({"task": "s144-lanes", "pct": 5}).encode("ascii"))
    ledger = _write_jsonl(tmp_path / "changes.jsonl",
                          [{"lane": "ds", "date": "2026-11-01", "old": OPUS,
                            "new": SONNET, "reason": "r"}], bom=False)
    block = ML.stamp(tmp_path, status_path=status, ledger_path=ledger)
    assert block["count"] == 1
    raw = status.read_bytes()
    assert not raw.startswith(BOM)
    doc = json.loads(raw.decode("ascii"))
    assert doc["pct"] == 5 and doc["model_changes"] == block


def test_read_daily_reads_a_bom_status_file(tmp_path):
    status = tmp_path / "status.json"
    daily = {"day": "2026-11-01", "lane_commits": 3}
    status.write_bytes(BOM + json.dumps({"daily": daily}).encode("ascii"))
    assert RL.read_daily(tmp_path, status_path=status) == daily


@pytest.mark.parametrize("junk", [[1, 2], "text", 7, True, None])
def test_read_daily_returns_none_for_a_non_object_daily_block(tmp_path, junk):
    status = tmp_path / "status.json"
    status.write_bytes(json.dumps({"daily": junk}).encode("ascii"))
    assert RL.read_daily(tmp_path, status_path=status) is None


def test_stamp_daily_reads_a_bom_status_file(tmp_path):
    status = tmp_path / "status.json"
    status.write_bytes(BOM + json.dumps({"task": "s144-lanes", "pct": 5}).encode("ascii"))
    fig = RL.stamp_daily(tmp_path, "2026-11-01", status_path=status)
    raw = status.read_bytes()
    assert not raw.startswith(BOM)
    doc = json.loads(raw.decode("ascii"))
    assert doc["pct"] == 5 and doc["daily"] == fig
