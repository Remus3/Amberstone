"""S144-Q-351: a function body closed by a trailing `}` in its own
statement is DEFINED, and a PowerShell head opens a frame, so `function f
{ $global:F='-n' }; $F='x'; f; git -C <rc> commit $F` counts at RC.

S144-Q-330's frame tracker (_func_calls) closed a body only at a
statement-LEADING `}` (bash's rule), so a one-statement PowerShell body
(`function f { ... }`, its `}` in the same statement) never closed: the
function was never defined, a call was never replayed (S144-Q-330) and
its body was never walked at the call (S144-Q-342). The PowerShell heads
_FUNC_OPEN does not take (`Function`, `filter`, `f($k)`, a glued `{`)
opened no frame at all. A value set after the definition then hid the
git command PowerShell runs (a MISS, fail open).

Measured with powershell.exe 5.1 (-NoProfile -Command, a `git` function
stub printing its args): every NOW_COUNTED shape ran `git -C ../rc
commit -n`. Measured with Git Bash 5.2.37 (a `git` function stub): bash
closes no body at a trailing `}` (`f(){ C=x }; ...` is a syntax error,
and `f(){ echo }; C=<git>; }; C=x; f; $C` runs the commit), so the bash
twins in UNCHANGED stay counted through the answer before this row.

DECISIONS (recorded in the commit):
- The closing `}`s are the net unbalanced `}` of the statement past its
  heads, read with quotes masked, when it ends with one (a glued `'-n'}`
  closes: PowerShell took it, measured). Bash reads such a `}` as a word,
  so the reading can drop a body bash keeps; the answer before this row
  is kept as the prefix (the OR layer below). Reverses if: the gate
  learns which shell a command runs in.
- PowerShell function names are case-insensitive (`function f {...};
  F` ran f, measured), but a call is still looked up by its exact
  spelling: filed as S144-Q-369.

The fix is a mode (_FUNC_PS_CLOSE): True reads such a close and head,
False never (the walk before this row); it is the OUTERMOST layer of
both readers. A replayed value can REPLACE a counted one (`function f {
$global:F='x' }; $F='-n'; f; git -C <rc> commit $F` ran `commit x`), so
a top-level _has_bypass of a command _func_ps_close_hint names is the
walk without the reading OR the walk with it, and _bypass_targets keeps
the answer without it as its prefix.
"""
from __future__ import annotations

import contextvars
from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

