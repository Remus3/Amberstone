"""S144-P-1273: the directive chain reads only JSON-object history records.

Measured 2026-12-17 at lane/repo HEAD a12c6a4d48 (ops/loop/loop_controller.py).
``read_directive_history`` skipped a line that failed ``json.loads`` but kept
ANY value that parsed - a list, a number, a string, ``null``. The file is
gitignored runtime state that is never cleared, so one such line (a truncated
append that still parses, a hand edit) stays in the 12-record window.
``_format_directive_chain`` then called ``r.get`` on it and raised
AttributeError inside ``build_director_context``; ``director()`` does not catch
it, so every director cycle - and every controller restart, which re-reads the
same file - died on the same line until someone edited the file by hand.

The fix: a parsed line is kept only when it is a JSON object, and ``n`` counts
kept records, so junk lines never displace real ones from the window.
"""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parent.parent
_SRC = _ROOT / "ops" / "loop" / "loop_controller.py"

_JUNK = ["[1, 2]", "7", '"x"', "null", "true", "3.5", "[]"]


def _load():
    name = "loop_controller_uut_s144p1273"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, _SRC)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def lc():
    return _load()


def _rec(cycle):
    return json.dumps({"cycle": cycle, "title": f"unit {cycle}",
                       "sha_after": f"{cycle:08d}", "verdict": "VERDICT: CLEAN",
                       "note": ""})


def _write(ctl, lines):
    (ctl / "directive_history.jsonl").write_bytes(
        ("\n".join(lines) + "\n").encode("ascii"))


@pytest.mark.parametrize("junk", _JUNK)
def test_non_object_line_is_skipped(lc, tmp_path, junk):
    _write(tmp_path, [_rec(1), junk, _rec(2)])
    recs = lc.read_directive_history(12, ctl=tmp_path)
    assert [r["cycle"] for r in recs] == [1, 2]
    assert all(isinstance(r, dict) for r in recs)


@pytest.mark.parametrize("junk", _JUNK)
def test_chain_renders_past_a_non_object_line(lc, tmp_path, junk):
    _write(tmp_path, [_rec(1), junk, _rec(2)])
    chain = lc._format_directive_chain(lc.read_directive_history(12, ctl=tmp_path))
    assert chain.splitlines() == [
        "- cycle 2: unit 2 -> 00000002 [VERDICT: CLEAN]",
        "- cycle 1: unit 1 -> 00000001 [VERDICT: CLEAN]",
    ]


def test_window_counts_kept_records_only(lc, tmp_path):
    """Junk lines between the newest records never push a real record out."""
    lines = []
    for c in range(1, 6):
        lines += [_rec(c), "null", "[0]"]
    _write(tmp_path, lines)
    recs = lc.read_directive_history(3, ctl=tmp_path)
    assert [r["cycle"] for r in recs] == [3, 4, 5]


def test_only_junk_reads_as_no_history(lc, tmp_path):
    _write(tmp_path, _JUNK)
    assert lc.read_directive_history(12, ctl=tmp_path) == []
    assert lc._format_directive_chain([]) == "(none issued yet this run)"


def test_unparseable_and_blank_lines_still_skipped(lc, tmp_path):
    _write(tmp_path, [_rec(1), "", "{not json", "   ", _rec(2)])
    assert [r["cycle"] for r in lc.read_directive_history(12, ctl=tmp_path)] == [1, 2]


def test_real_writer_round_trip_unchanged(lc, tmp_path):
    """Records the controller itself writes are all objects and all kept."""
    for c in (1, 2):
        lc.record_directive_outcome(
            c, "DIRECTIVE: unit", "aaaaaaaa", "bbbbbbbb",
            {"tests_pass": 1, "regressions": False}, "VERDICT: CLEAN", ctl=tmp_path)
    recs = lc.read_directive_history(12, ctl=tmp_path)
    assert [r["cycle"] for r in recs] == [1, 2]
