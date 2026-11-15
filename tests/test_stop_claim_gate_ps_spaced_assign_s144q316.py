"""S144-Q-316: a PowerShell assignment whose value is the NEXT word after
`$NAME=` (`$F= '-n'`) records that value, so `$F= '-n'; git -C <rc>
commit $F` counts at RC.

_assigned read `$NAME=VALUE` (one word) and `$NAME = VALUE` (the `=` a
word of its own), but `$F= '-n'` tokenizes as `$F=` then `-n`: the `=`
glued to the name with the value split off. The first word's value group
is the empty string, so the walk held "" and the git command PowerShell
runs was missed (a MISS, fail open).

Measured with powershell.exe 5.1 (-NoProfile -Command): `$F= '-n';
"[$F]"` prints `[-n]`; so do `$F= "-n"`, `$F=<TAB>'-n'`, `$F= '-n' ;`
and `$env:F9= '-n'; "[$env:F9]"`. `$F= 'a' 'b'` is a parse error (nothing
runs). `$F= -n` runs `-n` as a command (not recognized), as `$F = -n`
does.

Same root, swept in this row: the operator glued to the VALUE side
instead. `$F ='-n'` and `$F='-'; $F +='n'` both print `[-n]` (measured,
5.1); before this row _assigned read neither as an assignment at all.
Not the same root, filed separately: a scope, brace or type target
(`$global:F`, `${F}`, `[string]$F`) misses in every spacing.

DECISION (recorded in the commit): `$NAME= VALUE...` is read exactly as
its spaced twin `$NAME = VALUE...` already is - one value word recorded,
more than one _UNSET. Alternative: model PowerShell's expression grammar
(an unquoted `-n` value runs a command; `$A+'n'` concatenates). Rejected:
the twin reading already counts `$F = -n` (an over-count, fail closed),
and a different reading for one spacing would make the two forms
disagree. Reverses if: the gate gains a PowerShell expression reader for
the spaced twin.

The fix is a mode (_PS_SPACED_ASSIGN): True records the next word, False
never (the walk before this row, which held ""), a list records that one
was skipped. The new value REPLACES the "" the walk held before, so the
reading is kept monotone by construction, as S144-Q-315 keeps its own: a
top-level _has_bypass of a command that may hold `$NAME= ` is the walk
without the reading OR the walk with it, and _bypass_targets keeps the
answer without it as its prefix.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

# Run from <tmp>/caller; ../rc is RC, ../other another repo.
NOW_AT_RC = [
    # The filed shape (q407 FILINGS).
    "$F= '-n'; git -C ../rc commit $F",
    # Every quoting and blank the measurement printed `[-n]` for.
    "$F= \"-n\"; git -C ../rc commit $F",
    "$F=\t'-n'; git -C ../rc commit $F",
    "$F=  '-n'; git -C ../rc commit $F",
    "$F= '-n' ; git -C ../rc commit $F",
    "$F= -n; git -C ../rc commit $F",
    # A drive-qualified name, and the other bypass flag.
    "$env:F= '-n'; git -C ../rc commit $env:F",
    "$F= '--no-verify'; git -C ../rc push $F",
    # Held through a second spaced assignment, and behind a cd.
    "$F= '-n'; $G= $F; git -C ../rc commit $G",
    "$F= '-n'; cd ../rc; git commit $F",
    # Case-insensitive names, as PowerShell reads them.
    "$F= '-n'; git -C ../rc commit $f",
    # Same root, the other side glued (sibling sweep): `$F ='-n'` and the
    # append `$F +='n'` (measured: both print `[-n]`).
    "$F ='-n'; git -C ../rc commit $F",
    "$F =\"-n\"; git -C ../rc commit $F",
    "$env:F ='-n'; git -C ../rc commit $env:F",
    "$F ='--no-verify'; git -C ../rc push $F",
    "$F='-'; $F +='n'; git -C ../rc commit $F",
    "$F +='-n'; git -C ../rc commit $F",
]
NO_BYPASS = [
    # Assigned, never run.
    "$F= '-n'",
    "$F= '-n'; echo $F",
    # A held value that is no bypass flag.
    "$F= '-m'; git -C ../rc commit $F",
    # Two value words: a parse error, so nothing runs (_UNSET).
    "$F= 'a' 'b'; git -C ../rc commit $F",
    # Assigned to another name than the one used.
    "$F= '-n'; git -C ../rc commit $G",
    # No operator: `==` is none in PowerShell, and a quoted `=` is data.
    "$F =='-n'; git -C ../rc commit $F",
    "$F '=-n'; git -C ../rc commit $F",
    "$F +=='-n'; git -C ../rc commit $F",
    "$F ='-m'; git -C ../rc commit $F",
]
OTHER_ONLY = [
    "$F= '-n'; git -C ../other commit $F",
    "$env:F= '--no-verify'; git -C ../other push $env:F",
]
# Counted before this row but placed only at the caller: the held `-C`
# and path now place it at RC too (the old answer kept as the prefix).
PLACED = [
    ("$C= '-C'; $D= '../rc'; git $C $D commit -n", ["caller", "rc"]),
]
# Answers that must not move (the spaced twins and the one-word form).
UNCHANGED = [
    ("$F = '-n'; git -C ../rc commit $F", ["rc"]),
    ("$F='-n'; git -C ../rc commit $F", ["rc"]),
    ("$C = '-C'; $D = '../rc'; git $C $D commit -n", ["rc"]),
    ("$out= git -C ../rc push --no-verify", ["rc", None]),
    ("$out = git -C ../rc push --no-verify", ["rc", None]),
    ("$F='-'; $F+= 'n'; git -C ../rc commit $F", ["rc"]),
    ("$F= 'x'; git -C ../rc commit -n$F", ["rc"]),
    # The OR's positive control below: the old count is kept.
    ("$A='-n'; $F= ' x'; git -C ../rc commit $A$F", ["rc"]),
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _old(func, *args, **kwargs):
    """FUNC(*ARGS) with the spaced value never read: the walk before this
    row (the gate's memo lives for one top-level call, so the mode reaches
    the whole walk)."""
    token = gate._PS_SPACED_ASSIGN.set(False)
    try:
        return func(*args, **kwargs)
    finally:
        gate._PS_SPACED_ASSIGN.reset(token)


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_a_spaced_value_counts_at_rc(shape, tmp_path):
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
def test_a_spaced_value_off_rc_does_not_count(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["other"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize(("shape", "expected"), PLACED)
def test_a_held_path_now_places_it_at_rc(shape, expected, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _names(_old(gate._bypass_targets, shape, caller)) == ["caller"]
    assert _names(gate._bypass_targets(shape, caller)) == expected
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize(("shape", "expected"), UNCHANGED)
def test_these_answers_do_not_move(shape, expected, tmp_path):
    caller, _rc_common = _repos(tmp_path)
    assert _names(gate._bypass_targets(shape, caller)) == expected
    assert _names(_old(gate._bypass_targets, shape, caller)) == expected


def test_the_reading_alone_would_drop_a_count():
    """Positive control for the OR in _has_bypass: with the spaced value
    read, `$F= ' x'` glues a blank-led word onto a held `-n` flag
    (`$A$F` is `-n x`), which the walk with the reading alone no longer
    reads as a flag; the walk without it (F = "") does. The OR keeps the
    old count."""
    shape = "$A='-n'; $F= ' x'; git -C ../rc commit $A$F"
    assert _old(gate._has_bypass, shape) is True
    assert gate._memo_scope(gate._has_bypass_unspaced, shape, True, True,
                            True) is False
    assert gate._has_bypass(shape) is True


def test_the_mode_records_a_skipped_reading():
    """A recording run reads the old value and notes the skip, so
    _bypass_targets knows to run the walk with the reading."""
    seen = []
    token = gate._PS_SPACED_ASSIGN.set(seen)
    try:
        variables = {}
        assert gate._assigned("$F= '-n'", variables) is True
    finally:
        gate._PS_SPACED_ASSIGN.reset(token)
    assert variables["f"] == ""
    assert seen == ["ps-spaced"]


@pytest.mark.parametrize(("statement", "value"), [
    ("$F= '-n'", "-n"),
    ("$F= \"-n\"", "-n"),
    ("$env:F= '-n'", "-n"),
    ("$F= 'a' 'b'", gate._UNSET),
    ("$F='-n'", "-n"),
    ("$F = '-n'", "-n"),
    ("$F ='-n'", "-n"),
    ("$F ='a b'", "a b"),
    ("$F ='a' 'b'", gate._UNSET),
    ("$F +='-n'", "-n"),
])
def test_assigned_reads_the_value_word(statement, value):
    variables = {}
    assert gate._assigned(statement, variables) is True
    assert variables["f"] == value


@pytest.mark.parametrize("statement", ["$F =='-n'", "$F +=='-n'",
                                       "$F '=-n'", "$F '+=-n'"])
def test_no_operator_is_no_assignment(statement):
    """`==` / `+==` and a quoted `=` assign nothing PowerShell reads as a
    value (measured: `$F =='-n'` runs `=-n` as a command), so _assigned
    records nothing for them."""
    variables = {}
    assert gate._assigned(statement, variables) is False
    assert "f" not in variables


@pytest.mark.parametrize("statement", ["$F ='-n'", "$F +='-n'"])
def test_the_old_walk_read_no_glued_value(statement):
    """Before this row neither statement was an assignment: the mode off
    reads them as the old walk did, and a recording run notes the skip."""
    variables = {}
    token = gate._PS_SPACED_ASSIGN.set(False)
    try:
        assert gate._assigned(statement, variables) is False
    finally:
        gate._PS_SPACED_ASSIGN.reset(token)
    assert "f" not in variables
    seen = []
    token = gate._PS_SPACED_ASSIGN.set(seen)
    try:
        assert gate._assigned(statement, {}) is False
    finally:
        gate._PS_SPACED_ASSIGN.reset(token)
    assert "ps-spaced" in seen
