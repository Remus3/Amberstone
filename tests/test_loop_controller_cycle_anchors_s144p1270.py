"""S144-P-1270: a cycle with no commit id keeps the loop controller's anchors.

Measured 2026-12-17 at lane/repo HEAD a05f53e7a4 (ops/loop/loop_controller.py,
main's C2..C4 block). ``cycle_sha`` returns "" only when HEAD cannot be read
AND the executor reported no usable id (a git outage: ``git()`` degrades a
timeout or failure to ""). The block then ran as if "" were a commit:

- ``auditor(prev_sha, "")`` returned "VERDICT: CLEAN (no new commit this
  cycle)" - a claim nobody measured;
- that CLEAN verdict advanced ``last_clean_sha`` to "", which threw away an
  open R61 REGRESS window: the fix cycle after the outage was audited from the
  2-commit floor alone, without the commits it repairs;
- ``prev_sha`` became "", so the next cycle, with HEAD readable again and
  nothing committed, read as progress: the same-sha streak reset and the
  auditor scored already-audited commits again;
- the streak itself reset on the "" cycle (``"" != prev_sha``).

The fix: ``next_streak`` and ``settle_cycle`` leave the streak and both
anchors where they were when the cycle has no commit id, and the auditor says
the cycle was not audited instead of "no new commit".
"""
from __future__ import annotations

import importlib.util
import re
import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parent.parent
_SRC = _ROOT / "ops" / "loop" / "loop_controller.py"
_A = "a" * 40
_B = "b" * 40
_C = "c" * 40


def _load():
    name = "loop_controller_uut_s144p1270"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, _SRC)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def controller():
    return _load()


# ---- next_streak -------------------------------------------------------

def test_streak_counts_a_repeated_sha(controller):
    assert controller.next_streak(0, _A, _A) == 1
    assert controller.next_streak(1, _A, _A) == 2


def test_streak_resets_on_a_new_commit(controller):
    assert controller.next_streak(1, _A, _B) == 0


@pytest.mark.parametrize("streak", [0, 1, 5])
def test_streak_holds_when_the_cycle_has_no_commit_id(controller, streak):
    # Pre-fix: "" != prev_sha reset the streak, so an outage read as progress.
    assert controller.next_streak(streak, _A, "") == streak


def test_streak_from_an_unknown_start_is_not_a_repeat(controller):
    # head() failed at loop start, so prev_sha is "": a real sha is not a repeat.
    assert controller.next_streak(0, "", _A) == 0


# ---- settle_cycle -------------------------------------------------------

def test_clean_cycle_advances_both_anchors(controller):
    assert controller.settle_cycle(_A, _C, _B, regress=False) == (_B, _B)


def test_regress_cycle_keeps_the_clean_anchor(controller):
    # R61: a REGRESS keeps the window open back to the last known-good sha.
    assert controller.settle_cycle(_A, _C, _B, regress=True) == (_B, _C)


@pytest.mark.parametrize("regress", [False, True])
def test_no_commit_id_keeps_both_anchors(controller, regress):
    # Pre-fix: prev became "" and a CLEAN verdict set the clean anchor to "",
    # dropping an open REGRESS window.
    assert controller.settle_cycle(_A, _C, "", regress=regress) == (_A, _C)


def test_settle_returns_strings_only(controller):
    prev, clean = controller.settle_cycle("", "", "", regress=False)
    assert (prev, clean) == ("", "")


# ---- auditor ------------------------------------------------------------

def test_auditor_says_an_id_less_cycle_was_not_audited(controller, monkeypatch):
    def boom(*_a, **_k):
        raise AssertionError("no git / adjudicator call for an id-less cycle")

    monkeypatch.setattr(controller, "git", boom)
    monkeypatch.setattr(controller, "adjudicate", boom)
    verdict = controller.auditor(_A, "", _C)
    first, _, rest = verdict.partition("\n")
    assert first == "VERDICT: CLEAN"
    assert "not audited" in rest
    assert "no new commit" not in rest


def test_auditor_same_sha_still_reads_no_new_commit(controller, monkeypatch):
    def boom(*_a, **_k):
        raise AssertionError("no git / adjudicator call for a same-sha cycle")

    monkeypatch.setattr(controller, "git", boom)
    monkeypatch.setattr(controller, "adjudicate", boom)
    assert controller.auditor(_A, _A, _C) == "VERDICT: CLEAN\n(no new commit this cycle)"


# ---- main wires the helpers ---------------------------------------------

def _main_src() -> str:
    text = _SRC.read_text(encoding="utf-8")
    start = text.index("\ndef main(")
    end = text.find("\ndef ", start + 1)
    return text[start:] if end == -1 else text[start:end]


def test_main_routes_the_streak_through_next_streak():
    src = _main_src()
    assert "same_sha_streak = next_streak(same_sha_streak, prev_sha, new_sha)" in src
    assert not re.search(r"same_sha_streak\s*=\s*same_sha_streak\s*\+\s*1", src)


def test_main_routes_the_anchors_through_settle_cycle():
    src = _main_src()
    assert "prev_sha, last_clean_sha = settle_cycle(" in src
    assert not re.search(r"^\s*last_clean_sha\s*=\s*new_sha\b", src, re.M)
    assert not re.search(r"^\s*prev_sha\s*=\s*new_sha\b", src, re.M)


def test_main_records_the_outcome_before_settling_the_anchors():
    # The chain row must carry this cycle's sha_before, so settle_cycle runs
    # after record_directive_outcome reads prev_sha.
    src = _main_src()
    assert src.index("record_directive_outcome(cycle, body, prev_sha, new_sha") < src.index(
        "prev_sha, last_clean_sha = settle_cycle(")
