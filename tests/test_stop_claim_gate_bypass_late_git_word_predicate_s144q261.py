"""S144-Q-261 (a): the bypass PREDICATE reads the later git-named words.

tools/stop_claim_gate.py `_git_words_bypass` read only the FIRST word whose
basename is `git`, so an option or assignment VALUE ending in git hid the
real git command after it: `sudo -u git git commit -n` and
`GIT=/usr/bin/git git commit -n` were not counted at all (`_has_bypass`
False, `_bypass_targets` []). The long flags were already counted by the
old whole-command rule; `-n` and the abbreviated flags were not.

Slice (a) of the S144-Q-142 split (filed after cycle s144q363 failed to
converge on a design that also changed PLACEMENT): ONLY the predicate
changes. `_has_bypass` reads each of the first GIT_WORD_CANDIDATES_MAX
git-named words of a statement; placement (`_placed_reading`), the held
reading (`_held_bypass`) and the env -S split keep the first-word rule.
`_bypass_targets` is therefore EXACTLY the old answer for every command the
old predicate counted, and [None] (fail closed) for a command only the new
reading counts - so the new reading can only add a count, never move or
drop a target (the three refuted rounds of s144q363 each lost a target by
letting a later git word feed placement).
"""
from __future__ import annotations

import time

import pytest

from tests._timing_budget import fleet_test_guard
from tools import stop_claim_gate as gate

COUNTED_ONLY_AT_A_LATER_GIT_WORD = [
    "sudo -u git git commit -n -m x",
    "GIT=/usr/bin/git git commit -n -m x",
    "sudo -u git git am -n x.patch",
    "sudo -u git git commit --no-veri -m x",
    "GIT=/usr/bin/git git push --no-verif origin HEAD",
    'bash -c "sudo -u git git commit -n"',
    "x=$(sudo -u git git commit -n)",
    "cd /tmp && sudo -u git git -C ../rc commit -n",
]
NOT_COUNTED = [
    "sudo -u git git log -n 3",
    "GIT=/usr/bin/git git status",
    "sudo -u git git commit -m x",
    "echo git git",
    "sudo -u git git commit -m -n",
]


@pytest.mark.parametrize("shape", COUNTED_ONLY_AT_A_LATER_GIT_WORD)
def test_a_bypass_after_a_later_git_word_is_counted(shape):
    assert gate._has_bypass(shape) is True


@pytest.mark.parametrize("shape", COUNTED_ONLY_AT_A_LATER_GIT_WORD)
def test_a_predicate_only_hit_is_placed_none(shape, tmp_path):
    """Placement keeps the first-word rule, so it cannot place the
    statement; the fail-closed None counts it wherever it ran."""
    caller = (tmp_path / "caller").as_posix()
    assert gate._has_bypass(shape, late=False) is False
    assert gate._bypass_targets(shape, caller) == [None]


@pytest.mark.parametrize("shape", NOT_COUNTED)
def test_a_later_git_word_without_a_bypass_is_not_counted(shape, tmp_path):
    assert gate._has_bypass(shape) is False
    assert gate._bypass_targets(shape, (tmp_path / "c").as_posix()) == []


def test_run_from_outside_rc_it_counts_against_rc(tmp_path):
    (tmp_path / "rc" / ".git").mkdir(parents=True)
    (tmp_path / "caller" / ".git").mkdir(parents=True)
    rc = (tmp_path / "rc").as_posix()
    caller = (tmp_path / "caller").as_posix()
    rc_common = gate._git_common_dir(rc)
    for command in (f"sudo -u git git -C {rc} commit -n -m x",
                    "GIT=/usr/bin/git git -C ../rc commit -n -m x",
                    "sudo -u git git commit -n -m x"):
        assert gate._bypass_hits_rc(command, caller, rc_common) is True, command


def test_the_first_word_rule_is_kept_for_placement_and_held_readings():
    words = gate._tokens("sudo -u git git commit -n")
    assert gate._git_words_bypass(words) is False
    assert gate._git_words_bypass(words, late=True) is True
    first = gate._tokens("git commit -n")
    assert gate._git_words_bypass(first) is True
    assert gate._git_words_bypass(first, late=True) is True
    assert gate._held_bypass(gate._tokens("sudo -u git git commit $F"),
                             gate._tokens("sudo -u git git commit -n")) == ""


