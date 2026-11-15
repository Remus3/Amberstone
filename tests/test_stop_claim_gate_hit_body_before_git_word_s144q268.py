"""S144-Q-268: a flagged statement whose own words name a LATER git word
also walks the bounded bodies that run before that word.

S144-Q-265 walks a raw-text-flagged ("hit") statement's bounded bodies
(`_hit_bodies`) only when the statement's own words name no git word. When
a git word FOLLOWS the substitution (`r=$(git -C <rc> push --no-verify) git
status`), the own words place the statement from that later word, at the
caller, and the substitution's bypass at RC was missed. The same root cause
hid a non-flagged bypass in the body behind a flag written after it (`r=$(git
-C <rc> commit -n) git -C <other> push --no-verify`) and a PowerShell
condition (`if ($(git -C <rc> push --no-verify)) { git status }`).

The fix walks each hit body whose text, read with everything before it in
the statement, names no git word (`_hit_bodies_before_git`): the git word
the own words place from then lies after the body, so the body is a command
the own-words placement does not cover. A body that holds that git word
(`$r = git -C <rc> commit -n`, `r=$( git -C <rc> push --no-verify) git
status`) is not walked again, so no duplicate target appears. The targets
ride in S144-Q-265's last walk, appended past the answer before it, so
`_bypass_hits_rc` can only gain a count.
"""
from __future__ import annotations

import contextvars
from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

