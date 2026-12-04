"""S144-Q-342: a bash function call's body is read with the values at the
call, so `g(){ $C; }; C='git -C <rc> commit -n'; g` counts at RC.

The walk reads a function body where it is DEFINED (S144-Q-318,
S144-Q-341) and, at a call, replays the body's assignments (S144-Q-330).
It never read the body's COMMANDS at the call, so a held command whose
value is set after the definition was read with the definition-time value
(none) and never counted: bash looks the variable up when the function
runs, so the git command it runs was missed (a MISS, fail open).

Measured with Git Bash 5.2.37 (a `touch RAN` twin of each shape, the full
Git Bash path: a bare `bash` from Windows Python is System32's): bash
runs the held command for every NOW_AT_RC shape below (each head
spelling, a statement before the use, a trailing operand, a group, `!`,
a nested call to a function defined after the caller, a value changed
before the call, a value set by another function's replayed body, a
call behind `if ... then`, `&&` on either side, a pipeline, a `{ ... }`
group, a quoted name, newline breaks, a `cd` in the body or before the
call). It runs nothing for `echo $C`, an uncalled body, a call before
the value is set, `bash -c g` (no function in a child), `command g` (no
function lookup), a body that sets the value before its use, and a
function redefined before the call.

DECISIONS (recorded in the commit):
- The body is walked as its own command (_func_body_text: each statement
  past its heads, as S144-Q-330's replay reads it; a nested call is
  replaced by its callee's text), seeded with the walk's values and
  placed from the walk's directory at the call. Its `local` is not read
  (it sits outside a function frame there), so `g(){ local C=true; $C;
  }; C=<git>; g` over-counts, fail closed. Reverses if: the body walk
  reads a body's `local` declarations as S144-Q-331 does in a frame.
- `unset -f` is not read (`unset -f g; g` over-counts, fail closed).
  Reverses if: the replay drops an unset function. A body `return` was
  not read either (`g(){ return; $C; }` over-counted) until S144-Q-344
  stopped the body text at an unconditional `return` (NO_BYPASS since:
  tests/test_stop_claim_gate_func_return_s144q344.py).
- Still missed, filed as their own row (not this root: the walk finds no
  call there): a subshell-bodied function (`g() ( $C )`: _func_calls
  keeps `{` bodies only; read since by S144-Q-357 (a):
  tests/test_stop_claim_gate_func_call_sub_s144q357a.py), a prefix
  assignment on the call (`C=<git> g`; read since by S144-Q-357 (b):
  tests/test_stop_claim_gate_func_call_prefix_s144q357.py) and a call
  inside `( ... )` (read since by S144-Q-357 (c):
  tests/test_stop_claim_gate_func_call_paren_s144q357c.py); a call
  inside `$( ... )` was S144-Q-343 (read since:
  tests/test_stop_claim_gate_func_sub_defs_s144q343.py).

The fix is a mode (_FUNC_CALL_BODY): True reads it, False never (the walk
before this row). In _has_bypass it only adds a walk to the walk's own
OR, so the walk with it counts every command the walk without it counts
and needs no OR layer. In _bypass_targets a newly flagged body is placed
where it is called, so the OUTERMOST layer keeps the answer without the
reading as its prefix and appends only the targets it does not name yet.
"""
from __future__ import annotations

import functools
from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

_GIT = "'git -C ../rc commit -n'"
_SET = f"C={_GIT}; "

