"""S144-Q-318: an assignment-only statement glued to a bash function head
(`f(){ C='git -C <rc> commit -n'; }; f; $C`) records its value, so the
git command bash runs is counted at RC.

The walk splits that command at `;` into `f(){ C='...'`, `}`, `f` and
`$C`. The first statement's words are `f(){` and `C=...`: not every word
is NAME=VALUE, and `f(){` is no keyword head S144-Q-317 reads, so nothing
was recorded and `$C` held nothing (a MISS, fail open). The walk ALREADY
records a body's later statements where the body is defined
(`f(){ D=1; C='git ...'; }; f; $C` counts before this row), so only the
statement glued to the head was lost.

Measured with Git Bash 5.2.37 (`bash -c`, an `echo RAN` twin): every head
form runs the body's assignment in the current shell once called -
`f(){`, `f() {`, `f () {`, `f ( ) {`, a tab for any blank,
`function f {`, `function f() {`, `function f(){`, `function f () {`,
a name holding `-` or `.` (`a-b(){`), and a reserved word after
`function` (`function then {`, called as `\\then`). A body's `{ ... }` group
and `if ... fi` run in the current shell too, and `export C=...` sets C.
Nothing runs for: a `( ... )` body (a subshell keeps nothing), a quoted or
escaped name (`'f'(){`, `\\f(){`: not a valid identifier), a reserved word
in the `NAME()` form (`then(){`), `function f{` and `f(){C=` (syntax
errors), `Function f {` (keywords are case-sensitive), a prefix
assignment before the head (`x=1 f(){`) and a body that never closes its
last statement (`f(){ C=x }`). PowerShell 5.1: `function f { $C = "x" };
f; "[$C]"` prints `[]` (a function's assignment is its own scope), so a
`$NAME` assignment behind `function f {` is not read.

Same root, swept in this row: a function head behind a keyword head
(`if true; then f(){ C=...; }; fi; f; $C`), a nested head (`f(){ g(){
C=...; }; g; }; f; $C`) and `!` / `time` before the head each run the
body (measured) and each missed. Function and keyword heads are stripped
in any order, so `f(){ then C=...` (a bash syntax error) is read too: an
over-count on a command bash refuses, fail closed, as S144-Q-317 reads a
keyword head without checking the grammar around it.

DECISION (recorded in the commit): the body is read where it is DEFINED,
as the walk already reads the body's later statements and already counts
an uncalled `f(){ git -C <rc> commit -n; }`. So an uncalled
`f(){ C='git ...'; }; $C` counts (an over-count, fail closed) and a value
changed between the definition and the call (`f(){ C=<git>; }; C=x; f;
$C`) is missed, as before. Alternative: record each body and replay it at
each call. Rejected for this row: the walk has no call model, and the
body's later statements would need the same replay to stay consistent;
filed as its own row. Reverses if: the walk gains a function-call model
(then the head and the later statements move to the call together).
DECISION: `declare` / `typeset` glued to the head are read as the walk
reads them in a body's later statements (global), although bash makes
them local there (`f(){ declare C=...; }; f; $C` runs nothing:
measured). An over-count, fail closed, kept consistent with the later
statements. Reverses if: the walk gains a function scope.

The fix is a mode (_FUNC_ASSIGN): True records the statement past the
head, False never (the walk before this row), a list records that one
was skipped. The new value can REPLACE a counted one (`C=<git>; f(){
C=true; }; f; $C`), so the reading is kept monotone by construction, as
S144-Q-316 keeps its own: a top-level _has_bypass of a command that may
hold a function head is the walk without the reading OR the walk with
it, and _bypass_targets keeps the answer without it as its prefix.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

GIT = "'git -C ../rc commit -n'"

# Run from <tmp>/caller; ../rc is RC, ../other another repo.
NOW_AT_RC = [
    # The filed shape (q407 FILINGS).
    f"f(){{ C={GIT}; }}; f; $C",
    # Every head form and blank the measurement ran the body for.
    f"f() {{ C={GIT}; }}; f; $C",
    f"f () {{ C={GIT}; }}; f; $C",
    f"f ( ) {{ C={GIT}; }}; f; $C",
    f"f(){{\tC={GIT}; }}; f; $C",
    f"f()\t{{ C={GIT}; }}; f; $C",
    f"function f {{ C={GIT}; }}; f; $C",
    f"function f() {{ C={GIT}; }}; f; $C",
    f"function f(){{ C={GIT}; }}; f; $C",
    f"function f () {{ C={GIT}; }}; f; $C",
    f"function\tf\t{{ C={GIT}; }}; f; $C",
    f"f(){{ C={GIT};}}; f; $C",
    f"a-b(){{ C={GIT}; }}; a-b; $C",
    f"a.b(){{ C={GIT}; }}; a.b; $C",
    f"function then {{ C={GIT}; }}; \\then; $C",
    # Two assignments in the glued statement, and an export.
    f"f(){{ C={GIT} D=1; }}; f; $C",
    f"f(){{ export C={GIT}; }}; f; $C",
    # A held flag, the other bypass flag, and a use inside the body.
    "f(){ F=-n; }; f; git -C ../rc commit $F",
    "f(){ C='git -C ../rc push --no-verify'; }; f; $C",
    f"f(){{ C={GIT}; $C; }}; f",
    # A `{` group inside the body (S144-Q-317's head, behind this one).
    f"f(){{ {{ C={GIT}; }}; }}; f; $C",
    f"function f {{ {{ C={GIT}; }}; }}; f; $C",
    # Sibling sweep, same root: a function head behind a keyword head, a
    # nested head, and `!` / `time` heads (each measured to run the body).
    f"if true; then f(){{ C={GIT}; }}; fi; f; $C",
    f"f(){{ g(){{ C={GIT}; }}; g; }}; f; $C",
    f"! f(){{ C={GIT}; }}; f; $C",
    f"time f(){{ C={GIT}; }}; f; $C",
    # DECISION: the body is read where it is defined (fail closed).
    f"f(){{ C={GIT}; }}; $C",
]
NO_BYPASS = [
    # Defined and called, never run.
    f"f(){{ C={GIT}; }}; f",
    f"f(){{ C={GIT}; }}; f; echo $C",
    # A held command that is no bypass.
    "f(){ C='git -C ../rc commit -m x'; }; f; $C",
    # Assigned to another name than the one used.
    f"f(){{ C={GIT}; }}; f; $D",
    # A subshell body keeps nothing: S144-Q-340 reads its head-glued
    # assignment as the walk reads its later statements, an over-count
    # pinned there (test_stop_claim_gate_func_subshell_s144q340.py).
    # Not a function head: bash refuses each (measured).
    f"'f'(){{ C={GIT}; }}; f; $C",
    f"\\f(){{ C={GIT}; }}; f; $C",
    f"then(){{ C={GIT}; }}; then; $C",
    f"function f{{ C={GIT}; }}; f; $C",
    f"f(){{C={GIT}; }}; f; $C",
    f"Function f {{ C={GIT}; }}; f; $C",
    f"x=1 f(){{ C={GIT}; }}; f; $C",
    # PowerShell: a function's assignment is its own scope.
    "function f { $F = '-n' }; f; git -C ../rc commit $F",
]
OTHER_ONLY = [
    "f(){ C='git -C ../other commit -n'; }; f; $C",
    "function f { F=-n; }; f; git -C ../other commit $F",
]
# A literal `--no-verify` the old walk cannot place keeps its fail-closed
# None (the raw-text rule, _bypass_targets' docstring), here as before.
FAIL_CLOSED = [
    "function f { F=--no-verify; }; f; git -C ../other push $F",
    "f(){ F=--no-verify; }; f; git -C ../rc push $F",
]
# Answers that must not move: a body's later statement, a git command in
# the body, the newline-split body, and the OR's positive control.
UNCHANGED = [
    (f"f(){{ D=1; C={GIT}; }}; f; $C", ["rc"]),
    ("f(){ git -C ../rc commit -n; }; f", ["rc"]),
    ("f(){ git -C ../rc commit -n; }", ["rc"]),
    (f"f()\n{{\nC={GIT}\n}}\nf\n$C", ["rc"]),
    (f"C={GIT}; f(){{ C=true; }}; f; $C", ["rc"]),
    (f"f(){{ echo hi; }}; C={GIT}; $C", ["rc"]),
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _old(func, *args, **kwargs):
    """FUNC(*ARGS) with no function head read: the walk before this row
    (the gate's memo lives for one top-level call, so the mode reaches the
    whole walk). S144-Q-342's call-time body walk reads a called body's
    assignments too (`f(){ C=<git>; $C; }; f`), so it is off too."""
    token = gate._FUNC_ASSIGN.set(False)
    body = gate._FUNC_CALL_BODY.set(False)
    try:
        return func(*args, **kwargs)
    finally:
        gate._FUNC_CALL_BODY.reset(body)
        gate._FUNC_ASSIGN.reset(token)


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_a_function_body_assignment_counts_at_rc(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["rc"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_the_old_answer_missed_it(shape, tmp_path):
    """The red half: the walk before this row did not count it."""
    caller, rc_common = _repos(tmp_path)
    assert _old(gate._has_bypass, shape) is False
    assert _old(gate._bypass_targets, shape, caller) == []
    assert _old(gate._bypass_hits_rc, shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", NO_BYPASS)
def test_no_bypass_stays_uncounted(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is False
    assert gate._bypass_targets(shape, caller) == []
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", OTHER_ONLY)
def test_a_body_assignment_off_rc_does_not_count(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["other"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", FAIL_CLOSED)
def test_a_literal_flag_stays_fail_closed(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _old(gate._bypass_targets, shape, caller) == [None]
    assert gate._bypass_targets(shape, caller) == [None]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize(("shape", "expected"), UNCHANGED)
def test_these_answers_do_not_move(shape, expected, tmp_path):
    caller, _rc_common = _repos(tmp_path)
    assert _names(gate._bypass_targets(shape, caller)) == expected
    assert _names(_old(gate._bypass_targets, shape, caller)) == expected


def test_the_reading_alone_would_drop_a_count():
    """Positive control for the OR in _has_bypass: with the head read, the
    body's `C=true` replaces the held git command, which the walk with
    the reading alone no longer counts; the walk without it does. The OR
    keeps the old count (bash runs `true` here: an over-count kept, never
    a count dropped)."""
    shape = f"C={GIT}; f(){{ C=true; }}; f; $C"
    assert _old(gate._has_bypass, shape) is True
    assert gate._memo_scope(gate._has_bypass_unfunc, shape, True, True,
                            True) is False
    assert gate._has_bypass(shape) is True


@pytest.mark.parametrize(("statement", "rest"), [
    ("f(){ C=x", "C=x"),
    ("f() { C=x", "C=x"),
    ("f ( ) {\tC=x D=y", "C=x D=y"),
    ("function f { C=x", "C=x"),
    ("function f(){ C=x", "C=x"),
    ("function f () { C=x", "C=x"),
    ("function then { C=x", "C=x"),
    ("a-b(){ { C=x", "C=x"),
    ("then f(){ C=x", "C=x"),
    ("time f() { C=x", "C=x"),
    ("f(){ g(){ C=x", "C=x"),
    ("f(){ g", "g"),
])
def test_the_rest_past_the_head(statement, rest):
    assert gate._func_assign_rest(statement) == rest


@pytest.mark.parametrize("statement", [
    "f(){C=x", "function f{ C=x", "Function f { C=x", "'f'(){ C=x",
    "\\f(){ C=x", "then(){ C=x", "if(){ C=x", "f(){ ",
    # `f() ( C=x` is read since S144-Q-340 (its own file pins both modes).
    "x=1 f(){ C=x", "f(x){ C=x", "function f { $C = 'x'",
    "echo f(){ C=x", "C=x", "then C=x", "{ C=x", "then { C=x",
    "f(){ { $C = 'x'",
])
def test_no_function_head(statement):
    assert gate._func_assign_rest(statement) is None


def test_the_mode_records_a_skipped_reading():
    """A recording run records nothing and notes the skip, so
    _bypass_targets knows to run the walk with the reading."""
    seen = []
    token = gate._FUNC_ASSIGN.set(seen)
    try:
        variables = {}
        assert gate._func_assigned("f(){ C=x", variables) is False
    finally:
        gate._FUNC_ASSIGN.reset(token)
    assert variables == {}
    assert seen == ["func"]


def test_the_mode_off_reads_nothing():
    variables = {}
    token = gate._FUNC_ASSIGN.set(False)
    try:
        assert gate._func_assigned("f(){ C=x", variables) is False
    finally:
        gate._FUNC_ASSIGN.reset(token)
    assert variables == {}


def test_the_mode_on_records_the_body():
    variables = {}
    assert gate._func_assigned("f(){ C=x D=y", variables) is True
    assert variables["c"] == "x"
    assert variables["d"] == "y"
