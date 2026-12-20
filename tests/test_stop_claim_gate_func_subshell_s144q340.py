"""S144-Q-340: a bash function whose body is a `( ... )` subshell is read
as a function body, so `f() ( local C='git -C <rc> commit -n'; $C ); f`
counts at RC.

S144-Q-331 read `local` inside a function body and S144-Q-318 read an
assignment glued to a function head, but both knew `{` bodies only
(_FUNC_HEAD, _FUNC_OPEN, _func_frames). A subshell body (`f() ( ... )`,
`function f ( ... )`) opened no frame, so its `local` was never read,
and its head was never stripped, so its head-glued assignment was never
read either: the git command bash runs with the held value was missed (a
MISS, fail open).

Measured with Git Bash 5.2.37 (a `touch` twin of each shape, the full
Git Bash path: a bare `bash` from Windows Python is System32's): bash
runs the held command for every NOW_AT_RC shape below (each head
spelling, a head on its own line, `local` options, leads and appends, a
substitution, a group, a branch or a case arm in the body, a redirected
body and a later function the body calls). It runs nothing for `local`
outside a function (a plain `( ... )` subshell, a statement after a
subshell body, after an arithmetic `f() ((1))` body), for `local -p`,
and for `f() ( C=<git> ); f; $C` (the subshell's assignment is gone once
f returns).

DECISIONS (recorded in the commit):
- A subshell body is read where it is DEFINED, as S144-Q-318 and
  S144-Q-331 read a `{` body: an uncalled body is read as if it ran, and
  its values stay held after it closes (`f() ( C=<git> ); f; $C`
  over-counts, fail closed). Alternative: drop the body's values at its
  close. Rejected for this row: the gate models no scope for a `{` body
  either, and none for a subshell. S144-Q-318 pinned `f() ( C=<git>; );
  f; $C` uncounted only because the head went unread: at the base the
  later-statement twin `f() ( D=1; C=<git> ); f; $C` and `( C=<git> );
  $C` already counted (measured), so that pin moves to OVER_COUNTS here.
  Reverses if: the gate gains a subshell or function-scope model (filed
  as S144-Q-355).
- A call does not replay a subshell body (S144-Q-330 replays `{` bodies
  only): bash keeps nothing a subshell assigns, so `f() ( C=<git> ); C=x;
  f; $C` runs x. Reverses if: a measurement shows a subshell body's
  assignment surviving its call.
- The body closes at the first statement whose parentheses leave a `)`
  unmatched (_paren_balance: quotes and escapes skipped; a `(` a
  statement leaves open, a substitution's included, opens a frame a
  later `)` closes, so `x=$(a; b)` in the body keeps it open). A walk
  that never reads such a later `)` holds the body open (fail closed); a
  case arm's `)` is past its head (_keyword_assign_rest) and closes
  nothing. Reverses if: a measured shape closes the body early and
  misses a later `local` of it.
- Not read (filed, not this root): a plain `(` opener behind a function
  head (`f(){ ( local C=<git>; $C ); }; f` and `f() ( ( local C=<git>;
  $C ) ); f`, bash runs both: S144-Q-354, since read by its own mode,
  _FUNC_PAREN; its pins live in
  tests/test_stop_claim_gate_func_paren_s144q354.py). A command glued
  to a subshell head (`C=<git>; f() ( $C ); f`) was filed here too; it
  counts since S144-Q-341 (_FUNC_HEAD_CMD, 962085d7d6).

The fix is a mode (_FUNC_SUBSHELL): True reads it, False never (the walk
before this row); it is the outermost layer of both readers, so it needs
no recording run. A recorded value can REPLACE the one the walk held
(`C=<git>; f() ( C=true ); f; $C`, which bash runs), so a top-level
_has_bypass of a command _func_subshell_hint names is the walk without
the reading OR the walk with it, and _bypass_targets keeps the answer
without it as its prefix.
"""
from __future__ import annotations