# Run from <tmp>/caller; ../rc is RC, ../other another repo.
NOW_AT_RC = [
    "r=$(git -C ../rc push --no-verify) git status",
    "r=$(git -C ../rc commit --no-verify -m x) git -C ../other status",
    "r=`git -C ../rc push --no-verify` git status",
    "r=$(git -C ../rc push --no-verify) sudo git status",
    "local r=$(git -C ../rc push --no-verify) git",
    "then r=$(git -C ../rc push --no-verify) git status",
    # A bypass in the body that the raw text does not flag, behind a flag
    # written after it: the statement is a hit, so its body was skipped.
    "r=$(git -C ../rc commit -n) git -C ../other push --no-verify",
    # Same root cause, a PowerShell condition before a braced git word.
    "if ($(git -C ../rc push --no-verify)) { git status }",
    "while (git -C ../rc push --no-verify) { git status }",
]
# The new walk reads only the body; a later command is not read into it.
# S144-Q-279 (a multiplicity only): a plain glued uncut body is read split
# at its close, so the own words are not read a second time through it
# (the first two were ["other", "other"]; ORDERED below lost one too).
NOT_AT_RC = [
    ("r=$(git -C ../rc status) git -C ../other push --no-verify",
     ["other"]),
    ("r=$(git -C ../rc log --oneline) git -C ../other push --no-verify",
     ["other"]),
    # S144-Q-271: the flag is only in the body, so the own-words target at
    # the caller is dropped (it was ["caller", "other"]).
    ("r=$(git -C ../other push --no-verify) git status", ["other"]),
    ("if ($(git -C ../other push --no-verify)) { git status }", ["other"]),
]
# Answers that must not move: a body holding the git word the own words
# place from is not walked again (no duplicate target).
UNCHANGED = [
    ("$r = git -C ../rc commit -n", ["rc"]),
    ("$o = git -C ../other commit -n", ["other"]),
    ("$r = git -C ../rc commit --no-verify", ["rc", None]),
    ("r=$( git -C ../rc push --no-verify) git status", ["rc"]),
    ('r="$(git -C ../rc push --no-verify)" git status', ["rc", "rc"]),
    ("r=$(git -C ../rc push --no-verify) x=$(git status)", ["caller", "rc"]),
    ("git -C ../rc push --no-verify", ["rc"]),
    ("git -C ../other push --no-verify", ["other"]),
]
# Order: the S144-Q-265 ("own") targets are appended before this row's
# ("later") ones, even when the later-kind statement comes first, so the
# answer before this row stays a prefix (one walk with both kinds would
# put the `rc` body target before the S144-Q-265 `other` one).
ORDERED = [
    ("r=$(git -C ../rc commit -n) git -C ../other push --no-verify;"
     " r=$(git -C ../other push --no-verify)",
     ["other", "caller", "other", "rc"]),
    ("r=$(git -C ../other commit -n) git status --no-verify;"
     " r=$(git -C ../rc push --no-verify)",
     ["caller", "caller", "rc", "other"]),
]
# S144-Q-271 (ruling B, an over-count removal): each shape below has its
# flag only in a body its own git word follows, so the own-words target
# the answers before both rows placed first (named here) leaves the answer;
# every other target of the old answer stays a prefix of the new one.
Q271_DROPPED = {
    "r=$(git -C ../rc push --no-verify) git status": "caller",
    "r=$(git -C ../rc commit --no-verify -m x) git -C ../other status":
        "other",
    "r=`git -C ../rc push --no-verify` git status": "caller",
    "r=$(git -C ../rc push --no-verify) sudo git status": "caller",
    "local r=$(git -C ../rc push --no-verify) git": "caller",
    "then r=$(git -C ../rc push --no-verify) git status": "caller",
    "if ($(git -C ../rc push --no-verify)) { git status }": "caller",
    "while (git -C ../rc push --no-verify) { git status }": "caller",
    "r=$(git -C ../other push --no-verify) git status": "caller",
    "if ($(git -C ../other push --no-verify)) { git status }": "caller",
    "r=$(git -C ../rc push --no-verify) git status; git -C ../other push"
    " --no-verify": "caller",
}
NO_BYPASS = [
    "r=$(git -C ../rc status) git log",
    "r='$(git -C ../rc push --no-verify)' git status",
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _head(func, *args):
    """FUNC(*ARGS) with the S144-Q-265 hit bodies only: the answer before
    this row exactly (its fourth walk then adds nothing)."""
    def run():
        gate._HIT_BODIES.set("own")
        return func(*args)
    return contextvars.copy_context().run(run)


def _old(func, *args):
    """FUNC(*ARGS) with the S144-Q-265 / S144-Q-268 hit bodies off: the
    walk before both rows exactly (its last walk then adds nothing)."""
    def run():
        gate._HIT_BODIES.set(False)
        return func(*args)
    return contextvars.copy_context().run(run)


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_a_hit_body_before_a_git_word_on_rc_counts(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    targets = gate._bypass_targets(shape, caller)
    assert "rc" in _names(targets), targets
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_the_old_answer_missed_rc(shape, tmp_path):
    """The red half: the walk before this row never placed one at RC."""
    caller, rc_common = _repos(tmp_path)
    assert "rc" not in _names(_old(gate._bypass_targets, shape, caller))
    assert _old(gate._bypass_hits_rc, shape, caller, rc_common) is False


@pytest.mark.parametrize(("shape", "expected"), NOT_AT_RC)
def test_a_command_after_the_body_is_not_read_into_it(
        shape, expected, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _names(gate._bypass_targets(shape, caller)) == expected
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize(("shape", "expected"), UNCHANGED)
def test_answers_right_before_are_unchanged(shape, expected, tmp_path):
    caller, _rc_common = _repos(tmp_path)
    assert _names(gate._bypass_targets(shape, caller)) == expected
    assert _names(_head(gate._bypass_targets, shape, caller)) == expected


@pytest.mark.parametrize(("shape", "expected"), ORDERED)
def test_own_kind_targets_come_before_later_kind_ones(
        shape, expected, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _names(gate._bypass_targets(shape, caller)) == expected
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", NO_BYPASS)
def test_no_bypass_stays_uncounted(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._bypass_targets(shape, caller) == []
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize(
    ("statement", "expected"),
    [
        # The git word the own words place from lies after the body.
        ("r=$(git -C ../rc push --no-verify) git status",
         ["git -C ../rc push --no-verify"]),
        ("if ($(git -C ../rc push --no-verify)) { git status }",
         ["git -C ../rc push --no-verify"]),
        # The body holds that git word: the own words already place it.
        ("$r = git -C ../rc commit -n", []),
        ("r=$( git -C ../rc push --no-verify) git status", []),
        # A variable expands to the git word before the body ends.
        ("r=$( $G -C ../rc push --no-verify) git status", []),
        # Expanded, a variable glued to the opener is no git word either.
        ("r=$($G -C ../rc push --no-verify) git status",
         ["$G -C ../rc push --no-verify"]),
        # Not an assignment and no condition: no hit body at all.
        ("git -C ../rc push --no-verify", []),
    ],
)
def test_hit_bodies_before_git_reads_only_bodies_before_the_git_word(
        statement, expected):
    variables = {"g": "git"}  # the walk keys a variable by its lower name
    assert gate._hit_bodies_before_git(statement, variables) == expected


@pytest.mark.parametrize(
    "shape",
    NOW_AT_RC + NO_BYPASS
    + [shape for shape, _expected in NOT_AT_RC + UNCHANGED]
    + [
        "r=$(git -C ../rc push --no-verify) git status; git -C ../other"
        " push --no-verify",
        "cd ../rc; r=$(git push --no-verify) git status; cd ../other",
        "r=$(git -C ../other commit -n) git -C ../rc push --no-verify",
        "r=$(git -C ../rc commit -n 'a)b') git -C ../other push"
        " --no-verify",
        "r=$(git -C ../other commit -n) x; r=$(echo a ; sudo -u git git -C"
        " ../rc commit -n) git status --no-verify",
    ],
)
def test_the_old_answer_is_a_prefix(shape, tmp_path):
    """Differential: the answer with the hit bodies off (the answer before
    S144-Q-265) and the answer with the S144-Q-265 bodies only (the answer
    before this row) are each a PREFIX of the new one, and an old count is
    never lost. S144-Q-271: for a Q271_DROPPED shape, the old answer less
    its one dropped own-words target is the prefix."""
    caller, rc_common = _repos(tmp_path)
    new = gate._bypass_targets(shape, caller)
    for before in (_old, _head):
        old = before(gate._bypass_targets, shape, caller)
        if shape in Q271_DROPPED:
            dropped = [t for t in old if t is not None
                       and Path(t).name == Q271_DROPPED[shape]][:1]
            assert dropped, (before.__name__, old)
            old = gate._without(old, dropped)
        assert new[:len(old)] == old, (before.__name__, old, new)
        assert (gate._bypass_hits_rc(shape, caller, rc_common)
                or not before(gate._bypass_hits_rc, shape, caller, rc_common))
