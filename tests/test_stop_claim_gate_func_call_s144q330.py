"""S144-Q-330: a bash function call replays the assignments of the body
it calls, so `f(){ C='git -C <rc> commit -n'; }; C=x; f; $C` counts at
RC.

S144-Q-318 reads a function body where it is DEFINED (an uncalled body
is read as if it ran, fail closed), and the walk had no function-call
model. A value the command changes between a function's definition and
its call was therefore read as the later value, while bash runs the
body again at the call and sets it back (a MISS, fail open).

Measured with Git Bash 5.2.37 (a `touch` twin of each shape): bash runs
the held command for the filed shape, a body assignment after another
statement or before one, `function f {`, a call with arguments, a call
behind `then`, `while`, `time`, `!` or a `{` group, a call behind a
prefix assignment (`D=1 f`), a quoted or escaped call word (`'f'`,
`\\f`), a call with redirections before or after it, a call from
another function's body (`g(){ f; }; g`), a function a called body
defines and a later statement calls (`f(){ g(){ C=..; }; }; f; g`), an
appending body (`C+=' -n'`), a body that returns after its assignment,
`f && $C`, `declare -g`, `export` and `readonly` in the body, and a
head on its own line. It runs nothing for a redefined function, a
subshell call `(f)`, a call in a substitution, `builtin f`, `command
f`, a subshell body `f() ( ... )`, a body defining a function f never
calls, and a body `local`, `declare` or `typeset` (function-local).

DECISIONS (recorded in the commit):
- A call replays the ASSIGNMENTS of the body (each statement as the
  walk records one: _assigned, then a keyword head, then a function
  head), in order, after the call statement is read; a call inside the
  replayed body replays its own body (at most _FUNC_CALL_DEPTH deep).
  The body's commands are not walked again at the call: they are read
  where the body is defined (S144-Q-318), and a held command read with
  the call-time values is S144-Q-342's shape (the call-time body walk,
  _func_body_placed). Alternative: inline the
  whole body text at the call and walk it. Rejected for this row: the
  walk splits statements before it knows the body, and a text rewrite
  re-reads every other layer.
- A body `local`, `declare` or `typeset` without `-g` is NOT replayed:
  bash makes it function-local (measured: `f(){ declare C=..; }; C=x;
  f; $C` runs nothing). `declare -g`, `export` and `readonly` are.
- Calls bash never runs in this shell are still read as calls where the
  walk splits them into their own statement: `f | cat`, `f &`, `f ||
  $C` (a `$C` bash skips when f succeeds) and a call after `unset -f
  f`. Over-counts, fail closed (OVER_COUNTS). Reverses if: the walk
  gains a pipeline / background / exit-status model. A body that
  returns before its assignment was one too, until S144-Q-344 stopped
  the replay at an unconditional `return` (NO_BYPASS since:
  tests/test_stop_claim_gate_func_return_s144q344.py).

The fix is a mode (_FUNC_CALL): True replays, False never (the walk
before this row); it is the OUTERMOST layer of both readers. A replayed
value can REPLACE a counted one (`f(){ C=true; }; C=<git>; f; $C`, which
bash does not run, but the walk before this row counted), so a top-level
_has_bypass of a command that may hold a call (_func_call_hint) is the
walk without the replay OR the walk with it, and _bypass_targets keeps
the answer without it as its prefix.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

_GIT = "'git -C ../rc commit -n'"

# Run from <tmp>/caller; ../rc is RC, ../other another repo.
NOW_AT_RC = [
    # The filed shape (q418 FILINGS).
    f"f(){{ C={_GIT}; }}; C=x; f; $C",
    # The body's later statements move to the call together.
    f"f(){{ D=1; C={_GIT}; }}; C=x; f; $C",
    f"f(){{ C={_GIT}; D=1; }}; C=x; f; $C",
    f"f(){{ D=1; E=2; C={_GIT}; }}; C=x; f; $C",
    f"function f {{ C={_GIT}; }}; C=x; f; $C",
    f"function f() {{ C={_GIT}; }}; C=x; f; $C",
    f"f(){{ C={_GIT}; }}; C=x; f a b; $C",
    f"f(){{ C={_GIT}; }}; C=x; if true; then f; fi; $C",
    f"f(){{ C={_GIT}; }}; C=x; while f; do break; done; $C",
    f"f(){{ C={_GIT}; }}; C=x; time f; $C",
    f"f(){{ C={_GIT}; }}; C=x; ! f; $C",
    f"f(){{ C={_GIT}; }}; C=x; {{ f; }}; $C",
    f"f(){{ C={_GIT}; }}; C=x; 'f'; $C",
    f"f(){{ C={_GIT}; }}; C=x; \\f; $C",
    f"f(){{ C={_GIT}; }}; C=x; D=1 f; $C",
    f"f(){{ C={_GIT}; }}; C=x; f >/dev/null; $C",
    f"f(){{ C={_GIT}; }}; C=x; >/dev/null f; $C",
    f"f(){{ C={_GIT}; }}; C=x; f &>/dev/null; $C",
    f"f(){{ C={_GIT}; }}; C=x; f && $C",
    # A call from another function's body, and a function a called body
    # defines.
    f"f(){{ C={_GIT}; }}; g(){{ f; }}; C=x; g; $C",
    f"f(){{ g(){{ C={_GIT}; }}; }}; C=x; f; g; $C",
    # Body builtins bash keeps global.
    f"f(){{ declare -g C={_GIT}; }}; C=x; f; $C",
    f"f(){{ export C={_GIT}; }}; C=x; f; $C",
    f"f(){{ readonly C={_GIT}; }}; C=x; f; $C",
    # An appending body, a flag variable, a return after the assignment.
    "f(){ C+=' -n'; }; C='git -C ../rc commit'; f; $C",
    "f(){ F=-n; }; F=; f; git -C ../rc commit $F",
    f"f(){{ C={_GIT}; return; }}; C=x; f; $C",
    # Newlines for statement breaks, a head on its own line.
    f"f(){{ C={_GIT}; }}; C=x; f\n$C",
    f"f()\n{{\nC={_GIT}\n}}\nC=x\nf\n$C",
]
# Bash runs nothing (each measured), and neither reading counts.
NO_BYPASS = [
    # A redefinition replaces the body.
    f"f(){{ C={_GIT}; }}; f(){{ C=y; }}; C=x; f; $C",
    # Subshells: a parenthesized call, a substitution, a subshell body.
    f"f(){{ C={_GIT}; }}; C=x; (f); $C",
    f"f(){{ C={_GIT}; }}; C=x; echo $(f); $C",
    f"f() ( C={_GIT} ); C=x; f; $C",
    # No function call: builtin refuses it, command skips it.
    f"f(){{ C={_GIT}; }}; C=x; builtin f; $C",
    f"f(){{ C={_GIT}; }}; C=x; command f; $C",
    # Function-local declarations.
    f"f(){{ local C={_GIT}; }}; C=x; f; $C",
    f"f(){{ declare C={_GIT}; }}; C=x; f; $C",
    f"f(){{ typeset C={_GIT}; }}; C=x; f; $C",
    f"f(){{ declare -l C={_GIT}; }}; C=x; f; $C",
    # A body defining a function nobody calls.
    f"f(){{ g(){{ C={_GIT}; }}; }}; C=x; f; $C",
    # A call before the definition, another name called, no call.
    f"C=x; f; f(){{ D={_GIT}; }}; $C",
    f"f(){{ C={_GIT}; }}; C=x; g; $C",
    f"f(){{ C={_GIT}; }}; C=x; echo f; $C",
    # A held value that is no bypass, or only printed.
    "f(){ C='git -C ../rc commit -m x'; }; C=x; f; $C",
    f"f(){{ C={_GIT}; }}; C=x; f; echo $C",
    # A return before the assignment (S144-Q-344; an over-count before).
    f"f(){{ return; C={_GIT}; }}; C=x; f; $C",
]
OTHER_ONLY = [
    "f(){ C='git -C ../other commit -n'; }; C=x; f; $C",
    "f(){ F=-n; }; F=; f; git -C ../other commit $F",
]
# Answers that must not move: the OR's positive control (the walk before
# this row counts it; the replay alone drops it), and shapes already
# counted.
UNCHANGED = [
    (f"f(){{ C=x; }}; C={_GIT}; f; $C", ["rc"]),
    (f"f(){{ D=1; C=x; }}; C={_GIT}; f; $C", ["rc"]),
    (f"f(){{ C={_GIT}; }}; f; $C", ["rc"]),
    (f"f(){{ C={_GIT}; $C; }}; f", ["rc"]),
]
# Over-counts recorded as decisions (fail closed; see the docstring).
OVER_COUNTS = [
    f"f(){{ C={_GIT}; }}; C=x; f | cat; $C",
    f"f(){{ C={_GIT}; }}; C=x; f || $C",
    f"f(){{ C={_GIT}; }}; C=x; f & wait; $C",
    f"f(){{ C={_GIT}; }}; unset -f f; C=x; f; $C",
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _old(func, *args, **kwargs):
    """FUNC(*ARGS) with the call replay off: the walk before this row (the
    gate's memo lives for one top-level call, so the mode reaches the
    whole walk)."""
    token = gate._FUNC_CALL.set(False)
    try:
        return func(*args, **kwargs)
    finally:
        gate._FUNC_CALL.reset(token)


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_a_call_replays_its_body(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["rc"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_each_new_count_was_a_miss_before_this_row(shape, tmp_path):
    """The replay is what counts them: with it off, none counts."""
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


def test_the_or_keeps_a_count_the_replay_drops():
    """With the replay ON ALONE (no OR), the replaced value drops the
    count: the OR, not the replay, keeps it."""
    # A body statement past the head, so no inner layer's walk without
    # its own reading (S144-Q-318's head-glued one) keeps the count.
    shape = f"f(){{ D=1; C=x; }}; C={_GIT}; f; $C"
    token = gate._FUNC_CALL.set(True)
    try:
        assert gate._memo_scope(gate._has_bypass_func_call_walk, shape,
                                True, True, True) is False
    finally:
        gate._FUNC_CALL.reset(token)
    assert gate._has_bypass(shape) is True


def test_the_memo_key_carries_the_mode():
    """A run with the replay off must not reuse an entry a run with it on
    made (one top-level call walks both)."""
    shape = f"f(){{ C={_GIT}; }}; C=x; f; $C"

    def both():
        on = gate._has_bypass(shape, depth=1)
        token = gate._FUNC_CALL.set(False)
        try:
            off = gate._has_bypass(shape, depth=1)
        finally:
            gate._FUNC_CALL.reset(token)
        return on, off

    assert gate._memo_scope(both) == (True, False)


@pytest.mark.parametrize(("statements", "calls"), [
    # One answer per statement, in order: the name called, or None.
    (["f(){ C=x", " }", " f"], [None, None, "f"]),
    (["f(){ C=x", " }", " g"], [None, None, None]),
    # A call before the definition closes is no call to it.
    (["f(){ f", " }", " f"], [None, None, "f"]),
    (["f()", "{", "C=x", "}", "f a"], [None, None, None, None, "f"]),
    (["function f { :", " }", " then f"], [None, None, "f"]),
    (["f(){ :", " }", " D=1 E=2 f"], [None, None, "f"]),
    (["f(){ :", " }", " >x 2>&1 f"], [None, None, "f"]),
    (["f(){ :", " }", " > x f"], [None, None, "f"]),
    (["f(){ :", " }", " 'f'"], [None, None, "f"]),
    (["f(){ :", " }", " (f)"], [None, None, None]),
    (["f(){ :", " }", " builtin f"], [None, None, None]),
    (["f(){ :", " }", " D=1"], [None, None, None]),
    # A reserved word is no `NAME()` head.
    (["if(){ :", " }", " if"], [None, None, None]),
])
def test_func_calls_names_each_call(statements, calls):
    state = gate._func_call_state()
    assert [gate._func_calls(state, text) for text in statements] == calls


def test_func_calls_records_each_body():
    state = gate._func_call_state()
    for text in ["f(){ D=1", " g(){ C=x", " E=2", " }", " F=3", " }",
                 " h()", "{", " G=4", "}"]:
        gate._func_calls(state, text)
    bodies = state["defs"]
    assert set(bodies) == {"f", "g", "h"}
    assert [gate._bare(text) for text in bodies["g"]] == [
        "g(){ C=x", "E=2"]
    assert [gate._bare(text) for text in bodies["f"]] == [
        "f(){ D=1", "F=3"]
    assert [gate._bare(text) for text in bodies["h"]] == ["G=4"]


@pytest.mark.parametrize("text", [
    "f(){ C=x; }; f; $C",
    "function f { C=x; }; f",
    "f()\n{\n C+=x\n}",
])
def test_the_hint_names_each_form(text):
    assert gate._func_call_hint(text)


@pytest.mark.parametrize("text", [
    "C=x; f; $C",
    "f(){ :; }; f",
    "git -C ../rc commit -n",
])
def test_the_hint_skips_other_forms(text):
    assert not gate._func_call_hint(text)
