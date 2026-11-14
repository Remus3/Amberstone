"""ops/loop/lane_model_log.py true-audit (s144 lane 8, cycle s144t441, S144-T-1583..1591).

The model change log runs after every s144 lane cycle (s144_lane_driver.log_model_change
and stamp_status_extras). The driver swallows every exception, so a raise here is not a
crash: it silently drops that cycle's change line (or the status stamp). Each test below
pins one way junk input used to raise or write a wrong line. Paths are tmp."""
from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from ops.loop import lane_model_log as ML

OPUS = "claude-opus-5-5"
SONNET = "claude-sonnet-5-5"


def _row(ts, model, note="lane-s144-ds"):
    return {"ts": ts, "note": note, "model": model, "rc": 0}


def _usage(path: Path, rows) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes("".join(json.dumps(r) + "\n" for r in rows).encode("ascii"))
    return path


def _lines(path: Path) -> list:
    return [json.loads(x) for x in path.read_text(encoding="ascii").splitlines() if x]


# S144-T-1583: a naive timestamp outside the platform's localtime range (Windows:
# before 1970 or year 9999) made datetime.timestamp() raise OSError, so ONE junk usage
# row in the 16 MB tail made every lane's check_cycle raise until it aged out.
@pytest.mark.parametrize("junk_ts", ["1900-01-01T00:00:00", "0001-01-01T00:00:00",
                                     "9999-12-31T23:59:59"])
def test_ts_never_raises_on_an_out_of_range_naive_timestamp(junk_ts):
    assert ML._ts({"ts": junk_ts}) is None or isinstance(ML._ts({"ts": junk_ts}), float)


def test_one_junk_usage_row_does_not_silence_the_change_log(tmp_path):
    usage = _usage(tmp_path / "u.jsonl", [
        _row("1900-01-01T00:00:00", OPUS),
        _row("2026-11-13T10:00:00-06:00", SONNET),
        _row("2026-11-14T10:00:00-06:00", OPUS),
    ])
    ledger = tmp_path / "changes.jsonl"
    got = ML.check_cycle(tmp_path, "ds", {}, _row("2026-11-14T10:00:00-06:00", OPUS),
                         usage_path=usage, ledger_path=ledger)
    assert got is not None and got["old"] == SONNET and got["new"] == OPUS


# S144-T-1584: check_cycle appended a second identical line when asked about the same
# run again (or after --backfill had already written it); backfill dedupes on
# (lane, ts), check_cycle did not.
def test_check_cycle_is_idempotent_per_run(tmp_path):
    usage = _usage(tmp_path / "u.jsonl", [_row("2026-11-13T10:00:00-06:00", SONNET),
                                           _row("2026-11-14T10:00:00-06:00", OPUS)])
    ledger = tmp_path / "changes.jsonl"
    row = _row("2026-11-14T10:00:00-06:00", OPUS)
    assert ML.check_cycle(tmp_path, "ds", {}, row, usage_path=usage, ledger_path=ledger)
    assert ML.check_cycle(tmp_path, "ds", {}, row, usage_path=usage, ledger_path=ledger) is None
    assert len(_lines(ledger)) == 1


def test_check_cycle_after_backfill_writes_no_duplicate(tmp_path):
    usage = _usage(tmp_path / "u.jsonl", [_row("2026-11-13T10:00:00-06:00", SONNET),
                                           _row("2026-11-14T10:00:00-06:00", OPUS)])
    ledger = tmp_path / "changes.jsonl"
    assert len(ML.backfill(usage, ledger)) == 1
    assert ML.check_cycle(tmp_path, "ds", {}, _row("2026-11-14T10:00:00-06:00", OPUS),
                          usage_path=usage, ledger_path=ledger) is None
    assert len(_lines(ledger)) == 1


# S144-T-1585: stamp(last=0) merged the WHOLE ledger (xs[-0:] is xs) and a negative
# last dropped the newest lines instead of keeping any.
@pytest.mark.parametrize("last", [0, -3])
def test_stamp_with_a_non_positive_last_merges_no_lines(tmp_path, last):
    ledger = tmp_path / "changes.jsonl"
    for i in range(5):
        ML.append(ledger, {"ts": f"2026-11-14T10:{i:02d}:00-06:00", "date": "2026-11-14",
                           "lane": "ds", "old": OPUS, "new": SONNET, "reason": f"r{i}"})
    status = tmp_path / "s144-lanes.json"
    status.write_bytes(b'{"task": "s144-lanes"}')
    block = ML.stamp(tmp_path, status_path=status, ledger_path=ledger, last=last)
    assert block["lines"] == [] and block["count"] == 0


