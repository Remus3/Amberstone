"""S144-Q-283 (c): a second substitution in the same statement as a split
one is walked whole too.

S144-Q-283 (a) walks the body of a `$( ... )` that a statement break
splits (_split_bodies), and REACH skips each later piece that starts
inside a body already walked. But such a piece can also open a NEW
substitution after that body's close: `echo $(a; b) $(cd ../rc; git
commit -n)` splits into `echo $(a`, ` b) $(cd ../rc` and ` git commit
-n)`. The second piece starts inside `$(a; b)`, so it returned no body,
the second opener was never scanned, and the commit at RC was placed at
the caller only (a miss at RC); with words glued after the close the
command was never counted at all.

The fix keeps the reading of the piece that opened the split body (its
_substitution_spans generator and the span it stopped at, REACH items 2
and 3) and resumes it in the piece that starts inside that body, so the
later opener is read with the quoting the reading already tracks (a
second opener in single quotes stays data). A split walk (_IN_SPLIT)
now collects a skipped piece's split bodies before it skips the piece's
own words, so the same shape nested inside a split body is read too.

The resume is one more recorded layer (_SPLIT_RESUME, as _SPLIT_SUBS):
_bypass_targets computes the answer before this row first and keeps it
whole as the prefix, appending only targets the split walk with the
resumed reading places that it does not name yet. Without the layer, a
split walk that placed nothing and so kept a fail-closed None (` $(c; d)
r=$(git push --no-verify && )` from the caller) lost that None (measured
by the HEAD-against-new differential).
"""
from __future__ import annotations

import contextvars
import time
from pathlib import Path

import pytest

from tests._timing_budget import best_pair, scaling_ratio
from tools import stop_claim_gate as gate

