"""S144-Q-357 (a): a bash function whose body is a `( ... )` subshell is
walked at its call with the values at the call, so `g() ( $C ); C='git -C
<rc> commit -n'; g` counts at RC.

S144-Q-342 walks a called function's body with the walk's values at the
call, but the call machinery (_func_calls) kept `{ ... }` bodies only: a
subshell body was never defined there, so its call was no call and the
held command bash runs was missed (a MISS, fail open).

Measured with Git Bash 5.2.37 (a `touch RAN` twin of each shape, the full
Git Bash path, s144 q451): bash runs the held command for every NOW_AT_RC
shape below (each head spelling, a statement before the use, a trailing
operand, newline breaks, a lone head then `(`, a `{` caller of a subshell
function and the reverse, a nested `( ... )` or `{ ... }` inside the body,
a prefix on the call, a value changed before the call, a call behind `&&`,
in a pipeline, behind `if ... then`, a quoted name, a subshell function
calling another). It runs nothing for `echo $C`, an uncalled body, a call
before the value is set, `bash -c g`, `command g`, a body redefined with
`{` before the call, a `return` before the use, a body that sets the value
before its use, and a value the body assigns read after the call (a
subshell keeps nothing).

DECISIONS (recorded in the commit):
- A subshell body is defined apart from the `{` bodies (_func_call_state
  "subdefs"): its call walks its text (_func_body_text with sub) as
  S144-Q-342 walks a `{` body's, behind the call's prefix too (S144-Q-357
  (b)), but replays none of its assignments (S144-Q-330: bash keeps none).
  A later `{` definition of the name drops it; a later subshell definition
  does NOT drop an earlier `{` body, so `g(){ $C; }; g() ( true ); C=<git>;
  g` over-counts, fail closed. Reverses if: the walk orders the two kinds
  of definition and keeps only the last.
- A body's `local` is not read at the call (S144-Q-358's root), so `g() (
  local C=true; $C ); C=<git>; g` over-counts, fail closed.
- A call inside a substitution (`x=$(g)`), filed as its own row, is read
  since S144-Q-376 (tests/test_stop_claim_gate_func_sub_subdefs_s144q376.py).
  A call inside `( ... )` (S144-Q-357 (c)) is read since
  (tests/test_stop_claim_gate_func_call_paren_s144q357c.py).

The fix is a mode (_FUNC_CALL_SUB): True reads it, False never (the walk
before this row). A subshell head now opens its own frame in _past_heads,
so a statement of a nested subshell function moves out of the `{` body
that holds it, and a `{` body's replay can lose a value it held before:
so a top-level _has_bypass of a command _func_call_sub_hint names is the
walk without the reading OR the walk with it (the OUTERMOST layer), and
_bypass_targets keeps the answer without it as its prefix and appends
only the targets it does not name yet.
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
    # The filed shape (q437 FILINGS) and head spellings.
    "g() ( $C ); " + _SET + "g",
    "g()( $C ); " + _SET + "g",
    "function g ( $C ); " + _SET + "g",
    "function g() ( $C ); " + _SET + "g",
    # A statement before the use, a trailing operand.
    "g () ( D=1; $C ); " + _SET + "g",
    "g() ( $C x ); " + _SET + "g",
    # Newline breaks, and a lone head then `(`.
    f"g() (\n$C\n)\nC={_GIT}\ng",
    f"g()\n( $C )\nC={_GIT}\ng",
    # A `{` caller of a subshell function, and the reverse.
    "f(){ g; }; g() ( $C ); " + _SET + "f",
    "h(){ $C; }; g() ( h ); " + _SET + "g",
    "g() ( $C ); h(){ g; }; " + _SET + "h",
    # A subshell function calling another defined after it.
    "g() ( h ); h() ( $C ); " + _SET + "g",
    # A nested `( ... )` or `{ ... }` inside the body.
    "g() ( ( $C ) ); " + _SET + "g",
    "g() ( { $C; } ); " + _SET + "g",
    # A nested `( ... )` closed before the use, which stays in the body.
    "g() ( ( D=1; true ); $C ); " + _SET + "g",
    f"g() ( ( D=1; true )\n$C\n)\nC={_GIT}\ng",
    # A prefix on the call (S144-Q-357 (b)'s mode too).
    "g() ( $C ); C=" + _GIT + " g",
    # A value changed before the call.
    "g() ( $C ); C=x; " + _SET + "g",
    # The call behind `&&`, in a pipeline, behind a keyword, quoted.
    "g() ( $C ); " + _SET + "g && true",
    "g() ( $C ); " + _SET + "true && g",
    "g() ( $C ); " + _SET + "g | cat",
    "g() ( $C ); " + _SET + "if true; then g; fi",
    "g() ( $C ); " + _SET + "'g'",
]
# Placed from the directory at the call.
NOW_AT_RC_BY_CD = [
    "g() ( $C ); C='git commit -n'; cd ../rc; g",
]
# A `cd` in a subshell body's head statement leaves the walk's directory
# unknown (a reading before this row: `g() ( cd ../rc; true ); git commit
# -n` -> [<caller>, None]), so the call is placed at RC and nowhere (fail
# closed; filed as its own row).
NOW_AT_RC_AND_NOWHERE = [
    "g() ( cd ../rc; $C ); C='git commit -n'; g",
]
NO_BYPASS = [
    # The held command is handed to another command.
    "g() ( echo $C ); " + _SET + "g",
    # Never called, or called before the value is set.
    "g() ( $C ); " + _SET.rstrip("; "),
    "g() ( $C ); g; " + _SET.rstrip("; "),
    # A child shell sees no function; `command` looks none up.
    "g() ( $C ); " + _SET + "bash -c g",
    "g() ( $C ); " + _SET + "command g",
    # A held value that is no bypass.
    "g() ( $C ); C='git -C ../rc commit -m x'; g",
    # Redefined with `{` before the call; a return or a value before use.
    "g() ( $C ); g(){ true; }; " + _SET + "g",
    "g() ( return; $C ); " + _SET + "g",
    "g() ( C=true; $C ); " + _SET + "g",
]
OTHER_ONLY = [
    "g() ( $C ); C='git -C ../other commit -n'; g",
]
# Answers that must not move: the walk already read these.
UNCHANGED = [
    # S144-Q-340: a held value the subshell body sets where defined.
    ("f() ( local C=" + _GIT + "; $C ); f", ["rc"]),
    ("g() ( git -C ../rc commit -n ); g", ["rc"]),
    (_SET + "g(){ $C; }; g", ["rc"]),
]
# Over-counts recorded as decisions (fail closed; see the docstring).
OVER_COUNTS = [
    "g(){ $C; }; g() ( true ); " + _SET + "g",
    "g() ( local C=true; $C ); " + _SET + "g",
]
# Filed, closed since by S144-Q-376's own mode (_FUNC_SUB_SDEFS); its pins
# live in tests/test_stop_claim_gate_func_sub_subdefs_s144q376.py.
CLOSED_BY_Q376 = [
    "g() ( $C ); " + _SET + "x=$(g)",
]
# Filed, closed since by S144-Q-357 (c)'s own mode (_FUNC_PAREN_CALL); its
# pins live in tests/test_stop_claim_gate_func_call_paren_s144q357c.py.
CLOSED_BY_Q357C = [
    "g() ( $C ); " + _SET + "(g)",
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _old(func, *args, **kwargs):
    """FUNC(*ARGS) with the subshell-body call reading off: the walk
    before this row."""
    token = gate._FUNC_CALL_SUB.set(False)
    try:
        return func(*args, **kwargs)
    finally:
        gate._FUNC_CALL_SUB.reset(token)


@pytest.mark.parametrize("shape", NOW_AT_RC + NOW_AT_RC_BY_CD)
def test_a_subshell_body_call_counts_at_rc(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["rc"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", NOW_AT_RC_AND_NOWHERE)
def test_a_body_cd_in_the_head_statement_counts_fail_closed(shape,
                                                            tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["rc", None]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape",
                         NOW_AT_RC + NOW_AT_RC_BY_CD + NOW_AT_RC_AND_NOWHERE)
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


@pytest.mark.parametrize("shape", CLOSED_BY_Q376)
def test_closed_by_q376_counts_only_with_its_mode(shape):
    """S144-Q-376 counts it; with that mode off it is a miss."""
    assert gate._has_bypass(shape) is True
    token = gate._FUNC_SUB_SDEFS.set(False)
    try:
        assert gate._has_bypass(shape) is False
    finally:
        gate._FUNC_SUB_SDEFS.reset(token)


def _state(*statements):
    state = gate._func_call_state()
    for statement in statements:
        gate._func_calls(state, statement)
    return state


@pytest.mark.parametrize(("statements", "name", "text"), [
    (["g() ( $C )"], "g", "$C"),
    (["g() ( D=1", " $C )"], "g", "D=1\n$C"),
    (["g()", "( $C )"], "g", "$C"),
    (["g() (", "$C", ")"], "g", "$C"),
    # A nested `( ... )` is kept as bash runs it.
    (["g() ( ( $C ) )"], "g", "( $C )"),
    # A nested `(` closes its own frame, not the body's.
    (["g() ( ( D=1", " true )", " $C )"], "g", "( D=1\ntrue\n$C"),
    # A nested call to a `{` body is replaced by its text.
    (["h(){ $C", "}", "g() ( h )"], "g", "$C"),
])
def test_a_subshell_body_is_defined_apart(statements, name, text):
    state = _state(*statements)
    assert name not in state["defs"]
    assert gate._func_body_text(state, name, sub=True) == text
    assert state["frames"] == []


def test_the_mode_off_defines_no_subshell_body():
    state = gate._memo_scope(_old, _state, "g() ( $C )")
    assert state["subdefs"] == {}
    assert state["frames"] == []


def test_a_brace_definition_drops_the_subshell_one():
    state = _state("g() ( $C )", "g(){ true", "}")
    assert "g" not in state["subdefs"]
    assert state["defs"]["g"]


def test_a_brace_caller_reads_a_subshell_callee():
    state = _state("g(){ h", "}", "h() ( $C )")
    assert gate._func_body_text(state, "g") == "$C"
    # With the mode off `h` is no call: the statement is kept as is.
    assert _old(gate._func_body_text, state, "g") == "h"


def test_the_call_read_hands_on_the_subshell_body():
    """The body, then behind the prefix; no name is returned (no replay),
    and the mode off hands on nothing."""
    state = _state("g() ( $C )")
    seen = []
    on_call = functools.partial(list.append, seen)
    assert gate._func_call_read(state, "C=x g", on_call) is None
    assert seen == ["$C", "C=x\n$C"]
    seen.clear()
    assert _old(gate._func_call_read, state, "C=x g", on_call) is None
    assert seen == []
    assert gate._func_call_read(state, "h", on_call) is None
    assert seen == []


def test_a_call_replays_no_subshell_body():
    """S144-Q-330: bash keeps nothing a subshell body assigns."""
    state = _state("g() ( C=x )")
    variables = {}
    gate._func_replay(state, "g", variables)
    assert variables == {}


def test_the_or_keeps_a_count_the_new_reading_drops():
    """A nested subshell definition's statement moves out of the `{`
    body that held it, so that body's replay no longer holds the value:
    the walk with the reading alone drops a count the walk before it made
    (an over-count: bash runs nothing, measured), and the OUTERMOST OR,
    not the reading, keeps it (fail closed)."""
    shape = f"f(){{ g() ( C={_GIT} ); }}; C=x; f; $C"

    def walk():
        return gate._has_bypass_call_sub_walk(shape, extra=True,
                                              expand=True, late=True)

    assert gate._memo_scope(walk) is False
    assert gate._memo_scope(_old, walk) is True
    assert gate._has_bypass(shape) is True


def test_the_memo_key_carries_the_mode():
    """A run with the reading off must not reuse an entry a run with it on
    made (one top-level call walks both)."""
    shape = "g() ( $C ); " + _SET + "g"

    def both():
        on = gate._has_bypass(shape, depth=1)
        off = _old(gate._has_bypass, shape, depth=1)
        return on, off

    assert gate._memo_scope(both) == (True, False)


@pytest.mark.parametrize("shape", NOW_AT_RC + OTHER_ONLY + OVER_COUNTS)
def test_the_hint_names_every_subshell_call(shape):
    assert gate._func_call_sub_hint(shape) is True


@pytest.mark.parametrize("shape", [
    # `{` bodies only, and a `function NAME ( )` head with a `{` body.
    "g(){ $C; }; " + _SET + "g",
    "function g ( ) { $C; }; " + _SET + "g",
    "function g { $C; }; " + _SET + "g",
    # PowerShell function shapes (S144-Q-339 / S144-Q-352 / S144-Q-353).
    "function f { $global:F='-n' }; $F='x'; f; git -C ../rc commit $F",
    "if ($true) { function f { $script:F='-n' } }; f; "
    "git -C ../rc commit $F",
    # An arithmetic body; no `=`.
    "g() (( C=1 )); $C",
    "g() ( $C ); g",
])
def test_the_hint_skips_a_command_with_no_subshell_body(shape):
    assert gate._func_call_sub_hint(shape) is False


def test_an_unhinted_command_skips_the_second_walk(monkeypatch, tmp_path):
    """The OUTERMOST layers walk again only a command the hint names."""
    caller = (tmp_path / "caller").as_posix()
    calls = []
    real = gate._bypass_targets_call_prefix

    def spy(command, cwd):
        calls.append(gate._FUNC_CALL_SUB.get())
        return real(command, cwd)

    monkeypatch.setattr(gate, "_bypass_targets_call_prefix", spy)
    gate._bypass_targets("g(){ $C; }; " + _SET + "g", caller)
    assert calls == [False]
    calls.clear()
    gate._bypass_targets("g() ( $C ); " + _SET + "g", caller)
    assert calls == [False, True]


@pytest.mark.parametrize("shape", CLOSED_BY_Q357C)
def test_closed_by_q357c_counts_only_with_its_mode(shape):
    """S144-Q-357 (c) counts it; with that mode off it is a miss."""
    assert gate._has_bypass(shape) is True
    token = gate._FUNC_PAREN_CALL.set(False)
    try:
        assert gate._has_bypass(shape) is False
    finally:
        gate._FUNC_PAREN_CALL.reset(token)
