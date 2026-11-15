"""S144-Q-300: a prefix assignment whose value is a substitution with a
blank in it (`r=$(echo a) sudo $C`) no longer hides the command after it.

_tokens splits words at every blank outside quotes, so the unquoted
`r=$(echo a)` became the two words `r=$(echo` and `a)`, and `a)` was
read as the statement's command: the wrappers after it (`sudo`, `nice`,
`env`), the launcher it names (`bash -c '...'`) and a held git command
(`$C`) were never read. Bash reads `r=$(echo a)` as ONE word (an
assignment value is never split) and runs `sudo $C`, so
`C='git -C <rc> commit -n'; r=$(echo a) sudo $C` and
`r=$(echo a) bash -c 'git -C <rc> commit -n'` ran a bypass at RC that
_bypass_targets answered [] for (a MISS, fail open). The quoted
`r="$(echo a)"` and the blank-free `r=x` were already read.

The fix (_sub_prefix_reading, under _SUB_PREFIX) adds one reading of
each text in which every such prefix value of a statement that goes on
to a command is written `_` (its value is the substitution's output,
unknown from the text; the body itself is still walked in the reading as
written). It is an extra reading, so every count before it stays;
_bypass_targets computes the answer without it first (_SUB_PREFIX
recording: the answer before this row exactly) and keeps it whole as
the prefix, appending only what the walk with it places beyond it.
"""
from __future__ import annotations

import contextvars
from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