def test_only_the_first_candidates_are_read():
    cap = gate.GIT_WORD_CANDIDATES_MAX
    words = gate._tokens("git " * (cap + 3) + "commit -n")
    assert gate._git_word_starts(words) == list(range(cap))
    assert gate._git_word_starts(gate._tokens("echo hi")) == []
    late = gate._tokens("sudo " + "-u git " * cap + "git commit -n")
    assert gate._git_words_bypass(late, late=True) is False  # past the cap


# Every command below is either counted by the old predicate (its targets
# must be EXACTLY the old ones) or counted only by the new one ([None]).
# The s144q363 refuting shapes are here: each lost a target or a None there.
EXACTNESS_CORPUS = [
    "git -C ../other commit -n; sudo -u git git -C ../rc commit -n",
    "if ($(git -C ../rc commit -n)) { sudo -u git git commit -n }",
    "r=$(git -C ../rc commit -n) GIT=/usr/bin/git git commit -n",
    "git -C ../other log git commit -n env -S 'git -C ../rc commit -n'",
    'F=-n; git -C ../other log git commit $F env -S "git -C ../rc commit $F"',
    "r=$(bash -c 'echo --no-verify | xargs git -C ../rc push; "
    "sudo -u git git -C ../other commit -n')",
    'C="git commit -n"; GIT_DIR=../other/.git sudo -u git git commit -n; $C',
    "F=-n; git commit $F; bash -c 'sudo -u git git -C ../other commit -n'",
    "sudo -u git git -C ../other commit -n && git -C ../rc push --no-verify",
    "cd ../other; sudo -u git git commit -n",
    *COUNTED_ONLY_AT_A_LATER_GIT_WORD,
    *NOT_COUNTED,
]


@pytest.mark.parametrize("shape", EXACTNESS_CORPUS)
def test_targets_are_the_old_answer_or_a_fail_closed_none(shape, tmp_path,
                                                          monkeypatch):
    """A cap of one candidate IS the old first-word rule, so the old answer
    is measured by the same code with the cap set to 1. S144-Q-261 (b)
    APPENDS the later git words' targets, so the old answer is a prefix of
    the new one, and is all of it when it holds a None.
    S144-Q-262: the old answer is measured without the cut bodies too
    (the old walk had none); the new answer keeps the answer without them
    as its prefix and appends the cut targets after the late ones."""
    caller = (tmp_path / "caller").as_posix()
    new = gate._bypass_targets(shape, caller)
    counted = gate._has_bypass(shape)
    monkeypatch.setattr(gate, "GIT_WORD_CANDIDATES_MAX", 1)
    monkeypatch.setattr(gate, "_assignment_cut_commands", lambda statement: [])
    old = gate._bypass_targets(shape, caller)
    assert gate._has_bypass(shape) is gate._has_bypass(shape, late=False)
    if old:
        assert new[:len(old)] == old, (old, new)
        if None in old:
            assert new == old, (old, new)
    else:
        assert new == ([None] if counted else []), (old, new)


@pytest.mark.parametrize("unit", ["git log -n 1 ", "sudo -u git git commit -n ",
                                  "sudo -u git git log -n 1; "])
def test_many_git_words_stay_cheap(unit):
    """An uncapped reading of every git word was quadratic in s144q363 (the
    S144-Q-165 nested-group cost tests went from 5 s to 73 s)."""
    command = (unit * (19000 // len(unit)))[:19000]
    assert len(command) <= gate.COMMAND_PARSE_MAX
    start = time.perf_counter()
    gate._has_bypass(command)
    gate._bypass_targets(command, ".")
    assert time.perf_counter() - start < fleet_test_guard.budget(2.0)


def test_placement_never_decides_a_predicate_only_hit(monkeypatch, tmp_path):
    """The later-git-word reading never feeds placement: even a placement
    that answers for every command cannot replace the fail-closed None of
    a command only that reading counts (s144q363 round 3: a late placement
    outside RC displaced the walk's fallback None)."""
    caller = (tmp_path / "caller").as_posix()
    monkeypatch.setattr(gate, "_placed", lambda *_a, **_k: ["/elsewhere"])
    assert gate._bypass_targets("sudo -u git git commit -n", caller) == [None]
    # control: a first-word bypass is still placed by _placed
    assert gate._bypass_targets("git commit -n", caller) == ["/elsewhere"]


def test_one_memo_scope_keeps_the_two_readings_apart():
    command = "bash -c 'sudo -u git git commit -n'"
    both = gate._memo_scope(lambda: (gate._has_bypass(command),
                                     gate._has_bypass(command, late=False)))
    assert both == (True, False)
