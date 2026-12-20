"""S144-P-1377 and S144-P-1378: a damaged line in a JSONL log costs that line only.

S144-P-1378: a write the disk cut short leaves half a record and no newline.
The next append went straight after it, so both became one line no reader could
use. Seven writers still did that; they now go through
``core.jsonl_append.append_lines``, which ends the half first.

S144-P-1377: the coach trace writes non-ASCII text as it is, and read it back
with ``str.splitlines()``, which also cuts at U+2028, U+2029 and U+0085. A coach
answer holding one of those was lost, and a trim wrote the cut into the file.

All tests use ``tmp_path``.
"""
from __future__ import annotations

import importlib
import json
from types import SimpleNamespace

import pytest

from core import (
    coach_trace,
    death_recap,
    det_coach_shadow,
    ds_coach_shadow,
    hz_choice_shadow,
    live_benchmark_band_shadow,
    liveclient_cache,
)

base_coach = importlib.import_module("coaches._base_coach")
shared_vision = importlib.import_module("modes.shared_vision")

HALF = b'{"ts": 1.0, "mode": "sr", "text": "ha'
NOW = "2026-01-01T00:00:00+00:00"
BAND = {"metric": "cs_at_10", "band": "above-p75"}


def _recap(path, tag):
    assert death_recap.append_row({"tag": tag}, path)


def _det(path, tag):
    assert det_coach_shadow.log_det_coaching(
        tag, "Ahri", ["Zed"], det={}, native_choices=[], path=path, now_iso=NOW)


def _ds(path, tag):
    assert ds_coach_shadow.log_coach_hints(
        tag, "Ahri", ["Zed"], game_time_s=1.0,
        antitank_builder=lambda *a: {}, scaling_builder=lambda *a: {},
        path=path, now_iso=NOW)


def _hz(path, tag):
    assert hz_choice_shadow.log_precomputed_choices(
        tag, "Annie", "Caitlyn", choices=[], path=path, now_iso=NOW)


def _band(path, tag):
    assert live_benchmark_band_shadow.log_live_bands(
        tag, "Tristana", bands=[BAND], path=path, now_iso=NOW)


def _fusion(path, tag):
    shared_vision._log_fusion_shadow({"tag": tag})


def _tick(path, tag):
    base_coach.BaseCoach._trace_coach_tick(
        SimpleNamespace(_MODE_NAME=tag), "on_state", 1.0, {}, 1.0)


WRITERS = pytest.mark.parametrize(
    "write", [_recap, _det, _ds, _hz, _band, _fusion, _tick],
    ids=lambda fn: fn.__name__.strip("_"))


@pytest.fixture
def log(tmp_path, monkeypatch):
    """One path every writer is pointed at."""
    path = tmp_path / "data" / "coach_tick_trace.jsonl"
    monkeypatch.setattr(base_coach, "_APP_DIR", tmp_path)
    monkeypatch.setenv("RC_FUSION_SHADOW_PATH", str(path))
    monkeypatch.setattr(liveclient_cache, "_snapshot",
                        SimpleNamespace(data={"gameData": {}}, age_s=0.0))
    return path


def _tags(path):
    """The tag of each readable row, None for a line that is not JSON."""
    out = []
    for line in path.read_bytes().split(b"\n")[:-1]:
        try:
            row = json.loads(line)
        except ValueError:
            out.append(None)
            continue
        out.append(row.get("tag") or row.get("mode") or row["cv_reads"]["tag"])
    return out


@WRITERS
def test_the_record_after_the_half_is_read_back(log, write):
    write(log, "one")
    with log.open("ab") as fh:
        fh.write(HALF)
    write(log, "two")
    assert _tags(log) == ["one", None, "two"]
    assert log.read_bytes().split(b"\n")[1] == HALF, "the half stays, on its own line"


@WRITERS
def test_a_record_that_lacks_only_its_newline_is_kept(log, write):
    write(log, "one")
    log.write_bytes(log.read_bytes().rstrip(b"\n"))
    write(log, "two")
    assert _tags(log) == ["one", "two"]


@WRITERS
def test_a_healthy_log_gets_no_blank_line(log, write):
    log.parent.mkdir(parents=True)
    log.touch()
    write(log, "one")
    write(log, "two")
    data = log.read_bytes()
    assert _tags(log) == ["one", "two"]
    assert (data.count(b"\n"), data.count(b"\r")) == (2, 0)


@pytest.mark.parametrize("bad", [b'{"tag": "\xff', b"[" * 200_000],
                         ids=["non-utf8", "too-deep"])
def test_one_bad_line_does_not_hide_the_death_recaps(log, bad):
    _recap(log, "one")
    with log.open("ab") as fh:
        fh.write(bad)
    _recap(log, "two")
    assert [r["tag"] for r in death_recap.read_rows(log)] == ["one", "two"]


@pytest.fixture
def trace(tmp_path, monkeypatch):
    path = tmp_path / "trace.jsonl"
    monkeypatch.setattr(coach_trace, "_TRACE_FILE", path)
    return path


def _say(text):
    coach_trace.append(mode="ARAM", model="synthetic", response=text)


def _said():
    return [r["response"] for r in coach_trace.read_recent()]


CUTS = ("a\u2028b", "a\u2029b", "a\x85b", "a\x0bb\x0cc\x1cd\r\ne")


@pytest.mark.parametrize("text", CUTS, ids=["2028", "2029", "0085", "control"])
def test_a_line_separator_in_a_coach_answer_does_not_cut_the_record(trace, text):
    said = ["one", text, "two"]
    for item in said:
        _say(item)
    assert _said() == said
    coach_trace._trim()
    assert _said() == said
    assert trace.read_bytes().count(b"\n") == len(said)


def test_a_half_surrogate_costs_one_character_not_the_record(trace):
    _say("a\ud800b")
    assert _said() == ["a?b"]


def test_blank_lines_do_not_use_up_the_trim(trace, monkeypatch):
    monkeypatch.setattr(coach_trace, "MAX_LINES", 2)
    for item in ("one", "two", "three"):
        _say(item)
    with trace.open("ab") as fh:
        fh.write(b"\n\n")
    coach_trace._trim()
    assert _said() == ["two", "three"]
    assert trace.read_bytes().count(b"\n") == 2
