"""S144-Q-277: a held FLAG is read inside the command a statement runs
within itself (a substitution, a PowerShell condition).

S144-Q-269 walks a statement's bodies with the walk's variables (a seed),
but only when some variable holds a git word (_seed_names_git). A body
that names git itself and reads a held flag, `F=-n; r=$(git -C <rc>
commit $F)`, was still read with no variables, so `$F` stayed unexpanded:
_has_bypass answered False and _bypass_targets [], from outside RC too.

The fix also walks, with the seed, a body that names a git word and reads
a variable the walk holds (_body_reads_seed), under the same held rule.
_bypass_targets computes the answer without it first (_SEED_FLAGS
recording) and keeps that answer whole as the prefix, appending only the
targets the walk with it adds, so _bypass_hits_rc can only gain a count.
"""
from __future__ import annotations

import contextvars
from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

# Run from <tmp>/caller; ../rc is RC, ../other another repo.
NOW_AT_RC = [
    "F=-n; r=$(git -C ../rc commit $F)",
    "F=-n; r=$(git -C ../rc commit ${F})",
    "F=-n; r=`git -C ../rc commit $F`",
    "F='-n'; r=$(git -C ../rc commit $F)",
    'F=-n; r=$(git -C ../rc commit "$F")',
    "export F=-n; r=$(git -C ../rc commit $F)",
    "F=-n; a=1 r=$(git -C ../rc commit $F) true",
    "F=-n; r=$(git -C ../rc commit $F) git -C ../other status",
    "F=-n; r=$(x=$(git -C ../rc commit $F))",
    "F=-n; cd ../rc; r=$(git commit $F)",
    # A PowerShell condition substitution runs in the same scope too.
    "F=-n; if ($(git -C ../rc commit $F)) { x }",
    "$F = '-n'; $r = $(git -C ../rc commit $F)",
]
EXACT = [
    ("F=-n; r=$(git -C ../rc commit $F)", ["rc"]),
    ("F=-n; r=$(git -C ../other commit $F)", ["other"]),
    ("F=-n; r=$(git -C ../rc commit $F) git -C ../other status", ["rc"]),
    ("$F = '-n'; $r = $(git -C ../other commit $F)", ["other"]),
]
# Each held-flag form is answered as its literal form is.
PARITY = [
    ("F=-n; r=$(git -C ../rc commit $F)", "r=$(git -C ../rc commit -n)"),
    ("F=-n; r=$(git -C ../other commit $F)",
     "r=$(git -C ../other commit -n)"),
    ("F=-n; r=`git -C ../rc commit $F`", "r=`git -C ../rc commit -n`"),
    ("F=-n; a=1 r=$(git -C ../rc commit $F) true",
     "a=1 r=$(git -C ../rc commit -n) true"),
    ("F=-n; if ($(git -C ../rc commit $F)) { x }",
     "if ($(git -C ../rc commit -n)) { x }"),
]
NO_BYPASS = [
    "F=-n; r=$(git -C ../rc log $F 3)",
    "F=x; r=$(git -C ../rc commit $F)",
    # A held word after -m is the message.
    "F=-n; r=$(git -C ../rc commit -m $F)",
    # Single quotes hold no expansion and no substitution.
    "F=-n; r=$(git -C ../rc commit '$F')",
    "F=-n; r='$(git -C ../rc commit $F)'",
    # A child shell does not see an unexported assignment.
    "F=-n; r=$(bash -c 'git -C ../rc commit $F')",
    # A variable the walk does not hold.
    "x=1; r=$(git -C ../rc commit $F)",
]
# A held flag handed to echo with no -C is not counted at RC. The echo
# forms are over-counted at the caller before this row and after it, held
# or literal (S144-Q-264's class, pinned in UNCHANGED): this row adds no
# count to them.
NOT_AT_RC = [
    "m=-n; r=$(echo git commit $m)",
]
# Answers that must not move: commands counted before keep their targets.
UNCHANGED = [
    ("r=$(git -C ../rc commit -n)", ["rc"]),
    ("F=-n; git -C ../rc commit $F", ["rc"]),
    ("F=-n; G=git; r=$($G -C ../rc commit $F)", ["rc"]),
    ("G=git; r=$($G -C ../other commit -n)", ["other"]),
    ("F=--no-verify; r=$(git -C ../rc push $F)", [None]),
    ("F=-n; r=$(sudo git -C ../rc commit $F)", ["rc", "rc"]),
    ("D=../rc; r=$(git -C $D commit -n)", ["rc"]),
    ("m=-n; r=$(echo git commit $m)", ["caller", "caller"]),
    ("m=-n; r=$(echo git -C ../rc commit $m)", ["rc", "rc"]),
    ("git -C ../other push --no-verify", ["other"]),
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _old(func, *args, **kwargs):
    """FUNC(*ARGS) with the held-flag bodies off: the walk before this
    row."""
    def run():
        gate._SEED_FLAGS.set(False)
        return func(*args, **kwargs)
    return contextvars.copy_context().run(run)


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_a_held_flag_in_a_body_on_rc_counts(shape, tmp_path):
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
def test_the_body_is_placed_where_it_runs(shape, expected, tmp_path):
    caller, _rc_common = _repos(tmp_path)
    assert _names(gate._bypass_targets(shape, caller)) == expected


@pytest.mark.parametrize(("held", "literal"), PARITY)
def test_a_held_flag_is_answered_as_the_literal_one(held, literal, tmp_path):
    caller, _rc_common = _repos(tmp_path)
    assert _names(gate._bypass_targets(held, caller)) == _names(
        gate._bypass_targets(literal, caller))


@pytest.mark.parametrize("shape", NO_BYPASS)
def test_no_bypass_stays_uncounted(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is False
    assert gate._bypass_targets(shape, caller) == []
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", NOT_AT_RC)
def test_a_held_flag_handed_to_echo_is_not_counted_at_rc(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False
    assert "rc" not in _names(gate._bypass_targets(shape, caller))


@pytest.mark.parametrize(("shape", "expected"), UNCHANGED)
def test_answers_right_before_are_unchanged(shape, expected, tmp_path):
    caller, _rc_common = _repos(tmp_path)
    assert _names(gate._bypass_targets(shape, caller)) == expected
    assert _names(_old(gate._bypass_targets, shape, caller)) == expected


@pytest.mark.parametrize(
    "shape",
    NOW_AT_RC + NO_BYPASS + NOT_AT_RC
    + [shape for shape, _expected in EXACT + UNCHANGED]
    + [
        "F=-n; r=$(git -C ../other commit $F); git -C ../rc commit -n",
        "F=-n; r=$(git -C ../rc commit $F); sudo -u git git -C ../other"
        " commit -n",
        "F=-n; r=$(git -C ../other commit $F) git -C ../rc push"
        " --no-verify",
        "F=-n; cd ../rc; r=$(git commit $F); cd ../other",
        "F=-n; r=$(git -C ../rc commit ${F}); G=git; $G -C ../other"
        " commit -n",
        "F=-n; r=$(git -C ../other commit $F); git -C ../rc commit ${F}",
        # S144-Q-270's layer places the later RC body; the held-flag body
        # comes first in the command but must come after it in the answer.
        "F=-n; r=$(git -C ../other commit $F); a=1 r=$(git -C ../rc commit"
        " -n) true",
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


def test_the_recording_walk_runs_only_when_a_body_reads_a_held_variable(
        tmp_path):
    """The second walk runs only for a command with such a body: the
    recording pass appends "flag" for it and for nothing else."""
    caller, _rc_common = _repos(tmp_path)

    def seen(shape):
        def run():
            log = []
            gate._SEED_FLAGS.set(log)
            gate._bypass_targets(shape, caller)
            return log
        return contextvars.copy_context().run(run)

    assert seen("F=-n; r=$(git -C ../rc commit $F)")
    for shape in ("r=$(git -C ../rc commit -n)",
                  "F=-n; git -C ../rc commit $F",
                  "x=1; r=$(git -C ../rc commit $y)",
                  "F=-n; r=$(git -C ../rc commit '$F')",
                  # The body reads F but names no git word itself.
                  "F=-n; if ($(echo $F)) { git -C ../rc status }",
                  "G=git; r=$($G -C ../rc commit -n)"):
        assert not seen(shape), shape


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_a_recording_pass_walks_no_held_flag_body(shape):
    """While _bypass_targets computes the answer before this row
    (_SEED_FLAGS a list), or before S144-Q-269 (_SEED_BODIES a list), no
    held-flag body is walked: the pass only records that one was seen."""
    for var, mark in ((gate._SEED_FLAGS, "flag"),
                      (gate._SEED_BODIES, "seed")):
        def run(var=var):
            log = []
            var.set(log)
            return gate._has_bypass(shape), log
        found, log = contextvars.copy_context().run(run)
        assert found is False, (mark, shape)
        assert mark in log, (mark, shape)


def test_a_launcher_script_still_gets_no_variables(tmp_path):
    """The seed reaches only a statement's own bodies, never a launcher
    script it names (a child shell)."""
    caller, _rc_common = _repos(tmp_path)
    for shape in (
        "F=-n; bash -c 'git -C ../rc commit $F'",
        "F=-n; r=$(bash -c 'git -C ../rc commit $F')",
        "F=-n; X=-c; r=$(bash $X 'git -C ../rc commit $F')",
    ):
        assert gate._has_bypass(shape) is False, shape
        assert gate._bypass_targets(shape, caller) == [], shape
