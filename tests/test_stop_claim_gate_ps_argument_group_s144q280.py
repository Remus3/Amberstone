"""S144-Q-280: a PowerShell argument-mode group in a command's words is walked.

PowerShell runs a `( ... )` or `@( ... )` that opens an argument before it
runs the command, so `echo (git -C <rc> commit -n)`, `echo @(git -C <rc>
commit -n)` and `Write-Output (git -C <rc> commit -n)` run that commit.
The walk read `$( ... )` arguments (S144-Q-274) but never a bare group, so
_has_bypass answered False and _bypass_targets [] from outside RC.

The fix adds those bodies (_ps_argument_bodies) to _statement_bodies and
_hit_bodies behind a new contextvar _PS_ARG_GROUPS. _bypass_targets computes
the answer without them first (_PS_ARG_GROUPS recording) and keeps it whole
as the answer's prefix, appending only the targets the walk with them places
that it does not name yet, so _bypass_hits_rc can only gain a count.

Decided (the row's acceptance): a `(` glued to the word before it is not
read, so a bash array value (`a=(git -C <rc> commit -n)`, `declare -a a=(..)`,
`arr+=(..)`) stays data: bash never runs it. Its cost is a PowerShell miss,
kept below as an accepted residual (a glued member paren `a.b(..)`, an array
element `a,(..)`, a group inside a scriptblock argument `{ (..) }`).
"""
from __future__ import annotations

import contextvars
from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