# Run from <tmp>/caller; ../rc is RC, ../other another repo.
NOW_AT_RC = [
    # The filed shapes (q428 FILINGS, q436 STILL_MISSED) and head spellings.
    "g(){ $C; }; " + _SET + "g",
    "g(){ D=1; $C; }; " + _SET + "g",
    "function g { $C; }; " + _SET + "g",
    "function g() { $C; }; " + _SET + "g",
    "g ( ) { $C; }; " + _SET + "g",
    # A trailing operand, a group, `!`.
    "g(){ $C x; }; " + _SET + "g",
    "g(){ { $C; }; }; " + _SET + "g",
    "g(){ ! $C; }; " + _SET + "g",
    # A nested call to a function defined after the caller.
    "g(){ h; }; h(){ $C; }; " + _SET + "g",
    # The value changed before the call, or set by a replayed body.
    "g(){ $C; }; C=x; " + _SET + "g",
    "g(){ $C; }; f(){ " + _SET + "}; f; g",
    "g(){ $C; }; F=" + _GIT + "; C=$F; g",
    # A later change does not undo the call.
    "g(){ $C; }; " + _SET + "g; C=true",
    # The call behind a keyword, `&&`, in a pipeline, a group, quoted.
    "g(){ $C; }; if true; then " + _SET + "g; fi",
    "g(){ $C; }; " + _SET + "g && true",
    "g(){ $C; }; " + _SET + "true && g",
    "g(){ $C; }; " + _SET + "g | cat",
    "g(){ $C; }; " + _SET + "{ g; }",
    "g(){ $C; }; " + _SET + "'g'",
    f"g(){{ $C; }}\nC={_GIT}\ng",
]
# Placed from the directory at the call, or one the body moves to.
NOW_AT_RC_BY_CD = [
    "g(){ cd ../rc; $C; }; C='git commit -n'; g",
    "g(){ $C; }; C='git commit -n'; cd ../rc; g",
]
NO_BYPASS = [
    # The held command is handed to another command.
    "g(){ echo $C; }; " + _SET + "g",
    # Never called, or called before the value is set.
    "g(){ $C; }; " + _SET.rstrip("; "),
    "g(){ $C; }; g; " + _SET.rstrip("; "),
    # A child shell sees no function; `command` looks none up.
    "g(){ $C; }; " + _SET + "bash -c g",
    "g(){ $C; }; " + _SET + "command g",
    # A held value that is no bypass.
    "g(){ $C; }; C='git -C ../rc commit -m x'; g",
    # The body sets the value before its use; the function is redefined.
    "g(){ C=true; $C; }; " + _SET + "g",
    "g(){ $C; }; g(){ true; }; " + _SET + "g",
    # A return before the use (S144-Q-344; an over-count before).
    "g(){ return; $C; }; " + _SET + "g",
]
OTHER_ONLY = [
    "g(){ $C; }; C='git -C ../other commit -n'; g",
]
# Answers that must not move: the walk already read these.
UNCHANGED = [
    (_SET + "g(){ $C; }; g", ["rc"]),
    ("g(){ git -C ../rc commit -n; }; g", ["rc"]),
    (f"f(){{ C={_GIT}; }}; C=x; f; $C", ["rc"]),
    (_SET + "g(){ D=1; $C; }; g", ["rc"]),
]
# Over-counts recorded as decisions (fail closed; see the docstring).
OVER_COUNTS = [
    "g(){ local C=true; $C; }; " + _SET + "g",
    "g(){ $C; }; " + _SET + "unset -f g; g",
]
# Filed, closed since by S144-Q-357 (b)'s own mode (_FUNC_CALL_PREFIX); its
# pins live in tests/test_stop_claim_gate_func_call_prefix_s144q357.py.
CLOSED_BY_Q357 = [
    "g(){ $C; }; C=" + _GIT + " g",
]
# Filed, closed since by S144-Q-357 (a)'s own mode (_FUNC_CALL_SUB); its
# pins live in tests/test_stop_claim_gate_func_call_sub_s144q357a.py.
CLOSED_BY_Q357A = [
    "g() ( $C ); " + _SET + "g",
]
# Filed, closed since by S144-Q-357 (c)'s own mode (_FUNC_PAREN_CALL); its
# pins live in tests/test_stop_claim_gate_func_call_paren_s144q357c.py.
CLOSED_BY_Q357C = [
    "g(){ $C; }; " + _SET + "(g)",
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _old(func, *args, **kwargs):
    """FUNC(*ARGS) with the call-time body reading off: the walk before
    this row (the gate's memo lives for one top-level call, so the mode
    reaches the whole walk)."""
    token = gate._FUNC_CALL_BODY.set(False)
    try:
        return func(*args, **kwargs)
    finally:
        gate._FUNC_CALL_BODY.reset(token)


@pytest.mark.parametrize("shape", NOW_AT_RC + NOW_AT_RC_BY_CD)
def test_a_call_time_body_command_counts_at_rc(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["rc"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", NOW_AT_RC + NOW_AT_RC_BY_CD)
def test_each_new_count_was_a_miss_before_this_row(shape, tmp_path):
    """The reading is what counts them: with it off, none counts."""
    caller, rc_common = _repos(tmp_path)
    assert _old(gate._has_bypass, shape) is False
    assert _old(gate._bypass_targets, shape, caller) == []
    assert _old(gate._bypass_hits_rc, shape, caller, rc_common) is False


@pytest.mark.parametrize("shape",
                         NOW_AT_RC + OTHER_ONLY + OVER_COUNTS)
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


@pytest.mark.parametrize("shape", CLOSED_BY_Q357)
def test_closed_by_q357_counts_only_with_its_mode(shape):
    """S144-Q-357 (b) counts it; with that mode off it is a miss."""
    assert gate._has_bypass(shape) is True
    token = gate._FUNC_CALL_PREFIX.set(False)
    try:
        assert gate._has_bypass(shape) is False
    finally:
        gate._FUNC_CALL_PREFIX.reset(token)


@pytest.mark.parametrize("shape", CLOSED_BY_Q357A)
def test_closed_by_q357a_counts_only_with_its_mode(shape):
    """S144-Q-357 (a) counts it; with that mode off it is a miss."""
    assert gate._has_bypass(shape) is True
    token = gate._FUNC_CALL_SUB.set(False)
    try:
        assert gate._has_bypass(shape) is False
    finally:
        gate._FUNC_CALL_SUB.reset(token)


def test_the_mode_off_skips_the_body_walk():
    """_func_call_read hands a body on only with the mode True."""
    state = gate._func_call_state()
    for statement in ("g(){ $C", "}"):
        gate._func_calls(state, statement)
    seen = []
    on_call = functools.partial(list.append, seen)
    assert gate._func_call_read(state, "g", on_call) == "g"
    assert seen == ["$C"]
    token = gate._FUNC_CALL_BODY.set(False)
    try:
        assert gate._func_call_read(state, "g", on_call) == "g"
    finally:
        gate._FUNC_CALL_BODY.reset(token)
    assert seen == ["$C"]
    assert gate._func_call_read(state, "h", on_call) is None
    assert seen == ["$C"]


def test_an_empty_body_text_is_not_handed_on():
    """A body whose text is empty (a call past _FUNC_CALL_DEPTH) walks
    nothing."""
    state = gate._func_call_state()
    for statement in ("g(){ g", "}"):
        gate._func_calls(state, statement)
    seen = []
    on_call = functools.partial(list.append, seen)
    assert gate._func_call_read(state, "g", on_call) == "g"
    assert seen == []


@pytest.mark.parametrize(("statements", "name", "text"), [
    (["g(){ $C", "}"], "g", "$C"),
    (["g(){ D=1", "$C x", "}"], "g", "D=1\n$C x"),
    # A nested call is replaced by the callee's own text.
    (["g(){ h", "}", "h(){ $C", "}"], "g", "$C"),
    # A group and keyword heads are past.
    (["g(){ { $C", "}", "}"], "g", "$C"),
    # A call past _FUNC_CALL_DEPTH reads nothing.
    (["g(){ g", "}"], "g", ""),
])
def test_func_body_text(statements, name, text):
    state = gate._func_call_state()
    for statement in statements:
        gate._func_calls(state, statement)
    assert gate._func_body_text(state, name) == text


def test_the_hint():
    assert gate._func_call_body_hint("g(){ $C; }; C=x; g") is True
    assert gate._func_call_body_hint("g(){ $C; }; g") is False
    assert gate._func_call_body_hint("g(){ C=x; }; g") is False
    assert gate._func_call_body_hint("C=x; $C") is False


def test_the_memo_key_carries_the_mode():
    """A run with the reading off must not reuse an entry a run with it on
    made (one top-level call walks both)."""
    shape = "g(){ $C; }; " + _SET + "g"

    def both():
        on = gate._has_bypass(shape, depth=1)
        token = gate._FUNC_CALL_BODY.set(False)
        try:
            off = gate._has_bypass(shape, depth=1)
        finally:
            gate._FUNC_CALL_BODY.reset(token)
        return on, off

    assert gate._memo_scope(both) == (True, False)


def test_the_layer_appends_past_the_old_answer(tmp_path):
    """A newly flagged call that stands before a counted statement is
    placed past the old answer, not before it: one placed walk with the
    reading on places it first, so the layers (this row's, and
    S144-Q-330's _FUNC_CALL layer, whose base finds no call), not the
    walk, keep the prefix."""
    caller, _ = _repos(tmp_path)
    shape = ("g(){ $C; }; C='git -C ../other commit -n'; g; "
             "D='git -C ../rc commit -n'; $D")
    assert _names(_old(gate._bypass_targets, shape, caller)) == ["rc"]
    assert _names(gate._bypass_targets(shape, caller)) == ["rc", "other"]
    walk = gate._memo_scope(gate._placed, shape, caller, {}, 0)
    assert _names(walk) == ["other", "rc"]
    token = gate._FUNC_CALL_BODY.set(False)
    try:
        assert _names(gate._memo_scope(gate._placed, shape, caller, {},
                                       0)) == ["rc"]
    finally:
        gate._FUNC_CALL_BODY.reset(token)


@pytest.mark.parametrize("shape", CLOSED_BY_Q357C)
def test_closed_by_q357c_counts_only_with_its_mode(shape):
    """S144-Q-357 (c) counts it; with that mode off it is a miss."""
    assert gate._has_bypass(shape) is True
    token = gate._FUNC_PAREN_CALL.set(False)
    try:
        assert gate._has_bypass(shape) is False
    finally:
        gate._FUNC_PAREN_CALL.reset(token)
