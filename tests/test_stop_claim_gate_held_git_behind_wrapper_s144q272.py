"""S144-Q-272: a git word held whole in a variable is read behind a
wrapper, not only as the statement's head.

_held_bypass took a held statement's git word as its own only when the
expanded HEAD was git (`G=git; $G commit -n`), a keyword reading's head
was, or a RAW word was named git. A variable that holds the git word
whole, placed behind a wrapper (`G=git; sudo $G -C <rc> commit -n`), is
none of the three, so the predicate answered False and _bypass_targets []
from outside RC, though the literal `sudo git -C <rc> commit -n` was
placed at RC. The same held inside a body (`G=git; r=$(sudo $G -C <rc>
commit -n)`).

The fix (_held_git_start, under _HELD_WORDS) reads each expanded word
that a variable holding exactly one git-named word became (marked, then
compared word by word) as the statement's own git word, and places the
statement from the first such word that is a bypass. A held STRING that
holds a whole git command handed to another command (`m='git commit -n';
sudo echo $m`) is still data: its value is not one git word.
_bypass_targets computes the answer without them first (_HELD_WORDS
recording: the answer before this row exactly) and keeps it whole as the
prefix, appending only what the walk with them places beyond it.
"""
from __future__ import annotations

import contextvars
from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

# Run from <tmp>/caller; ../rc is RC, ../other another repo.
NOW_AT_RC = [
    "G=git; sudo $G -C ../rc commit -n",
    "G=git; r=$(sudo $G -C ../rc commit -n)",
    "G='git'; sudo $G -C ../rc commit -n",
    'G="git"; sudo $G -C ../rc commit -n',
    "G=/usr/bin/git; sudo $G -C ../rc commit -n",
    "G=git.exe; sudo $G -C ../rc commit -n",
    "G=git; sudo ${G} -C ../rc commit -n",
    'G=git; sudo "$G" -C ../rc commit -n',
    "G=git; nice $G -C ../rc commit -n",
    "G=git; command $G -C ../rc commit -n",
    "G=git; exec $G -C ../rc commit -n",
    "G=git; time $G -C ../rc commit -n",
    "G=git; if true; then sudo $G -C ../rc commit -n; fi",
    # The held git word behind a wrapper option that is itself git.
    "G=git; sudo -u git $G -C ../rc commit -n",
    "G=git; sudo -u $G $G -C ../rc commit -n",
    # A later statement, after a cd.
    "G=git; cd ../rc; sudo $G commit -n",
    "export G=git; sudo $G -C ../rc commit -n",
]
NO_BYPASS = [
    # A held whole git command handed to another command is data.
    "m='git commit -n'; sudo echo $m",
    "m='git -C ../rc commit -n'; echo $m",
    'm="git commit -n"; sudo echo "$m"',
    # A held git word with no bypass after it.
    "G=git; sudo $G -C ../rc commit -m x",
    "G=git; sudo $G -C ../rc status",
    "G=git; grep -n $G file",
    # Quoted whole with more words: one word, not a git word.
    'G=git; echo "$G commit -n"',
    # Glued to more text, it names no git word.
    "G=git; sudo ${G}x -C ../rc commit -n",
    "G=git; sudo x$G -C ../rc commit -n",
    # A single-quoted reference is not expanded.
    "G=git; sudo '$G' -C ../rc commit -n",
    # An unset variable holds nothing.
    "sudo $G -C ../rc commit -n",
    # A value with a space is two words in bash (`/x` runs), not git.
    'G="/x y/git"; sudo $G -C ../rc commit -n',
    'G="\'a b\'/git"; sudo $G -C ../rc commit -n',
    # A held whole command is data even beside a held git word.
    "G=git; m='git commit -n'; sudo echo $m",
    "G=git; m='git -C ../rc commit -n'; echo $m $G status",
]
OTHER_ONLY = [
    "G=git; sudo $G -C ../other commit -n",
    "G=git; r=$(sudo $G -C ../other commit -n)",
]
EXACT = [
    ("G=git; sudo $G -C ../rc commit -n", ["rc"]),
    ("G=git; sudo $G -C ../other commit -n", ["other"]),
    # Placed from the held word that is a bypass, not the first git word
    # (the S144-Q-263 late pass places the same word too: named once).
    ("G=git; sudo -u $G $G -C ../rc commit -n", ["rc"]),
    # A held hit never suppresses the body walk (S144-Q-157), so a body
    # glued to its opener is placed from both, at one repo: named once.
    ("G=git; r=$(sudo $G -C ../rc commit -n)", ["rc"]),
    ("G=git; r=$(sudo $G -C ../rc commit -n); r=$(sudo $G -C ../rc"
     " commit -n)", ["rc"]),
    ("G=git; r=$(sudo $G -C ../other commit -n) x", ["other"]),
    ("G=git; cd ../rc; sudo $G commit -n", ["rc"]),
    # A wrapper that moves the command places it None (fail closed).
    ("G=git; env -C ../other $G commit -n", [None]),
    # The answer before this row stays the prefix across statements.
    ("G=git; sudo $G -C ../rc commit -n; git -C ../other commit -n",
     ["other", "rc"]),
]
# Answers that must not move.
UNCHANGED = [
    ("sudo git -C ../rc commit -n", ["rc"]),
    ("G=git; $G -C ../rc commit -n", ["rc"]),
    ("G=git; r=$($G -C ../rc commit -n)", ["rc"]),
    ("F=-n; sudo git -C ../rc commit $F", ["rc"]),
    ("$G = 'git'; & $G -C ../rc commit -n", ["rc"]),
    # S144-Q-261 (a): counted only by the later git word, placed None.
    ("sudo -u git git -C ../rc commit -n", [None]),
    ("G=git; $G -C ../other commit -n", ["other"]),
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _old(func, *args, **kwargs):
    """FUNC(*ARGS) with the held whole git words off: the walk before
    this row (S144-Q-275's wrapped held command, read later, off too: it
    also reads `sudo $G ...` once G holds git)."""
    def run():
        gate._HELD_WORDS.set(False)
        gate._WRAPPED_HELD.set(False)
        return func(*args, **kwargs)
    return contextvars.copy_context().run(run)


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_a_held_git_word_behind_a_wrapper_counts_at_rc(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert gate._has_bypass(shape, late=False) is True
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
def test_a_held_git_word_off_rc_does_not_count(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["other"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize(("shape", "expected"), EXACT)
def test_each_statement_is_placed_where_it_runs(shape, expected, tmp_path):
    caller, _rc_common = _repos(tmp_path)
    assert _names(gate._bypass_targets(shape, caller)) == expected


@pytest.mark.parametrize(("shape", "expected"), UNCHANGED)
def test_answers_right_before_are_unchanged(shape, expected, tmp_path):
    caller, _rc_common = _repos(tmp_path)
    assert _names(gate._bypass_targets(shape, caller)) == expected
    assert _names(_old(gate._bypass_targets, shape, caller)) == expected


@pytest.mark.parametrize(
    "shape",
    NOW_AT_RC + NO_BYPASS + OTHER_ONLY
    + [shape for shape, _expected in EXACT + UNCHANGED]
    + [
        "G=git; git -C ../other commit -n; sudo $G -C ../rc commit -n",
        "G=git; sudo $G -C ../rc commit -n; sudo -u git git -C ../other"
        " commit -n",
        "G=git; r=$(git -C ../other commit -n) sudo $G -C ../rc commit -n",
        "G=git; cd $X; sudo $G commit -n",
        "G=git; a=1 r=$(sudo $G -C ../rc commit -n) true",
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


def test_the_held_walk_is_skipped_with_no_held_git_word(
        tmp_path, monkeypatch):
    """A command with no held whole git word behind another word is walked
    once at this layer (its answer is the answer before this row
    exactly)."""
    caller, _rc_common = _repos(tmp_path)
    calls = []
    real = gate._bypass_targets_later

    def later(command, cwd):
        mode = gate._HELD_WORDS.get()
        calls.append(mode if isinstance(mode, bool) else "recording")
        return real(command, cwd)

    monkeypatch.setattr(gate, "_bypass_targets_later", later)

    def targets(command):
        # This layer alone: the S144-Q-275 layer outside it walks it again,
        # and so does the S144-Q-350 one (`G=git` holds a piece of git).
        def run():
            gate._WRAPPED_HELD.set(False)
            gate._GIT_JOINED.set(False)
            return _names(gate._bypass_targets(command, caller))
        return contextvars.copy_context().run(run)

    assert targets("G=git; $G -C ../rc commit -n") == ["rc"]
    assert calls == ["recording"]
    calls.clear()
    assert targets("G=git; sudo $G -C ../rc commit -n") == ["rc"]
    assert calls == ["recording", True]


def test_an_env_split_string_is_still_split_first():
    """The rule before this row decides first: an `env -S` string is
    "split" (placed None) even when a held git word start is offered."""
    words = ["env", "-S", "$C"]
    expanded = ["env", "-S", "git commit -n"]
    assert gate._held_bypass(words, expanded) == "split"
    assert gate._held_bypass(words, expanded, lambda: 0) == "split"
    assert gate._held_bypass(["sudo", "$G"], ["sudo", "git"],
                             lambda: 1) == "held"
    assert gate._held_bypass(["sudo", "$G"], ["sudo", "git"],
                             lambda: None) == ""


def test_the_memo_keeps_the_modes_apart(tmp_path):
    """One memo scope answers the recording walk and the full walk apart."""
    shape = "G=git; sudo $G -C ../rc commit -n"
    seen = []

    def run():
        gate._WRAPPED_HELD.set(False)  # this row alone (S144-Q-275 off)
        gate._HELD_WORDS.set(seen)
        recording = gate._has_bypass(shape)
        gate._HELD_WORDS.set(True)
        return recording, gate._has_bypass(shape)

    def scoped():
        return gate._memo_scope(lambda: contextvars.copy_context().run(run))

    assert contextvars.copy_context().run(scoped) == (False, True)
    assert seen == ["held"]
