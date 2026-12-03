"""S144-Q-329: a PowerShell assignment whose target carries a scope
(`$global:F`), braces (`${F}`) or a type literal (`[string]$F`) records
its value, and a scoped reference (`$global:F`, `${global:F}`) reads the
variable it names, so `$global:F='-n'; git -C <rc> commit $global:F`
counts at RC.

_assigned read only `$NAME` and `$env:NAME` targets (_PS_ASSIGN), and
_expand only `$NAME`, `${NAME}` and `$env:NAME` references (_VAR_REF).
Every other target was read as a command, not an assignment, so the git
command PowerShell runs with the held flag was missed (a MISS, fail
open), in every spacing.

Measured with powershell.exe 5.1 (-NoProfile -File): each of these sets
the variable `$F` reads, printing `[-n]`: `$global:F='-n'`,
`$script:F`, `$local:F`, `$private:F`, `$variable:F`, `${F}`,
`${global:F}`, `${env:F}` (read as `$env:F`), `[string]$F`, `[string]
$F = '-n'`, `$global:F = '-n'`, `$global:F= '-n'`, `${F} = '-n'`,
`${F}+='-n'`, `$global:X='-'; $global:X+='n'` and `[string]$Y='-';
$Y+='n'`; scope names match in any case (`$Global:V`, `$GLOBAL:v`).
`$function:T='-n'` defines a FUNCTION (`$T` prints empty), and
`$using:R='-n'` is a parse error, so neither is read.

DECISIONS (recorded in the commit):
- A scope is read as naming the same variable as the bare name, as the
  gate already reads `$env:F` and `$F` as one: at the global scope a
  `-Command` run uses, `$global:F`, `$script:F` and `$F` are one variable.
  Alternative: model scopes. Rejected: the gate has no scope model and a
  lookup falls through to the global scope anyway. Reverses if: the gate
  gains a scope model.
- A type literal is dropped and the value recorded whatever the type
  (`[int]$P='-n'` throws in PowerShell, so that one over-counts, fail
  closed). Alternative: read [string] only. Rejected: a cast that fails
  leaves the old value and the gate cannot run the conversion. Reverses
  if: the gate gains a PowerShell type reader.
- The scoped reference is read in every command, a bash one too (`$global`
  then `:F` in bash): an over-count, fail closed. Reverses if: the walk
  learns which shell a statement runs in.
- Not read: a brace name with a space (`${my var}`), which _expand never
  read either. Reverses if: a measured shape needs it.

The fix is a mode (_PS_SCOPED_ASSIGN): True reads them, False never (the
walk before this row); it is the outermost layer of both readers, so it
needs no recording run (as S144-Q-328's _GIT_WORD_ANY_CASE). A recorded
value REPLACES the one the walk held before, so the reading is kept
monotone by construction: a top-level _has_bypass of a command that may
hold one (_PS_SCOPED_HINT) is the walk without the reading OR the walk
with it, and _bypass_targets keeps the answer without it as its prefix.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

# Run from <tmp>/caller; ../rc is RC, ../other another repo.
NOW_AT_RC = [
    # The three filed shapes (q417 FILINGS).
    "$global:F='-n'; git -C ../rc commit $global:F",
    "${F}='-n'; git -C ../rc commit $F",
    "[string]$F='-n'; git -C ../rc commit $F",
    # Every scope and drive the measurement printed `[-n]` for.
    "$global:F='-n'; git -C ../rc commit $F",
    "$script:F='-n'; git -C ../rc commit $F",
    "$local:F='-n'; git -C ../rc commit $F",
    "$private:F='-n'; git -C ../rc commit $F",
    "$variable:F='-n'; git -C ../rc commit $F",
    "$script:F='-n'; git -C ../rc commit $script:F",
    # Braces, with and without a scope or drive.
    "${F}='-n'; git -C ../rc commit ${F}",
    "${global:F}='-n'; git -C ../rc commit $F",
    "${env:F}='-n'; git -C ../rc commit $env:F",
    "${F} = '--no-verify'; git -C ../rc push ${F}",
    # Type literals, glued, spaced, qualified and stacked.
    "[string] $F = '-n'; git -C ../rc commit $F",
    "[System.String]$F='-n'; git -C ../rc commit $F",
    "[ValidateNotNull()][string]$F='-n'; git -C ../rc commit $F",
    "[string]$global:F='-n'; git -C ../rc commit $F",
    # Scope names in any case, as PowerShell reads them.
    "$Global:F='-n'; git -C ../rc commit $GLOBAL:f",
    # The reference side alone: a plain assignment read through a scope.
    "$F='-n'; git -C ../rc commit $global:F",
    "$F='-n'; git -C ../rc commit ${global:F}",
    "$F='-n'; git -C ../rc commit ${env:F}",
    # A braced scoped reference is the statement's only variable use, so
    # the walk's variable-use prechecks must read it too.
    "F=-n; r=$(git -C ../rc commit ${global:F})",
    "$F='-n'; echo (git -C ../rc commit ${global:F})",
    # Every spacing (S144-Q-316's one-side-glued forms) and the append.
    "$global:F = '-n'; git -C ../rc commit $F",
    "$global:F= '-n'; git -C ../rc commit $F",
    "$global:F ='-n'; git -C ../rc commit $F",
    "$global:F='-'; $global:F+='n'; git -C ../rc commit $F",
    "${F}+='-n'; git -C ../rc commit $F",
    "[string]$F='-'; $F+='n'; git -C ../rc commit $F",
    # Held through a second scoped assignment, and behind a cd.
    "$global:F='-n'; $script:G=$global:F; git -C ../rc commit $G",
    "$global:F='-n'; cd ../rc; git commit $F",
]
NO_BYPASS = [
    # Assigned, never run.
    "$global:F='-n'",
    "${F}='-n'; echo ${F}",
    # A held value that is no bypass flag.
    "$global:F='-m'; git -C ../rc commit $F",
    "[string]$F='-m'; git -C ../rc commit $F",
    # Assigned to another name than the one used.
    "$global:F='-n'; git -C ../rc commit $G",
    # `$function:` defines a function, not a variable (measured: `$F`
    # prints empty afterwards).
    "$function:F='-n'; git -C ../rc commit $F",
    # A member or an index is no variable assignment.
    "$global:F.x='-n'; git -C ../rc commit $F",
    "${F}[0]='-n'; git -C ../rc commit $F",
    # A word glued past the braces names no target (measured: a parse
    # error), so it is never read as `$Fx`.
    "${F}x='-n'; git -C ../rc commit $Fx",
    "$global:G='x'; ${F}x='-n'; git -C ../rc commit $Fx",
    # A typed target in a function body stays in the function's scope, as
    # a plain one does (measured: `function f { [string]$F = '-n' }; f;
    # "[$F]"` prints `[]`).
    "function f { [string]$F = '-n' }; f; git -C ../rc commit $F",
    "function f { $F = '-n' }; f; git -C ../rc commit $F",
]
OTHER_ONLY = [
    "$global:F='-n'; git -C ../other commit $F",
    "${F}='--no-verify'; git -C ../other push ${F}",
    "[string]$F='-n'; git -C ../other commit $F",
]
# Answers that must not move: the plain forms, and the OR's positive
# control (the old reading ignores the scoped assignment, so it counts the
# held `-n`; the new one replaces it with `x`, and the old count is kept).
UNCHANGED = [
    ("$F='-n'; git -C ../rc commit $F", ["rc"]),
    ("$env:F='-n'; git -C ../rc commit $env:F", ["rc"]),
    ("$F='-n'; git -C ../rc commit ${F}", ["rc"]),
    ("$F = '-n'; git -C ../rc commit $F", ["rc"]),
    ("$F='-n'; $global:F='x'; git -C ../rc commit $F", ["rc"]),
    ("${F}='x'; git -C ../rc commit -n", ["rc"]),
    # A scoped target whose value RUNS a command stays a command, as the
    # walk before this row read it (its body walked by S144-Q-141): it
    # gains no fail-closed None, so a push placed elsewhere stays there.
    ("$global:out = git -C ../rc push --no-verify", ["rc"]),
    ("$global:out = git -C ../other push --no-verify", ["other"]),
    ("${out} = git -C ../other push --no-verify", ["other"]),
    ("[string]$out = git -C ../other push --no-verify", ["other"]),
    ("$global:r = $(git -C ../rc commit -n)", ["rc"]),
    # An old fail-closed None is kept as the whole answer, as every layer
    # keeps it: the walk before this row could not place the held path.
    ("$global:D='../rc'; git -C $global:D commit -n", [None]),
]
# The reference side reads as the plain twin does at HEAD: an unknown
# head word may be empty, so the cd may run and the directory is unknown
# (S144-Q-320's `$R cd <rc>; git commit -n` -> [<caller>, None]).
TWIN = [
    ("$global:R cd ../rc; git commit -n", "$R cd ../rc; git commit -n"),
    ("${global:R} cd ../rc; git commit -n", "$R cd ../rc; git commit -n"),
]
# Over-counts recorded as decisions (fail closed; see the docstring).
OVER_COUNTS = [
    # PowerShell throws on the cast; the gate records the value anyway.
    "[int]$F='-n'; git -C ../rc commit $F",
    # Bash reads `$global` then `:F`; the scoped reading is shell-blind.
    "F=-n; git -C ../rc commit $global:F",
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _old(func, *args, **kwargs):
    """FUNC(*ARGS) with the scoped reading off: the walk before this row
    (the gate's memo lives for one top-level call, so the mode reaches the
    whole walk)."""
    token = gate._PS_SCOPED_ASSIGN.set(False)
    try:
        return func(*args, **kwargs)
    finally:
        gate._PS_SCOPED_ASSIGN.reset(token)


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_a_scoped_target_counts_at_rc(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert "rc" in _names(gate._bypass_targets(shape, caller))
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_each_new_count_was_a_miss_before_this_row(shape, tmp_path):
    """The reading is what counts them: with it off, none counts."""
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


@pytest.mark.parametrize(("shape", "twin"), TWIN)
def test_a_scoped_reference_reads_as_its_plain_twin(shape, twin, tmp_path):
    caller, _ = _repos(tmp_path)
    assert _names(gate._bypass_targets(shape, caller)) == ["caller", None]
    assert _names(gate._bypass_targets(twin, caller)) == ["caller", None]
    # Before this row the scoped head word was read as `$global` then
    # `:R`, a word that is never empty, so the cd was read as not run.
    assert _names(_old(gate._bypass_targets, shape, caller)) == ["caller"]


@pytest.mark.parametrize("shape", OVER_COUNTS)
def test_recorded_over_counts(shape, tmp_path):
    """Decisions, not defects: each counts at RC (fail closed)."""
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


def test_the_or_keeps_a_count_the_new_reading_drops(tmp_path):
    """With the reading ON ALONE (no OR), the replaced value drops the
    count: the OR, not the reading, keeps it."""
    shape = "$F='-n'; $global:F='x'; git -C ../rc commit $F"
    token = gate._PS_SCOPED_ASSIGN.set(True)
    try:
        assert gate._memo_scope(gate._has_bypass_ps_scoped_walk, shape,
                                True, True, True) is False
    finally:
        gate._PS_SCOPED_ASSIGN.reset(token)
    assert gate._has_bypass(shape) is True


@pytest.mark.parametrize("text", [
    "$global:F='-n'",
    "${F}='-n'",
    "[string]$F='-n'",
    "git commit ${global:F}",
    "$Script:F=1",
])
def test_the_hint_names_each_form(text):
    assert gate._PS_SCOPED_HINT.search(text)


@pytest.mark.parametrize("text", [
    "$F='-n'; git commit $F",
    "$env:F='-n'",
    "git commit -m 'x'",
    # A plain braced reference reads the same either way (no extra walk).
    "F=-n; git -C ../rc commit ${F}",
])
def test_the_hint_skips_plain_forms(text):
    assert gate._PS_SCOPED_HINT.search(text) is None


def test_the_memo_key_carries_the_mode():
    """A run with the reading off must not reuse an entry a run with it on
    made (one top-level call walks both)."""
    shape = "$global:F='-n'; git -C ../rc commit $F"

    def both():
        on = gate._has_bypass(shape, depth=1)
        token = gate._PS_SCOPED_ASSIGN.set(False)
        try:
            off = gate._has_bypass(shape, depth=1)
        finally:
            gate._PS_SCOPED_ASSIGN.reset(token)
        return on, off

    assert gate._memo_scope(both) == (True, False)