# Run from <tmp>/caller; ../rc is RC, ../other another repo.
# Counted before, placed at the caller only; now placed at RC too.
PLACED_NOW = [
    ("echo $(a; b) $(cd ../rc; git commit -n)", ["caller"]),
    ("r=$(a; b) s=$(cd ../rc; git commit -n)", ["caller"]),
    ("echo $(a && b) $(cd ../rc && git commit -n)", ["caller"]),
    ("echo $(a\nb) $(cd ../rc\ngit commit -n)", ["caller"]),
    ("echo $(a; b) <(cd ../rc; git commit -n)", ["caller"]),
    ("echo $(a; b) $(c; d) $(cd ../rc; git commit -n)", ["caller"]),
    ("echo $(a; b) x $(cd ../rc; git push --no-verify)", ["caller"]),
    # Glued to the close: a `#` inside a word is no comment, so the
    # resumed reading (not a scan started at the close) reads the opener.
    ("echo $(a; b)#$(cd ../rc; git commit -n)", ["caller"]),
    ("echo $(a; b)x$(cd ../rc; git commit -n)", ["caller"]),
    # Nested inside a split body: the split walk (_IN_SPLIT) skips the
    # piece's own words but still reads its split bodies.
    ("echo $(echo $(a; b) $(cd ../rc; git commit -n))", ["caller"]),
    ("r=$(x; echo $(a; b) $(cd ../rc; git commit -n))", ["caller"]),
    # Two statements, each with the shape: each body is placed where it
    # runs.
    ("echo $(a; b) $(cd ../rc; git commit -n); "
     "echo $(c; d) $(cd ../other; git commit -n)", ["caller", "caller"]),
]
# Never counted before (_has_bypass False); now counted at RC.
COUNTED_NOW = [
    "echo $(a; b) $(cd ../rc; git commit -n) x",
    "r=$(a; b) s=$(cd ../rc; git commit -n) x",
    "echo $(a; b) $(true; git -C ../rc commit -n) x",
]
# Exact answers with the bodies walked.
EXACT = [
    ("echo $(a; b) $(cd ../other; git commit -n)", ["caller", "other"]),
    ("echo $(echo $(a; b) $(cd ../rc; git commit -n)); "
     "echo $(c; d) $(cd ../other; git commit -n)",
     ["caller", "caller", "rc", "other"]),
    # The subshell's cd never moves the statements after its close.
    ("echo $(a; b) $(cd ../rc; git status) && git commit -n", ["caller"]),
    ("echo $(a; b) $(cd ../rc; true); git commit -n", ["caller"]),
    # A comment after the first close hides the second opener, and
    # (S144-Q-284) its git word is placed nowhere (it was ["caller"], an
    # over-count: bash runs no commit here).
    ("echo $(a; b) x # $(cd ../rc; git commit -n)", []),
    ("echo $(a; b) #$(cd ../rc; git commit -n)", []),
    # The second opener in double quotes still runs; the quotes mask its
    # breaks, so it is closed in its piece and the argument reader reads it.
    ('echo $(a; b) "$(cd ../rc; git commit -n)"', ["rc"]),
    # An unclosed second substitution (a bash syntax error) is not walked.
    ("echo $(a; b) $(cd ../rc; git commit -n x", ["caller"]),
]
# Data: the second opener is in single quotes, so nothing runs.
NO_BYPASS = [
    "echo $(a; b) '$(cd ../rc; git commit -n)'",
    "echo \"$(a; b)\" '$(cd ../rc; git commit -n)'",
    "echo $(a; b) \\$(cd ../rc; git commit -n) x",
    "echo $(a; b) $(cd ../rc; git status) x",
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _old(func, *args, **kwargs):
    """FUNC(*ARGS) with the split bodies off: the walk before S144-Q-283."""
    def run():
        gate._SPLIT_SUBS.set(False)
        return func(*args, **kwargs)
    return contextvars.copy_context().run(run)


def _head(func, *args, **kwargs):
    """FUNC(*ARGS) with the resumed reading off: the walk before this row."""
    def run():
        gate._SPLIT_RESUME.set(False)
        return func(*args, **kwargs)
    return contextvars.copy_context().run(run)


# A split walk that placed nothing kept a fail-closed None before this row;
# the resumed body now places the push, and the None stays (the prefix).
KEPT_NONE = [
    (" $(c; d) r=$(git push --no-verify && )", ["caller", None]),
]


@pytest.mark.parametrize(("shape", "before"), PLACED_NOW)
def test_a_later_substitution_after_a_split_one_is_placed(shape, before,
                                                          tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _names(_old(gate._bypass_targets, shape, caller)) == before
    assert _old(gate._bypass_hits_rc, shape, caller, rc_common) is False
    new = _names(gate._bypass_targets(shape, caller))
    assert new[:len(before)] == before
    assert "rc" in new[len(before):]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", COUNTED_NOW)
def test_a_later_substitution_glued_to_outer_words_counts(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _old(gate._has_bypass, shape) is False
    assert gate._has_bypass(shape) is True
    assert gate._has_bypass(shape, late=False) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["rc"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize(("shape", "names"), EXACT)
def test_exact_answers(shape, names, tmp_path):
    caller, _rc = _repos(tmp_path)
    assert _names(gate._bypass_targets(shape, caller)) == names


@pytest.mark.parametrize("shape", NO_BYPASS)
def test_data_and_harmless_bodies_stay_uncounted(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is False
    assert gate._bypass_targets(shape, caller) == []
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", [s for s, _ in PLACED_NOW] + COUNTED_NOW
                         + [s for s, _ in EXACT] + NO_BYPASS)
def test_the_old_answer_is_a_prefix(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    old = _old(gate._bypass_targets, shape, caller)
    new = gate._bypass_targets(shape, caller)
    assert new[:len(old)] == old
    if _old(gate._bypass_hits_rc, shape, caller, rc_common):
        assert gate._bypass_hits_rc(shape, caller, rc_common)
    if _old(gate._has_bypass, shape):
        assert gate._has_bypass(shape)


@pytest.mark.parametrize(("shape", "names"), KEPT_NONE)
def test_a_fail_closed_none_before_this_row_is_kept(shape, names, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _names(_head(gate._bypass_targets, shape, caller)) == names
    assert _names(gate._bypass_targets(shape, caller))[:len(names)] == names
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", [s for s, _ in PLACED_NOW] + COUNTED_NOW
                         + [s for s, _ in EXACT] + NO_BYPASS
                         + [s for s, _ in KEPT_NONE])
@pytest.mark.parametrize("here", ["caller", "rc"])
def test_the_answer_before_this_row_is_a_prefix(shape, here, tmp_path):
    _caller, rc_common = _repos(tmp_path)
    cwd = (tmp_path / here).as_posix()
    head = _head(gate._bypass_targets, shape, cwd)
    assert gate._bypass_targets(shape, cwd)[:len(head)] == head
    if _head(gate._bypass_hits_rc, shape, cwd, rc_common):
        assert gate._bypass_hits_rc(shape, cwd, rc_common)
    if _head(gate._has_bypass, shape):
        assert gate._has_bypass(shape)


def test_recording_mode_resumes_none_and_records_once():
    raw = "echo $(a; b) $(cd ../rc; git commit -n)"
    seen = []

    def run():
        gate._SPLIT_RESUME.set(seen)
        return _bodies(raw)

    assert contextvars.copy_context().run(run) == ["a; b"]
    assert seen == ["resume"]


def _bodies(raw):
    reach = [0, False]
    bodies = []
    for begin, stop in gate._statement_spans(raw):
        bodies.extend(gate._split_bodies(raw, begin, stop, reach))
    return bodies


def test_the_reading_resumes_in_a_piece_inside_a_split_body():
    assert _bodies("echo $(a; b) $(cd ../rc; git commit -n)") == [
        "a; b", "cd ../rc; git commit -n"]
    assert _bodies("echo $(a; b) $(c; d) $(e; f)") == [
        "a; b", "c; d", "e; f"]
    # The resumed reading keeps its quoting: a single-quoted opener after
    # the close is data, a double-quoted one is not.
    assert _bodies("echo $(a; b) '$(c; d)'") == ["a; b"]
    assert _bodies("echo \"$(a; b)\" '$(c; d)'") == []
    # Double quotes mask the breaks: closed in its piece, not a split.
    assert _bodies('echo $(a; b) "$(c; d)"') == ["a; b"]
    # A closed later substitution is the argument reader's, not a split.
    assert _bodies("echo $(a; b) $(c)") == ["a; b"]


@pytest.mark.parametrize("shape", [
    "echo $(echo $(a; b) $(cd ../rc; git commit -n) x) y",
    "r=$(x; echo $(a; b) $(cd ../rc; git commit -n) y) z",
])
def test_the_split_walk_reads_a_skipped_piece_s_bodies(shape, tmp_path):
    """Inside a split body (_IN_SPLIT) a piece that starts inside a deeper
    split body skips its own words, but its later split bodies are still
    walked, in _has_bypass and in placement: glued words make the old walk
    count nothing, so only that body can count it."""
    caller, rc_common = _repos(tmp_path)
    assert _old(gate._has_bypass, shape) is False
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["rc"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


def test_a_long_run_of_split_substitutions_costs_linear(tmp_path):
    """Each piece resumes the reading once: the cost of a run of split
    substitutions is linear in its length. Read as the 900/300 time ratio
    (linear about 3, quadratic about 9; s181 measured 2.4 here) rather than
    a seconds bar, which tracked the machine: 0.93-1.08 s locally, 1.56-1.75 s
    on CI runners against the old 1.5 s bar (best_pair in
    tests/_timing_budget.py)."""
    def run(k):
        shape = "echo " + "$(a; b) " * k + "$(cd ../rc; git commit -n)"
        return lambda: gate._bypass_targets(shape, tmp_path.as_posix())

    assert run(900)()
    t_small, t_big = best_pair(run(300), run(900))
    assert scaling_ratio(t_small, t_big) < 5.0, (t_small, t_big)