# Run from <tmp>/caller; ../rc is RC, ../other another repo.
HELD = "C='git -C ../rc commit -n'; "
NOW_AT_RC = [
    # The filed shape and its backtick twin.
    HELD + "r=$(echo a) sudo $C",
    HELD + "r=`echo a` sudo $C",
    # The held command behind other wrappers.
    HELD + "r=$(echo a) nice -n 5 $C",
    HELD + "r=$(echo a) env $C",
    HELD + "r=$(echo a b c) timeout 5 $C",
    # More than one prefix assignment, in either order.
    HELD + "r=$(echo a) a=1 sudo $C",
    HELD + "a=1 r=$(echo a) sudo $C",
    HELD + "r=$(echo a) s=`echo b` sudo $C",
    # Text glued after the substitution is the same word.
    HELD + "r=$(echo a)x sudo $C",
    HELD + "r=x$(echo a) sudo $C",
    # The body reads the held variable too.
    HELD + "r=$(echo $C) sudo $C",
    # Behind a keyword head.
    HELD + "if true; then r=$(echo a) sudo $C; fi",
    # Same root, no variable: the launcher the command names.
    "r=$(echo a) bash -c 'git -C ../rc commit -n'",
    "r=`echo a` bash -c 'git -C ../rc commit -n'",
    "r=$(echo a) sh -c 'git -C ../rc commit -n'",
    "r=$(echo a) sudo bash -c 'git -C ../rc commit -n'",
    HELD + 'r=$(echo a) bash -c "$C"',
]
# S144-Q-304 (filed s144 queue cycle 401, a separate root): a held git
# command at the head of a statement behind ANY prefix assignment is not
# read (`C='git -C <rc> commit -n'; a=1 $C` -> [] before this row too),
# so the collapsed reading of these (`r=_ $C`) is not read either. Strict:
# it flips when S144-Q-304 lands.
KNOWN_MISS = [
    HELD + "a=1 $C",
    HELD + "r=$(echo a) $C",
    HELD + "r=`echo a` $C",
]
NO_BYPASS = [
    # A held whole command handed to a command that does not run it.
    HELD + "r=$(echo a) echo $C",
    HELD + "r=$(echo a) sudo echo $C",
    HELD + "r=$(echo a) command -v $C",
    # A held git command with no bypass.
    "C='git -C ../rc commit -m x'; r=$(echo a) sudo $C",
    "r=$(echo a) bash -c 'git -C ../rc status'",
    # A single-quoted reference is not expanded.
    HELD + "r=$(echo a) sudo '$C'",
    # Not a prefix assignment: export's argument, an echo argument.
    HELD + "export r=$(echo a) sudo $C",
    HELD + "echo r=$(echo a) sudo $C",
    # Assignments with no command after them run nothing more.
    HELD + "r=$(echo a)",
    HELD + "r=$(echo a) b=$(echo c)",
]
OTHER_ONLY = [
    "C='git -C ../other commit -n'; r=$(echo a) sudo $C",
    "r=$(echo a) bash -c 'git -C ../other commit -n'",
]
EXACT = [
    (HELD + "r=$(echo a) sudo $C", ["rc"]),
    ("r=$(echo a) bash -c 'git -C ../rc commit -n'", ["rc"]),
    # Placed from the directory the walk is in.
    ("C='git commit -n'; cd ../rc; r=$(echo a) sudo $C", ["rc"]),
    # A wrapper that moves the command places it None.
    ("C='git commit -n'; r=$(echo a) sudo -D ../other $C", [None]),
    # A git location assignment in front places it None.
    ("C='git commit -n'; GIT_DIR=$(echo x) sudo $C", [None]),
    # The answer before this row stays the prefix across statements.
    (HELD + "r=$(echo a) sudo $C; git -C ../other commit -n",
     ["other", "rc"]),
]
# Answers that must not move.
UNCHANGED = [
    ("r=$(echo a) sudo git -C ../rc commit -n", ["rc"]),
    ("G=git; r=$(echo a) sudo $G -C ../rc commit -n", ["rc"]),
    ("r=$(git -C ../rc commit -n) true", ["rc"]),
    (HELD + 'r="$(echo a)" sudo $C', ["rc"]),
    (HELD + "r=x sudo $C", ["rc"]),
    ("C='git commit -n'; GIT_DIR=x sudo $C", [None]),
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _old(func, *args, **kwargs):
    """FUNC(*ARGS) with the prefix reading off: the walk before this row."""
    def run():
        gate._SUB_PREFIX.set(False)
        return func(*args, **kwargs)
    return contextvars.copy_context().run(run)


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_a_command_after_a_substitution_prefix_counts_at_rc(shape, tmp_path):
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


@pytest.mark.xfail(strict=True, reason="S144-Q-304: a held command behind "
                   "a bare prefix assignment is not read")
@pytest.mark.parametrize("shape", KNOWN_MISS)
def test_a_held_head_behind_a_prefix_assignment_is_a_known_miss(
        shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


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
    NOW_AT_RC + KNOWN_MISS + NO_BYPASS + OTHER_ONLY
    + [shape for shape, _expected in EXACT + UNCHANGED]
    + [
        "git -C ../other commit -n; " + HELD + "r=$(echo a) sudo $C",
        HELD + "r=$(git -C ../other commit -n) sudo $C",
        HELD + "r=$(echo a) cd ../other; git commit -n",
        "r=$(pwd) cd ../rc; git commit -n",
        "r=$(echo git) $r -C ../rc commit -n",
        HELD + "r=$(echo a; echo b) sudo $C",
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


@pytest.mark.parametrize(("text", "expected"), [
    ("r=$(echo a) sudo $C", "r=_ sudo $C"),
    ("r=`echo a` sudo $C", "r=_ sudo $C"),
    ("a=1 r=$(echo a)x s=`b c` sudo $C", "a=1 r=_ s=_ sudo $C"),
    ("x; then r=$(echo a) $C; y", "x; then r=_ $C; y"),
    ("r=$(cd x; echo a) sudo $C", "r=_ sudo $C"),
    # Nothing to collapse: a value that is one word already.
    ("r=$(echo) sudo $C", "r=$(echo) sudo $C"),
    ('r="$(echo a)" sudo $C', 'r="$(echo a)" sudo $C'),
    # No command after the assignments: no reading.
    ("r=$(echo a)", "r=$(echo a)"),
    ("r=$(echo a) b=$(echo c); x", "r=$(echo a) b=$(echo c); x"),
    # Not a prefix: an argument, an export, a PowerShell assignment.
    ("echo r=$(echo a) x", "echo r=$(echo a) x"),
    ("export r=$(echo a) x", "export r=$(echo a) x"),
    ("$r = $(echo a) x", "$r = $(echo a) x"),
    # An unclosed substitution is left as written.
    ("r=$(echo a sudo $C", "r=$(echo a sudo $C"),
])
def test_the_reading(text, expected):
    assert gate._sub_prefix_reading(text) == expected


def test_the_prefix_walk_is_skipped_with_no_such_prefix(tmp_path, monkeypatch):
    """A command with no substitution prefix to collapse is walked once at
    this layer (its answer is the answer before this row exactly)."""
    caller, _rc_common = _repos(tmp_path)
    calls = []
    real = gate._bypass_targets_escapes

    def inner(command, cwd):
        mode = gate._SUB_PREFIX.get()
        calls.append(mode if isinstance(mode, bool) else "recording")
        return real(command, cwd)

    monkeypatch.setattr(gate, "_bypass_targets_escapes", inner)
    assert _names(gate._bypass_targets(HELD + "sudo $C", caller)) == ["rc"]
    assert calls == ["recording"]
    calls.clear()
    assert _names(gate._bypass_targets(
        HELD + "r=$(echo a) sudo $C", caller)) == ["rc"]
    assert calls == ["recording", True]


def test_the_memo_keeps_the_modes_apart():
    """One memo scope answers the recording walk and the full walk apart."""
    shape = HELD + "r=$(echo a) sudo $C"
    seen = []

    def run():
        gate._SUB_PREFIX.set(seen)
        recording = gate._has_bypass(shape)
        gate._SUB_PREFIX.set(True)
        return recording, gate._has_bypass(shape)

    def scoped():
        return gate._memo_scope(lambda: contextvars.copy_context().run(run))

    assert contextvars.copy_context().run(scoped) == (False, True)
    assert seen == ["prefix"]
