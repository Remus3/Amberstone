"""S144-Q-352: a PowerShell function head behind a brace head is read, so
`if ($true) { function f { $global:F='-n' } }; f; git -C <rc> commit
$F` counts at RC.

An `if` / `elseif` / `else` / `foreach` / `while` / `do` / `try` /
`catch` / `finally` block opens no scope in PowerShell, so a function
defined inside one is defined for the rest of the command, and a
global-scoped assignment in its body is the value git runs with. Two
readers missed it: S144-Q-339's definition-site reading
(_ps_func_scoped_rest) matched the function head at the statement start
only, and S144-Q-330's frame tracker (_past_heads) opened no frame at a
brace head, so the body was never DEFINED, a call never replayed it and
the value set after the definition hid the git command PowerShell runs
(a MISS, fail open).

Measured with powershell.exe 5.1 (-NoProfile -File, a `git` function
stub printing its args): every NOW_COUNTED shape ran `git -C ../rc
commit -n`; `& { function f {...} }` (a script block: a child scope)
and the REPLACING / function-local twins in UNCHANGED ran `commit x`.

DECISIONS (recorded in the commit):
- The brace heads read are _PS_BRACE_OPEN's (the S144-Q-158 set:
  condition heads with a balanced `( ... )`, block heads, any case),
  and a `}` before `else` / `elseif` / `catch` / `finally` closes the
  block a head of the same statement opened. A `switch` / `for` head is
  not read (not measured). Reverses if: a measured shape needs one.
- A body is read as if it ran, whatever the condition (`if ($false) {
  function f {...} }` defines nothing in PowerShell): an over-count,
  fail closed, as S144-Q-339 reads an uncalled body.
- A statement that holds a brace head closes as many frames as its
  quote-masked text past its heads goes below depth zero, not only its
  trailing `}`s, so `do { function f {...} } while ($false)` and `try {
  function f {...} } finally { }` define f. Reverses if: the gate
  learns which shell a command runs in.
- A `}` closing a block before the function head in the same statement
  (`try { $a=1 } finally { function f {...} }`) counts too: a walk
  reading splits that statement at `$a=1 }`, and the `} finally {` it
  leaves is read as a brace head (_PS_BRACE_NEXT, then _PS_BRACE_OPEN).

The fix is a mode (_FUNC_PS_BRACE): True reads such a head, False never
(the walk before this row); it is the OUTERMOST layer of both readers.
A replayed value can REPLACE a counted one (`if ($true) { function f {
$global:F='x' } }; $F='-n'; f; git -C <rc> commit $F` ran `commit x`),
so a top-level _has_bypass of a command _func_ps_brace_hint names is the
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
    # The filed shape (q434 FILINGS) and its `$F='x'` twin.
    "if ($true) { function f { $global:F='-n' } }; f; "
    "git -C ../rc commit $F",
    "if ($true) { function f { $global:F='-n' } }; $F='x'; f; "
    "git -C ../rc commit $F",
    # The brace heads the acceptance names, measured.
    "if ($false) { } else { function f { $global:F='-n' } }; $F='x'; f; "
    "git -C ../rc commit $F",
    "if ($false) { } elseif ($true) { function f { $global:F='-n' } }; "
    "$F='x'; f; git -C ../rc commit $F",
    "foreach ($i in 1) { function f { $global:F='-n' } }; $F='x'; f; "
    "git -C ../rc commit $F",
    "try { function f { $global:F='-n' } } finally { }; $F='x'; f; "
    "git -C ../rc commit $F",
    "try { function f { $global:F='-n' } } catch { }; $F='x'; f; "
    "git -C ../rc commit $F",
    "while ($true) { function f { $global:F='-n' }; break }; $F='x'; f; "
    "git -C ../rc commit $F",
    "do { function f { $global:F='-n' } } while ($false); $F='x'; f; "
    "git -C ../rc commit $F",
    # Spellings: the `;`-before-`}` twin, glued braces, any case, a
    # filter, a nested head, a script-scoped target.
    "if ($true) { function f { $global:F='-n' }; }; $F='x'; f; "
    "git -C ../rc commit $F",
    "if ($true) {function f {$global:F='-n'}}; $F='x'; f; "
    "git -C ../rc commit $F",
    "If ($true) { Function f { $global:F='-n' } }; $F='x'; f; "
    "git -C ../rc commit $F",
    "if ($true) { filter f { $global:F='-n' } }; $F='x'; f; "
    "git -C ../rc commit $F",
    "if ($true) { if ($true) { function f { $global:F='-n' } } }; "
    "$F='x'; f; git -C ../rc commit $F",
    "if ($true) { function f { $script:F='-n' } }; $F='x'; f; "
    "git -C ../rc commit $F",
    # A `}` closing a block before the head, in the same statement.
    "try { $a=1 } finally { function f { $global:F='-n' } }; $F='x'; "
    "f; git -C ../rc commit $F",
]
# Placed exactly: each statement where it runs.
EXACT = [
    ("if ($true) { function f { $global:F='-n' } }; $F='x'; f; "
     "git -C ../other commit $F", ["other"]),
    ("try { function f { $global:F='-n' } } finally { }; $F='x'; f; "
     "git -C ../other commit $F", ["other"]),
]
UNCHANGED = [
    # Counted before this row: the body walked at the call (S144-Q-342
    # reads the git text inline) and a top-level body (S144-Q-351).
    ("if ($true) { function f { git -C ../rc commit $F } }; $F='-n'; f",
     ["rc"]),
    ("function f { $global:F='-n' }; $F='x'; f; git -C ../rc commit $F",
     ["rc"]),
    # A script block is a child scope (PowerShell ran `commit x`): this
    # row reads no `& {` head; the count before it is kept (over-count).
    ("& { function f { $global:F='-n' } }; $F='x'; f; "
     "git -C ../rc commit $F", ["rc"]),
    # The body value REPLACES a counted one (PowerShell ran `commit x`);
    # the answer before this row is kept as the prefix (over-count).
    ("if ($true) { function f { $global:F='x' } }; $F='-n'; f; "
     "git -C ../rc commit $F", ["rc"]),
    # Nothing counted (PowerShell ran `commit x`, or no commit).
    ("if ($true) { function f { $F='-n' } }; $F='x'; f; "
     "git -C ../rc commit $F", []),
    ("if ($true) { function f { $global:F='x' } }; $F='x'; f; "
     "git -C ../rc commit $F", []),
    ("if ($true) { function f { $global:F='-n' } }; $F='x'; f; "
     "git -C ../rc status $F", []),
    # Bash keyword heads read as before.
    ("if true; then f(){ C='git -C ../rc commit -n'; }; fi; f; $C",
     ["rc"]),
    ("git -C ../rc commit -n", ["rc"]),
]
# A body read where it is DEFINED, uncalled (S144-Q-339's decision: read
# as if it ran, fail closed; PowerShell ran `commit` with no flag): the
# top-level twin already counted, so the brace twin now counts too.
OVER_COUNT = [
    "if ($true) { function f { $global:F='-n' } }; git -C ../rc commit $F",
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
        gate._FUNC_PS_BRACE.set(False)
        return func(*args, **kwargs)
    return contextvars.copy_context().run(run)


@pytest.mark.parametrize("shape", NOW_COUNTED)
def test_a_function_behind_a_brace_head_counts_at_rc(shape, tmp_path):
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


@pytest.mark.parametrize("shape", OVER_COUNT)
def test_an_uncalled_body_is_read_where_defined(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    top = "function f { $global:F='-n' }; git -C ../rc commit $F"
    assert gate._bypass_hits_rc(top, caller, rc_common) is True
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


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
    "shape", NOW_COUNTED + OVER_COUNT
    + [shape for shape, _expected in EXACT + UNCHANGED])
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


@pytest.mark.parametrize(("statement", "expected"), [
    ("if ($true) { function f { $global:F='-n' } }", "$F='-n'"),
    ("If ($x) { Function f { [string]$global:F = '-n' } }", "$F = '-n'"),
    ("if ($false) { } else { function f { $global:F='-n' } }", "$F='-n'"),
    ("try { function f { $global:F='-n' } } finally { }", "$F='-n'"),
    ("do { function f { $global:F='-n' } } while ($false)", "$F='-n'"),
    ("foreach ($i in 1) {function f {$global:F='-n'}}", "$F='-n'"),
    # Not read: a function-local target, a script block, no head.
    ("if ($true) { function f { $F='-n' } }", None),
    ("& { function f { $global:F='-n' } }", None),
    ("if ($true) { $global:F='-n' }", None),
])
def test_ps_func_scoped_rest_behind_a_brace_head(statement, expected):
    assert gate._ps_func_scoped_rest(statement) == expected


def test_the_old_reading_matched_the_statement_start_only():
    def run():
        gate._FUNC_PS_BRACE.set(False)
        return gate._ps_func_scoped_rest(
            "if ($true) { function f { $global:F='-n' } }")
    assert contextvars.copy_context().run(run) is None
    # And the top-level reading is unchanged by the mode.
    assert (gate._ps_func_scoped_rest("function f { $global:F='-n' }")
            == "$F='-n'")


def _defined(statements, mode=True):
    def run():
        gate._FUNC_PS_BRACE.set(mode)
        state = gate._func_call_state()
        for statement in statements:
            gate._func_calls(state, statement)
        return state
    return contextvars.copy_context().run(run)


# The old tracker defined nothing here: a block head it cannot pass
# (`else {`, `try {`, `do {`) or a `}` it read as a word.
NEWLY_DEFINED = [
    ["if ($false) { } else { function f { $global:F='-n' } }"],
    ["try { function f { $global:F='-n' } } finally { }"],
    ["do { function f { $global:F='-n' } } while ($false)"],
    ["try { function f { $global:F='-n' } } catch { }"],
]
# The old tracker passed `if (...) {` / `while (...) {` as bash keyword
# heads and defined f already; the miss was the reading of its body
# (_ps_func_scoped_rest, above). The frames must still balance.
ALREADY_DEFINED = [
    ["if ($true) { function f { $global:F='-n' } }"],
    ["if ($true) { function f { $global:F='-n' }", " }"],
    ["if ($true) { if ($true) { function f { $global:F='-n' } } }"],
    ["while ($true) { function f { $global:F='-n' }", " break }"],
]


@pytest.mark.parametrize("statements", NEWLY_DEFINED + ALREADY_DEFINED)
def test_func_calls_defines_a_body_behind_a_brace_head(statements):
    state = _defined(statements)
    assert state["frames"] == []
    assert "f" in state["defs"]


@pytest.mark.parametrize("statements", NEWLY_DEFINED)
def test_the_old_tracker_defined_nothing(statements):
    assert _defined(statements, mode=False)["defs"] == {}


def test_a_block_opened_after_the_close_stays_open():
    """`} else {` after the body: the else block is still open."""
    state = _defined(["if ($x) { function f { $global:F='-n' } } else {"])
    assert "f" in state["defs"]
    assert [kind for kind, _name, _body in state["frames"]] == ["group"]


@pytest.mark.parametrize(("command", "expected"), [
    ("if ($true) { function f { $global:F='-n' } }", True),
    ("TRY { FILTER f { x } } finally { }", True),
    ("function f { $global:F='-n' }", False),
    ("if ($true) { $global:F='-n' }", False),
    ("iffy f; functions g", False),
])
def test_func_ps_brace_hint(command, expected):
    assert gate._func_ps_brace_hint(command) is expected


def test_the_memo_keys_the_mode():
    """One memo scope serves both readings: an entry the walk without the
    reading made must not answer the walk with it."""
    shape = ("if ($true) { function f { $global:F='-n' } }; $F='x'; f; "
             "git -C ../rc commit $F")

    def run():
        token = gate._BYPASS_MEMO.set({})
        try:
            old = gate._has_bypass(shape, depth=1)
            gate._FUNC_PS_BRACE.set(True)
            return old, gate._has_bypass(shape, depth=1)
        finally:
            gate._BYPASS_MEMO.reset(token)

    def outer():
        gate._FUNC_PS_BRACE.set(False)
        return run()
    assert contextvars.copy_context().run(outer) == (False, True)
