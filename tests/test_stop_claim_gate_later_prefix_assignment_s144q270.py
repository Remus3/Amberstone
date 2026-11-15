"""S144-Q-270: every prefix assignment of a bash statement is read, not
only the first.

_assignment_value matched only the first `name=` of a statement
(_SH_ASSIGN_HEAD), so the substitution of a LATER prefix assignment was
never walked: `a=1 r=$(git -C <rc> commit -n) true` read the value `1 r=$(
...) true`, which opens with no substitution, and the predicate answered
False and _bypass_targets [] from outside RC. A flagged statement
(`a=1 r=$(git -C <rc> push --no-verify) git status`) was placed from its
own `git status` only, at the caller.

The fix reads each later prefix assignment's value like the first (its
substitution cut at the matching close, _later_assignment_commands) as a
statement body, under _LATER_ASSIGN. _bypass_targets computes the answer
without them first (_LATER_ASSIGN recording: the answer before this row
exactly) and keeps it whole as the answer's prefix, appending only what
the walk with them places beyond it, so _bypass_hits_rc can only gain a
count.
"""
from __future__ import annotations

import contextvars
from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

# Run from <tmp>/caller; ../rc is RC, ../other another repo.
NOW_AT_RC = [
    "a=1 r=$(git -C ../rc commit -n) true",
    "a=1 r=$(git -C ../rc commit -n)",
    "a=1 b=2 r=$(git -C ../rc commit -n) true",
    "a= r=$(git -C ../rc commit -n) true",
    "a=$(echo x) r=$(git -C ../rc commit -n) true",
    'a="x y" r=$(git -C ../rc commit -n) true',
    "a='x y' r=$(git -C ../rc commit -n)",
    'a=$(echo ")") r=$(git -C ../rc commit -n)',
    "a=1 r=`git -C ../rc commit -n` true",
    'a=1 r="$(git -C ../rc commit -n)" true',
    "a=1 r+=$(git -C ../rc commit -n) true",
    "export a=1 r=$(git -C ../rc commit -n)",
    "if true; then a=1 r=$(git -C ../rc commit -n); fi",
    # An unclosed substitution runs the rest of the statement.
    "a=1 r=$(git -C ../rc commit -n",
    # The first body on another repo no longer hides the second.
    "r=$(git -C ../other commit -n) x=$(git -C ../rc commit -n)",
    "r=$(git -C ../other commit -n) x=$(git -C ../rc commit -n) true",
    # A held git word in a later body (S144-Q-269 seed) is read too.
    "G=git; a=1 r=$($G -C ../rc commit -n) true",
    # No cap on how many are read (a cap would fail open past it).
    "a=1 " + " ".join(f'v{i}="$(echo x)"' for i in range(60))
    + " r=$(git -C ../rc commit -n) true",
]
# The base answer: nothing for most, the first body only for the two whose
# first assignment runs a command.
BASE = {
    "r=$(git -C ../other commit -n) x=$(git -C ../rc commit -n)":
        ["other", "other"],
    "r=$(git -C ../other commit -n) x=$(git -C ../rc commit -n) true":
        ["other"],
}
# A flagged statement: placed from its own words before (at the caller
# when they name `git status`), now its later body is walked too.
FLAGGED = [
    "a=1 r=$(git -C ../rc push --no-verify) git status",
    "a=1 r=$(git -C ../rc push --no-verify)",
]
EXACT = [
    ("a=1 r=$(git -C ../rc commit -n) true", ["rc"]),
    ("a=1 r=$(git -C ../other commit -n) true", ["other"]),
    ("a=1 b=$(git -C ../other commit -n) r=$(git -C ../rc commit -n) true",
     ["other", "rc"]),
    ("r=$(git -C ../other commit -n) x=$(git -C ../rc commit -n) true",
     ["other", "rc"]),
    ("a=1 r=$(git -C ../rc push --no-verify) git status",
     ["caller", "rc"]),
    # The answer before this row stays the prefix across statements.
    ("a=1 r=$(git -C ../rc commit -n) true; git -C ../other commit -n",
     ["other", "rc"]),
    # ... and past a target the S144-Q-265 hit-body walk appended before.
    ("a=1 r=$(git -C ../rc commit -n) true; r=$(git -C ../other push"
     " --no-verify)", ["caller", "other", "rc"]),
]
# A later prefix assignment is answered as the same assignment alone.
PARITY = [
    ("a=1 r=$(git -C ../rc commit -n) true",
     "r=$(git -C ../rc commit -n) true"),
    ("a=1 r=`git -C ../rc commit -n` true",
     "r=`git -C ../rc commit -n` true"),
    ('a=1 r="$(git -C ../rc commit -n)" true',
     'r="$(git -C ../rc commit -n)" true'),
    ("a=1 r=$(git -C ../other commit -n) true",
     "r=$(git -C ../other commit -n) true"),
    ("a=1 r=$(git -C ../rc commit -n)", "r=$(git -C ../rc commit -n)"),
]
NO_BYPASS = [
    "a=1 r=$(git log -n 3) true",
    "a=1 r=$(git -C ../rc status)",
    "a=1 r=$(git -C ../rc commit -m x) true",
    "a=1 r='$(git -C ../rc commit -n)' true",
    "a='1 r=$(git -C ../rc commit -n)' true",
    "a=1 r=\\$(git -C ../rc commit -n) true",
    "a=1 r=$(echo 'git -C ../rc commit -n') true",
    "m='git -C ../rc commit -n'; a=1 r=$(echo $m) true",
]
OTHER_ONLY = [
    "a=1 r=$(git -C ../other commit -n) true",
    "a=1 b=2 r=`git -C ../other commit -n`",
]
# Answers that must not move.
UNCHANGED = [
    ("r=$(git -C ../rc commit -n) true", ["rc"]),
    ("r=$(git -C ../rc commit -n)", ["rc"]),
    ("a=1 git -C ../rc commit -n", ["rc"]),
    ("G=git; r=$($G -C ../rc commit -n)", ["rc"]),
    # S144-Q-271 moved it from ["caller", "rc"]: the flag is only in the
    # body, so the caller-side own-words target is dropped.
    ("r=$(git -C ../rc push --no-verify) git status", ["rc"]),
    ("$r = (git -C ../rc commit -n) + 1", ["rc"]),
    # The S144-Q-261 (a) fail-closed base is kept whole.
    ("a=1 r=$(git -C ../other commit -n) y=$(sudo -u git git -C ../rc"
     " commit -n)", [None]),
    ("a=1 r=$(git -C ../other commit -n) true; sudo -u git git -C ../rc"
     " commit -n", [None]),    # A fail-closed None the S144-Q-262 cut walk appended is kept whole.
    ("r=$(sudo -u git git -C ../rc commit -n) true; a=1 x=$(git -C"
     " ../other commit -n) true", [None]),
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _old(func, *args, **kwargs):
    """FUNC(*ARGS) with the later prefix assignments off: the walk before
    this row (S144-Q-274: with the argument substitutions off too, which
    also read a later assignment's body inside the uncut first body)."""
    def run():
        gate._LATER_ASSIGN.set(False)
        gate._ARG_SUBS.set(False)
        return func(*args, **kwargs)
    return contextvars.copy_context().run(run)


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_a_later_prefix_assignment_on_rc_counts(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert gate._has_bypass(shape, late=False) is True
    assert "rc" in _names(gate._bypass_targets(shape, caller))
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_the_old_answer_missed_it(shape, tmp_path):
    """The red half: the walk before this row did not place it at RC."""
    caller, rc_common = _repos(tmp_path)
    assert _names(_old(gate._bypass_targets, shape, caller)) == BASE.get(
        shape, [])
    assert _old(gate._bypass_hits_rc, shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", FLAGGED)
def test_a_flagged_statement_walks_its_later_body(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _old(gate._bypass_hits_rc, shape, caller, rc_common) is False
    assert "rc" in _names(gate._bypass_targets(shape, caller))
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize(("shape", "expected"), EXACT)
def test_each_body_is_placed_where_it_runs(shape, expected, tmp_path):
    caller, _rc_common = _repos(tmp_path)
    assert _names(gate._bypass_targets(shape, caller)) == expected


@pytest.mark.parametrize(("later", "alone"), PARITY)
def test_a_later_assignment_is_answered_as_one_alone(later, alone, tmp_path):
    caller, _rc_common = _repos(tmp_path)
    assert gate._has_bypass(later) == gate._has_bypass(alone)
    assert _names(gate._bypass_targets(later, caller)) == _names(
        gate._bypass_targets(alone, caller))


@pytest.mark.parametrize("shape", NO_BYPASS)
def test_no_bypass_stays_uncounted(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is False
    assert gate._bypass_targets(shape, caller) == []
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", OTHER_ONLY)
def test_a_later_body_off_rc_does_not_count(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["other"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize(("shape", "expected"), UNCHANGED)
def test_answers_right_before_are_unchanged(shape, expected, tmp_path):
    caller, _rc_common = _repos(tmp_path)
    assert _names(gate._bypass_targets(shape, caller)) == expected
    assert _names(_old(gate._bypass_targets, shape, caller)) == expected


@pytest.mark.parametrize(
    "shape",
    NOW_AT_RC + FLAGGED + NO_BYPASS + OTHER_ONLY
    + [shape for shape, _expected in EXACT + UNCHANGED]
    + [
        "a=1 r=$(git -C ../rc commit -n) true; sudo -u git git -C ../other"
        " commit -n",
        "cd ../rc; a=1 r=$(git commit -n); cd ../other",
        "a=1 r=$(git -C ../other commit -n) git -C ../rc push --no-verify",
        "F=-n; a=1 r=$(git -C ../rc commit $F)",
        "a=1 r=$(x=1 y=$(git -C ../rc commit -n))",
        "a=1 r=$(git -C ../other push --no-verify) x=$(git -C ../rc"
        " commit -n) git status",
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


def test_the_later_walk_is_skipped_with_no_later_assignment(
        tmp_path, monkeypatch):
    """A command with no later prefix assignment body is walked once at
    this layer (its answer is the answer before this row exactly)."""
    caller, _rc_common = _repos(tmp_path)
    calls = []
    real = gate._bypass_targets_seeded

    def seeded(command, cwd):
        mode = gate._LATER_ASSIGN.get()
        calls.append(mode if isinstance(mode, bool) else "recording")
        return real(command, cwd)

    monkeypatch.setattr(gate, "_bypass_targets_seeded", seeded)
    assert _names(gate._bypass_targets(
        "r=$(git -C ../rc commit -n) true", caller)) == ["rc"]
    # S144-Q-300: each has a split substitution prefix value before a
    # command, so the same walks run again with it collapsed
    # (_bypass_targets_prefix, an outer layer).
    assert calls == ["recording"] * 2
    calls.clear()
    gate._bypass_targets("a=1 r=$(git -C ../rc commit -n) true", caller)
    assert calls == ["recording", True] * 2


@pytest.mark.parametrize(
    ("statement", "expected"),
    [
        ("a=1 r=$(git commit -n) true", ["git commit -n"]),
        ("a=1 b=2 r=$(x) s=$(y) z", ["x", "y"]),
        ("a= r=$(x)", ["x"]),
        ('a="p q" r=$(x)', ["x"]),
        ("a='p q' r=$(x)", ["x"]),
        ('a=$(echo ")") r=$(x)', ["x"]),
        ('a="$(echo ")")" r=$(x)', ["x"]),
        ('a="$(echo " r=$(y) ")" r=$(x)', ["x"]),
        ('a="`echo \\"`" r=$(x)', ["x"]),
        ('a="p\\" q" r=$(x)', ["x"]),
        ("a=p\\ q r=$(x)", ["x"]),
        ("a=(p q) r=$(x)", ["x"]),
        # Only the S144-Q-158 brace reading is an assignment here.
        ("if ($x) { a=1 r=$(x)", ["x"]),
        ("a=`p q` r=$(x)", ["x"]),
        ("a=1 r=`x y` z", ["x y"]),
        ('a=1 r="$(x)" z', ["x"]),
        ("a=1 r+=$(x)", ["x"]),
        ("export a=1 r=$(x)", ["x"]),
        ("then a=1 r=$(x)", ["x"]),
        ("a=1 r=$(x", ["x"]),
        # The first assignment's own body is not a later one.
        ("r=$(x) s=$(y)", ["y"]),
        ("r=$(x) true", []),
        # A later word that is not an assignment ends the prefix.
        ("a=1 true r=$(x)", []),
        ("a=1 r=x$(y)", []),
        ("a=1 r='$(x)'", []),
        ("a=1 r=\\$(x)", []),
        ("a='1 r=$(x)'", []),
        # An unclosed first value hides the rest (read by the old body).
        ("a=$(p r=$(x)", []),
        # PowerShell has no prefix assignments.
        ("$a = 1 r=$(x)", []),
        ("git commit -n", []),
    ],
)
def test_later_assignment_commands(statement, expected):
    assert gate._later_assignment_commands(statement) == expected
