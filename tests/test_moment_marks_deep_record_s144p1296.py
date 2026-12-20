"""The moment-marks readers treat a too-deep JSON record as unreadable (S144-P-1296).

core/moment_marks.py parsed the marks jsonl and the per-game pin files in a
try that caught ValueError (or OSError / ValueError) but not RecursionError:

- read_marks: docstring "malformed lines are skipped, never fatal". One line
  nested past the recursion limit raised out of it, and so out of
  attach_for_game, the post-game collector's attach step.
- pins_for_match: docstring "[] on any miss". A too-deep pin file raised
  (the two routes catch Exception, so they degraded, but the contract broke).
- read_marks_strict / pins_for_match_strict: they promise MarksUnreadable for
  "bad JSON", and core/vod_retention.moment_marks_count catches only
  MarksUnreadable to fail safe (KEEP). A too-deep record raised RecursionError
  straight through that guard instead of reading as UNKNOWN.

The fix adds RecursionError, never RuntimeError, to the four caught sets.
Measured on CPython 3.14: json.loads("[" * 200000 + "]" * 200000) raises
RecursionError. A plain RuntimeError (a programming error) still surfaces.
"""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from core import moment_marks as mm
from core import vod_retention

DEEP = "[" * 200000 + "]" * 200000

ROW_A = {"game_id": "7001", "game_time_s": 61.5, "wall_ts": 1000.0}
ROW_B = {"game_id": "7001", "game_time_s": 120.0, "wall_ts": 1060.0}


def _write_lines(p, lines):
    p.write_bytes(("\n".join(lines) + "\n").encode("ascii"))


def test_premise_deep_line_raises_recursion_error():
    with pytest.raises(RecursionError):
        json.loads(DEEP)


# ---- tolerant readers -------------------------------------------------------

def test_read_marks_skips_a_too_deep_line_and_keeps_the_rest(tmp_path):
    p = tmp_path / "moment_marks.jsonl"
    _write_lines(p, [json.dumps(ROW_A), DEEP, json.dumps(ROW_B)])
    got = mm.read_marks(p)
    assert [m["game_time_s"] for m in got] == [61.5, 120.0]


def test_attach_for_game_survives_a_too_deep_line(tmp_path):
    p = tmp_path / "moment_marks.jsonl"
    _write_lines(p, [DEEP, json.dumps(ROW_A)])
    out = tmp_path / "by_game"
    pins = mm.attach_for_game("7001", 600, 1100.0, marks_file=p, out_dir=out)
    assert [pin["game_time_s"] for pin in pins] == [61.5]
    assert (out / "7001.json").is_file()


def test_pins_for_match_reads_a_too_deep_pin_file_as_a_miss(tmp_path):
    (tmp_path / "7001.json").write_bytes(DEEP.encode("ascii"))
    assert mm.pins_for_match("NA1_7001", out_dir=tmp_path) == []


def test_pins_for_match_keeps_a_deep_but_legal_pin_file(tmp_path):
    # Positive control: nesting under the limit is still read.
    doc = {"pins": [{"game_time_s": 61.5, "wall_ts": 1000.0, "x": [[[[1]]]]}]}
    (tmp_path / "7001.json").write_text(json.dumps(doc), encoding="ascii")
    got = mm.pins_for_match("NA1_7001", out_dir=tmp_path)
    assert [pin["game_time_s"] for pin in got] == [61.5]


# ---- strict readers ---------------------------------------------------------

def test_read_marks_strict_names_a_too_deep_line_unreadable(tmp_path):
    p = tmp_path / "moment_marks.jsonl"
    _write_lines(p, [json.dumps(ROW_A), DEEP])
    with pytest.raises(mm.MarksUnreadable, match=r":2: not JSON"):
        mm.read_marks_strict(p)


def test_pins_for_match_strict_names_a_too_deep_pin_file_unreadable(tmp_path):
    (tmp_path / "7001.json").write_bytes(DEEP.encode("ascii"))
    with pytest.raises(mm.MarksUnreadable, match="not JSON"):
        mm.pins_for_match_strict("NA1_7001", out_dir=tmp_path)


def test_vod_retention_mark_count_is_unknown_on_a_too_deep_pin_file(
        tmp_path, monkeypatch):
    # The consumer: a too-deep pin file must read as UNKNOWN (None -> KEEP),
    # not raise RecursionError through the MarksUnreadable guard.
    (tmp_path / "7001.json").write_bytes(DEEP.encode("ascii"))
    monkeypatch.setattr(mm, "attached_dir", lambda: tmp_path)
    assert vod_retention.moment_marks_count("NA1_7001", (900.0, 1200.0)) is None


def test_vod_retention_mark_count_is_unknown_on_a_too_deep_marks_line(
        tmp_path, monkeypatch):
    marks = tmp_path / "moment_marks.jsonl"
    _write_lines(marks, [json.dumps(ROW_A), DEEP])
    monkeypatch.setattr(mm, "attached_dir", lambda: tmp_path / "no_pins")
    monkeypatch.setattr(mm, "marks_path", lambda: marks)
    assert vod_retention.moment_marks_count("NA1_7001", (900.0, 1200.0)) is None


# ---- the fix stays narrow ---------------------------------------------------

def test_a_plain_runtime_error_still_surfaces(tmp_path, monkeypatch):
    p = tmp_path / "moment_marks.jsonl"
    _write_lines(p, [json.dumps(ROW_A)])

    def boom(*_a, **_k):
        raise RuntimeError("programming error")

    # Swap the module's own json binding, never the process-wide json.loads.
    monkeypatch.setattr(mm, "json", SimpleNamespace(loads=boom))
    with pytest.raises(RuntimeError, match="programming error"):
        mm.read_marks(p)
    with pytest.raises(RuntimeError, match="programming error"):
        mm.read_marks_strict(p)
