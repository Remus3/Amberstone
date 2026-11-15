"""S144-Q-308: an assignment-only statement that APPENDS to a variable
(`C+=' -n'`, PowerShell `$C += ' -n'`) updates the value the walk holds,
so `C='git -C <rc> commit'; C+=' -n'; $C` counts at RC.

_assigned recorded `NAME=VALUE` statements only (bash) and `$NAME = VALUE`
(PowerShell); an append statement was not an assignment to it, so the
held value stayed as it was (or unset) and the git command bash runs was
missed (a MISS, fail open). Measured in Git Bash with an echo twin:
`C='echo RAN commit'; C+=' -n'; $C` prints `RAN commit -n`; an unset name
appends to the empty string (`unset C; C+='echo RAN2'; $C` prints `RAN2`,
also behind `export`); `C+=x` glues onto the old value (`RAN5x`); `C+="
$C"` reads the old value first; `a=1 C+='..'` records both. An array
append (`C+=(b)`) leaves `$C` (element 0) as it was (`RAN7 a`).
PowerShell 5.1: `$F='-'; $F+='n'` gives `-n`, `$G+='x'` (unset) gives
`x`, `$H += ' n'` and `$I+= 'b'` append too, `$env:E1 += 'q'` gives `q`.

DECISION (recorded in the commit): an append to a name the walk has not
recorded appends to "" - what bash and PowerShell do with an unset name
(measured above). Alternative: append to _UNSET (the walk's unknown
value). Rejected: it glues the unknown marker onto the value's first
word, so `C+='git -C <rc> commit -n'; $C` (the filed shape) would stay a
miss, and the layer below keeps every answer before this row a prefix,
so "" can only ADD a count, never drop one. Reverses if: the gate starts
reading the caller's environment for unrecorded names.

The fix is a mode (_APPEND_ASSIGN): True records appends, False never
(the walk before this row), a list records that one was skipped. An
append CAN change an old answer (`C+=x` turns `-n` into `-nx`), so the
reading is kept monotone by construction, not by enumeration: a top-level
_has_bypass of a command holding `+=` is the walk without appends OR the
walk with them, and _bypass_targets keeps the answer without them as its
prefix and appends only targets it does not name yet.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

# Run from <tmp>/caller; ../rc is RC, ../other another repo.
NOW_AT_RC = [
    # The filed shapes (q403 FILINGS).
    "C='git -C ../rc commit'; C+=' -n'; $C",
    "C+='git -C ../rc commit -n'; $C",
    "export C+='git -C ../rc commit -n'; $C",
    # Built a word at a time, behind wrappers and prefixes.
    "C='git -C ../rc'; C+=' commit -n'; sudo $C",
    "C='git -C ../rc'; C+=' commit'; C+=' -n'; $C",
    "C='git -C ../rc commit'; C+=' -n'; a=1 $C",
    "C='git -C ../rc commit'; C+=' -n'; nohup $C",
    "C='git'; C+=' -C ../rc commit -n'; $C",
    "C=git; C+=' -C ../rc commit -n'; $C",
    # A flag built a character at a time.
    "F=-; F+=n; git -C ../rc commit $F",
    "F=--no-; F+=verify; git -C ../rc push $F",
    # Several appends in one statement, and one beside a plain assignment.
    "a=1 C+='git -C ../rc commit -n'; $C",
    "C=git; C+=' -C ../rc' D=1; C+=' commit -n'; $C",
    # A held whole command in a substitution, after the append.
    "C='git -C ../rc commit'; C+=' -n'; r=$($C)",
    # PowerShell appends, every spacing form.
    "$F='-'; $F+='n'; git -C ../rc commit $F",
    "$F='-'; $F += 'n'; git -C ../rc commit $F",
    "$F='-'; $F+= 'n'; git -C ../rc commit $F",
    "$F+='-n'; git -C ../rc commit $F",
    "$env:F='-'; $env:F+='n'; git -C ../rc commit $env:F",
]
NO_BYPASS = [
    # The appended value never runs as a command.
    "C='git -C ../rc commit'; C+=' -n'",
    "C='git -C ../rc commit'; C+=' -n'; echo $C",
    "C='git -C ../rc commit'; C+=' -m x'; $C",
    # An array append leaves `$C` (element 0) as it was (measured).
    "C='git -C ../rc commit'; C+=(-n); $C",
    "C='git -C ../rc commit'; C+=( -n ); $C",
    # Not an append word: bash runs it as a command name.
    "C='git -C ../rc commit'; C++=' -n'; $C",
    "C='git -C ../rc commit'; 1C+=' -n'; $C",
    "C='git -C ../rc commit'; C-=' -n'; $C",
    # A quoted append is one word: no such command, no assignment.
    "C='git -C ../rc commit'; 'C+= -n'; $C",
    # Appended to another name than the one run.
    "C='git -C ../rc commit'; D+=' -n'; $C",
]
OTHER_ONLY = [
    "C='git -C ../other commit'; C+=' -n'; $C",
    "F=-; F+=n; git -C ../other commit $F",
    "$F='-'; $F+='n'; git -C ../other commit $F",
]
EXACT = [
    ("C='git -C ../rc commit'; C+=' -n'; $C", ["rc"]),
    ("C='git commit'; C+=' -n'; cd ../rc; $C", ["rc"]),
    ("F=-; F+=n; git -C ../rc commit $F", ["rc"]),
    # A PowerShell command assignment is placed as its `=` twin is
    # (`$out = git -C ../rc push --no-verify` -> [rc, None]).
    ("$out += git -C ../rc push --no-verify", ["rc", None]),
    # Two statements, one placed before this row: the new one is appended.
    ("git -C ../other commit -n; C='git -C ../rc'; C+=' commit -n'; $C",
     ["other", "rc"]),
]
# Answers that must not move.
UNCHANGED = [
    ("C='git -C ../rc commit'; C=$C' -n'; $C", ["rc"]),
    ("C='git -C ../rc commit -n'; $C", ["rc"]),
    ("D='x git -C ../rc commit -n'; a+=$D", ["rc"]),
    ("r+=$(git -C ../rc commit -n)", ["rc"]),
    ("C='git -C ../rc commit -n'; a+=1 $C", ["rc"]),
    ("C=' -n'; C+=\"$C\"; git -C ../rc commit $C", ["rc"]),
]
# Before this row these counted; an append changes the value, but the
# old answer is kept (monotone), so they still count where they did.
KEPT = [
    ("C='git -C ../rc commit -n'; C+=x; $C", ["rc"]),
    ("C='git -C ../rc commit -n'; C+=' -m x'; $C", ["rc"]),
    ("$C='git -C ../rc commit -n'; $C+='x'; & $C", None),
    # No flag in the raw text, so only the walk without appends counts it
    # (the walk with them reads `--no-verifyx`).
    ("A=--no-; B=verify; F=$A$B; F+=x; git -C ../rc push $F", ["rc"]),
]


def test_the_walk_with_appends_alone_would_drop_a_count():
    """Positive control for KEPT's last row: the walk with appends alone
    misses it, so the OR in _has_bypass is what keeps it counted."""
    shape = "A=--no-; B=verify; F=$A$B; F+=x; git -C ../rc push $F"
    assert gate._memo_scope(gate._memo_has_bypass, shape, 0, True, True,
                            True, ()) is False
    assert _old(gate._has_bypass, shape) is True
    assert gate._has_bypass(shape) is True


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _old(func, *args, **kwargs):
    """FUNC(*ARGS) with appends never recorded: the walk before this row
    (the gate's memo lives for one top-level call, so the mode reaches
    the whole walk)."""
    token = gate._APPEND_ASSIGN.set(False)
    try:
        return func(*args, **kwargs)
    finally:
        gate._APPEND_ASSIGN.reset(token)


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_an_appended_value_counts_at_rc(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert "rc" in _names(gate._bypass_targets(shape, caller))
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_the_old_answer_missed_it(shape, tmp_path):
    """The red half: the walk before this row did not count it."""
    caller, rc_common = _repos(tmp_path)
    assert _old(gate._has_bypass, shape) is False
    assert _old(gate._bypass_targets, shape, caller) == []
    assert _old(gate._bypass_hits_rc, shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", NO_BYPASS)
def test_no_bypass_stays_uncounted(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is False
    assert gate._bypass_targets(shape, caller) == []
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", OTHER_ONLY)
def test_an_append_off_rc_does_not_count(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["other"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize(("shape", "expected"), EXACT + UNCHANGED)
def test_each_statement_is_placed_where_it_runs(shape, expected, tmp_path):
    caller, _rc_common = _repos(tmp_path)
    assert _names(gate._bypass_targets(shape, caller)) == expected


@pytest.mark.parametrize(("shape", "expected"), UNCHANGED)
def test_the_old_answer_already_held_these(shape, expected, tmp_path):
    caller, _rc_common = _repos(tmp_path)
    assert _names(_old(gate._bypass_targets, shape, caller)) == expected


@pytest.mark.parametrize(("shape", "expected"), KEPT)
def test_a_value_an_append_changes_keeps_its_old_count(shape, expected,
                                                       tmp_path):
    caller, rc_common = _repos(tmp_path)
    old_hit = _old(gate._bypass_hits_rc, shape, caller, rc_common)
    assert gate._has_bypass(shape) is _old(gate._has_bypass, shape)
    assert gate._bypass_hits_rc(shape, caller, rc_common) is old_hit
    old = _names(_old(gate._bypass_targets, shape, caller))
    if expected is not None:
        assert old == expected
    assert _names(gate._bypass_targets(shape, caller))[:len(old)] == old


@pytest.mark.parametrize(
    "shape",
    NOW_AT_RC + NO_BYPASS + OTHER_ONLY
    + [shape for shape, _expected in EXACT + UNCHANGED + KEPT],
)
def test_counts_only_grow(shape, tmp_path):
    """_has_bypass and _bypass_hits_rc can only gain a count, and the
    answer before this row is a prefix of the answer."""
    caller, rc_common = _repos(tmp_path)
    if _old(gate._has_bypass, shape):
        assert gate._has_bypass(shape) is True
    if _old(gate._bypass_hits_rc, shape, caller, rc_common):
        assert gate._bypass_hits_rc(shape, caller, rc_common) is True
    old = _names(_old(gate._bypass_targets, shape, caller))
    new = _names(gate._bypass_targets(shape, caller))
    assert new[:len(old)] == old


@pytest.mark.parametrize("template", [
    "D='x git -C ../rc commit -n'; a{eq}$D",
    "a{eq}'git -C ../rc commit -n'; $a",
    "a{eq}'git -C ../rc commit -n'; sudo $a",
    "export a{eq}'git -C ../other commit -n'; $a",
    "F{eq}-n; git -C ../rc commit $F",
    "F{eq}-n; git -C ../rc commit -m x",
    "a{eq}1 F{eq}-n; git -C ../rc commit $F",
])
def test_an_append_to_an_unrecorded_name_reads_as_its_plain_twin(
        template, tmp_path):
    """The DECISION: an unrecorded name appends to "", so the append
    answers exactly as its `=` twin."""
    caller, rc_common = _repos(tmp_path)
    plain = template.format(eq="=")
    append = template.format(eq="+=")
    assert gate._has_bypass(append) is gate._has_bypass(plain)
    assert (_names(gate._bypass_targets(append, caller))
            == _names(gate._bypass_targets(plain, caller)))
    assert (gate._bypass_hits_rc(append, caller, rc_common)
            is gate._bypass_hits_rc(plain, caller, rc_common))


@pytest.mark.parametrize(("statement", "before", "after"), [
    ("C+=' -n'", {"c": "git commit"}, {"c": "git commit -n"}),
    ("C+=x", {}, {"c": "x"}),
    ("export C+=x", {}, {"c": "x"}),
    ("a=1 C+=x", {"c": "y"}, {"a": "1", "c": "yx"}),
    ("C+=x C+=y", {}, {"c": "xy"}),
    ("C+=\"$C\"", {"c": "a"}, {"c": "aa"}),
    ("C+=$D", {"c": "a"}, {"c": "a" + gate._UNSET}),
    ("$F+='n'", {"f": "-"}, {"f": "-n"}),
    ("$F += 'n'", {"f": "-"}, {"f": "-n"}),
    ("$F+= 'n'", {"f": "-"}, {"f": "-n"}),
    ("$env:F += 'n'", {}, {"f": "n"}),
    # As `$F = a b` is: more than one word is a value the walk cannot read.
    ("$F += a b", {"f": "-"}, {"f": "-" + gate._UNSET}),
    ("$F+=", {"f": "-"}, {"f": "-"}),
])
def test_the_append_is_recorded(statement, before, after):
    variables = dict(before)
    assert gate._assigned(statement, variables) is True
    variables.pop(gate._PS_HELD, None)
    assert variables == after


@pytest.mark.parametrize("statement", [
    "C+=(b)",
    "C+=( b )",
    "a=1 C+=(b)",
    "C++=x",
    "1C+=x",
    "C-=x",
])
def test_not_an_append_is_not_recorded(statement):
    variables = {"c": "a", "f": "-"}
    assert gate._assigned(statement, variables) is False
    assert variables == {"c": "a", "f": "-"}


def test_the_old_walk_never_records_an_append():
    """Positive control for _old: with the mode False, an append is no
    assignment; with it recording, the skip is noted and nothing moves."""
    variables = {"c": "a"}
    assert _old(gate._assigned, "C+=x", variables) is False
    assert variables == {"c": "a"}
    seen = []
    token = gate._APPEND_ASSIGN.set(seen)
    try:
        assert gate._assigned("C+=x", variables) is False
    finally:
        gate._APPEND_ASSIGN.reset(token)
    assert variables == {"c": "a"} and seen == ["append"]
    # A plain assignment is recorded in every mode.
    assert _old(gate._assigned, "C=x", variables) is True
    assert variables["c"] == "x"
    assert gate._APPEND_ASSIGN.get() is True
