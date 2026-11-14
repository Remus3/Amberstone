"""S144-Q-269: a git word held in a variable is read inside the command a
statement runs within itself (a substitution, a PowerShell condition).

_has_bypass walks a statement's bodies (_statement_bodies) like a launcher
script, with NO variables. That is right for a child shell (`bash -c`
does not see the parent's unexported assignments), but a substitution
runs in the same shell: `G=git; r=$($G -C <rc> commit -n)` runs `git -C
<rc> commit -n`. Its body named no git word, so the predicate answered
False and _bypass_targets [], from outside RC too.

The fix walks such a body once more with the walk's variables (a seed),
under the S144-Q-157 held rule, so a held string handed to another
command (`m='git commit -n'; r=$(echo $m)`) stays data. _bypass_targets
computes the answer without the seeded bodies first and keeps it whole as
the answer's prefix, appending only what the seeded walk adds, so
_bypass_hits_rc can only gain a count.
"""
from __future__ import annotations

import contextvars
from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

# Run from <tmp>/caller; ../rc is RC, ../other another repo.
NOW_AT_RC = [
    "G=git; r=$($G -C ../rc commit -n)",
    "G=git; r=$($G -C ../rc commit -n) true",
    "G=git; r=$($G -C ../rc commit -n) git status",
    "G=git; r=$($G -C ../rc commit -n); git status",
    "G=git; r=$( $G -C ../rc commit -n)",
    "G=git; r=`$G -C ../rc commit -n`",
    "G=git; r=$(${G} -C ../rc commit -n)",
    "export G=git; r=$($G -C ../rc commit -n)",
    # The whole git command held, run as the substitution's head.
    "C='git -C ../rc commit -n'; r=$($C)",
    # A PowerShell condition substitution runs in the same scope too.
    "G=git; if ($($G -C ../rc commit -n)) { x }",
]
EXACT = [
    ("G=git; r=$($G -C ../rc commit -n)", ["rc"]),
    ("G=git; r=$($G -C ../other commit -n)", ["other"]),
    ("C='git -C ../other commit -n'; r=$($C)", ["other"]),
]
# Each held form is answered as its literal-git form is (the held word is
# the only difference). `sudo $G` (S144-Q-272), a PowerShell `&` inside a
# condition substitution (S144-Q-273) and a second prefix assignment
# (S144-Q-270) are other rows: their literal forms differ or miss too.
PARITY = [
    ("G=git; r=$($G -C ../rc commit -n)", "r=$(git -C ../rc commit -n)"),
    ("G=git; r=$($G -C ../rc commit -n) true",
     "r=$(git -C ../rc commit -n) true"),
    ("G=git; r=$($G -C ../rc commit -n) git status",
     "r=$(git -C ../rc commit -n) git status"),
    ("G=git; r=`$G -C ../rc commit -n`", "r=`git -C ../rc commit -n`"),
    ("G=git; r=$($G -C ../other commit -n)",
     "r=$(git -C ../other commit -n)"),
    ("G=git; if ($($G -C ../rc commit -n)) { x }",
     "if ($(git -C ../rc commit -n)) { x }"),
]
NO_BYPASS = [
    "G=git; r=$($G -C ../rc status)",
    "G=git; r=$($G -C ../rc log -n 3)",
    # A held string handed to another command is data (S144-Q-157).
    "m='git commit -n'; r=$(echo $m)",
    "m='git -C ../rc commit -n'; r=$(printf %s $m) true",
    # A child shell does not see an unexported assignment.
    "G=git; r=$(bash -c '$G -C ../rc commit -n')",
    # Single quotes hold no substitution.
    "G=git; r='$($G -C ../rc commit -n)'",
]
# Answers that must not move: commands counted before keep their targets.
UNCHANGED = [
    ("r=$(git -C ../rc commit -n)", ["rc"]),
    ("G=git; $G -C ../rc commit -n", ["rc"]),
    ("$G = 'git'; $r = & $G -C ../rc commit -n", ["rc"]),
    ("$G = 'git'; $r = $(& $G -C ../rc commit -n)", ["rc"]),
    ("G=git; r=$($G -C ../rc push --no-verify)", [None]),
    ("G=git; $G -C ../other commit -n; sudo -u $G $G -C ../rc commit -n",
     ["other", "rc"]),
    ("git -C ../other push --no-verify", ["other"]),
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _old(func, *args, **kwargs):
    """FUNC(*ARGS) with the seeded bodies off: the walk before this row.
    S144-Q-272 (a later row) is off too: its held whole git word also
    reads `r=$( $G ...)`, whose body opens with a space, from the
    statement's own words."""
    def run():
        gate._SEED_BODIES.set(False)
        gate._HELD_WORDS.set(False)
        return func(*args, **kwargs)
    return contextvars.copy_context().run(run)


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_a_held_git_word_in_a_body_on_rc_counts(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert gate._has_bypass(shape, late=False) is True
    assert "rc" in _names(gate._bypass_targets(shape, caller))
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_the_old_answer_missed_it(shape, tmp_path):
    """The red half: the walk before this row counted none of them."""
    caller, rc_common = _repos(tmp_path)
    assert _old(gate._has_bypass, shape) is False
    assert _old(gate._bypass_targets, shape, caller) == []
    assert _old(gate._bypass_hits_rc, shape, caller, rc_common) is False


@pytest.mark.parametrize(("shape", "expected"), EXACT)
def test_the_body_is_placed_where_it_runs(shape, expected, tmp_path):
    caller, _rc_common = _repos(tmp_path)
    assert _names(gate._bypass_targets(shape, caller)) == expected


@pytest.mark.parametrize(("held", "literal"), PARITY)
def test_a_held_git_word_is_answered_as_the_literal_one(
        held, literal, tmp_path):
    caller, _rc_common = _repos(tmp_path)
    assert _names(gate._bypass_targets(held, caller)) == _names(
        gate._bypass_targets(literal, caller))


@pytest.mark.parametrize("shape", NO_BYPASS)
def test_no_bypass_stays_uncounted(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is False
    assert gate._bypass_targets(shape, caller) == []
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize(("shape", "expected"), UNCHANGED)
def test_answers_right_before_are_unchanged(shape, expected, tmp_path):
    caller, _rc_common = _repos(tmp_path)
    assert _names(gate._bypass_targets(shape, caller)) == expected
    assert _names(_old(gate._bypass_targets, shape, caller)) == expected


@pytest.mark.parametrize(
    "shape",
    NOW_AT_RC + NO_BYPASS
    + [shape for shape, _expected in EXACT + UNCHANGED]
    + [
        "G=git; r=$($G -C ../rc commit -n); sudo -u git git -C ../other"
        " commit -n",
        "G=git; cd ../rc; r=$($G commit -n); cd ../other",
        "G=git; r=$($G -C ../other commit -n) git -C ../rc push"
        " --no-verify",
        "F=-n; G=git; r=$($G -C ../rc commit $F)",
        "G=git; r=$(x=$($G -C ../rc commit -n))",
    ],
)
def test_the_old_answer_is_a_prefix(shape, tmp_path):
    """_bypass_hits_rc can only gain a count: the answer before this row
    is a prefix of the new one."""
    caller, rc_common = _repos(tmp_path)
    old = _old(gate._bypass_targets, shape, caller)
    new = gate._bypass_targets(shape, caller)
    assert new[:len(old)] == old
    if _old(gate._has_bypass, shape):
        assert gate._has_bypass(shape) is True
    if _old(gate._bypass_hits_rc, shape, caller, rc_common):
        assert gate._bypass_hits_rc(shape, caller, rc_common) is True


def test_a_launcher_script_still_gets_no_variables(tmp_path):
    """The seed reaches only a statement's own bodies, never a launcher
    script it names (a child shell)."""
    caller, _rc_common = _repos(tmp_path)
    for shape in (
        "G=git; bash -c '$G -C ../rc commit -n'",
        # The expanded words differ ($X), so the held walk reads the
        # launcher it names: still with no variables.
        "G=git; X=-c; bash $X '$G -C ../rc commit -n'",
        "G=git; r=$(X=-c; bash $X '$G -C ../rc commit -n')",
    ):
        assert gate._has_bypass(shape) is False, shape
        assert gate._bypass_targets(shape, caller) == [], shape
