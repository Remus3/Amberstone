"""S144-Q-341: a held command glued to a bash function head is read as a
command, so `C='git -C <rc> commit -n'; g(){ $C; }; g` counts at RC.

The walk reads each statement's words with the walk's variables
(S144-Q-157), and reads a held command behind keyword and brace heads
(`then $C`, `{ $C`: _keyword_readings, _bare). A function body's first
statement keeps its head glued to it (`g(){ $C`), and the head is no
keyword, so the held command was read with `g(){` as its first word and
never counted: the git command bash runs when g is called was missed (a
MISS, fail open). `g(){ D=1; $C; }; g` already counted, because there
`$C` is its own statement.

Measured with Git Bash 5.2.37 (a `touch RAN` twin of each shape, the full
Git Bash path: a bare `bash` from Windows Python is System32's): bash
runs the held command for every NOW_AT_RC shape below (each head
spelling, a subshell body, a trailing operand, a group, `!`, a prefix
assignment, a redirection, nohup / command leads, a head behind `if
...; then` or `time`, a nested head, a head on its own line, a `( ... )`
lead, a redirected body and a body in a substitution). It runs
nothing for `echo $C`, `command -v $C`, an uncalled body, a body called
after the value changed (`g(){ $C; }; C=true; g`), `g(){ then $C; }` (a
syntax error) and `then(){ $C; }` (no valid head).

DECISIONS (recorded in the commit):
- The text past a function head is read where the body is DEFINED, with
  the walk's values there, as S144-Q-318 reads a head-glued assignment:
  an uncalled body is read as if it ran, and a later change of the
  value is not seen (`C=<git>; g(){ $C; }; C=true; g` over-counts, fail
  closed). Reverses if: the gate reads a body ONLY at its call (the
  call-time half, S144-Q-342, is one more reading: `g(){ $C; }; C=<git>;
  g` counts since then, pinned in
  tests/test_stop_claim_gate_func_call_body_s144q342.py; it reads many
  shapes below at the call too, so _old turns both readings off).
- The heads stripped are _func_assign_rest's (function heads and bash
  keyword heads in any order), now also before a `$` word
  (_func_head_rest), so `g(){ then $C; }` (a bash syntax error) is
  counted: an over-count, fail closed, as S144-Q-314 keeps a stray `x)
  then $C`. Reverses if: a measured shape the strip reads wrongly runs a
  different command than the one counted.
- A subshell body's head (`g() ( $C )`) is stripped as S144-Q-340 strips
  it (under _FUNC_SUBSHELL).

The fix is a mode (_FUNC_HEAD_CMD): True reads it, False never (the walk
before this row). In _has_bypass it only adds a held reading inside the
walk's own OR, so the walk with it counts every command the walk without
it counts and needs no OR layer. In _bypass_targets a newly flagged
statement is placed where it stands, so the OUTERMOST layer keeps the
answer without the reading as its prefix and appends only the targets it
does not name yet.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

_GIT = "'git -C ../rc commit -n'"
_C = f"C={_GIT}; "

# Run from <tmp>/caller; ../rc is RC, ../other another repo.
NOW_AT_RC = [
    # The filed shapes (q427 FILINGS) and every head spelling.
    _C + "g(){ $C; }; g",
    _C + "function g { $C; }; g",
    _C + "function g() { $C; }; g",
    _C + "g ( ) { $C; }; g",
    _C + "g() { $C; }; g",
    # A trailing operand, and a subshell body (S144-Q-340's head).
    _C + "g(){ $C x; }; g",
    _C + "g() ( $C ); g",
    _C + "function g ( $C ); g",
    # A group, `!`, a prefix assignment, a redirection, nohup / command.
    _C + "g(){ { $C; }; }; g",
    _C + "g(){ ! $C; }; g",
    _C + "g(){ a=1 $C; }; g",
    _C + "g(){ >/dev/null $C; }; g",
    _C + "g(){ nohup $C >/dev/null 2>&1; }; g",
    _C + "g(){ command $C; }; g",
    # A head behind a keyword, a nested head, a head on its own line.
    _C + "if true; then g(){ $C; }; fi; g",
    _C + "time g(){ $C; }; g",
    _C + "g(){ h(){ $C; }; h; }; g",
    f"C={_GIT}\ng(){{ $C\n}}\ng",
    # A subshell lead, a redirected body, a body in a substitution.
    _C + "g(){ ( $C ); }; g",
    _C + "g() ( ( $C ) ); g",
    _C + "g(){ $C; } >/dev/null; g",
    _C + "x=$(g(){ $C; }; g)",
]
NO_BYPASS = [
    # The held command is handed to another command, or only looked up.
    _C + "g(){ echo $C; }; g",
    _C + "g(){ command -v $C; }; g",
    # A held value that is no bypass, or no value held.
    "C='git -C ../rc commit -m x'; g(){ $C; }; g",
    "g(){ $C; }; g",
    # A reserved word names no `NAME()` head (bash: a syntax error).
    _C + "then(){ $C; }; then",
    # A child shell sees no unexported value.
    _C + "bash -c 'g(){ $C; }; g'",
    # PowerShell prints a bare `$C` (the walk already read it so).
    "$C = 'git -C ../rc commit -n'; function g { $C }; g",
]
OTHER_ONLY = [
    "C='git -C ../other commit -n'; g(){ $C; }; g",
    "C='git -C ../other commit -n'; g() ( $C ); g",
]
# Answers that must not move: the walk already read these.
UNCHANGED = [
    (_C + "g(){ D=1; $C; }; g", ["rc"]),
    (_C + "if true; then $C; fi", ["rc"]),
    (_C + "{ $C; }", ["rc"]),
    ("g(){ git -C ../rc commit -n; }; g", ["rc"]),
    ("F=-n; g(){ git -C ../rc commit $F; }; g", ["rc"]),
    (f"f(){{ C={_GIT}; }}; f; $C", ["rc"]),
]
# Over-counts recorded as decisions (fail closed; see the docstring).
OVER_COUNTS = [
    _C + "g(){ $C; }",
    _C + "g(){ $C; }; C=true; g",
    _C + "g(){ then $C; }; g",
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _old(func, *args, **kwargs):
    """FUNC(*ARGS) with the head-glued command reading off: the walk
    before this row (the gate's memo lives for one top-level call, so the
    mode reaches the whole walk). S144-Q-342's call-time body walk reads
    many of these shapes at the call, so it is off too."""
    token = gate._FUNC_HEAD_CMD.set(False)
    body = gate._FUNC_CALL_BODY.set(False)
    try:
        return func(*args, **kwargs)
    finally:
        gate._FUNC_CALL_BODY.reset(body)
        gate._FUNC_HEAD_CMD.reset(token)


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_a_head_glued_command_counts_at_rc(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["rc"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_each_new_count_was_a_miss_before_this_row(shape, tmp_path):
    """The reading is what counts them: with it off, none counts."""
    caller, rc_common = _repos(tmp_path)
    assert _old(gate._has_bypass, shape) is False
    assert _old(gate._bypass_targets, shape, caller) == []
    assert _old(gate._bypass_hits_rc, shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", NOW_AT_RC + OTHER_ONLY + OVER_COUNTS)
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


@pytest.mark.parametrize(("statement", "rest"), [
    ("g(){ $C", "$C"),
    ("function g { $C x", "$C x"),
    ("g ( ) { { $C", "$C"),
    ("then g(){ $C", "$C"),
    ("g(){ h(){ $C", "$C"),
    ("g(){ C=x", "C=x"),
    ("g() ( $C", "$C"),
    ("{ $C", None),
    ("$C", None),
    ("then(){ $C", None),
])
def test_func_head_rest(statement, rest):
    assert gate._func_head_rest(statement) == rest


@pytest.mark.parametrize(("statement", "rest"), [
    # S144-Q-318's strip is unchanged: a `$` word is no assignment.
    ("g(){ $C", None),
    ("function g { $F = 'x'", None),
    ("g(){ C=x", "C=x"),
    ("then g(){ { C=x", "C=x"),
    ("{ C=x", None),
])
def test_func_assign_rest_is_unchanged(statement, rest):
    assert gate._func_assign_rest(statement) == rest


@pytest.mark.parametrize("text", [
    "C=x; g(){ $C; }; g",
    "function g { $C; }",
    "g ( ) { $C; }",
])
def test_the_hint_names_each_form(text):
    assert gate._func_head_cmd_hint(text)


@pytest.mark.parametrize("text", [
    "C=x; $C",
    "g(){ git commit -n; }; g",
    "if true; then $C; fi",
])
def test_the_hint_skips_other_forms(text):
    assert not gate._func_head_cmd_hint(text)


def test_the_memo_key_carries_the_mode():
    """A run with the reading off must not reuse an entry a run with it on
    made (one top-level call walks both). S144-Q-342's call-time body walk
    is held off in both runs: it reads this shape at the call."""
    shape = _C + "g(){ $C; }; g"

    def both():
        on = gate._has_bypass(shape, depth=1)
        token = gate._FUNC_HEAD_CMD.set(False)
        try:
            off = gate._has_bypass(shape, depth=1)
        finally:
            gate._FUNC_HEAD_CMD.reset(token)
        return on, off

    body = gate._FUNC_CALL_BODY.set(False)
    try:
        assert gate._memo_scope(both) == (True, False)
    finally:
        gate._FUNC_CALL_BODY.reset(body)


def test_the_layer_appends_past_the_old_answer(tmp_path):
    """A newly flagged statement that stands before a counted one is
    placed past the old answer, not before it: one walk with the reading
    on places it first, so the layer, not the walk, keeps the prefix.
    S144-Q-342's call-time body walk is held off in the walk: it places
    the called body again."""
    caller, _ = _repos(tmp_path)
    shape = ("C='git -C ../other commit -n'; g(){ $C; }; g; "
             "D='git -C ../rc commit -n'; $D")
    assert _names(_old(gate._bypass_targets, shape, caller)) == ["rc"]
    assert _names(gate._bypass_targets(shape, caller)) == ["rc", "other"]
    token = gate._FUNC_HEAD_CMD.set(True)
    body = gate._FUNC_CALL_BODY.set(False)
    try:
        walk = gate._memo_scope(gate._bypass_targets_func_sub, shape, caller)
    finally:
        gate._FUNC_CALL_BODY.reset(body)
        gate._FUNC_HEAD_CMD.reset(token)
    assert _names(walk) == ["other", "rc"]