# Run from <tmp>/caller; ../rc is RC, ../other another repo.
NOW_COUNTED = [
    # The filed shape (q434 FILINGS) and the PowerShell heads it names.
    "function f { $global:F='-n' }; $F='x'; f; git -C ../rc commit $F",
    "Function f { $global:F='-n' }; $F='x'; f; git -C ../rc commit $F",
    "filter f { $global:F='-n' }; $F='x'; f; git -C ../rc commit $F",
    "function f($k) { $global:F='-n' }; $F='x'; f 1; "
    "git -C ../rc commit $F",
    "function f {$global:F='-n'}; $F='x'; f; git -C ../rc commit $F",
    "function f{ $global:F='-n' }; $F='x'; f; git -C ../rc commit $F",
    # The `}` closing a later statement of a one-line body.
    "function f { $x=1; $global:F='-n' }; $F='x'; f; "
    "git -C ../rc commit $F",
    # The same root through S144-Q-342: the body walked at the call.
    "function f { git -C ../rc commit $F }; $F='-n'; f",
    "Function f { git -C ../rc commit $F }; $F='-n'; f",
    # A piped call: PowerShell runs it in its own scope (measured `-n`).
    "function f { $global:F='-n' }; $F='x'; f | Out-Null; "
    "git -C ../rc commit $F",
]
# Placed exactly: each statement where it runs.
EXACT = [
    ("function f { $global:F='-n' }; $F='x'; f; git -C ../other commit $F",
     ["other"]),
    ("function f { git -C ../other commit $F }; $F='-n'; f", ["other"]),
]
UNCHANGED = [
    # Counted before this row: the `;`-before-`}` twin (S144-Q-339).
    ("function f { $global:F='-n'; }; $F='x'; f; git -C ../rc commit $F",
     ["rc"]),
    # Bash twins: bash closes no body at a trailing `}` (measured, each
    # runs the commit); the answer before this row is kept.
    ("f(){ echo }; C='git -C ../rc commit -n'; }; C=x; f; $C", ["rc"]),
    ("f(){ echo }; $C; }; C='git -C ../rc commit -n'; f", ["rc"]),
    # The body value REPLACES a counted one (PowerShell ran `commit x`);
    # the answer before this row is kept as the prefix (an over-count).
    ("function f { $global:F='x' }; $F='-n'; f; git -C ../rc commit $F",
     ["rc"]),
    ("Function f { $global:F='x' }; $F='-n'; f; git -C ../rc commit $F",
     ["rc"]),
    # Nothing counted (PowerShell ran `commit x` or no git).
    ("function f { $global:F='x' }; $F='x'; f; git -C ../rc commit $F",
     []),
    ("function f { $F='-n' }; $F='x'; f; git -C ../rc commit $F", []),
    ("function f { $global:F='-n' }; $F='x'; f; git -C ../rc status $F",
     []),
    # Filed, not this row (S144-Q-369): counted since S144-Q-369 shipped,
    # pinned in tests/test_stop_claim_gate_ps_func_case_s144q369.py.
    # Counted before this row, and still placed the same.
    ("f(){ C='git -C ../rc commit -n'; }; f; $C", ["rc"]),
    ("function f {}; $F='-n'; f; git -C ../rc commit $F", ["rc"]),
    ("git -C ../rc commit -n", ["rc"]),
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _old(func, *args, **kwargs):
    """FUNC(*ARGS) without the reading: the walk before this row (the red
    run on the base source is recorded in the cycle report)."""
    def run():
        gate._FUNC_PS_CLOSE.set(False)
        return func(*args, **kwargs)
    return contextvars.copy_context().run(run)


@pytest.mark.parametrize("shape", NOW_COUNTED)
def test_a_closed_one_statement_body_counts_at_rc(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert "rc" in _names(gate._bypass_targets(shape, caller))
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", NOW_COUNTED)
def test_the_old_answer_missed_it(shape, tmp_path):
    """The red half: the walk without the reading did not count it."""
    caller, rc_common = _repos(tmp_path)
    assert _old(gate._bypass_hits_rc, shape, caller, rc_common) is False
    assert _old(gate._has_bypass, shape) is False


@pytest.mark.parametrize(("shape", "expected"), EXACT + UNCHANGED)
def test_each_statement_is_placed_where_it_runs(shape, expected, tmp_path):
    caller, _rc_common = _repos(tmp_path)
    assert _names(gate._bypass_targets(shape, caller)) == expected


@pytest.mark.parametrize(("shape", "expected"), UNCHANGED)
def test_the_old_answer_already_held_these(shape, expected, tmp_path):
    caller, _rc_common = _repos(tmp_path)
    assert _names(_old(gate._bypass_targets, shape, caller)) == expected
    assert gate._has_bypass(shape) is _old(gate._has_bypass, shape)


@pytest.mark.parametrize(
    "shape", NOW_COUNTED + [shape for shape, _expected in EXACT + UNCHANGED])
def test_the_old_answer_is_a_prefix(shape, tmp_path):
    """_bypass_hits_rc and _has_bypass can only gain a count: the answer
    without the reading is a prefix of the new one."""
    caller, rc_common = _repos(tmp_path)
    old = _old(gate._bypass_targets, shape, caller)
    new = gate._bypass_targets(shape, caller)
    assert new[:len(old)] == old
    if _old(gate._has_bypass, shape):
        assert gate._has_bypass(shape) is True
    if _old(gate._bypass_hits_rc, shape, caller, rc_common):
        assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize(("text", "expected"), [
    ("$global:F='-n' }", 1),
    ("$global:F='-n'}", 1),
    ("}", 1),
    ("if ($x) { $global:F='-n' } }", 1),
    ("$global:F='-n' } }", 2),
    ("git commit ${F}", 0),
    ("echo '}'", 0),
    ("echo \"a }\"", 0),
    ("$global:F='-n'", 0),
    ("{ $x }", 0),
    ("} x", 0),
])
def test_func_trailing_closes(text, expected):
    assert gate._func_trailing_closes(text) == expected


def _defined(statements):
    def run():
        state = gate._func_call_state()
        for statement in statements:
            gate._func_calls(state, statement)
        return state
    return contextvars.copy_context().run(run)


@pytest.mark.parametrize(("statements", "name", "body"), [
    (["function f { $global:F='-n' }"], "f",
     ("function f { $global:F='-n'",)),
    (["Function f { $global:F='-n' }"], "f",
     ("Function f { $global:F='-n'",)),
    (["filter f($k) {$global:F='-n'}"], "f",
     ("filter f($k) {$global:F='-n'",)),
    (["function f { $x=1", " $global:F='-n' }"], "f",
     ("function f { $x=1", " $global:F='-n'")),
    # The `;`-before-`}` twin: the leading `}` closes it, as before.
    (["function f { $global:F='-n'", " }"], "f",
     ("function f { $global:F='-n'",)),
])
def test_func_calls_defines_a_trailing_close(statements, name, body):
    state = _defined(statements)
    assert state["frames"] == []
    assert state["defs"][name] == body


def test_the_old_tracker_left_it_open():
    def run():
        gate._FUNC_PS_CLOSE.set(False)
        state = gate._func_call_state()
        gate._func_calls(state, "function f { $global:F='-n' }")
        return state
    state = contextvars.copy_context().run(run)
    assert state["defs"] == {}
    assert len(state["frames"]) == 1


@pytest.mark.parametrize(("command", "expected"), [
    ("function f { $global:F='-n' }; f", True),
    ("FILTER f { x }", True),
    ("f(){ echo }", True),
    ("function f { $global:F='-n'", False),
    ("echo }", False),
    ("functions f { x }", False),
])
def test_func_ps_close_hint(command, expected):
    assert gate._func_ps_close_hint(command) is expected


def test_the_memo_keys_the_mode():
    """One memo scope serves both readings: an entry the walk without the
    reading made must not answer the walk with it."""
    shape = "function f { $global:F='-n' }; $F='x'; f; git -C ../rc commit $F"

    def run():
        token = gate._BYPASS_MEMO.set({})
        try:
            old = gate._has_bypass(shape, depth=1)
            gate._FUNC_PS_CLOSE.set(True)
            return old, gate._has_bypass(shape, depth=1)
        finally:
            gate._BYPASS_MEMO.reset(token)

    def outer():
        gate._FUNC_PS_CLOSE.set(False)
        return run()
    assert contextvars.copy_context().run(outer) == (False, True)
