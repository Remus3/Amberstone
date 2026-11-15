"""S144-Q-274: a command substitution in a statement's ARGUMENTS is walked.

Bash runs every `$( ... )`, backtick and `<( ... )` / `>( ... )` in a
command's words before it runs the command, and PowerShell runs a `$( ... )`
in an argument the same way, so `echo $(git -C <rc> commit -n)` runs that
commit. The walk read only an assignment's value (S144-Q-135, S144-Q-262)
and each later prefix assignment's (S144-Q-270), so a substitution in an
argument was never walked: _has_bypass answered False and _bypass_targets
[] from outside RC (`export a r=$(...)` too: a plain name ends the prefix
scan; and a substitution nested in a double-quoted first value).

The fix adds those bodies (_argument_bodies) to _statement_bodies and
_hit_bodies behind a new contextvar _ARG_SUBS. _bypass_targets computes the
answer without them first (_ARG_SUBS recording) and keeps it whole as the
answer's prefix, appending only the targets the walk with them places that
it does not name yet, so _bypass_hits_rc can only gain a count. A
single-quoted span, a backslash-escaped `$(` / backtick and a `#` comment
stay data.
"""
from __future__ import annotations

import contextvars
from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

# Run from <tmp>/caller; ../rc is RC, ../other another repo.
NOW_AT_RC = [
    "echo $(git -C ../rc commit -n)",
    'echo "$(git -C ../rc commit -n)"',
    "echo `git -C ../rc commit -n`",
    'echo "`git -C ../rc commit -n`"',
    "export a r=$(git -C ../rc commit -n)",
    'a="$(echo " r=$(git -C ../rc commit -n) ")"',
    "diff <(git -C ../rc commit -n) x",
    "tee >(git -C ../rc commit -n) < f",
    "echo x | grep $(git -C ../rc commit -n)",
    """printf '%s' "$(git -C ../rc commit -n)\"""",
    "echo $(echo $(git -C ../rc commit -n))",
    "echo pre$(git -C ../rc commit -n)post",
    "if test $(git -C ../rc commit -n); then x; fi",
    # Split at the `;` inside it: the unclosed piece runs to its end.
    "echo $(git -C ../rc commit -n; true)",
    # The walk's variables reach the body (same shell).
    "F=-n; echo $(git -C ../rc commit $F)",
    "G=git; echo $($G -C ../rc commit -n)",
    # A cd before the statement places the body from there.
    "cd ../rc && echo $(git commit -n)",
    # PowerShell runs a `$( ... )` in a double-quoted value; a backslash
    # is no escape there.
    '$r = "a $(git -C ../rc commit -n)"',
    '$r = "dir\\$(git -C ../rc commit -n)"',
    'if ($x) { $r = "a $(git -C ../rc commit -n)" }',
]
# Counted before, but placed only from the statement's own words (HERE).
PLACED_NOW = [
    "echo $(git -C ../rc push --no-verify)",
    "echo `git -C ../rc push --no-verify`",
]
EXACT = [
    ("echo $(git -C ../other commit -n)", ["other"]),
    ("cd ../other && echo $(git commit -n)", ["other"]),
    ("echo `git -C ../other commit -n`", ["other"]),
    ("echo $(git -C ../other commit -n) $(git -C ../rc commit -n)",
     ["other", "rc"]),
]
NO_BYPASS = [
    "echo '$(git -C ../rc commit -n)'",
    "echo \\$(git -C ../rc commit -n)",
    "echo \\`git -C ../rc commit -n\\`",
    "echo $(git -C ../rc status)",
    "echo $(git -C ../rc log -n 3)",
    "echo x # $(git -C ../rc commit -n)",
    "echo \"a '$(git -C ../rc status)' b\"",
    # A held string handed to another command is still data.
    "m='git commit -n'; echo $(echo $m)",
    # A backtick is PowerShell's escape: in a PowerShell assignment, and
    # unclosed anywhere (bash rejects an unclosed backtick).
    '$r = "x `$(git -C ../rc commit -n)"',
    '$r = "`git -C ../rc commit -n`"',
    'echo "a `$(git -C ../rc commit -n)"',
    "echo b `} until (git -C ../rc commit -n)",
]
# Answers that must not move: commands counted before keep their targets.
UNCHANGED = [
    ("r=$(git -C ../rc commit -n)", ["rc"]),
    ("a=1 r=$(git -C ../rc commit -n) true", ["rc"]),
    ("git -C ../other push --no-verify", ["other"]),
    ("git -C ../rc commit -n", ["rc"]),
    ("$r = $(git -C ../rc commit -n)", ["rc"]),
    ("if ($(git -C ../rc commit -n)) { x }", ["rc"]),
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _old(func, *args, **kwargs):
    """FUNC(*ARGS) with the argument bodies off: the walk before this row
    (which had no S144-Q-283 (a) split bodies either)."""
    def run():
        gate._ARG_SUBS.set(False)
        gate._SPLIT_SUBS.set(False)
        return func(*args, **kwargs)
    return contextvars.copy_context().run(run)


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_an_argument_substitution_on_rc_counts(shape, tmp_path):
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
def test_a_flagged_argument_substitution_is_placed_where_it_runs(
        shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _names(_old(gate._bypass_targets, shape, caller)) == ["caller"]
    assert _old(gate._bypass_hits_rc, shape, caller, rc_common) is False
    assert _names(gate._bypass_targets(shape, caller)) == ["caller", "rc"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize(("shape", "expected"), EXACT)
def test_each_is_placed_where_it_runs(shape, expected, tmp_path):
    caller, _rc_common = _repos(tmp_path)
    assert _names(gate._bypass_targets(shape, caller)) == expected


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


def test_the_scanner_reads_each_substitution_once_and_skips_data():
    scan = gate._argument_substitution_commands
    assert scan("echo $(a) `b` <(c) >(d)") == ["a", "b", "c", "d"]
    assert scan('echo "$(a) `b`" x') == ["a", "b"]
    assert scan("echo $(a) $(a)") == ["a"]
    assert scan("echo $(a $(b)) c") == ["a $(b)"]
    assert scan("echo $(a") == ["a"]
    assert scan("echo '$(a)' \\$(b) \\`c\\` x") == []
    assert scan("echo x # $(a)") == []
    assert scan("echo $#x $(a)") == ["a"]
    assert scan('echo "<(a)"') == []
    assert scan("echo $(  )") == []
    assert scan('echo "a `$(b)"') == []
    assert scan('$r = "`a` $(b)" `$(c) \\$(d)') == ["b", "d"]
    assert scan("$r = echo <(a) >(b)") == []


def test_the_recording_mode_adds_none_and_records():
    """While _bypass_targets computes the old answer, _statement_bodies
    adds no argument body and records that one would have been added; an
    assignment's own body is no argument body."""
    def run(mode, shape):
        gate._ARG_SUBS.set(mode)
        return gate._statement_bodies(shape)

    shape = "echo $(git -C ../rc commit -n)"
    seen = []
    old = contextvars.copy_context().run(run, False, shape)
    assert contextvars.copy_context().run(run, seen, shape) == old
    assert seen == ["arg"]
    new = contextvars.copy_context().run(run, True, shape)
    assert new == [*old, "git -C ../rc commit -n"]
    seen = []
    shape = "r=$(git -C ../rc commit -n)"
    assert contextvars.copy_context().run(run, seen, shape) == (
        contextvars.copy_context().run(run, True, shape))
    assert seen == []


@pytest.mark.parametrize(
    "shape",
    NOW_AT_RC + PLACED_NOW + NO_BYPASS
    + [shape for shape, _expected in EXACT + UNCHANGED]
    + [
        "git -C ../other commit -n; echo $(git -C ../rc commit -n)",
        "echo $(git -C ../rc commit -n); git -C ../other commit -n",
        "cd ../other; echo $(git commit -n); cd ../rc; git commit -n",
        "r=$(git -C ../other commit -n) x; echo $(git -C ../rc commit -n)",
        "r=$(git -C ../rc commit -m x) true -n",
        "r=$(echo a ; sudo -u git git -C ../rc commit -n) y",
        "bash -c 'echo $(git -C ../rc commit -n)'",
        "echo $(git -C ../other push --no-verify)",
        "F=--no-verify; echo $(git -C ../rc push $F)",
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