# Run from <tmp>/caller; ../rc is RC, ../other another repo.
NOW_AT_RC = [
    "echo (git -C ../rc commit -n)",
    "echo @(git -C ../rc commit -n)",
    "Write-Output (git -C ../rc commit -n)",
    "Write-Output @(git -C ../rc commit -n)",
    "echo a (git -C ../rc commit -n) b",
    "Write-Output -InputObject (git -C ../rc commit -n)",
    # bash runs a `time` / `coproc` group too
    "time (git -C ../rc commit -n)",
    # A cd before the statement places the body from there.
    "cd ../rc; echo (git commit -n)",
    "cd ../rc && Write-Output (git commit -n)",
    # The walk's variables reach the body (same shell).
    "F=-n; echo (git -C ../rc commit $F)",
    # Behind a PowerShell brace head or a bash keyword head.
    "if ($x) { Write-Output (git -C ../rc commit -n) }",
    "} else { echo (git -C ../rc commit -n) }",
    "then echo (git -C ../rc commit -n)",
    # A group in a group's command, and one in a substitution body.
    "echo (Write-Output (git -C ../rc commit -n))",
    "echo $(echo (git -C ../rc commit -n))",
    # Another group or substitution before it is skipped whole.
    "echo $(echo a) (git -C ../rc commit -n)",
    "echo {a} (git -C ../rc commit -n)",
    "echo 'a (b' (git -C ../rc commit -n)",
    'echo "a (b" (git -C ../rc commit -n)',
    # An unclosed `@(` runs to the end of the statement (`@( )` holds
    # statements, so a `;` inside it splits the statement here).
    "echo @(git -C ../rc commit -n; true)",
]
# Counted before, but placed only from the statement's own words (HERE).
PLACED_NOW = [
    "echo (git -C ../rc push --no-verify)",
    "echo @(git -C ../rc push --no-verify)",
]
EXACT = [
    ("echo (git -C ../other commit -n)", ["other"]),
    ("cd ../other && echo (git commit -n)", ["other"]),
    ("echo (git -C ../other commit -n) (git -C ../rc commit -n)",
     ["other", "rc"]),
]
NO_BYPASS = [
    # Decided: a bash array value is data (the `(` is glued to `=`).
    "a=(git -C ../rc commit -n)",
    "declare -a a=(git -C ../rc commit -n)",
    "arr+=(git -C ../rc commit -n)",
    "local a=(x (git -C ../rc commit -n))",
    # Quoted, escaped or commented: data in both shells.
    "echo '(git -C ../rc commit -n)'",
    'echo "(git -C ../rc commit -n)"',
    "echo \\(git -C ../rc commit -n\\)",
    "echo `(git -C ../rc commit -n)",
    "echo x # (git -C ../rc commit -n)",
    # Not a bypass, or a `(` that never closes (a parse error).
    "echo (git -C ../rc status)",
    "echo (git -C ../rc log -n 3)",
    "echo (git -C ../rc commit -n",
    # Not a command's argument: a value, a scriptblock, a definition.
    "$f = { (git -C ../rc commit -n) }",
    "function f { (git -C ../rc commit -n) }",
    "$x (git -C ../rc commit -n)",
    "5 (git -C ../rc commit -n)",
    # Decided: a bash pattern, list or function head (_PS_ARG_GROUP_SKIP),
    # and a group after an empty `( )` (a bash function head).
    "case x in (git -C ../rc commit -n) ;; esac",
    "for x in (git -C ../rc commit -n)",
    "select x in (git -C ../rc commit -n)",
    "function f (git -C ../rc commit -n)",
    "f () (git -C ../rc commit -n)",
    "f() (git -C ../rc commit -n)",
    # An escaped space opens no word.
    "echo \\ (git -C ../rc commit -n)",
    "echo ` (git -C ../rc commit -n)",
]
# Accepted residual: PowerShell runs each, the word-start rule does not read
# it (left uncounted, as before this row). Reverses if: a PowerShell
# transcript shows one of these shapes bypassing a hook in RC.
RESIDUAL_MISS = [
    "Write-Output a.b(git -C ../rc commit -n)",
    "Write-Output a,(git -C ../rc commit -n)",
    "Invoke-Command { (git -C ../rc commit -n) }",
    "echo `} (git -C ../rc commit -n)",
]
# Answers that must not move: commands counted before keep their targets.
UNCHANGED = [
    ("( git -C ../rc commit -n )", ["rc"]),
    ("r=$(git -C ../rc commit -n)", ["rc"]),
    ("echo $(git -C ../rc commit -n)", ["rc"]),
    ("if ($(git -C ../rc commit -n)) { x }", ["rc"]),
    ("git -C ../other push --no-verify", ["other"]),
    ("git -C ../rc commit -n", ["rc"]),
    # Counted before this row and not by it. A true count, not an
    # over-count: PowerShell runs the group (S144-Q-285, closed and pinned
    # in tests/test_stop_claim_gate_spaced_array_kept_s144q285.py).
    ("a=( git -C ../rc commit -n )", ["rc"]),
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _old(func, *args, **kwargs):
    """FUNC(*ARGS) with the argument groups off: the walk before this row."""
    def run():
        gate._PS_ARG_GROUPS.set(False)
        # S144-Q-473: and the later group reading, which counts `time (git
        # -C <rc> commit -n)` by itself (bash runs it in <rc>).
        gate._GROUP_WORDS.set(False)
        return func(*args, **kwargs)
    return contextvars.copy_context().run(run)


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_an_argument_group_on_rc_counts(shape, tmp_path):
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


@pytest.mark.parametrize("shape", PLACED_NOW)
def test_a_flagged_argument_group_is_placed_where_it_runs(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _names(_old(gate._bypass_targets, shape, caller)) == ["caller"]
    assert _old(gate._bypass_hits_rc, shape, caller, rc_common) is False
    assert _names(gate._bypass_targets(shape, caller)) == ["caller", "rc"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize(("shape", "expected"), EXACT)
def test_each_is_placed_where_it_runs(shape, expected, tmp_path):
    caller, _rc_common = _repos(tmp_path)
    assert _names(gate._bypass_targets(shape, caller)) == expected


@pytest.mark.parametrize("shape", NO_BYPASS + RESIDUAL_MISS)
def test_data_and_the_accepted_residual_stay_uncounted(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is False
    assert gate._bypass_targets(shape, caller) == []
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize(("shape", "expected"), UNCHANGED)
def test_answers_right_before_are_unchanged(shape, expected, tmp_path):
    caller, _rc_common = _repos(tmp_path)
    assert _names(gate._bypass_targets(shape, caller)) == expected
    assert _names(_old(gate._bypass_targets, shape, caller)) == expected


def test_the_scanner_reads_word_start_groups_only():
    scan = gate._ps_argument_groups
    assert scan("echo (a) @(b) x") == ["a", "b"]
    assert scan("echo (a) (a)") == ["a"]
    assert scan("echo (a (b)) c") == ["a (b)"]
    assert scan("echo @(a") == ["a"]
    assert scan("echo (a") == []
    assert scan("a=(b) c=(d)") == []
    assert scan("echo x(a) $(b) <(c) $x.y(d) {(e)} '(f)' \"(g)\"") == []
    assert scan("echo \\(a\\) `(b) x # (c)") == []
    assert scan("echo (  )") == []
    # The command word itself opens no argument (a leading group is the
    # walk's subshell or a PowerShell expression).
    assert scan("(a) (b)") == []
    assert scan("( echo (a) )") == ["a"]
    assert scan("echo a) (b)") == []
    assert scan("echo b } until (a)") == []
    assert scan("echo b `} until (a)") == []
    assert scan('echo "`}" (a)') == ["a"]
    assert scan("echo $() (a) @() (b)") == ["a", "b"]
    assert scan("f () (a)") == []
    assert scan("echo \\\\ (a)") == ["a"]
    assert scan("CASE x in (a)") == []
    assert scan("sudo (a)") == ["a"]
    assert scan("$x (a)") == []
    assert scan("if ($x) { echo (a) }") == ["a"]


def test_the_recording_mode_adds_none_and_records():
    """While _bypass_targets computes the old answer, _statement_bodies
    adds no group body and records that one would have been added."""
    def run(mode, shape):
        gate._PS_ARG_GROUPS.set(mode)
        return gate._statement_bodies(shape)

    shape = "echo (git -C ../rc commit -n)"
    seen = []
    old = contextvars.copy_context().run(run, False, shape)
    assert contextvars.copy_context().run(run, seen, shape) == old
    assert seen == ["group"]
    new = contextvars.copy_context().run(run, True, shape)
    assert new == [*old, "git -C ../rc commit -n"]
    seen = []
    shape = "r=$(git -C ../rc commit -n)"
    assert contextvars.copy_context().run(run, seen, shape) == (
        contextvars.copy_context().run(run, True, shape))
    assert seen == []


@pytest.mark.parametrize(
    "shape",
    NOW_AT_RC + PLACED_NOW + NO_BYPASS + RESIDUAL_MISS
    + [shape for shape, _expected in EXACT + UNCHANGED]
    + [
        "git -C ../other commit -n; echo (git -C ../rc commit -n)",
        "echo (git -C ../rc commit -n); git -C ../other commit -n",
        "cd ../other; echo (git commit -n); cd ../rc; git commit -n",
        "r=$(git -C ../other commit -n) x; echo (git -C ../rc commit -n)",
        "r=$(git -C ../rc commit -m x) true -n",
        "r=$(echo a ; sudo -u git git -C ../rc commit -n) y",
        "echo (git -C ../other push --no-verify)",
        "F=--no-verify; echo (git -C ../rc push $F)",
        "echo (x) $(git -C ../rc push --no-verify) (git -C ../other commit -n)",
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