# S144-T-1586: one non-UTF-8 byte in the change ledger made read_ledger raise
# UnicodeDecodeError (not an OSError), so --backfill crashed and every status stamp
# failed; the torn line is now dropped like a non-JSON one and the good lines survive.
def test_read_ledger_drops_a_non_utf8_line_and_keeps_the_rest(tmp_path):
    ledger = tmp_path / "changes.jsonl"
    good = json.dumps({"ts": "2026-11-14T10:00:00-06:00", "lane": "ds"}).encode("ascii")
    ledger.write_bytes(good + b"\n" + b'{"lane": "\xff\xfe"}\n' + good + b"\n")
    rows = ML.read_ledger(ledger)
    assert [r["lane"] for r in rows] == ["ds", "ds"]


def test_backfill_survives_a_non_utf8_ledger_line(tmp_path):
    usage = _usage(tmp_path / "u.jsonl", [_row("2026-11-13T10:00:00-06:00", SONNET),
                                           _row("2026-11-14T10:00:00-06:00", OPUS)])
    ledger = tmp_path / "changes.jsonl"
    ledger.write_bytes(b'{"lane": "\xff"}\n')
    assert len(ML.backfill(usage, ledger)) == 1


# S144-T-1587: backfill treated a usage row with no parseable ts as a run: it wrote a
# change line with ts "None" and date "None", and every such row shared that one key.
# check_cycle and previous_row already skip those rows; backfill now does too.
def test_backfill_skips_a_row_without_a_parseable_ts(tmp_path):
    usage = _usage(tmp_path / "u.jsonl", [
        _row("2026-11-13T10:00:00-06:00", OPUS),
        {"note": "lane-s144-ds", "model": SONNET},
        _row("2026-11-14T10:00:00-06:00", OPUS),
        _row("not-a-date", SONNET),
    ])
    ledger = tmp_path / "changes.jsonl"
    assert ML.backfill(usage, ledger) == []
    assert not ledger.exists() or _lines(ledger) == []


# S144-T-1588: a non-dict rec raised AttributeError on (rec or {}).get AFTER the change
# was measured, so the line was lost.
@pytest.mark.parametrize("rec", ["junk", ["x"], 7])
def test_check_cycle_tolerates_a_non_dict_rec(tmp_path, rec):
    usage = _usage(tmp_path / "u.jsonl", [_row("2026-11-13T10:00:00-06:00", SONNET),
                                           _row("2026-11-14T10:00:00-06:00", OPUS)])
    ledger = tmp_path / "changes.jsonl"
    got = ML.check_cycle(tmp_path, "ds", rec, _row("2026-11-14T10:00:00-06:00", OPUS),
                         usage_path=usage, ledger_path=ledger)
    assert got is not None and got["run_id"] is None
    assert len(_lines(ledger)) == 1


# S144-T-1589: a log path the OS cannot even form (an embedded NUL) raised ValueError
# out of start_line_models instead of the documented (None, None).
def test_start_line_models_returns_none_on_an_unformable_path():
    assert ML.start_line_models("lane\x00.log") == (None, None)


# S144-T-1591: builtin open() accepts an int as a file descriptor, so a junk int log
# path (or usage path) read from, then CLOSED, a descriptor the driver owns. Path()
# refuses an int, so neither helper touches the descriptor.
def test_an_int_path_never_closes_a_descriptor_it_does_not_own(tmp_path):
    held = tmp_path / "held.bin"
    held.write_bytes(b"lane start x model=m kit_lane_model= y\n")
    fd = os.open(str(held), os.O_RDONLY | getattr(os, "O_BINARY", 0))
    try:
        assert ML.start_line_models(fd) == (None, None)
        assert ML.usage_rows(fd) == []
        os.fstat(fd)  # still open
    finally:
        try:
            os.close(fd)
        except OSError:
            pass


# S144-T-1590: the change date was ts[:10], which is only the date for the extended ISO
# form; a basic-form ts ("20261108T112916-0600", which fromisoformat accepts) gave a
# garbage date and missed the KNOWN_CHANGES reason.
def test_change_date_comes_from_the_parsed_timestamp(tmp_path):
    usage = _usage(tmp_path / "u.jsonl", [_row("20261107T100000-0600", SONNET),
                                           _row("20261108T112916-0600", OPUS)])
    ledger = tmp_path / "changes.jsonl"
    got = ML.check_cycle(tmp_path, "ds", {}, _row("20261108T112916-0600", OPUS),
                         usage_path=usage, ledger_path=ledger)
    assert got is not None and got["date"] == "2026-11-08"
    assert "RM-1267" in got["reason"]
    (line,) = ML.backfill(usage, tmp_path / "bf.jsonl")
    assert line["date"] == "2026-11-08" and "RM-1267" in line["reason"]
