"""S144-Q-339: a global-, script- or env-scoped PowerShell assignment in a
function body is recorded, so `function f { $global:F = '-n' }; f; git
-C <rc> commit $F` counts at RC.

_func_assign_rest dropped every body opening with `$` (PowerShell keeps a
plain `$F = ...` function-local), and since S144-Q-329 _func_assigned
also refused a typed one (`[string]$F`). A scoped target escapes the
function's scope, so the git command PowerShell runs with the held flag
was missed (a MISS, fail open).

Measured with powershell.exe 5.1 (-NoProfile -File, a `git` function
stub printing its args, from <tmp>/caller): after the call, `git -C
../rc commit $F` ran with `-n` for `$global:F`, `$script:F`,
`[string]$global:F`, `[string]$script:F`, `[string] $global:F = ...`,
`${global:F}`, `${script:F}`, `$env:F` / `${env:F}` (read as `$env:F`),
scope names in any case (`$GLOBAL:F`, `$Script:F`), a `{` glued to the
body (`function f {$global:F='-n'}`), the keyword in any case
(`Function`, `FUNCTION`), a parameter list (`function f()`, `function
f($k)`), a `filter` head, a `;` before the `}`, a dashed name (`function
a-b`) and `--no-verify` on a push. A plain `$F`, a typed `[string]$F`,
`$local:F`, `$private:F` and `$variable:F` stayed function-local (git
ran without `-n`).

DECISIONS (recorded in the commit):
- The body is read where it is DEFINED, as S144-Q-318 reads a bash body:
  an uncalled function's scoped value is held as if it ran (PowerShell
  ran `commit` without `-n`): an over-count, fail closed. Reverses if:
  the gate reads PowerShell calls (as S144-Q-330 does for bash).
- A nested function head is not read: PowerShell keeps a nested
  `function g` local to its outer body (`function f { function g {
  ... } }; f; g` refused `g`, measured), so its body is no global
  assignment of the outer call. Reverses if: a measured shape needs it.
- `$variable:F` is left function-local (measured), though S144-Q-329
  reads it as `$F` at the top level. Reverses if: a PowerShell version
  is measured where it escapes.

Not this row, filed (each measured `-n` with powershell.exe 5.1):
- S144-Q-351: a one-statement body (`function f { $global:F='-n' }`, its
  `}` in the same statement) never closes its S144-Q-330 frame, so a
  call after a reassignment is not replayed: `function f {
  $global:F='-n' }; $F='x'; f; git -C ../rc commit $F` is still [].
- S144-Q-352: a function head behind a brace head (`if ($true) {
  function f { $global:F='-n' } }; f; ...`) is not read.
- S144-Q-353: several targets or a chain (`$F, $G = '-n', 'x'`, `$F =
  $G = '-n'`) are not read at the top level either.

The fix is a mode (_FUNC_PS_SCOPED): True reads such a body, False never
(the walk before this row); it is the OUTERMOST layer of both readers. A
recorded value can REPLACE a counted one (`$F='-n'; function f {
$global:F='x' }; f; git -C <rc> commit $F` ran `commit x`), so a
top-level _has_bypass of a command _func_ps_scoped_hint names is the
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
    # The filed shape (q426 FILINGS) and its scope / brace / type siblings.
    "function f { $global:F = '-n' }; f; git -C ../rc commit $F",
    "function f { $global:F='-n' }; f; git -C ../rc commit $global:F",
    "function f { $script:F='-n' }; f; git -C ../rc commit $F",
    "function f { [string]$global:F='-n' }; f; git -C ../rc commit $F",
    "function f { [string]$script:F='-n' }; f; git -C ../rc commit $F",
    "function f { [string] $global:F = '-n' }; f; git -C ../rc commit $F",
    "function f { ${global:F}='-n' }; f; git -C ../rc commit $F",
    "function f { ${script:F}='-n' }; f; git -C ../rc commit $F",
    "function f { $env:F='-n' }; f; git -C ../rc commit $env:F",
    "function f { ${env:F}='-n' }; f; git -C ../rc commit $env:F",
    "function f { $GLOBAL:F='-n' }; f; git -C ../rc commit $F",
    "function f { $Script:F='-n' }; f; git -C ../rc commit $F",
    # Head spellings PowerShell takes.
    "function f {$global:F='-n'}; f; git -C ../rc commit $F",
    "Function f { $global:F='-n' }; f; git -C ../rc commit $F",
    "FUNCTION f { $global:F='-n' }; f; git -C ../rc commit $F",
    "function f() { $global:F='-n' }; f; git -C ../rc commit $F",
    "function f($k) { $global:F='-n' }; f 1; git -C ../rc commit $F",
    "filter f { $global:F='-n' }; f; git -C ../rc commit $F",
    "function f\t{\t$global:F='-n'\t}; f; git -C ../rc commit $F",
    "function f { $global:F = '-n'; }; f; git -C ../rc commit $F",
    "function a-b { $global:F='-n' }; a-b; git -C ../rc commit $F",
    "function f { $global:F='--no-verify' }; f; git -C ../rc push $F",
    # A launcher body; a call after a reassignment, replayed when the
    # body's `}` is its own statement (S144-Q-330; measured `-n`).
    "pwsh -c 'function f { $global:F=\"-n\" }; f; git -C ../rc commit $F'",
    "function f { $global:F='-n'; }; $F='x'; f; git -C ../rc commit $F",
]
# Placed exactly: each statement where it runs.
EXACT = [
    ("function f { $global:F='-n' }; f; git -C ../other commit $F",
     ["other"]),
    # Read where it is defined (docstring): an over-count, fail closed.
    ("function f { $global:F='-n' }; git -C ../rc commit $F", ["rc"]),
    # A later scoped top-level value replaces it (PowerShell ran `commit
    # x`), but S144-Q-329 keeps the walk without its scoped reading as an
    # OR, and that walk does not see `$global:F='x'`: an over-count, fail
    # closed, as `$F='-n'; $global:F='x'; git -C ../rc commit $F` is
    # already read before this row. Reverses if: S144-Q-329's OR is
    # narrowed.
    ("function f { $global:F='-n' }; f; $global:F='x'; "
     "git -C ../rc commit $F", ["rc"]),
    ("$F='-n'; $global:F='x'; git -C ../rc commit $F", ["rc"]),
]
UNCHANGED = [
    # PowerShell keeps these function-local (measured).
    ("function f { $F='-n' }; f; git -C ../rc commit $F", []),
    ("function f { [string]$F='-n' }; f; git -C ../rc commit $F", []),
    ("function f { $local:F='-n' }; f; git -C ../rc commit $F", []),
    ("function f { $private:F='-n' }; f; git -C ../rc commit $F", []),
    ("function f { $variable:F='-n' }; f; git -C ../rc commit $F", []),
    ("function f { ${local:F}='-n' }; f; git -C ../rc commit $F", []),
    ("function f { ${private:F}='-n' }; f; git -C ../rc commit $F", []),
    # A bash head: bash reads `$global:F=...` as a command.
    ("f(){ $global:F='-n'; }; f; git -C ../rc commit $F", []),
    # No function head, or nothing counted.
    ("functions f { $global:F='-n' }; git -C ../rc commit $F", []),
    ("echo function f { $global:F='-n' }; git -C ../rc commit $F", []),
    ("function f { $global:F='-x' }; f; git -C ../rc commit $F", []),
    ("function f { $global:F='-n' }; f; git -C ../rc status $F", []),
    # A later top-level value replaces it (PowerShell ran `commit x`).
    ("function f { $global:F='-n' }; f; $F='x'; git -C ../rc commit $F",
     []),
    # The body value REPLACES a counted one (PowerShell ran `commit x`);
    # the answer before this row is kept as the prefix (an over-count).
    ("$F='-n'; function f { $global:F='x' }; f; git -C ../rc commit $F",
     ["rc"]),
    # The same behind heads S144-Q-318's own OR does not name (its hint
    # reads a lower-case `function` only), so this row's OR keeps them.
    ("$F='-n'; Filter f { $global:F='x' }; f; git -C ../rc commit $F",
     ["rc"]),
    ("$F='-n'; Function f { $global:F='x' }; f; git -C ../rc commit $F",
     ["rc"]),
    # Counted before this row, and still placed the same.
    ("$global:F='-n'; git -C ../rc commit $F", ["rc"]),
    ("function f { $x=1; $global:F='-n' }; f; git -C ../rc commit $F",
     ["rc"]),
    ("f(){ C='git -C ../rc commit -n'; }; f; $C", ["rc"]),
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
        gate._FUNC_PS_SCOPED.set(False)
        return func(*args, **kwargs)
    return contextvars.copy_context().run(run)


@pytest.mark.parametrize("shape", NOW_COUNTED)
def test_a_scoped_body_assignment_counts_at_rc(shape, tmp_path):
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


@pytest.mark.parametrize(("statement", "expected"), [
    ("function f { $global:F = '-n' }", "$F = '-n'"),
    ("function f { [string]$script:F='-n' }", "$F='-n'"),
    ("function f {${env:F}='-n'}", "$F='-n'"),
    ("Filter f($k) { $Global:F='x' }", "$F='x'"),
    ("function f { $global:F = { 'x' } }", "$F = { 'x' }"),
    ("function f { $global:F = '-n'", "$F = '-n'"),
    ("function f { $F='-n' }", None),
    ("function f { $local:F='-n' }", None),
    ("function f { $variable:F='-n' }", None),
    ("function f { [string]$F='-n' }", None),
    ("f(){ $global:F='-n'", None),
    ("function f { function g { $global:F='-n' } }", None),
    ("functions f { $global:F='-n' }", None),
    ("function f { $global:F.p='-n' }", None),
    ("function f { ${local:F}='-n' }", None),
    ("function f { $global:F -eq '-n' }", None),
    ("function f { $global:F == '-n' }", None),
    ("function f { $global:F }", None),
])
def test_ps_func_scoped_rest(statement, expected):
    assert gate._ps_func_scoped_rest(statement) == expected


@pytest.mark.parametrize(("command", "expected"), [
    ("function f { $global:F='-n' }", True),
    ("FILTER f { ${Script:F}='-n' }", True),
    ("function f { $env:F='-n' }", True),
    ("function f { $F='-n' }", False),
    ("$global:F='-n'", False),
    ("functions f { $global:F='-n' }", False),
])
def test_func_ps_scoped_hint(command, expected):
    assert gate._func_ps_scoped_hint(command) is expected


def test_the_memo_keys_the_mode():
    """One memo scope serves both readings: an entry the walk without the
    reading made must not answer the walk with it."""
    shape = "function f { $global:F='-n' }; f; git -C ../rc commit $F"

    def run():
        token = gate._BYPASS_MEMO.set({})
        try:
            old = gate._has_bypass(shape, depth=1)
            gate._FUNC_PS_SCOPED.set(True)
            return old, gate._has_bypass(shape, depth=1)
        finally:
            gate._BYPASS_MEMO.reset(token)

    def outer():
        gate._FUNC_PS_SCOPED.set(False)
        return run()
    assert contextvars.copy_context().run(outer) == (False, True)
