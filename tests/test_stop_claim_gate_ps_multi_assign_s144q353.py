"""S144-Q-353: a PowerShell assignment with several targets or a chain is
recorded, so `$F, $G = '-n', 'x'; git -C <rc> commit $F` and `$F = $G =
'-n'; git -C <rc> commit $F` count at RC.

_assigned read only one `$NAME` target: `$F, $G = '-n', 'x'` was no
assignment at all (nothing recorded), and `$F = $G = '-n'` held F as
the unknown of a several-word value (_UNSET) and G not at all, so a
later `commit $F` read no flag: a MISS, fail open.

Measured with Windows PowerShell 5.1 (powershell.exe -NoProfile -File,
a `git` function stub that prints its arguments through a native
python argv printer): each NOW_AT_RC shape ran `commit -n` (one ran
`commit --no-verify`). Targets take the values in order; a target with
no value left gets `$null` (no argument); the LAST target takes every
value left over as an array (`$F, $G = 'x', '-n', 'y'` passes `-n y`
for `$G`); the right side is evaluated before any target is set (`$G =
'-n'; $F, $G = $G, 'x'` gives F `-n`); a parenthesised list (`('-n',
'x')`, `@('-n', 'x')`) is split like a bare one; one value is not split
(`$F, $G = '-n'` gives F `-n`, G `$null`); a chain sets every target to
the one value (`$F = $G = $H = '-n'`), assigned right to left; a
scoped, braced, typed or env target works as its single-target twin.

DECISIONS (recorded in the commit):
- A new mode (_PS_MULTI_ASSIGN) with its own OR layer in _has_bypass and
  prefix layer in _bypass_targets, the S144-Q-329 shape: a recorded
  value REPLACES what the walk held, so the old answer is kept.
  Alternative: fold it into S144-Q-329's mode. Rejected: one fact per
  kill switch, and plain `$F, $G` targets are no scoped reading.
- A value list that is not literal is not split: one value that is no
  quoted string or number (`$F, $G = $X`, X possibly an array) and a
  value list for the last target that holds the leftovers (an array)
  are read as before or held unknown, and filed (S144-Q-371) with the
  single-target array value `$F = '-n', 'x'` and a compound operator in
  a chain (`$F = $G += '-n'`).
- `$F = '-n'; $F, $G = 'x', 'y'; git -C <rc> commit $F` (PowerShell runs
  `commit x`) keeps its old count: the walk without the reading counts
  it and the OR keeps it (fail closed), as every replacing reading's
  layer does.
- A function body (S144-Q-339's reading) may open with a scoped list
  (`function f { $global:F, $global:G = '-n', 'x' }`), measured: called,
  PowerShell sets each scoped target. A body chain with a local target
  (`$global:F = $G = '-n'`) records G as well, an over-count (fail
  closed) of the class the walk already has for `function f {
  $global:F = '-n'; $G = '-n' }`. Not read: a list opened by a local
  target (`$G, $global:F = ...`).
- Measuring trap: a PowerShell function named like a built-in alias
  (`h`, `ft`, `fw`) is never called (the alias wins), so each body
  shape here uses a `set*` name.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

_RC = "git -C ../rc commit"

# Run from <tmp>/caller; ../rc is RC, ../other another repo. Each ran
# `commit -n` (or `--no-verify`) under powershell.exe 5.1.
NOW_AT_RC = [
    # The two filed shapes (q434 FILINGS).
    f"$F, $G = '-n', 'x'; {_RC} $F",
    f"$F = $G = '-n'; {_RC} $F",
    # The chain's inner target, a third link, a long flag.
    f"$F = $G = '-n'; {_RC} $G",
    f"$F = $G = $H = '-n'; {_RC} $F",
    f"$F = $G = '--no-verify'; {_RC} $G",
    # Spacing.
    f"$F,$G='-n','x'; {_RC} $F",
    f'$F , $G = "-n" , "x"; {_RC} $F',
    f"$F= $G ='-n'; {_RC} $F",
    f"$F, $G = \"-n\", 'x' ; {_RC} $F",
    # Order: the second target, a replaced value, two references.
    f"$G, $F = 'x', '-n'; {_RC} $F",
    f"$F, $G = 'x', '-n'; {_RC} $G",
    f"$F='x'; $F, $G = '-n', 'x'; {_RC} $F",
    f"$F, $G = '-n', 'x'; {_RC} $G $F",
    # Fewer values than targets; one literal value.
    f"$F, $G, $H = 'x', '-n'; {_RC} $G",
    f"$F, $G = '-n'; {_RC} $F",
    # The right side is evaluated before a target is set.
    f"$G='-n'; $F, $G = $G, 'x'; {_RC} $F",
    f"$X='-n'; $F, $G = $X, 'x'; {_RC} $F",
    # A parenthesised list is split; a quoted comma is text; a number.
    f"$F, $G = ('-n', 'x'); {_RC} $F",
    f"$F, $G = @('-n', 'x'); {_RC} $F",
    f"$F, $G = 'a,b', '-n'; {_RC} $G",
    f"$F, $G = 1, '-n'; {_RC} $G",
    # Scoped, braced, typed and env targets (S144-Q-329's twins).
    f"$global:F, $global:G = '-n', 'x'; {_RC} $F",
    f"$F = $global:G = '-n'; {_RC} $G",
    f"$env:F, $G = '-n', 'x'; {_RC} $env:F",
    f"${{F}}, $G = '-n', 'x'; {_RC} $F",
    f"[string]$F, [string]$G = '-n', 'x'; {_RC} $F",
    # A scoped list opening a called function body (S144-Q-339's
    # reading), behind a brace head too (S144-Q-352's).
    f"function setf {{ $global:F, $global:G = '-n', 'x' }}; $F='x'; "
    f"setf; {_RC} $F",
    f"function setg {{ $global:F, $global:G = 'x', '-n' }}; $G='x'; "
    f"setg; {_RC} $G",
    f"if ($true) {{ function seth {{ $global:F, $global:G = '-n', 'x' }}"
    f" }}; $F='x'; seth; {_RC} $F",
    f"function seti {{ $script:F, $env:G = '-n', 'x' }}; $F='x'; seti; "
    f"{_RC} $F",
    f"function setj {{ [string]$global:F, $global:G = '-n', 'x' }}; "
    f"$F='y'; setj; {_RC} $F",
]
# PowerShell ran no flag for each (measured).
NO_BYPASS = [
    f"$F, $G = 'x', '-n'; {_RC} $F",
    f"$F = $G = 'x'; {_RC} $F",
    f"$F, $G, $H = '-n', 'x'; {_RC} $H",
    f"$F, $G = 'x', '-n', 'y'; {_RC} $F",
    f"$F, $G = '-n', 'x'; {_RC} '$F'",
    f"$F='-n'; $F = $G = 'x'; {_RC} $F",
    # A body list that sets no flag, and one never called.
    f"function setk {{ $global:F, $global:G = 'x', '-n' }}; $F='x'; "
    f"setk; {_RC} $F",
    f"function setl {{ $global:F, $global:G = '-n', 'x' }}; $F='x'; "
    f"{_RC} $F",
]
OTHER_ONLY = [
    "$F, $G = '-n', 'x'; git -C ../other commit $F",
    "$F = $G = '-n'; git -C ../other commit $G",
]
# Answers that must not move: a value that runs a command (its body is
# walked as before), and a replaced flag the walk without the reading
# counts (PowerShell runs `commit x`: kept, fail closed).
UNCHANGED = [
    ("$F, $G = (git -C ../rc commit -n), 'x'", ["rc"]),
    ("$F = $G = (git -C ../rc commit -n)", ["rc"]),
    (f"$F='-n'; $F, $G = 'x', 'y'; {_RC} $F", ["rc"]),
]
# A recorded over-count (fail closed): a chain in a function body
# records its function-local target too, so `commit $G` counts where
# PowerShell runs `commit x` (G is local to setm), as the walk already
# does for `function f { $global:F = '-n'; $G = '-n' }` on the base.
OVER_COUNTS = [
    f"function setm {{ $global:F = $G = '-n' }}; $G='x'; setm; {_RC} $G",
]
# Filed as S144-Q-371 (PowerShell ran `commit -n` for each); read since
# S144-Q-371 (tests/test_stop_claim_gate_ps_array_s144q371.py).
FILED_S144Q371 = [
    # The last target takes the leftovers as an array.
    f"$F, $G = 'x', '-n', 'y'; {_RC} $G",
    # A single-target array value.
    f"$F = '-n', 'x'; {_RC} $F",
    # One value that is no literal (X may be an array: it is split).
    f"$X='-n'; $F, $G = $X; {_RC} $F",
    # A compound operator in a chain.
    f"$F = $G += '-n'; {_RC} $F",
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _old(func, *args, **kwargs):
    """FUNC(*ARGS) with the reading off: the walk before this row (the
    gate's memo lives for one top-level call, so the mode reaches the
    whole walk)."""
    token = gate._PS_MULTI_ASSIGN.set(False)
    try:
        return func(*args, **kwargs)
    finally:
        gate._PS_MULTI_ASSIGN.reset(token)


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_a_multi_or_chain_assignment_counts_at_rc(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["rc"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_each_new_count_was_a_miss_before_this_row(shape, tmp_path):
    """The reading is what counts them: with it off, none counts."""
    caller, rc_common = _repos(tmp_path)
    assert _old(gate._has_bypass, shape) is False
    assert _old(gate._bypass_targets, shape, caller) == []
    assert _old(gate._bypass_hits_rc, shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", NOW_AT_RC + OTHER_ONLY)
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
    """A decision, not a defect: it counts at RC (fail closed)."""
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


def test_a_body_list_is_read_only_under_the_mode():
    statement = "function f { $global:F, $global:G = '-n', 'x' }"
    assert gate._ps_func_scoped_rest(statement) == (
        "$F, $global:G = '-n', 'x'")
    assert _old(gate._ps_func_scoped_rest, statement) is None
    # A local target opening the list is no S144-Q-339 body here; S144-Q-371
    # reads it under its own mode (its test file).
    token = gate._PS_ARRAY_VALUE.set(False)
    try:
        assert gate._ps_func_scoped_rest(
            "function f { $G, $global:F = 'x', '-n' }") is None
    finally:
        gate._PS_ARRAY_VALUE.reset(token)


@pytest.mark.parametrize("shape", FILED_S144Q371)
def test_the_filed_residue_counts_since_s144q371(shape, tmp_path):
    """S144-Q-371 reads these (its own mode, its own test file): each
    counts at RC; with its mode off, this row's answer (no count)."""
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["rc"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True
    token = gate._PS_ARRAY_VALUE.set(False)
    try:
        assert gate._has_bypass(shape) is False
        assert gate._bypass_targets(shape, caller) == []
    finally:
        gate._PS_ARRAY_VALUE.reset(token)


@pytest.mark.parametrize(("statement", "held"), [
    ("$F, $G = '-n', 'x'", {"f": "-n", "g": "x"}),
    ("$F,$G='-n','x'", {"f": "-n", "g": "x"}),
    ("$F = $G = '-n'", {"f": "-n", "g": "-n"}),
    ("$F = $G = $H = 'v'", {"f": "v", "g": "v", "h": "v"}),
    ("$F, $G, $H = 'a', 'b'", {"f": "a", "g": "b", "h": gate._UNSET}),
    ("$F, $G = 'a'", {"f": "a", "g": gate._UNSET}),
    ("$F, $G = 'a', 'b', 'c'", {"f": "a", "g": gate._UNSET}),
    ("$F, $G = ('a', 'b')", {"f": "a", "g": "b"}),
    ("$F, $G = @('a', 'b')", {"f": "a", "g": "b"}),
    ("$F, $G = 'a,b', \"c,d\"", {"f": "a,b", "g": "c,d"}),
    ("$F, $G = 'a b', 1", {"f": "a b", "g": "1"}),
    ("$global:F, ${G} = 'a', 'b'", {"f": "a", "g": "b"}),
    ("$env:F = [string]$G = 'a'", {"f": "a", "g": "a"}),
    ("$F, $G = $(true), 'b'", {"f": gate._UNSET, "g": "b"}),
])
def test_assigned_records_each_target(statement, held):
    """With S144-Q-371's mode off: the leftovers are _UNSET here (that row
    holds them as an array)."""
    variables = {}
    token = gate._PS_ARRAY_VALUE.set(False)
    try:
        assert gate._assigned(statement, variables) is True
    finally:
        gate._PS_ARRAY_VALUE.reset(token)
    for name, value in held.items():
        assert variables[name] == value, name
        assert name in variables[gate._PS_HELD], name


def test_the_right_side_is_read_before_a_target_is_set():
    variables = {}
    gate._assigned("$F = 'a'", variables)
    gate._assigned("$G = 'b'", variables)
    assert gate._assigned("$F, $G = $G, $F", variables) is True
    assert (variables["f"], variables["g"]) == ("b", "a")


@pytest.mark.parametrize("statement", [
    # One target, a non-literal single value, a compound chain, an
    # index or member target, an empty item, a chain behind a list.
    "$F = 'a'",
    "$F, $G = $X",
    "$F = $G += 'a'",
    "$F[0], $G = 'a', 'b'",
    "$F.p, $G = 'a', 'b'",
    "$F, $G = 'a', , 'b'",
    "$F, $G = 'a',",
    "$F, $G = $H = 'a'",
    "$F, = 'a'",
    "$F, $G == 'a'",
    "git $F, $G = 'a'",
])
def test_ps_multi_reads_skips_other_forms(statement):
    assert gate._ps_multi_reads(statement) is None


def test_scoped_targets_need_the_scoped_reading():
    """With S144-Q-329's reading off, only a plain or env target is one."""
    token = gate._PS_SCOPED_ASSIGN.set(False)
    try:
        assert gate._ps_multi_reads("$global:F, $G = 'a', 'b'") is None
        assert gate._ps_multi_reads("$env:F, $G = 'a', 'b'") is not None
    finally:
        gate._PS_SCOPED_ASSIGN.reset(token)
    assert gate._ps_multi_reads("$global:F, $G = 'a', 'b'") is not None


def test_assigned_records_only_under_the_mode():
    variables = {}
    assert _old(gate._assigned, "$F, $G = '-n', 'x'", variables) is False
    assert "f" not in variables
    chained = {}
    _old(gate._assigned, "$F = $G = '-n'", chained)
    assert chained["f"] == gate._UNSET
    assert "g" not in chained


@pytest.mark.parametrize("text", [
    "$F, $G = 'a', 'b'",
    "$F,$G='a'",
    "$F = $G = 'a'",
    "$F=[string]$G='a'",
    "${F}, $G = 1",
    "$global:F = $global:G = 1",
])
def test_the_hint_names_each_form(text):
    assert gate._ps_multi_hint(text)


@pytest.mark.parametrize("text", [
    "$F = 'a'; git $F",
    "$F == $G",
    "git -C ../rc commit -n",
    "F=a; G=b; $F",
])
def test_the_hint_skips_other_forms(text):
    assert not gate._ps_multi_hint(text)


def test_the_memo_key_carries_the_mode():
    """A run with the reading off must not reuse an entry a run with it on
    made (one top-level call walks both)."""
    shape = f"$F, $G = '-n', 'x'; {_RC} $F"

    def both():
        on = gate._has_bypass(shape, depth=1)
        token = gate._PS_MULTI_ASSIGN.set(False)
        try:
            off = gate._has_bypass(shape, depth=1)
        finally:
            gate._PS_MULTI_ASSIGN.reset(token)
        return on, off

    assert gate._memo_scope(both) == (True, False)
