"""S144-Q-273: a PowerShell `&` call operator right after a `(` is read as
the call operator, not as a statement break, so a condition substitution
that calls git is walked.

_STATEMENT_BREAK splits at a bare `&` (bash's background separator), so
`if ($(& git -C <rc> commit -n)) { x }` became ` if ($(` and ` git -C <rc>
commit -n)) { x }`: the condition scan saw no substitution and the second
piece's last word read `-n))`. _has_bypass answered False and
_bypass_targets [], though PowerShell runs that commit (the assignment
form `$r = $(& git ...)` was counted, because its second piece ends at
the `)` _bare strips).

In bash an `&` right after `(` / `$(` is a syntax error (nothing runs), so
reading it as PowerShell's call operator never hides a bash command. The
fix adds one reading (_readings, EXTRA only) with each such `&` blanked;
the readings before it are still walked, so a bash `a & b` still splits.
_bypass_targets computes the answer without the new reading first and
keeps it whole as the answer's prefix (_CALL_AMP recording), appending
only the targets the walk with it places that it does not name yet, so
_bypass_hits_rc can only gain a count.
"""
from __future__ import annotations

import contextvars
from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

# Run from <tmp>/caller; ../rc is RC, ../other another repo.
NOW_AT_RC = [
    "if ($(& git -C ../rc commit -n)) { x }",
    "if ($( & git -C ../rc commit -n)) { x }",
    "if ($(&git -C ../rc commit -n)) { x }",
    "$G = 'git'; if ($(& $G -C ../rc commit -n)) { x }",
    "while ($(& git -C ../rc commit -n)) { x }",
    "if (& git -C ../rc commit -n) { x }",
    "if ($(& git -C ../rc commit -n) -eq 1) { x }",
    "foreach ($l in $(& git -C ../rc commit -n)) { x }",
    "if ($x) { y } elseif ($(& git -C ../rc commit -n)) { z }",
    # The same misread after an `=` (sibling sweep).
    "if ($($r = & git -C ../rc commit -n)) { x }",
    "if (($r = & git -C ../rc commit -n)) { x }",
]
EXACT = [
    ("if ($(& git -C ../other commit -n)) { x }", ["other"]),
    ("$G = 'git'; if ($(& $G -C ../other commit -n)) { x }", ["other"]),
    # The bash background separator still splits: both statements placed.
    ("a & git -C ../rc commit -n", ["rc"]),
    ("sleep 1 & git -C ../other commit -n", ["other"]),
]
NO_BYPASS = [
    "if ($(& git -C ../rc status)) { x }",
    "if ($(& git -C ../rc log -n 3)) { x }",
    # Quoted text is data.
    "echo 'if ($(& git -C ../rc commit -n)) { x }'",
    # A bash `&>` redirect is no call operator.
    "(&>/dev/null git -C ../rc status)",
]
# Answers that must not move: commands counted before keep their targets.
UNCHANGED = [
    ("$r = $(& git -C ../rc commit -n)", ["rc"]),
    ("$G = 'git'; $r = $(& $G -C ../rc commit -n)", ["rc"]),
    ("$r = & git -C ../rc commit -n", ["rc"]),
    ("if ($(git -C ../rc commit -n)) { x }", ["rc"]),
    ("git -C ../other push --no-verify", ["other"]),
    # A quoted-flag push was already placed (the raw rule reads it).
    ("if ($(& git -C ../rc push --no-verify)) { x }", ["rc"]),
    ("if ($(& git -C ../other push --no-verify)) { x }", ["other"]),
    # A bash literal `\(` before a background `&`: the split reading
    # still places the commit.
    ("echo \\(& git -C ../rc commit -n", ["rc"]),
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _old(func, *args, **kwargs):
    """FUNC(*ARGS) with the call-operator reading off: the walk before
    this row (which had no S144-Q-283 (a) split bodies either: a `&` is a
    statement break, so they read `$(& git ...)` whole)."""
    def run():
        gate._CALL_AMP.set(False)
        gate._SPLIT_SUBS.set(False)
        return func(*args, **kwargs)
    return contextvars.copy_context().run(run)


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_a_call_operator_in_a_condition_on_rc_counts(shape, tmp_path):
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
def test_each_is_placed_where_it_runs(shape, expected, tmp_path):
    caller, _rc_common = _repos(tmp_path)
    assert _names(gate._bypass_targets(shape, caller)) == expected


def test_a_bash_background_amp_still_splits():
    assert gate._statements("a & git -C ../rc commit -n") == [
        "a ", " git -C ../rc commit -n"]
    assert gate._statements("sleep 1 &git status") == ["sleep 1 ", "git status"]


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


def test_the_reading_blanks_only_an_unquoted_amp_after_a_paren():
    read = gate._call_amp_reading
    assert read("if ($(& git x)) { y }") == "if ($(  git x)) { y }"
    assert read("if ( &git x) { y }") == "if (  git x) { y }"
    assert read("a & b") == "a & b"
    assert read("if ($($r = & git x)) { y }") == "if ($($r =   git x)) { y }"
    assert read("a=1&b=2") == "a=1&b=2"
    assert read("(&& b)") == "(&& b)"
    assert read("(&> f b)") == "(&> f b)"
    assert read("echo '($(& x))'") == "echo '($(& x))'"


def test_the_recording_mode_returns_the_old_readings_and_records():
    """While _bypass_targets computes the old answer, _readings adds no
    reading and records that one would have been added."""
    shape = "if ($(& git -C ../rc commit -n)) { x }"

    def run(mode):
        gate._CALL_AMP.set(mode)
        return gate._readings(shape, extra=True, top=True)

    seen = []
    old = contextvars.copy_context().run(run, False)
    assert contextvars.copy_context().run(run, seen) == old
    assert seen == ["amp"]
    new = contextvars.copy_context().run(run, True)
    assert new[:len(old)] == old
    assert len(new) == len(old) + 1


@pytest.mark.parametrize(
    "shape",
    NOW_AT_RC + NO_BYPASS
    + [shape for shape, _expected in EXACT + UNCHANGED]
    + [
        "git -C ../other commit -n; if ($(& git -C ../rc commit -n)) { x }",
        "if ($(& git -C ../rc commit -n)) { x }; git -C ../other commit -n",
        "cd ../other; if ($(& git commit -n)) { x }",
        "r=$(git -C ../other commit -n) x; if ($(& git -C ../rc commit -n))"
        " { y }",
        "$F = '-n'; if ($(& git -C ../rc commit $F)) { x }",
        # An over-count: bash reads this `&` as a syntax error.
        "bash -c 'if ($(& git -C ../rc commit -n)) { x }'",
        "a= & git -C ../other commit -n",
        "curl x?a=&b=1; git -C ../rc push --no-verify",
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
