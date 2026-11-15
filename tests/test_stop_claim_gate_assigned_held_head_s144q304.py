"""S144-Q-304: a held git command at the HEAD of a statement behind bash
prefix assignments alone (`C='git -C <rc> commit -n'; a=1 $C`) is read.

Bash runs `a=1 $C` as `git -C <rc> commit -n` with `a=1` in its
environment, but _bypass_targets answered [] for it (a MISS, fail open):
_held_bypass reads the expanded head only when it is the first word (or
the first after a keyword), and the S144-Q-275 wrapped reading
(_wrapped_git_starts) is asked only when _wrapped_head finds a WRAPPER
(`sudo`, `env`, ...) after the assignments, so a bare `NAME=VALUE`
before the held head was never stripped. `a=1 git -C <rc> commit -n`
(a literal git word) and `G=git; a=1 $G -C <rc> commit -n` (a held git
word, S144-Q-272) were already counted, and so was `a=1 sudo $C`.

The fix (_assigned_git_head, under _ASSIGN_HEAD) lets _wrapped_git_starts
also read a git head that _unwrap_lead leaves after stripping at least
one prefix assignment, each a WHOLE word (_whole_assign_word: not the
`r=$(echo` fragment _tokens splits off `r=$(echo $C)`, which only
prints). It runs inside the S144-Q-275 layer, whose
recording computes the answer without any wrapped read first and keeps
it whole as the prefix, so counts only grow.
"""
from __future__ import annotations

import contextvars
from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

