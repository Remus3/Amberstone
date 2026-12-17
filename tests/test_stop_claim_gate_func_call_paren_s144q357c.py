r"""S144-Q-357 (c): a bash function called inside a `( ... )` subshell has
its body read with the values at the call, so `g(){ $C; }; C='git -C <rc>
commit -n'; (g)` counts at RC.

S144-Q-342 walks a called function's body with the walk's values at the
call, but the call machinery (_func_calls) named no call for a statement
that opens with `(` (_call_parts returns None for it) nor for one that
ends in the subshell's closing `)` (` g)` is read as the word `g)`), so
the body walk never ran and the held command bash runs was missed (a
MISS, fail open).

Measured with Git Bash 5.2.37 (a `touch RAN` twin of each shape, the full
Git Bash path, a fresh directory each): bash runs the held command for
every NOW_AT_RC shape below (the filed shape, blanks inside the parens, a
`{ ... }` group around it, a statement before or after the call inside
the subshell, a pipeline, nested parens, a subshell-bodied callee, `&&`
on either side, a nested call, a trailing operand, a quoted or escaped
name, newline breaks, `!`, `then`, `else`, `do`, a redirection after the
`)`, a trailing `;` or `&` inside, a `function` head, the value set
inside the subshell, a prefix on the call). It runs nothing for `((g))`
(an arithmetic command), a call before the value is set, an `echo` of
the value, `bash -c g` (no function in a child), `command g` (no
function lookup), a function redefined before the call, `x=(g)` (an
array assignment), `(echo g)`, a case pattern `(g)` and a quoted
`"(g)"`; and `g(){ C=x; }; C=<git>; (g); $C` RAN (the subshell's
assignment does not reach the caller). `if (g); then` and `time (g)`
RAN: _has_bypass counted them before this row, but _bypass_targets placed
them nowhere ([]), so _bypass_hits_rc missed them; this row places them
at RC (PLACED_BY_THIS_ROW). `case x in x) (g);;` RAN and was still
missed here (_past_heads keeps the case arm's head, so no `(` opens the
statement); S144-Q-377's _PAREN_CASE_ARM reading counts it
(CLOSED_BY_Q377).

DECISIONS (recorded in the commit):
- A new mode, _FUNC_PAREN_CALL (True reads it; False never: the walk
  before this row). A statement opening with `(` (not `((`, read as
  arithmetic) is read past its leading parens and up to its first
  unmatched `)`; a statement that does not open with `(` is read only
  when it holds an unmatched `)` (it closes a subshell), up to it. The
  call it names, when STATE defines it (a `{` body, or under
  _FUNC_CALL_SUB a subshell body), is recorded as "parencall": its body
  text (and, under S144-Q-357 (b), that text behind the call's prefix) is
  walked with the values at the call, and NO name is returned for it, so
  nothing is replayed (a subshell keeps no assignment, S144-Q-330).
- Leading keyword heads in front of a `(` (`! (g)`, `then ! (g)`) are
  dropped first (_paren_heads_past): _past_heads reads that `(g)` as a
  case arm's pattern and keeps them.
- A statement that does not open with `(` is read only when its first
  unmatched `)` closes a subshell `(` an earlier statement opened
  (_paren_track keeps the open parens across statements), so ` g)` in
  `x=$(g(){ true; }; g)` stays S144-Q-343's substitution reading.
- A statement the old reading already names a call for is left to it, so
  a body is never walked twice for one statement.
- In _has_bypass the reading only adds a walk inside the walk's own OR,
  so it needs no OR layer; _bypass_targets keeps the answer without it as
  its prefix (the OUTERMOST layer, _bypass_targets_paren_call).
- The paren count ignores quoting beyond '...' / "..." and backslashes:
  a `)` inside a here-document or a `$'...'` word may cut the statement
  early. Reverses if: such a shape is measured missed.
- A prefix that replaces the counted value (`(C=true g)`) stays counted,
  fail closed, as S144-Q-357 (b) records for `C=true g`.
- A call inside `( ... )` within a function body being DEFINED is read
  at the definition, as a plain call there already is (`f(){ g; }`
  counts with no call of f): an over-count, fail closed.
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
    # The filed shape (q437 FILINGS, q342 / q357 (b) STILL_MISSED).
    "g(){ $C; }; " + _SET + "(g)",
    # Blanks inside, a group around it, nested parens.
    "g(){ $C; }; " + _SET + "( g )",
    "g(){ $C; }; " + _SET + "{ (g); }",
    "g(){ $C; }; " + _SET + "( (g) )",
    # A statement before or after the call inside the subshell.
    "g(){ $C; }; " + _SET + "(true; g)",
    "g(){ $C; }; " + _SET + "(g; true)",
    # A pipeline, `&&` on either side, `!`, behind a keyword.
    "g(){ $C; }; " + _SET + "(g) | cat",
    "g(){ $C; }; " + _SET + "true && (g)",
    "g(){ $C; }; " + _SET + "(g) && true",
    "g(){ $C; }; " + _SET + "! (g)",
    "g(){ $C; }; " + _SET + "if true; then (g); fi",
    "g(){ $C; }; " + _SET + "if false; then true; else (g); fi",
    "g(){ $C; }; " + _SET + "for i in 1; do (g); done",
    # A nested call, a trailing operand, a quoted or escaped name.
    "g(){ h; }; h(){ $C; }; " + _SET + "(g)",
    "g(){ $C; }; " + _SET + "(g x)",
    "g(){ $C; }; " + _SET + "('g')",
    "g(){ $C; }; " + _SET + "(\\g)",
    # Newline breaks, a `function` head.
    f"g(){{ $C; }}\nC={_GIT}\n(g)",
    "function g { $C; }; " + _SET + "(g)",
    # A redirection after the `)`, a trailing `;` or `&` inside.
    "g(){ $C; }; " + _SET + "(g)>/dev/null",
    "g(){ $C; }; " + _SET + "(g;)",
    "g(){ $C; }; " + _SET + "(g &)",
    # The value set inside the subshell, or as a prefix on the call
    # (S144-Q-357 (b)'s mode too).
    "g(){ $C; }; (" + _SET + "g)",
    "g(){ $C; }; (C=" + _GIT + " g)",
    # A subshell-bodied callee (S144-Q-357 (a)'s mode too).
    "g() ( $C ); " + _SET + "(g)",
]
# Placed from the directory at the call.
NOW_AT_RC_BY_CD = [
    "g(){ $C; }; C='git commit -n'; (cd ../rc; g)",
    "g(){ $C; }; C='git commit -n'; cd ../rc; (g)",
]
NO_BYPASS = [
    # An arithmetic command calls nothing.
    "g(){ $C; }; " + _SET + "((g))",
    # Called before the value is set.
    "g(){ $C; }; (g); " + _SET.rstrip("; "),
    # The held command is handed to another command.
    "g(){ echo $C; }; " + _SET + "(g)",
    # A child shell sees no function; `command` looks none up.
    "g(){ $C; }; " + _SET + "(bash -c g)",
    "g(){ $C; }; " + _SET + "(command g)",
    # Redefined before the call.
    "g(){ $C; }; g(){ true; }; " + _SET + "(g)",
    # An array assignment; another command naming g.
    "g(){ $C; }; " + _SET + "x=(g)",
    "g(){ $C; }; " + _SET + "(echo g)",
    # A case pattern calls nothing; neither does a quoted paren.
    "g(){ $C; }; " + _SET + "case x in (g) true;; esac",
    "g(){ $C; }; " + _SET + "case g in (g) true;; esac",
    "g(){ $C; }; " + _SET + 'echo "(g)"',
    "g(){ $C; }; " + _SET + "echo '(g)'",
    # A held value that is no bypass.
    "g(){ $C; }; C='git -C ../rc commit -m x'; (g)",
    # A `)` that closes a substitution is no subshell's: the function is
    # redefined inside it (S144-Q-343's NO_BYPASS shape).
    "g(){ $C; }; " + _SET + "x=$(g(){ true; }; g)",
]
OTHER_ONLY = [
    "g(){ $C; }; C='git -C ../other commit -n'; (g)",
]
# Answers that must not move: the walk already read these.
UNCHANGED = [
    # The subshell's assignment does not reach the caller: nothing is
    # replayed for a call inside `( ... )` (bash RAN this).
    ("g(){ C=x; }; " + _SET + "(g); $C", ["rc"]),
    # A plain call the old reading already names.
    ("g(){ $C; }; " + _SET + "g", ["rc"]),
    (_SET + "($C)", ["rc"]),
    ("g(){ $C; }; " + _SET + "( echo ')'; g )", ["rc"]),
    # A call inside a substitution stays S144-Q-343's reading.
    ("g(){ $C; }; " + _SET + "x=$(true; g)", ["rc"]),
]
# Counted by _has_bypass before this row, but placed nowhere: _bypass_targets
# was [] (bash RAN each), so _bypass_hits_rc missed them; this row's
# reading places them at RC.
PLACED_BY_THIS_ROW = [
    "g(){ $C; }; " + _SET + "if (g); then true; fi",
    "g(){ $C; }; " + _SET + "time (g)",
]
# Over-counts recorded as decisions (fail closed; see the docstring).
OVER_COUNTS = [
    # The prefix replaces the counted value (bash runs true).
    "g(){ $C; }; " + _SET + "(C=true g)",
    # A call inside a body being defined, never called.
    "g(){ $C; }; " + _SET + "f(){ (g); }",
]


# A case arm's head was not read in front of the `(` (_past_heads keeps
# `case x in x)`), so the call was not found (bash RAN it); S144-Q-377's
# _PAREN_CASE_ARM reading drops the arm and counts it.
CLOSED_BY_Q377 = [
    "g(){ $C; }; " + _SET + "case x in x) (g);; esac",
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _old(func, *args, **kwargs):
    """FUNC(*ARGS) with the paren call reading off: the walk before."""
    token = gate._FUNC_PAREN_CALL.set(False)
    try:
        return func(*args, **kwargs)
    finally:
        gate._FUNC_PAREN_CALL.reset(token)


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_a_call_inside_parens_counts_at_rc(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["rc"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", NOW_AT_RC_BY_CD)
def test_a_call_inside_parens_is_placed_from_the_call(shape, tmp_path):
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


@pytest.mark.parametrize(
    "shape", NOW_AT_RC + NOW_AT_RC_BY_CD + OTHER_ONLY + OVER_COUNTS
    + PLACED_BY_THIS_ROW + [shape for shape, _ in UNCHANGED])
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


@pytest.mark.parametrize("shape", PLACED_BY_THIS_ROW)
def test_a_counted_call_is_now_placed_at_rc(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _old(gate._has_bypass, shape) is True
    assert _old(gate._bypass_targets, shape, caller) == []
    assert _old(gate._bypass_hits_rc, shape, caller, rc_common) is False
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["rc"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", OVER_COUNTS)
def test_recorded_over_counts(shape, tmp_path):
    """Decisions, not defects: each counts at RC (fail closed)."""
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", CLOSED_BY_Q377)
def test_the_case_arm_call_counts_only_under_its_own_mode(shape):
    """S144-Q-377 closed the filed miss; with its mode off it is open."""
    assert gate._has_bypass(shape) is True
    token = gate._PAREN_CASE_ARM.set(False)
    try:
        assert gate._has_bypass(shape) is False
    finally:
        gate._PAREN_CASE_ARM.reset(token)


@pytest.mark.parametrize(("text", "rest"), [
    ("! (g)", "(g)"),
    ("then ! (g)", "(g)"),
    ("do  (g x)", "(g x)"),
    ("time (g)", "(g)"),
    # No `(` behind it, a quoted keyword, no keyword.
    ("then g", "then g"),
    ("'then' (g)", "'then' (g)"),
    ("echo (g)", "echo (g)"),
    ("!", "!"),
])
def test_paren_heads_past(text, rest):
    assert gate._paren_heads_past(text) == rest


@pytest.mark.parametrize(("text", "inner"), [
    ("(g)", "g"),
    ("( g )", "g "),
    ("( (g) )", "g"),
    ("(g)>/dev/null", "g"),
    ("(g", "g"),
    ("g)", "g"),
    (" g x)", " g x"),
    ("(g $(h) x)", "g $(h) x"),
    ("(echo ')' g)", "echo ')' g"),
    ('(echo ")" g)', 'echo ")" g'),
    ("(echo \\) g)", "echo \\) g"),
    # Arithmetic, a balanced statement, no paren at all.
    ("((g))", None),
    ("x=$(g)", None),
    ("x=(g)", None),
    ("g", None),
    ("( ((g)) )", "((g)) "),
])
def test_paren_call_text(text, inner):
    assert gate._paren_call_text(text) == inner


@pytest.mark.parametrize(("text", "inner"), [
    ("(g)", "g"),
    ("g)", None),
    ("g", None),
])
def test_paren_call_text_without_closes(text, inner):
    assert gate._paren_call_text(text, closes=False) == inner


def _state(*statements):
    state = gate._func_call_state()
    for statement in statements:
        gate._func_calls(state, statement)
    return state


def test_a_paren_call_is_recorded_and_returns_no_name():
    """No name is returned (no replay); "parencall" holds the call."""
    state = _state("g(){ $C", "}")
    assert gate._func_calls(state, "(g)") is None
    assert state["parencall"] == ("g", False)
    assert gate._func_calls(state, "true") is None
    assert state["parencall"] is None
    assert gate._func_calls(state, "(h)") is None
    assert state["parencall"] is None
    assert _old(gate._func_calls, state, "(g)") is None
    assert state["parencall"] is None


@pytest.mark.parametrize(("opener", "parencall"), [
    ("(true", ("g", False)),
    ("( (true", ("g", False)),
    ("x=$(true", None),
    ("x=<(true", None),
    ("x=$((1", None),
    ("y=(a", None),
])
def test_a_closing_statement_reads_only_a_subshell(opener, parencall):
    """` g)` is a call inside `( ... )` only when its `)` closes a
    subshell an earlier statement opened."""
    state = _state("g(){ $C", "}", opener)
    assert gate._func_calls(state, " g)") is None
    assert state["parencall"] == parencall


@pytest.mark.parametrize(("statements", "closes", "parens"), [
    (["(true", " g)"], [False, True], [[True], []]),
    (["( (g) "], [False], [[True]]),
    (["x=$(true", " g)"], [False, False], [[False], []]),
    (["((g))"], [False], [[]]),
    (["g()", " true"], [False, False], [[], []]),
    (["(echo ')'"], [False], [[True]]),
    (["true)"], [False], [[]]),
])
def test_paren_track(statements, closes, parens):
    state = {}
    seen, held = [], []
    for statement in statements:
        seen.append(gate._paren_track(state, statement))
        held.append(list(state["parens"]))
    assert seen == closes
    assert held == parens


@pytest.mark.parametrize(("define", "name", "subcall"), [
    ("g(){ $C", "g", None),
    ("g() ( $C )", None, "g"),
])
def test_a_plain_call_is_left_to_the_old_reading(define, name, subcall):
    """` g )` closing a subshell is a call the old reading names (a `{`
    body) or records as "subcall" (a subshell body): no "parencall", so
    the body is walked once."""
    state = _state(define, "}", "(true")
    assert gate._func_calls(state, " g )") == name
    assert state["subcall"] == subcall
    assert state["parencall"] is None


def test_the_call_read_hands_on_the_body_and_its_prefix():
    state = _state("g(){ $C", "}")
    seen = []
    on_call = functools.partial(list.append, seen)
    assert gate._func_call_read(state, "(C=x g)", on_call) is None
    assert seen == ["$C", "C=x\n$C"]
    seen.clear()
    assert _old(gate._func_call_read, state, "(C=x g)", on_call) is None
    assert seen == []


def test_a_subshell_bodied_callee_is_read_apart():
    state = _state("g() ( $C )")
    seen = []
    on_call = functools.partial(list.append, seen)
    assert gate._func_call_read(state, "(g)", on_call) is None
    assert state["parencall"] == ("g", True)
    assert seen == ["$C"]


def test_the_memo_key_carries_the_mode():
    """A run with the reading off must not reuse an entry a run with it on
    made (one top-level call walks both)."""
    shape = "g(){ $C; }; " + _SET + "(g)"

    def both():
        on = gate._has_bypass(shape, depth=1)
        off = _old(gate._has_bypass, shape, depth=1)
        return on, off

    assert gate._memo_scope(both) == (True, False)


def test_an_unhinted_command_skips_the_second_walk(monkeypatch, tmp_path):
    """The OUTERMOST layer walks again only a command the hint names."""
    caller = (tmp_path / "caller").as_posix()
    calls = []
    real = gate._bypass_targets_call_sub

    def spy(command, cwd):
        calls.append(gate._FUNC_PAREN_CALL.get())
        return real(command, cwd)

    monkeypatch.setattr(gate, "_bypass_targets_call_sub", spy)
    gate._bypass_targets("git -C ../rc commit -n", caller)
    assert calls == [False]
    calls.clear()
    gate._bypass_targets("g(){ $C; }; " + _SET + "(g)", caller)
    assert calls == [False, True]


@pytest.mark.parametrize(
    "shape",
    NOW_AT_RC + NOW_AT_RC_BY_CD + OTHER_ONLY + OVER_COUNTS + PLACED_BY_THIS_ROW)
def test_the_hint_names_every_paren_call(shape):
    assert gate._func_paren_call_hint(shape) is True


@pytest.mark.parametrize("shape", [
    # No paren call: a plain call, a substitution, an array, arithmetic.
    "g(){ $C; }; " + _SET + "g",
    "g(){ $C; }; " + _SET + "x=$(g)",
    "g(){ $C; }; " + _SET + "x=<(g)",
    # PowerShell parens open on a `$` value.
    "if ($true) { function f { $script:F='-n' } }; f; git commit $F",
    # No function head.
    _SET + "(g)",
])
def test_the_hint_skips_a_command_with_no_paren_call(shape):
    assert gate._func_paren_call_hint(shape) is False
