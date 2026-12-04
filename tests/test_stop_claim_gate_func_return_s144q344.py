"""S144-Q-344: a bash function call stops replaying its body at an
unconditional `return`, so `f(){ C='git -C <rc> commit -n'; return; C=x;
}; C=x; f; $C` counts at RC.

S144-Q-330 replays, at a call, the assignments of the body it calls, and
S144-Q-342 walks the body's commands with the values at the call. Both
read every statement of the body, so a statement past a `return` that
bash never runs was read too: `C=x` after the `return` replaced the held
command (a MISS, fail open), and `f(){ return; C=<git>; }; C=x; f; $C`
and `g(){ return; $C; }; C=<git>; g` counted a command bash never runs
(recorded over-counts, fail closed).

Measured with Git Bash 5.2.37 (a `touch` twin of each shape): bash runs
the held command for the filed shape, `return 1`, `return $?`, a head on
its own line, `function f {`, a callee's return inside a caller (it
ends the callee only), and an earlier balanced substitution. It runs
nothing for a `return` before the assignment or the held command. It
runs the held command past a `return` bash never takes or takes in a
child: `false && return`, `true || return`, an and-list continued over a
newline or a backslash-newline, `return | cat`, `return &`, a `return`
inside `if`, `while`, `case`, `( ... )`, `$( ... )` (split or whole),
`{ return; } | cat`, and a nested function's body.

DECISIONS (recorded in the commit):
- A body statement is an unconditional return (_func_returns) only when
  every part of this holds: its text past its function and group heads
  is `return`, `return <n>` or `return $?`; the innermost open frame is
  the function itself (no `{` group); the statement is not chained (no
  `&&`, `||` or `|` before it, no `|` or `&` after it, no
  backslash-newline before it: _func_chained); and no statement of the
  body so far, this one included, holds a compound keyword, `!`, `time`,
  an unbalanced parenthesis or backtick, or a here-document (_func_flat).
  _func_calls then records _FUNC_RETURN_MARK after it in the body, and
  the replay (_func_replay) and the body text (_func_body_text) stop
  there. A called function's return ends that function's replay only.
- Returns bash does take but the rule above does not read keep the old
  answer (the rest of the body is replayed): `true && return`, `{
  return; }`, a `return` inside a loop, `return >/dev/null`, and a
  `return` after any compound in the body (`if ...; fi; return`).
  Over-counts, fail closed (OVER_COUNTS). Reverses if: the walk gains an
  exit-status or compound-depth model of a body.
- A body read where it is DEFINED (S144-Q-318, S144-Q-341) is still read
  whole, return or not (`C=<git>; g(){ return; $C; }; g` counts): that
  reading is the fail-closed one for an uncalled body. Reverses if: the
  definition-site reading learns the call model.
- Positional parameters (`f(){ C=$1; }; f '<git>'; $C`) and `eval` in a
  body are filed as their own rows (S144-Q-361, S144-Q-362).

The fix is a mode (_FUNC_RETURN): True stops at the mark, False never
(the walk before this row; no mark is recorded). It needs no OR layer:
it moves only the S144-Q-330 / S144-Q-342 readings, whose own layers keep
the answer before them as the prefix.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

_GIT = "'git -C ../rc commit -n'"

# Run from <tmp>/caller; ../rc is RC, ../other another repo.
NOW_AT_RC = [
    # The filed shape (q431 FILINGS).
    f"f(){{ C={_GIT}; return; C=x; }}; C=x; f; $C",
    # Return statuses, the long head, a head on its own line.
    f"f(){{ C={_GIT}; return 1; C=x; }}; C=x; f; $C",
    f"f(){{ C={_GIT}; return $?; C=x; }}; C=x; f; $C",
    f"function f {{ C={_GIT}; return; C=x; }}; C=x; f; $C",
    f"f()\n{{\nC={_GIT}\nreturn\nC=x\n}}\nC=x\nf\n$C",
    # A callee's return ends the callee only.
    f"g(){{ C={_GIT}; return; C=x; }}; f(){{ g; }}; C=x; f; $C",
    f"g(){{ return; C=x; }}; f(){{ C={_GIT}; g; }}; C=x; f; $C",
    # A balanced substitution before it keeps the body flat.
    f"f(){{ x=$(date); C={_GIT}; return; C=x; }}; C=x; f; $C",
]
# Bash runs nothing (each measured), and the walk no longer counts it.
NO_BYPASS = [
    # S144-Q-330's recorded over-count, and its siblings.
    f"f(){{ return; C={_GIT}; }}; C=x; f; $C",
    f"f(){{ return 1; C={_GIT}; }}; C=x; f; $C",
    f"f(){{ C=y; return; C={_GIT}; }}; C=x; f; $C",
    f"f(){{ x=$(date); return; C={_GIT}; }}; C=x; f; $C",
    # S144-Q-342's recorded over-count (the body text stops too).
    f"g(){{ return; $C; }}; C={_GIT}; g",
]
# Bash runs the held command past a `return` it never takes in this
# shell (each measured): the walk must keep counting each.
STILL_COUNTED = [
    f"f(){{ false && return; C={_GIT}; }}; C=x; f; $C",
    f"f(){{ true || return; C={_GIT}; }}; C=x; f; $C",
    f"f(){{ false &&\nreturn; C={_GIT}; }}; C=x; f; $C",
    f"f(){{ false && \\\nreturn; C={_GIT}; }}; C=x; f; $C",
    f"f(){{ return | cat; C={_GIT}; }}; C=x; f; $C",
    f"f(){{ return & wait; C={_GIT}; }}; C=x; f; $C",
    f"f(){{ if false; then return; fi; C={_GIT}; }}; C=x; f; $C",
    f"f(){{ if [ -n \"$X\" ]; then\necho\nreturn\nfi\nC={_GIT}; }}; C=x;"
    " f; $C",
    f"f(){{ while false; do return; done; C={_GIT}; }}; C=x; f; $C",
    f"f(){{ case x in y) return;; esac; C={_GIT}; }}; C=x; f; $C",
    f"f(){{ (return); C={_GIT}; }}; C=x; f; $C",
    f"f(){{ (echo; return); C={_GIT}; }}; C=x; f; $C",
    f"f(){{ {{ return; }} | cat; C={_GIT}; }}; C=x; f; $C",
    f"f(){{ x=$(return); C={_GIT}; }}; C=x; f; $C",
    f"f(){{ x=$(echo; return; echo); C={_GIT}; }}; C=x; f; $C",
    f"f(){{ g(){{ return; }}; C={_GIT}; }}; C=x; f; $C",
    f"f(){{ g(){{ return; }}; g; C={_GIT}; }}; C=x; f; $C",
    f"f(){{ cat <<EOF\nreturn\nEOF\nC={_GIT}\n}}\nC=x\nf\n$C",
]
OTHER_ONLY = [
    "f(){ C='git -C ../other commit -n'; return; C=x; }; C=x; f; $C",
]
# Over-counts recorded as decisions (bash runs nothing; fail closed).
OVER_COUNTS = [
    f"f(){{ {{ return; }}; C={_GIT}; }}; C=x; f; $C",
    f"f(){{ true && return; C={_GIT}; }}; C=x; f; $C",
    f"f(){{ for i in 1; do return; done; C={_GIT}; }}; C=x; f; $C",
    f"f(){{ return >/dev/null; C={_GIT}; }}; C=x; f; $C",
    f"f(){{ if true; then :; fi; return; C={_GIT}; }}; C=x; f; $C",
    f"C={_GIT}; g(){{ return; $C; }}; g",
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _old(func, *args, **kwargs):
    """FUNC(*ARGS) with the stop off: the walk before this row (the gate's
    memo lives for one top-level call, so the mode reaches the whole
    walk)."""
    token = gate._FUNC_RETURN.set(False)
    try:
        return func(*args, **kwargs)
    finally:
        gate._FUNC_RETURN.reset(token)


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_a_return_ends_the_replay(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["rc"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_each_new_count_was_a_miss_before_this_row(shape, tmp_path):
    """The stop is what counts them: with it off, none counts."""
    caller, rc_common = _repos(tmp_path)
    assert _old(gate._has_bypass, shape) is False
    assert _old(gate._bypass_targets, shape, caller) == []
    assert _old(gate._bypass_hits_rc, shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", NOW_AT_RC + STILL_COUNTED + OTHER_ONLY
                         + OVER_COUNTS)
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


@pytest.mark.parametrize("shape", NO_BYPASS)
def test_each_clear_was_an_over_count_before_this_row(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _old(gate._has_bypass, shape) is True
    assert _old(gate._bypass_hits_rc, shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", STILL_COUNTED)
def test_a_return_bash_skips_keeps_the_count(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["rc"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", OTHER_ONLY)
def test_placed_only_in_the_other_repo(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["other"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", OVER_COUNTS)
def test_recorded_over_counts(shape, tmp_path):
    """Decisions, not defects: each counts at RC (fail closed)."""
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


def test_the_memo_key_carries_the_mode():
    """A run with the stop off must not reuse an entry a run with it on
    made."""
    shape = f"f(){{ C={_GIT}; return; C=x; }}; C=x; f; $C"

    def both():
        on = gate._has_bypass(shape, depth=1)
        token = gate._FUNC_RETURN.set(False)
        try:
            off = gate._has_bypass(shape, depth=1)
        finally:
            gate._FUNC_RETURN.reset(token)
        return on, off

    assert gate._memo_scope(both) == (True, False)


def _body(statements, chained=None):
    state = gate._func_call_state()
    chained = chained or [False] * len(statements)
    for text, link in zip(statements, chained):
        gate._func_calls(state, text, chained=link)
    return state["defs"]


def test_func_calls_marks_an_unconditional_return():
    defs = _body(["f(){ C=x", " return", " C=y", " }"])
    assert defs["f"] == ("f(){ C=x", " return", gate._FUNC_RETURN_MARK,
                         " C=y")


def test_func_calls_marks_a_head_glued_return():
    defs = _body(["f(){ return 2", " C=y", " }"])
    assert defs["f"] == ("f(){ return 2", gate._FUNC_RETURN_MARK, " C=y")


@pytest.mark.parametrize("statements", [
    # A group, a keyword, a subshell, a here-document, a loop.
    ["f(){ { return", " }", " C=y", " }"],
    ["f(){ if true", " then return", " fi", " }"],
    ["f(){ (echo", " return)", " }"],
    ["f(){ cat <<EOF", "return", "EOF", "}"],
    ["f(){ for i in 1", " do return", " done", " }"],
    # A return with redirections or a word that is no status.
    ["f(){ return >x", " }"],
    ["f(){ return x y", " }"],
    # Not a return.
    ["f(){ returns", " }"],
])
def test_func_calls_marks_no_other_return(statements):
    defs = _body(statements)
    assert gate._FUNC_RETURN_MARK not in defs["f"]


def test_func_calls_marks_no_chained_return():
    defs = _body(["f(){ false", " return", " }"], [False, True, False])
    assert gate._FUNC_RETURN_MARK not in defs["f"]


def test_func_calls_marks_nothing_with_the_mode_off():
    token = gate._FUNC_RETURN.set(False)
    try:
        defs = _body(["f(){ C=x", " return", " C=y", " }"])
    finally:
        gate._FUNC_RETURN.reset(token)
    assert gate._FUNC_RETURN_MARK not in defs["f"]


@pytest.mark.parametrize(("raw", "piece", "chained"), [
    ("a; return; b", "return", False),
    ("a\nreturn\nb", "return", False),
    ("return", "return", False),
    ("a && return", "return", True),
    ("a || return", "return", True),
    ("a | return", "return", True),
    ("a &&\nreturn", "return", True),
    ("a && \\\nreturn", "return", True),
    ("return | cat", "return", True),
    ("return & wait", "return", True),
    ("return |& cat", "return", True),
    ("return && b", "return", False),
    ("return || b", "return", False),
    ("a & return", "return", False),
])
def test_func_chained(raw, piece, chained):
    begin = raw.index(piece)
    assert gate._func_chained(raw, begin, begin + len(piece)) is chained


@pytest.mark.parametrize(("statement", "flat"), [
    ("f(){ C=x", True),
    ("x=$(date)", True),
    ("C='if then (('", True),
    ("if true", False),
    (" then C=x", False),
    ("x=$(echo", False),
    ("echo `date", False),
    ("cat <<EOF", False),
    ("! true", False),
    ("time true", False),
])
def test_func_flat(statement, flat):
    assert gate._func_flat(statement) is flat


def test_the_replay_stops_at_the_mark():
    state = gate._func_call_state()
    state["defs"]["f"] = ("f(){ C=a", gate._FUNC_RETURN_MARK, " C=b")
    variables = {}
    gate._func_replay(state, "f", variables)
    # The walk keys a name case-folded (PowerShell reads it so).
    held = {key: value for key, value in variables.items()
            if not key.startswith("\x00")}
    assert held == {"c": "a"}


def test_the_body_text_stops_at_the_mark():
    state = gate._func_call_state()
    state["defs"]["f"] = ("f(){ a", " return", gate._FUNC_RETURN_MARK,
                          " b")
    assert gate._func_body_text(state, "f") == "a\nreturn"
