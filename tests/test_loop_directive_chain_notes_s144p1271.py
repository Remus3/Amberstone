"""S144-P-1271: the directive chain keeps the controller's audit qualifier.

Measured 2026-12-17 at lane/repo HEAD 653aa84783 (ops/loop/loop_controller.py).
``record_directive_outcome`` stores only the FIRST line of the cycle's
verdict. The controller writes four verdicts of its own - no commit id
(S144-P-1270), no new commit, auditor adjudicator error, fixed-directive mode -
each "VERDICT: CLEAN" plus a parenthesised second line saying the cycle was
NOT audited. The chain kept "VERDICT: CLEAN" and dropped the qualifier, so
``_format_directive_chain`` showed the director an unaudited cycle exactly as
it shows a clean audit. An id-less cycle also rendered as "->  [VERDICT: CLEAN]"
with a blank where the sha goes.

The fix: the record carries the controller's qualifier as ``note`` (a single
parenthesised second line; an adjudicator's free-text reason is not one), and
the chain line renders the note inside the brackets and "(no commit id)" for an
empty sha. Records written before the fix (no ``note`` key) render unchanged.
"""
from __future__ import annotations

import importlib.util
import re
import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parent.parent
_SRC = _ROOT / "ops" / "loop" / "loop_controller.py"

_NO_ID = "(no commit id this cycle - HEAD unreadable, none reported; not audited)"
_NO_NEW = "(no new commit this cycle)"
_ADJ_ERR = ("(auditor adjudicator error - could not audit this cycle; "
            "treated as non-regress)")
_FIXED = "(fixed-directive mode: auditor disabled)"


def _load():
    name = "loop_controller_uut_s144p1271"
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


def _record(lc, ctl, verdict, *, cycle=1, before="aaaaaaaa", after="bbbbbbbb"):
    return lc.record_directive_outcome(
        cycle, "THEME: lift\nSCOPE: unit", before, after,
        {"tests_pass": 1, "regressions": False}, verdict, ctl=ctl)


@pytest.mark.parametrize("note", [_NO_ID, _NO_NEW, _ADJ_ERR, _FIXED])
def test_record_keeps_the_controller_qualifier(lc, tmp_path, note):
    rec = _record(lc, tmp_path, f"VERDICT: CLEAN\n{note}")
    assert rec["verdict"] == "VERDICT: CLEAN"
    assert rec["note"] == note
    assert lc.read_directive_history(5, ctl=tmp_path)[-1]["note"] == note


def test_auditor_own_verdicts_reach_the_record(lc, tmp_path):
    """The two auditor() branches that need no adjudicator, end to end."""
    sha = "a" * 40
    rec = _record(lc, tmp_path, lc.auditor(sha, ""), after="")
    assert rec["note"] == _NO_ID
    rec = _record(lc, tmp_path, lc.auditor(sha, sha), cycle=2)
    assert rec["note"] == _NO_NEW


@pytest.mark.parametrize("verdict", [
    "VERDICT: CLEAN",
    "VERDICT: CLEAN\nThe diff only touches docs; nothing regressed.",
    "VERDICT: REGRESS\n(the fix reverts item 4)\nand breaks two tests",
    "VERDICT: REGRESS\nClaude self-reported it could NOT reach green this cycle.",
    "",
    "VERDICT: CLEAN\n()",
])
def test_an_adjudicator_reason_is_not_a_note(lc, tmp_path, verdict):
    """Only a lone parenthesised second line is the controller's qualifier."""
    assert _record(lc, tmp_path, verdict)["note"] == ""


def test_note_is_capped(lc, tmp_path):
    long = "(" + "x" * 400 + ")"
    note = _record(lc, tmp_path, f"VERDICT: CLEAN\n{long}")["note"]
    assert note
    assert len(note) <= 160


def test_chain_renders_the_note_and_an_empty_sha(lc, tmp_path):
    _record(lc, tmp_path, f"VERDICT: CLEAN\n{_NO_ID}", cycle=7, after="")
    _record(lc, tmp_path, "VERDICT: CLEAN\nreason text", cycle=8,
            after="cccccccc")
    out = lc._format_directive_chain(lc.read_directive_history(5, ctl=tmp_path))
    lines = out.splitlines()
    assert lines[0] == "- cycle 8: lift - unit -> cccccccc [VERDICT: CLEAN]"
    assert lines[1] == (f"- cycle 7: lift - unit -> (no commit id) "
                        f"[VERDICT: CLEAN {_NO_ID}]")


def test_a_pre_fix_record_renders_unchanged(lc):
    rec = {"cycle": 3, "title": "t", "sha_after": "bbbbbbbb",
           "verdict": "VERDICT: CLEAN"}
    assert lc._format_directive_chain([rec]) == (
        "- cycle 3: t -> bbbbbbbb [VERDICT: CLEAN]")


def test_a_non_string_note_is_ignored(lc):
    """directive_history.jsonl is runtime state a hand edit can bend."""
    rec = {"cycle": 3, "title": "t", "sha_after": "bbbbbbbb",
           "verdict": "VERDICT: CLEAN", "note": ["x"]}
    assert lc._format_directive_chain([rec]) == (
        "- cycle 3: t -> bbbbbbbb [VERDICT: CLEAN]")


def test_every_controller_clean_literal_yields_a_note(lc, tmp_path):
    """Class guard: each CLEAN-plus-parenthesised-line literal the controller writes."""
    src = _SRC.read_text(encoding="utf-8")
    found = re.findall(r'"VERDICT: CLEAN\\n(\([^"]*\))"', src)
    assert len(found) >= 4, found
    for note in found:
        assert _record(lc, tmp_path, f"VERDICT: CLEAN\n{note}")["note"] == note
