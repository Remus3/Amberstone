"""S144-P-1320 and S144-P-1321: one too-deep JSON record never ends a gated tool.

``json.loads`` raises RecursionError, not ValueError, on JSON nested deeper
than the parser allows. Seven gated tools caught only ValueError, so one such
record ended the tool in a traceback and the rest of the evidence was lost.

Contract: a too-deep record is treated exactly as the malformed record the tool
already handles, and the readable records around it are still used.
"""
from __future__ import annotations

import io
import json
import urllib.request
from collections import Counter

import pytest

from core import live_item_tape as lit
from tools import (
    gated_frame_readback,
    gated_g241_ocr_native as g241,
    gated_g303_variant_reach as g303,
    gated_g316_shadow_game_id as g316,
    gated_lx01_draft_check as lx01,
    gated_lx05_tape_check as lx05,
    gated_rm869_vision_fields as rm869,
    gated_tft_lt02r as lt02r,
)

TOO_DEEP = "[" * 200_000
MALFORMED = "{not json"
BAD = pytest.mark.parametrize("bad", [MALFORMED, TOO_DEEP], ids=["malformed", "too-deep"])

LONG_SWORD, CAULFIELD = 1036, 3133


def test_the_too_deep_sample_really_raises_recursion_error():
    with pytest.raises(RecursionError):
        json.loads(TOO_DEEP)


@BAD
def test_g316_grades_the_rows_around_a_bad_line(bad, tmp_path, capsys):
    row = json.dumps({"ts": "2026-08-12T20:01:00Z", "game_id": "7000000001",
                      "game_run_id": "7000000001"})
    path = tmp_path / "hz.jsonl"
    path.write_text(f"{row}\n{bad}\n{row}\n", encoding="utf-8", newline="\n")
    assert g316.main(["--since", "2026-08-12T20:00:00Z", "--path", str(path)]) == 0
    out = capsys.readouterr().out
    assert out.startswith("PASS: ")
    assert "real=2 rows=2" in out


@BAD
def test_g303_reads_a_bad_store_as_no_user_builds_and_leaves_it(bad, tmp_path):
    store = tmp_path / "user_builds.json"
    store.write_text(bad, encoding="utf-8")
    _, user, _ = g303._default_sources(str(store))
    assert user("Vayne") == []
    assert [p.name for p in tmp_path.iterdir()] == ["user_builds.json"]
    assert store.read_text(encoding="utf-8") == bad


class _Opener:
    """Stands in for a urllib opener: every open() answers with one body."""

    def __init__(self, body: str) -> None:
        self._body = body.encode("ascii")

    def open(self, *_args, **_kwargs) -> io.BytesIO:
        return io.BytesIO(self._body)


@BAD
def test_g241_reads_a_bad_truth_reply_as_no_reading(bad, monkeypatch):
    monkeypatch.setattr(urllib.request, "build_opener", lambda *_a: _Opener(bad))
    assert g241._default_truth_fetch() is None


@BAD
def test_g241_names_a_bad_relay_reply(bad, monkeypatch):
    # The tool imports its sibling by bare name, so that module is the one patched.
    monkeypatch.setitem(g241.sys.modules, "gated_frame_readback", gated_frame_readback)
    monkeypatch.setattr(g241.sys, "path", list(g241.sys.path))
    monkeypatch.setattr(gated_frame_readback, "_OPENER", _Opener(bad))
    assert g241._default_relay_fetch("synthetic") == (
        None, {"error": "reply is not a JSON envelope"})


@BAD
def test_lx01_keeps_the_tape_rows_around_a_bad_line(bad, tmp_path):
    rows = [json.dumps({"t": t, "phase": p}) for t, p in ((1.0, "ChampSelect"), (2.0, "InProgress"))]
    tape = tmp_path / "tape.jsonl"
    tape.write_text(f"{rows[0]}\n{bad}\n{rows[1]}\n", encoding="utf-8", newline="\n")
    assert lx01.load_tape(tape)["phases"] == [(1.0, "ChampSelect"), (2.0, "InProgress")]


@BAD
def test_lx05_folds_the_rows_around_a_bad_one(bad):
    good = json.dumps({"riot_id": "TapeP1#TST"})
    rows = [(1000, lit.EV_PURCHASED, None, LONG_SWORD, 100, bad),
            (2000, lit.EV_PURCHASED, None, LONG_SWORD, 100, good)]
    assert lx05.fold_rows(rows) == {(None, 100): Counter({LONG_SWORD: 1}),
                                    ("TapeP1#TST", 100): Counter({LONG_SWORD: 1})}


@BAD
def test_lx05_reports_a_combine_it_cannot_read_as_a_bad_recipe(bad, monkeypatch):
    rows = [(1000, lit.EV_COMBINED, None, CAULFIELD, 100, bad)]
    monkeypatch.setattr(lx05, "tape_rows", lambda _conn, _mid: {
        "rows": rows, "source_column": True, "non_tape_item_rows": 0})
    out = lx05.check(None, "NA1_9000000005", lit.load_default_catalog())
    assert out["combine_recipe_bad"] == [CAULFIELD]


@BAD
def test_rm869_reads_a_bad_coaching_file_as_absent(bad, tmp_path):
    path = tmp_path / "aram_coaching_data.json"
    path.write_text(bad, encoding="utf-8")
    assert rm869.snapshot(path, ["vision"]) == {"present": False}


@BAD
def test_lt02r_reads_a_bad_json_file_as_none(bad, tmp_path):
    (tmp_path / "eog_raw.json").write_text(bad, encoding="utf-8")
    assert lt02r.eog_board_units(tmp_path) is None


@BAD
def test_lt02r_keeps_the_frames_around_a_bad_line(bad, tmp_path):
    rows = [json.dumps({"file": f, "kind": "game", "t": t}) for f, t in (("a.png", 1), ("b.png", 2))]
    (tmp_path / "frames.jsonl").write_text(f"{rows[0]}\n{bad}\n{rows[1]}\n", encoding="utf-8", newline="\n")
    assert [f["file"] for f in lt02r.game_frames(tmp_path)] == ["a.png", "b.png"]
