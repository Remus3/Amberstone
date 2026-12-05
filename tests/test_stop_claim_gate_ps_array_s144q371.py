"""S144-Q-371: a PowerShell ARRAY value is held as its elements, so `$F =
'-n', 'x'; git -C <rc> commit $F` and `$F, $G = 'x', '-n', 'y'; git -C
<rc> commit $G` count at RC.

_assigned held an array value unknown (_UNSET): a single-target list
(`$F = '-n', 'x'`, `@(...)`, `(...)`, `,'-n'`), the leftovers the last
list target takes (`$F, $G = 'x', '-n', 'y'`), a copy of an array (`$F =
$X`), a compound `+=` and a chain behind it (`$F = $G += '-n'`). A list
with one non-literal value (`$F, $G = $X`) and a function body list
opened by a local target (`function f { $G, $global:F = 'x', '-n' }`)
were not read at all. A later `commit $F` read no flag: a MISS, fail
open.

Measured with Windows PowerShell 5.1 (powershell.exe -NoProfile -File,
a `git` function stub that passes `@args` to a NATIVE python argv
printer; a PowerShell-function printer shows an array as one argument,
which a native command never sees): a native command gets each element
of an array variable as its own argument (`$F = '-n', 'x'` passes `-n
x` as two); an array nested in another is one argument, its elements
joined with a space (`$X = '-n', 'x'; $F = $X, 'y'` passes `-n x` and
`y`); `@($X)` and `($X)` are X's elements; an empty element passes no
argument; `"$F"` is one argument; `+=` appends to an array, and to a
null target makes the array; a list target list spreads one array
value (`$X = 'x', '-n'; $F, $G = $X` gives G `-n`).

DECISIONS (recorded in the commit):
- A new mode (_PS_ARRAY_VALUE) as the OUTERMOST layer of both readers,
  the S144-Q-353 shape: a held array REPLACES what the walk held, so the
  walk without it is kept (OR in _has_bypass, prefix in
  _bypass_targets).
- An array is kept in VARIABLES under a key no `$NAME` can spell
  (_PS_ARRAY, as _PS_HELD), the plain value its elements joined with a
  space (PowerShell's own string form), so every other reader sees a
  string; only _held_text passes the elements as words. A later
  assignment to the name drops it (_held_kind), and a value that no
  longer matches the joined form is not read as one.
- Only literal elements, plain references and parenthesised lists of
  them are read; any other element (a subexpression, a command, a
  double-quoted expansion) leaves the statement to the walk before
  this row.
- Recorded over-counts (fail closed): `commit $F[1]` reads the whole
  array (PowerShell passes `x`).
"""
from __future__ import annotations

from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

_RC = "git -C ../rc commit"

