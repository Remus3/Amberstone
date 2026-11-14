"""S144-Q-275: a git COMMAND held whole in a variable is read behind a
run-wrapper or prefix command, not only as the statement's head.

_held_bypass took a held statement's git word as its own only when the
expanded HEAD was git (`C='git commit -n'; $C`), a keyword reading's head
was, a RAW word was named git, or (S144-Q-272) a variable held exactly
one git word. A variable holding a whole git command handed to a command
that RUNS its arguments (`C='git -C <rc> commit -n'; sudo $C`, also
`nice` / `time` / `command` / `exec` / `nohup` / `env` / `timeout`) is
none of these, so the predicate answered False and _bypass_targets []
from outside RC, though bash runs `git -C <rc> commit -n`.

The fix (_wrapped_git_start, under _WRAPPED_HELD) strips the expanded
words' leading wrappers and prefix commands with _unwrapped (the closed
tables _launcher_scripts already reads: env, wsl, _PREFIX_COMMANDS with
each one's own options) and reads the command left as the statement's
own when it is headed by a git word, placing the statement from that
word. A held string handed to a command that does not run it (`m='git
commit -n'; sudo echo $m`, `echo $C`, `command -v $C`, `sudo -l $C`) is
still data: the command left is not git, or none runs. _bypass_targets
computes the answer without it first (_WRAPPED_HELD recording: the
answer before this row exactly) and keeps it whole as the prefix,
appending only what the walk with it places beyond it.
"""
from __future__ import annotations

import contextvars
from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