# Run from <tmp>/caller; ../rc is RC, ../other another repo.
HELD = "C='git -C ../rc commit -n'; "
NOW_AT_RC = [
    # The filed shapes (S144-Q-304 body; the three S144-Q-300 KNOWN_MISS).
    HELD + "a=1 $C",
    HELD + "a=1 b=2 $C",
    HELD + "if true; then a=1 $C; fi",
    HELD + "r=$(echo a) $C",
    HELD + "r=`echo a` $C",
    # A quoted value with a blank is one word too.
    HELD + 'r="x y" $C',
    # Behind other keyword and brace heads.
    HELD + "! a=1 $C",
    HELD + "{ a=1 $C; }",
    HELD + "while true; do a=1 $C; done",
    HELD + "(a=1 $C)",
    # A quoted or escaped paren in a value is data (verifier round 1:
    # _tokens dequotes, so the first cut of the whole-word rule read
    # `b=')'` as the unbalanced `b=)` and missed these).
    HELD + "a=1 b=')' $C",
    HELD + 'a=1 b="(" $C',
    HELD + "a=1 b=\\( $C",
    # In a pipeline, a list, a substitution body, on its own line.
    HELD + "a=1 $C | cat",
    HELD + "true && a=1 $C",
    HELD + "x=$(a=1 $C)",
    "C='git -C ../rc commit -n'\na=1 $C",
]
NO_BYPASS = [
    # A held whole command handed to a command that does not run it.
    HELD + "a=1 echo $C",
    HELD + "a=1 printf %s $C",
    HELD + "a=1 command -v $C",
    # A held git command with no bypass.
    "C='git -C ../rc commit -m x'; a=1 $C",
    # Not a prefix assignment: a builtin's argument, an echo argument.
    HELD + "export a=1 $C",
    HELD + "local a=1 $C",
    HELD + "echo a=1 $C",
    # Assignments with no command after them run nothing more.
    HELD + "a=$C",
    HELD + "a=1 b=$C",
    # A quoted reference is one word (no such command), a single-quoted
    # one is not expanded.
    HELD + 'a=1 "$C"',
    HELD + "a=1 '$C'",
    # A substitution that only prints the held command: _tokens splits
    # the unquoted value at its blanks, and the fragment `r=$(echo` is no
    # prefix assignment of the git word after it (counted by the first
    # cut of this row, caught by the verifier-style probe).
    HELD + "r=$(echo $C)",
    HELD + "r=$(echo $C )true",
    HELD + "r=$(echo $C) true",
    HELD + "r=$(echo $C) echo x",
    HELD + "r=`echo $C` true",
]
OTHER_ONLY = [
    "C='git -C ../other commit -n'; a=1 $C",
]
EXACT = [
    (HELD + "a=1 $C", ["rc"]),
    # Placed from the directory the walk is in.
    ("C='git commit -n'; cd ../rc; a=1 $C", ["rc"]),
    # A git location assignment in front places it None (as `GIT_DIR=x
    # sudo $C` was already).
    ("C='git commit -n'; GIT_DIR=x $C", [None]),
    # The answer before this row stays the prefix across statements.
    (HELD + "a=1 $C; git -C ../other commit -n", ["other", "rc"]),
    ("git -C ../other commit -n; " + HELD + "a=1 $C", ["other", "rc"]),
]
# Answers that must not move.
UNCHANGED = [
    ("a=1 git -C ../rc commit -n", ["rc"]),
    ("G=git; a=1 $G -C ../rc commit -n", ["rc"]),
    (HELD + "a=1 sudo $C", ["rc"]),
    (HELD + "$C", ["rc"]),
    (HELD + "($C)", ["rc"]),
    ("C='git commit -n'; GIT_DIR=x sudo $C", [None]),
]
# S144-Q-305 (a separate root, shipped s144 queue cycle 403): a `NAME+=`
# prefix is stripped too (_prefix_assign), so a held head behind one is
# read. Its own file pins the shape and its siblings; here it is kept as
# the former strict KNOWN_MISS, now a plain assertion.
APPEND_PREFIX = [
    HELD + "a+=1 $C",
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _old(func, *args, **kwargs):
    """FUNC(*ARGS) with the assigned-head reading off: the walk before
    this row."""
    def run():
        gate._ASSIGN_HEAD.set(False)
        return func(*args, **kwargs)
    return contextvars.copy_context().run(run)


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_a_held_head_behind_a_prefix_assignment_counts_at_rc(
        shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert "rc" in _names(gate._bypass_targets(shape, caller))
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_the_old_answer_missed_it(shape, tmp_path):
    """The red half: the walk before this row did not place it at RC."""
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
def test_a_command_off_rc_does_not_count(shape, tmp_path):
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


@pytest.mark.parametrize("shape", APPEND_PREFIX)
def test_a_held_head_behind_an_append_prefix_counts_at_rc(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize(
    "shape",
    NOW_AT_RC + NO_BYPASS + OTHER_ONLY + APPEND_PREFIX
    + [shape for shape, _expected in EXACT + UNCHANGED],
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


@pytest.mark.parametrize(("words", "expected"), [
    (["a=1", "git", "commit"], True),
    (["a=1", "b=2", "git", "commit"], True),
    (["then", "a=1", "git", "commit"], True),
    # No assignment stripped: the S144-Q-157 / S144-Q-158 head rules.
    (["git", "commit"], False),
    (["then", "git", "commit"], False),
    # Not a git head after the assignments.
    (["a=1", "echo", "git"], False),
    (["a=1", "sudo", "git"], False),
    # An assignment-only statement keeps its last word.
    (["a=1"], False),
    (["a=git"], False),
    # Not a prefix assignment.
    (["export", "a=1", "git"], False),
    # S144-Q-305: an append prefix is stripped too.
    (["a+=1", "git", "commit"], True),
    ([], False),
    # A fragment split off an unquoted substitution is no assignment.
    (["r=$(echo", "git", "-n)"], False),
    (["r=`echo", "git", "-n`", "x"], False),
    (["r=$(echo)", "git", "commit"], True),
    (["b=)", "git", "commit"], True),
])
def test_the_assigned_git_head(words, expected):
    assert gate._assigned_git_head(words) is expected


@pytest.mark.parametrize(("word", "expected"), [
    ("a=1", True),
    ("r=$(echo a)", True),
    ("r=`echo a`", True),
    ("r=$(a $(b))", True),
    # _tokens words arrive dequoted: `b=')'` is `b=)`, `b="("` is `b=(`.
    ("b=)", True),
    ("b=(", True),
    ("b=)$(x)", True),
    ("r=$(echo", False),
    ("r=x$(echo", False),
    ("r=$(a $(b)", False),
    ("r=`echo", False),
    ("r=`a` `b", False),
])
def test_the_whole_assign_word(word, expected):
    assert gate._whole_assign_word(word) is expected


def test_the_switch_turns_the_reading_off():
    def run():
        gate._ASSIGN_HEAD.set(False)
        return gate._assigned_git_head(["a=1", "git", "commit"])
    assert contextvars.copy_context().run(run) is False