# Run from <tmp>/caller; ../rc is RC, ../other another repo. Each ran
# `commit -n` (with other arguments) under powershell.exe 5.1.
NOW_AT_RC = [
    # The filed shapes (q445 FILINGS).
    f"$F, $G = 'x', '-n', 'y'; {_RC} $G",
    f"$F = '-n', 'x'; {_RC} $F",
    f"$X='-n'; $F, $G = $X; {_RC} $F",
    f"$F = $G += '-n'; {_RC} $F",
    f"function setf {{ $G, $global:F = 'x', '-n' }}; $F='x'; setf; "
    f"{_RC} $F",
    # Single-target array forms.
    f"$F = @('-n', 'x'); {_RC} $F",
    f"$F = ('-n', 'x'); {_RC} $F",
    f"$F = 'x', '-n'; {_RC} $F",
    f"$F = ,'-n'; {_RC} $F",
    f"$F = ,'-n', 'x'; {_RC} $F",
    f"$F = 'a b', '-n'; {_RC} $F",
    f"$F = '', '-n'; {_RC} $F",
    f'$F = "-n", 1; {_RC} $F',
    f"$F='-n','x'; {_RC} $F",
    # Copies of an array.
    f"$X = '-n', 'x'; $F = $X; {_RC} $F",
    f"$X = '-n', 'x'; $F = @($X); {_RC} $F",
    f"$F = '-n', 'x'; $global:G = $F; {_RC} $G",
    # A list spreading one array value, or taking one as an element.
    f"$X = '-n', 'x'; $F, $G = $X; {_RC} $F",
    f"$X = 'x', '-n'; $F, $G = $X; {_RC} $G",
    f"$X = 'x', '-n', 'y'; $F, $G = $X; {_RC} $G",
    f"$X = 'x', '-n'; $F, $G = $X, 'y'; {_RC} $F",
    f"$F, $G = 'x', ('-n', 'y'); {_RC} $G",
    f"$F, $G = ,'-n'; {_RC} $F",
    # `+=` on an array, on a null target, and in a chain.
    f"$F = '-n', 'x'; $F += 'y'; {_RC} $F",
    f"$F = 'x', 'y'; $F += '-n'; {_RC} $F",
    f"$F += '-n', 'x'; {_RC} $F",
    f"$G = 'x', 'y'; $F = $G += '-n'; {_RC} $F",
    f"$G = '-n', 'x'; $F = $G += 'y'; {_RC} $F",
    f"$F = $G += '-n', 'x'; {_RC} $F",
    # A chain whose value is an array.
    f"$F = $G = '-n', 'x'; {_RC} $G",
    # Scoped and typed targets.
    f"$global:F = '-n', 'x'; {_RC} $F",
    f"[string[]]$F = '-n', 'x'; {_RC} $F",
]
# PowerShell ran no flag for each (measured).
NO_BYPASS = [
    # A nested array is one argument, its elements joined.
    f"$X = '-n', 'x'; $F = $X, 'y'; {_RC} $F",
    f"$X = '-n', 'x'; $F = @($X, 'y'); {_RC} $F",
    # A later scalar replaces the array.
    f"$F = 'x', '-n'; $F = 'y'; {_RC} $F",
    # A double-quoted array is one argument.
    f"$F = '-n', 'x'; {_RC} \"$F\"",
    f"$F = '-n', 'x'; $G = \"$F\"; {_RC} $G",
    # A string `+=` an array is one string.
    f"$G = 'x'; $G += '-n', 'y'; {_RC} $G",
    # The flag only in another target.
    f"$F, $G = '-n', 'x', 'y'; {_RC} $G",
    f"$F = 'x', 'y'; {_RC} $F",
    f"$F='-n'; $F = 'x', 'y'; {_RC} $F",
]
OTHER_ONLY = [
    "$F = '-n', 'x'; git -C ../other commit $F",
    "$F, $G = 'x', '-n', 'y'; git -C ../other commit $G",
]
# Answers that must not move: an element that runs a command (its body
# is walked as before), a one-element array the walk without the reading
# already counts, and a flag the reading REPLACES (X null: PowerShell
# runs `commit` with no flag) that the walk without it keeps: kept, fail
# closed.
UNCHANGED = [
    ("$F = (git -C ../rc commit -n), 'x'", ["rc"]),
    (f"$F = @('-n'); {_RC} $F", ["rc"]),
    (f"$F='-n'; $F, $G = $X; {_RC} $F", ["rc"]),
]
# Not this row (filed S144-Q-398; PowerShell runs `commit -n`): a
# command in an array element after the first is not walked, with the
# reading on or off.
STILL_MISSES = [
    "$F = 'x', (git -C ../rc commit -n)",
]
# Recorded over-counts (fail closed): an index reads the whole array.
OVER_COUNTS = [
    f"$F = '-n', 'x'; {_RC} $F[1]",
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
    token = gate._PS_ARRAY_VALUE.set(False)
    try:
        return func(*args, **kwargs)
    finally:
        gate._PS_ARRAY_VALUE.reset(token)


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_an_array_value_counts_at_rc(shape, tmp_path):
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


@pytest.mark.parametrize("shape", STILL_MISSES)
def test_still_misses(shape):
    """Pinned so a fix flips it on purpose (S144-Q-398)."""
    assert gate._has_bypass(shape) is False
    assert _old(gate._has_bypass, shape) is False


@pytest.mark.parametrize(("statements", "name", "elements"), [
    (["$F = '-n', 'x'"], "f", ("-n", "x")),
    (["$F = ,'a'"], "f", ("a",)),
    (["$F = @('a', 'b')"], "f", ("a", "b")),
    (["$F = ,'a', 'b'"], "f", ("a", "b")),
    (["$F, $G = 'a', 'b', 'c'"], "g", ("b", "c")),
    (["$X = 'a', 'b'", "$F = $X"], "f", ("a", "b")),
    (["$X = 'a', 'b'", "$F = $X, 'c'"], "f", ("a b", "c")),
    (["$F = 'a', 'b'", "$F += 'c'"], "f", ("a", "b", "c")),
    (["$F += 'a', 'b'"], "f", ("a", "b")),
    (["$F = $G = 'a', 'b'"], "f", ("a", "b")),
    # An element nothing assigned is unknown; so is the plain value.
    (["$F = 'a', $Y"], "f", ("a", gate._UNSET)),
])
def test_assigned_holds_the_elements(statements, name, elements):
    variables = {}
    for statement in statements:
        assert gate._assigned(statement, variables) is True, statement
    assert gate._ps_array(variables, name) == elements
    assert name in variables[gate._PS_HELD]
    joined = " ".join(elements)
    assert variables[name] == (gate._UNSET if gate._UNSET in joined
                               else joined)


@pytest.mark.parametrize(("statements", "name", "value"), [
    # A spread scalar; a compound chain onto a null target.
    (["$X = 'a'", "$F, $G = $X"], "f", "a"),
    (["$X = 'a'", "$F, $G = $X"], "g", gate._UNSET),
    (["$F = $G += 'a'"], "f", "a"),
    (["$F = $G += 'a'"], "g", "a"),
])
def test_assigned_holds_a_scalar_these_forms_give(statements, name, value):
    variables = {}
    for statement in statements:
        assert gate._assigned(statement, variables) is True, statement
    assert gate._ps_array(variables, name) is None
    assert variables[name] == value


@pytest.mark.parametrize("statement", ["$F = @('a')", "$F = @()",
                                       "$F += @('a')", "$F = ('a')"])
def test_a_zero_or_one_element_paren_is_left_to_the_older_readings(
        statement):
    """S144-Q-346 / S144-Q-365 read these; no array is held."""
    variables = {}
    gate._assigned(statement, variables)
    assert gate._ps_array(variables, "f") is None
    assert gate._PS_ARRAY not in variables


def test_an_element_this_row_does_not_read_leaves_the_statement():
    """A subexpression element: S144-Q-353's reading, as before."""
    variables = {}
    assert gate._assigned("$F, $G = 'a', $(true), 'c'", variables) is True
    assert gate._ps_array(variables, "g") is None
    assert variables["g"] == gate._UNSET


@pytest.mark.parametrize("statement", [
    "$F, $G = 'a', 'b'", "$F = $G = 'a'", "$F = 'a'", "$F = $X"])
def test_a_statement_holding_no_array_is_left_to_the_older_readings(
        statement):
    """No array, and a form S144-Q-353 (or the one-target reading) reads:
    this reading records nothing, so their answer stands exactly."""
    variables = {}
    assert gate._ps_array_assigned(statement, variables) is False
    assert variables == {}


def test_no_array_and_no_hint_reads_nothing(monkeypatch):
    """The early exit: a statement no array can reach is not parsed."""
    def boom(*_args):
        raise AssertionError("parsed")
    monkeypatch.setattr(gate, "_ps_array_reads", boom)
    assert gate._ps_array_assigned("$F = $X", {"x": "a"}) is False
    with pytest.raises(AssertionError, match="parsed"):
        gate._ps_array_assigned("$F = 'a', 'b'", {})


def test_a_later_assignment_drops_the_array():
    variables = {}
    gate._assigned("$F = 'a', 'b'", variables)
    gate._assigned("$F = 'a b'", variables)
    assert gate._ps_array(variables, "f") is None
    # A value rewritten behind the walk's back is no array either.
    gate._assigned("$G = 'a', 'b'", variables)
    variables["g"] = "c"
    assert gate._ps_array(variables, "g") is None


def test_held_words_pass_each_element():
    variables = {}
    gate._assigned("$F = '-n', 'a b', ''", variables)
    assert gate._held_words("git commit $F", variables) == [
        "git", "commit", "-n", "a b"]
    assert gate._held_words('git commit "$F"', variables) == [
        "git", "commit", "-n 'a b'"]


def test_tagged_values_keep_an_array_readable():
    """S144-Q-307's own-word tagging marks each element too."""
    variables = {}
    gate._assigned("$F = '-n', 'x'", variables)
    held = gate._held_own("git commit $F", variables)
    assert held is not None
    raw, own = held
    assert raw == ["git", "commit", "-n", "x"]
    assert own == [True, True, False, False]


def test_keyword_assign_names_skip_the_array_key():
    assert gate._keyword_assign_names("$F = 'a', 'b'") == frozenset({"f"})


def test_nothing_is_held_with_the_reading_off():
    variables = {}
    _old(gate._assigned, "$F = '-n', 'x'", variables)
    assert gate._PS_ARRAY not in variables
    assert variables["f"] == gate._UNSET


def test_a_body_list_opened_by_a_local_target_is_read_under_the_mode():
    statement = "function f { $G, $global:F = 'x', '-n' }"
    assert gate._ps_func_scoped_rest(statement) == "$G, $global:F = 'x', '-n'"
    assert _old(gate._ps_func_scoped_rest, statement) is None
    # No scoped target: no body that escapes the function.
    assert gate._ps_func_scoped_rest(
        "function f { $G, $F = 'x', '-n' }") is None


@pytest.mark.parametrize("text", [
    "$F = 'a', 'b'",
    "$F=@('a')",
    "$F = ,'a'",
    "$F += 'a', 'b'",
    "$F = $G += 'a'",
    "$F, $G = $X",
])
def test_the_hint_names_each_form(text):
    assert gate._ps_array_hint(text)


@pytest.mark.parametrize("text", [
    "$F = 'a'; git $F",
    "git -C ../rc commit -n",
    "F=a,b; git $F",
    "$F == $G",
])
def test_the_hint_skips_other_forms(text):
    assert not gate._ps_array_hint(text)


def test_the_memo_key_carries_the_mode():
    """A run with the reading off must not reuse an entry a run with it on
    made (one top-level call walks both)."""
    shape = f"$F = '-n', 'x'; {_RC} $F"

    def both():
        on = gate._has_bypass(shape, depth=1)
        token = gate._PS_ARRAY_VALUE.set(False)
        try:
            off = gate._has_bypass(shape, depth=1)
        finally:
            gate._PS_ARRAY_VALUE.reset(token)
        return on, off

    assert gate._memo_scope(both) == (True, False)