# Run from <tmp>/caller; ../rc is RC, ../other another repo.
HELD = "C='git -C ../rc commit -n'; "
NOW_AT_RC = [
    HELD + "sudo $C",
    HELD + "nice $C",
    HELD + "nice -n 5 $C",
    HELD + "time $C",
    HELD + "command $C",
    HELD + "exec $C",
    HELD + "nohup $C",
    HELD + "env $C",
    HELD + "env A=1 $C",
    HELD + "timeout 5 $C",
    HELD + "sudo -u root nice -n 5 $C",
    HELD + "if true; then sudo $C; fi",
    HELD + "r=$(sudo $C)",
    HELD + "A=1 sudo $C",
    # Each reading _launcher_scripts walks: prefix options in full
    # (getopt_long abbreviations), BSD xargs, a PowerShell brace head.
    HELD + "nice --adj 5 $C",
    HELD + "timeout --sig KILL 5 $C",
    HELD + "xargs -R 1 $C",
    HELD + "if ($x) { sudo $C }",
    # A wrapper option value that is itself git does not hide the command.
    HELD + "sudo -u git $C",
    # The held part may be the git word and some words, the rest literal.
    "C='git -C ../rc commit'; sudo $C -n",
    "C='git -C ../rc'; sudo $C commit -n",
    "C='git -C ../rc push --no-verify'; sudo $C",
    "C='/usr/bin/git -C ../rc commit -n'; sudo $C",
    "export C='git -C ../rc commit -n'; sudo $C",
    "C='git commit -n'; cd ../rc; sudo $C",
    # Same root: a literal git word behind a wrapper option that is git,
    # its bypass held (the first git word is the option value).
    "F=-n; sudo -u git git -C ../rc commit $F",
]
NO_BYPASS = [
    # A held whole command handed to a command that does not run it.
    "m='git commit -n'; sudo echo $m",
    HELD + "echo $C",
    HELD + "sudo echo $C",
    HELD + "nice printf '%s' $C",
    HELD + "grep -n $C file",
    # A prefix that runs nothing.
    HELD + "command -v $C",
    HELD + "sudo -l $C",
    HELD + "sudo -V $C",
    # A held git command with no bypass.
    "C='git -C ../rc commit -m x'; sudo $C",
    "C='git -C ../rc status'; sudo $C",
    "C='git -C ../rc commit -m -n'; sudo $C",
    # A single-quoted reference is not expanded.
    HELD + "sudo '$C'",
    # An unset variable holds nothing.
    "sudo $C",
    # Glued to more text, it names no git word.
    HELD + "sudo x$C",
    # Quoted, the whole command is ONE word: no program named git runs.
    HELD + 'sudo "$C"',
    # A value with a space before git is split by bash (`'a` runs).
    "C=\"'a b'/git -C ../rc commit -n\"; sudo $C",
]
OTHER_ONLY = [
    "C='git -C ../other commit -n'; sudo $C",
    "C='git -C ../other commit -n'; r=$(nice $C)",
]
EXACT = [
    (HELD + "sudo $C", ["rc"]),
    ("C='git -C ../other commit -n'; sudo $C", ["other"]),
    # Placed from the command's git word, not the first git-named word.
    (HELD + "sudo -u git $C", ["rc"]),
    ("F=-n; sudo -u git git -C ../rc commit $F", ["rc"]),
    ("C='git commit -n'; cd ../rc; sudo $C", ["rc"]),
    # A wrapper or prefix that moves the command places it None.
    ("C='git commit -n'; sudo -D ../other $C", [None]),
    ("C='git commit -n'; env -C ../other $C", [None]),
    # A git location assignment in front places it None.
    ("C='git commit -n'; sudo GIT_DIR=../other/.git $C", [None]),
    # A body glued to its opener is placed from both, at one repo.
    (HELD + "r=$(sudo $C)", ["rc"]),
    # The answer before this row stays the prefix across statements.
    (HELD + "sudo $C; git -C ../other commit -n", ["other", "rc"]),
]
# Answers that must not move.
UNCHANGED = [
    ("sudo git -C ../rc commit -n", ["rc"]),
    (HELD + "$C", ["rc"]),
    ("G=git; sudo $G -C ../rc commit -n", ["rc"]),
    ("F=-n; sudo git -C ../rc commit $F", ["rc"]),
    ("sudo -u git git -C ../rc commit -n", [None]),
    ("C='git -C ../rc commit -n'; bash -c \"$C\"", ["rc"]),
    ("C='git -C ../other commit -n'; $C", ["other"]),
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _old(func, *args, **kwargs):
    """FUNC(*ARGS) with the wrapped held command off: the walk before
    this row."""
    def run():
        gate._WRAPPED_HELD.set(False)
        return func(*args, **kwargs)
    return contextvars.copy_context().run(run)


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_a_held_command_behind_a_wrapper_counts_at_rc(shape, tmp_path):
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
def test_a_held_command_off_rc_does_not_count(shape, tmp_path):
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
        "git -C ../other commit -n; " + HELD + "sudo $C",
        HELD + "sudo $C; sudo -u git git -C ../other commit -n",
        HELD + "r=$(git -C ../other commit -n) sudo $C",
        HELD + "cd $X; sudo $C",
        HELD + "G=git; sudo $G -C ../other commit -n; sudo $C",
        HELD + "a=1 r=$(sudo $C) true",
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


def test_the_wrapped_walk_is_skipped_with_no_wrapped_command(
        tmp_path, monkeypatch):
    """A command with no held git command behind a wrapper is walked once
    at this layer (its answer is the answer before this row exactly)."""
    caller, _rc_common = _repos(tmp_path)
    calls = []
    real = gate._bypass_targets_held

    def held(command, cwd):
        mode = gate._WRAPPED_HELD.get()
        calls.append(mode if isinstance(mode, bool) else "recording")
        return real(command, cwd)

    monkeypatch.setattr(gate, "_bypass_targets_held", held)
    assert _names(gate._bypass_targets(HELD + "$C", caller)) == ["rc"]
    assert calls == ["recording"]
    calls.clear()
    assert _names(gate._bypass_targets(HELD + "sudo $C", caller)) == ["rc"]
    assert calls == ["recording", True]


def test_the_rules_before_decide_first():
    """An `env -S` string is still "split" and a held git word still
    "held" when a wrapped start is offered; "wrapped" only after them."""
    words = ["env", "-S", "$C"]
    expanded = ["env", "-S", "git commit -n"]
    assert gate._held_bypass(words, expanded, None, lambda: 0) == "split"
    assert gate._held_bypass(["sudo", "$G"], ["sudo", "git"],
                             lambda: 1, lambda: 1) == "held"
    assert gate._held_bypass(["sudo", "$C"], ["sudo", "git", "x"],
                             lambda: None, lambda: 1) == "wrapped"
    assert gate._held_bypass(["sudo", "$C"], ["sudo", "git", "x"],
                             None, lambda: 1) == "wrapped"
    assert gate._held_bypass(["sudo", "$C"], ["sudo", "git", "x"],
                             lambda: None, lambda: None) == ""


def test_the_wrapped_start_is_the_commands_git_word():
    expanded = ["sudo", "-u", "git", "git", "-C", "x", "commit", "-n"]
    assert gate._wrapped_git_starts(expanded) == [3]
    assert gate._wrapped_git_starts(["sudo", "echo", "git", "commit"]) == []
    assert gate._wrapped_git_starts(["git", "commit", "-n"]) == []
    assert gate._wrapped_git_starts(["command", "-v", "git"]) == []
    # An `env -S` splice is no suffix of the words, so no index of them
    # names its git word (the statement is "split", placed None).
    assert gate._wrapped_git_starts(
        ["nice", "env", "-S", "git -C x", "commit", "-n"]) == []


def test_the_memo_keeps_the_modes_apart():
    """One memo scope answers the recording walk and the full walk apart."""
    shape = HELD + "sudo $C"
    seen = []

    def run():
        gate._WRAPPED_HELD.set(seen)
        recording = gate._has_bypass(shape)
        gate._WRAPPED_HELD.set(True)
        return recording, gate._has_bypass(shape)

    def scoped():
        return gate._memo_scope(lambda: contextvars.copy_context().run(run))

    assert contextvars.copy_context().run(scoped) == (False, True)
    assert seen == ["wrapped"]