import functools
from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

_GIT = "'git -C ../rc commit -n'"

# Run from <tmp>/caller; ../rc is RC, ../other another repo.
NOW_AT_RC = [
    # The filed shape (q431 FILINGS) and every head spelling.
    f"f() ( local C={_GIT}; $C ); f",
    f"f()( local C={_GIT}; $C ); f",
    f"f() (local C={_GIT}; $C); f",
    f"f ( ) ( local C={_GIT}; $C ); f",
    f"function f ( local C={_GIT}; $C ); f",
    f"function f() ( local C={_GIT}; $C ); f",
    f"function f () ( local C={_GIT}; $C ); f",
    f"function f() (local C={_GIT}; $C); f",
    # A later statement of the body, and a head on its own line.
    f"f() ( D=1; local C={_GIT}; $C ); f",
    f"f()\n(\n local C={_GIT}\n $C\n)\nf",
    f"function f\n( local C={_GIT}; $C ); f",
    f"f() ( local C={_GIT}\n$C\n)\nf",
    # Options, leads, a trailing operand and an append.
    f"f() ( local -x C={_GIT}; $C ); f",
    f"f() ( local C={_GIT} -x; $C ); f",
    f"f() ( builtin local C={_GIT}; $C ); f",
    "f() ( local C='git -C ../rc'; local C+=' commit -n'; $C ); f",
    # S144-Q-318's head-glued assignment in a subshell body.
    f"f() ( C={_GIT}; $C ); f",
    f"function f ( C={_GIT}; $C ); f",
    # A substitution, a group, a branch or a case arm in the body.
    f"f() ( x=$(echo a; echo b); local C={_GIT}; $C ); f",
    f"f() ( {{ local C={_GIT}; }}; $C ); f",
    f"f() ( if true; then local C={_GIT}; fi; $C ); f",
    f"f() ( case a in a) local C={_GIT};; esac; $C ); f",
    # Heads behind a keyword, inside a `{` body or inside a subshell body.
    f"if true; then f() ( local C={_GIT}; $C ); fi; f",
    f"time f() ( local C={_GIT}; $C ); f",
    f"f(){{ g() ( local C={_GIT}; $C ); g; }}; f",
    f"f() ( g() ( local C={_GIT}; $C ); g ); f",
    # A redirected body, and dynamic scope.
    f"f() ( local C={_GIT}; $C ) >/dev/null; f",
    f"f() ( local C={_GIT}; g ); g(){{ D=1; $C; }}; f",
]
NO_BYPASS = [
    # Outside a function bash refuses `local` and sets nothing.
    f"( local C={_GIT}; $C )",
    f"f(){{ :; }}; ( local C={_GIT}; $C )",
    f"f() ( :; ); ( local C={_GIT}; $C )",
    f"f() ( :; ); local C={_GIT}; $C",
    f"f() ( D=1 ); local C={_GIT}; $C",
    f"f() ( D=$(echo x) ); local C={_GIT}; $C",
    f"f() ( echo ')' ); local C={_GIT}; $C",
    f"f() ( :; ) && local C={_GIT}; $C",
    # An arithmetic body is no subshell.
    f"f() ((1)); local C={_GIT}; $C",
    # Print mode; a nested subshell's local is gone at its close.
    f"f() ( local -p C={_GIT}; $C ); f",
    f"f() ( ( local C={_GIT} ); $C ); f",
    # A held value that is no bypass, or handed to another command.
    "f() ( local C='git -C ../rc commit -m x'; $C ); f",
    f"f() ( local C={_GIT}; echo $C ); f",
]
OTHER_ONLY = [
    "f() ( local C='git -C ../other commit -n'; $C ); f",
    "function f ( F=-n; git -C ../other commit $F ); f",
]
# Answers that must not move: the `{` twins, a body statement the walk
# already read, and the OR's positive controls (the old reading keeps the
# outer value, which bash runs once f returns; the new one replaces it
# with `true`, and the old count is kept).
UNCHANGED = [
    (f"f(){{ local C={_GIT}; $C; }}; f", ["rc"]),
    (f"f(){{ C={_GIT}; }}; f; $C", ["rc"]),
    (f"f() ( D=1; C={_GIT}; $C ); f", ["rc"]),
    (f"C={_GIT}; f() ( C=true ); f; $C", ["rc"]),
    (f"C={_GIT}; f() ( local C=true; ); f; $C", ["rc"]),
    (f"declare C={_GIT}; f() ( local C=true ); f; $C", ["rc"]),
    (f"C={_GIT}; f() ( D=1; local C=true ); f; $C", ["rc"]),
    # Only this row's OR keeps it (test_only_this_rows_or_keeps_it).
    (f"f(){{ C={_GIT}; }}; f; g() ( C=true ); g; $C", ["rc"]),
]
# Over-counts recorded as decisions (fail closed; see the docstring).
OVER_COUNTS = [
    f"f() ( C={_GIT} ); f; $C",
    # S144-Q-318 pinned this one uncounted (its NO_BYPASS); the walk
    # already counted the later-statement twin below and `( C=<git> );
    # $C`, so the glued statement now reads as they do.
    f"f() ( C={_GIT}; ); f; $C",
    f"f() ( D=1; C={_GIT} ); f; $C",
    f"f() ( local C={_GIT} ); f; $C",
    f"f() ( local C={_GIT}; $C ); :",
]
# Filed, not this root: closed by S144-Q-354's own mode (_FUNC_PAREN),
# so each counts with it and is a miss without it.
CLOSED_BY_Q354 = [
    f"f(){{ ( local C={_GIT}; $C ); }}; f",
    f"f() ( ( local C={_GIT}; $C ) ); f",
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _old(func, *args, **kwargs):
    """FUNC(*ARGS) with the subshell-body reading off: the walk before
    this row (the gate's memo lives for one top-level call, so the mode
    reaches the whole walk). S144-Q-357 (a)'s later call reading
    (_FUNC_CALL_SUB) is off too: it walks a called subshell body's text,
    so it counts `f() ( C=<git>; $C ); f` on its own, and the walk before
    this row had neither."""
    tokens = (gate._FUNC_SUBSHELL.set(False), gate._FUNC_CALL_SUB.set(False))
    try:
        return func(*args, **kwargs)
    finally:
        gate._FUNC_CALL_SUB.reset(tokens[1])
        gate._FUNC_SUBSHELL.reset(tokens[0])


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_a_subshell_body_counts_at_rc(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert "rc" in _names(gate._bypass_targets(shape, caller))
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_each_new_count_was_a_miss_before_this_row(shape, tmp_path):
    """The reading is what counts them: with it off, none counts."""
    caller, rc_common = _repos(tmp_path)
    assert _old(gate._has_bypass, shape) is False
    assert _old(gate._bypass_targets, shape, caller) == []
    assert _old(gate._bypass_hits_rc, shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_the_old_answer_is_a_prefix(shape, tmp_path):
    caller, _ = _repos(tmp_path)
    old = _old(gate._bypass_targets, shape, caller)
    new = gate._bypass_targets(shape, caller)
    assert new[:len(old)] == old
    assert None not in new


@pytest.mark.parametrize("shape", NO_BYPASS)
def test_no_bypass(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is False
    assert gate._bypass_targets(shape, caller) == []
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", OTHER_ONLY)
def test_placed_only_in_the_other_repo(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["other"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize(("shape", "names"), UNCHANGED)
def test_unchanged_answers(shape, names, tmp_path):
    caller, _ = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert _old(gate._has_bypass, shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == names
    assert _names(_old(gate._bypass_targets, shape, caller)) == names


@pytest.mark.parametrize("shape", OVER_COUNTS)
def test_recorded_over_counts(shape, tmp_path):
    """Decisions, not defects: each counts at RC (fail closed)."""
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", CLOSED_BY_Q354)
def test_the_filed_misses_are_closed_by_their_own_mode(shape):
    """S144-Q-354 closed them; this row's reading alone does not.

    S144-Q-441: S144-Q-383 (a later row, _FUNC_CALL_LOCAL) reads a
    called body's text in local scope, so a call of the `{` body
    `f(){ ( local C=<git>; $C ); }; f` counts by that route too, with
    _FUNC_PAREN off. That route is held off across BOTH answers (as the
    S144-Q-354 and S144-Q-373 _old helpers do), so the one mode that
    differs between them is _FUNC_PAREN.
    """
    later = gate._FUNC_CALL_LOCAL.set(False)
    try:
        assert gate._has_bypass(shape) is True
        token = gate._FUNC_PAREN.set(False)
        try:
            assert gate._has_bypass(shape) is False
        finally:
            gate._FUNC_PAREN.reset(token)
    finally:
        gate._FUNC_CALL_LOCAL.reset(later)


@pytest.mark.parametrize("on", [True, False])
def test_the_ors_keep_a_count_the_new_reading_drops(on):
    """Inside S144-Q-331's OR (no OR left around the `local` reading),
    the reading drops the count and the walk without it keeps it: the
    ORs (S144-Q-331's and this row's), not the reading, keep it. A
    replacement goes through S144-Q-318's or S144-Q-331's reading, so
    their own ORs already keep it; this row's OR keeps the prefix by
    construction (see _bypass_targets)."""
    shape = f"C={_GIT}; f() ( D=1; local C=true ); f; $C"
    tokens = (gate._FUNC_SUBSHELL.set(on), gate._LOCAL_ASSIGN.set(True))
    try:
        found = gate._memo_scope(gate._has_bypass_local_walk, shape, True,
                                 True, True)
    finally:
        gate._LOCAL_ASSIGN.reset(tokens[1])
        gate._FUNC_SUBSHELL.reset(tokens[0])
    assert found is (not on)
    assert gate._has_bypass(shape) is True
    walk = functools.partial(gate._has_bypass_func_sub_walk, extra=True,
                             expand=True, late=True)
    assert gate._memo_scope(walk, shape) is True


def test_only_this_rows_or_keeps_it(tmp_path):
    """Every inner OR's mode-off run reads neither head-glued statement
    (C unset), the walk with them on reads both (C=true last): only the
    walk with this row's reading off keeps `f`'s value, which bash runs
    (measured)."""
    shape = f"f(){{ C={_GIT}; }}; f; g() ( C=true ); g; $C"
    walk = functools.partial(gate._has_bypass_func_sub_walk, extra=True,
                             expand=True, late=True)
    assert gate._memo_scope(walk, shape) is False
    assert gate._has_bypass(shape) is True
    caller, _ = _repos(tmp_path)
    assert _names(gate._bypass_targets(shape, caller)) == ["rc"]


@pytest.mark.parametrize(("statements", "inside"), [
    # One verdict per statement, in order.
    (["f() ( D=1", " local C=x", " $C )", " f"],
     [True, True, True, False]),
    # A closing `)` statement is read inside: the verdict comes first.
    (["f()", "(", " local C=x", ")", "f"],
     [False, True, True, True, False]),
    (["function f", "", "( local C=x", " $C )", " f"],
     [False, False, True, True, False]),
    (["f() ( { local C=x", " } )", " local D=y"], [True, True, False]),
    (["f() ( x=$(a", " b)", " local C=x", " $C )", " local D=y"],
     [True, True, True, True, False]),
    (["f() ( ( local C=x", " )", " $C )", " local D=y"],
     [True, True, True, False]),
    (["f() ( echo ')'", " )", " local C=x"], [True, True, False]),
    # A case arm's `)` is past its head and closes nothing.
    (["f() ( case a in a) local C=x", " esac", " local D=y )",
      " local E=z"], [True, True, True, False]),
    # A plain subshell, an arithmetic body and a reserved name open none.
    (["( local C=x", " $C )"], [False, False]),
    (["f() ((1))", " local C=x"], [False, False]),
    (["if() ( local C=x", " )"], [False, False]),
    # A `{` body's frames are unchanged.
    (["f(){ ( local C=x", " ) ", " }", " local D=y"],
     [True, True, False, False]),
])
def test_func_frames_tracks_the_subshell_body(statements, inside):
    frames = []
    assert [gate._func_frames(frames, text) for text in statements] == inside


@pytest.mark.parametrize("statements", [
    ["f() ( D=1", " local C=x", " $C )", " f"],
    ["f()", "(", " local C=x", ")", "f"],
])
def test_func_frames_reads_no_subshell_body_with_the_mode_off(statements):
    frames = []
    token = gate._FUNC_SUBSHELL.set(False)
    try:
        assert not any(gate._func_frames(frames, text)
                       for text in statements)
    finally:
        gate._FUNC_SUBSHELL.reset(token)


@pytest.mark.parametrize(("text", "balance"), [
    ("a )", (0, 1)),
    ("( a", (1, 0)),
    ("x=$(a)", (0, 0)),
    ("x=$(a", (1, 0)),
    ("echo ')' \\)", (0, 0)),
    ("diff <(a) >(b) )", (0, 1)),
    ("$((1 + (2))) )", (0, 1)),
])
def test_paren_balance(text, balance):
    assert gate._paren_balance(text) == balance


@pytest.mark.parametrize(("statement", "rest"), [
    ("f() ( C=x", "C=x"),
    ("f()(C=x", "C=x"),
    ("function f ( C=x", "C=x"),
    ("function f ( ) ( C=x", "C=x"),
    ("f() ((C=1", None),
    ("if() ( C=x", None),
])
def test_func_assign_rest_strips_a_subshell_head(statement, rest):
    assert gate._func_assign_rest(statement) == rest
    token = gate._FUNC_SUBSHELL.set(False)
    try:
        assert gate._func_assign_rest(statement) is None
    finally:
        gate._FUNC_SUBSHELL.reset(token)


@pytest.mark.parametrize("text", [
    "f() ( local C=x; $C ); f",
    "f()\n(\n C=x\n)",
    "function f ( C=x; )",
])
def test_the_hint_names_each_form(text):
    assert gate._func_subshell_hint(text)


@pytest.mark.parametrize("text", [
    "f(){ local C=x; $C; }; f",
    "( C=x; $C )",
    "f() ( :; ); f",
    "f() ((C=1))",
])
def test_the_hint_skips_other_forms(text):
    assert not gate._func_subshell_hint(text)


def test_the_memo_key_carries_the_mode():
    """A run with the reading off must not reuse an entry a run with it on
    made (one top-level call walks both).

    S144-Q-441: S144-Q-383's called-body reading (_FUNC_CALL_LOCAL)
    counts this shape on its own, so with it on the `off` run is True
    whatever the key holds. It is held off across BOTH runs, so the one
    mode that differs between them is _FUNC_SUBSHELL and the pair still
    proves that mode is in the memo key.
    """
    shape = f"f() ( local C={_GIT}; $C ); f"

    def both():
        on = gate._has_bypass(shape, depth=1)
        token = gate._FUNC_SUBSHELL.set(False)
        try:
            off = gate._has_bypass(shape, depth=1)
        finally:
            gate._FUNC_SUBSHELL.reset(token)
        return on, off

    later = gate._FUNC_CALL_LOCAL.set(False)
    try:
        assert gate._memo_scope(both) == (True, False)
    finally:
        gate._FUNC_CALL_LOCAL.reset(later)
