"""S144-Q-303: a cd behind bash prefix assignments (`r=x cd <rc>`) moves
the walk's directory.

Bash runs `r=x cd <rc>` as the cd builtin with `r=x` in its environment,
so the directory changes (measured with Git Bash: `r=x cd sub; pwd`,
`r=$(echo a) cd sub; pwd`, `a+=1 cd sub; pwd` and `r=x pushd sub; pwd`
all print `.../sub`). The walk read `r=x` as the statement's command and
kept HERE, so `r=x cd ../rc; C='git commit -n'; sudo $C` from outside RC
was placed at the caller (a MISPLACEMENT, fail open).

PowerShell does NOT run it: Windows PowerShell 5.1 and PowerShell 7 both
read `r=x` as a command name, raise CommandNotFoundException and stay in
the directory they were in (measured: `r=x cd sub; (Get-Location).Path`
prints the parent). The gate reads both shells' commands, so the
directory after such a statement is shell-dependent: it is UNKNOWN (None,
fail closed), exactly as a cd behind a keyword head that may not run is
(S144-Q-153). This decides the row's "moves HERE (or places None when the
path is unknown)" acceptance as None in every case, recorded in the cycle
report: a bash-only HERE would drop the count of
`cd ../rc; r=x cd ../other; git commit -n`, which PowerShell runs at RC.

The fix (_prefixed_cd, under _PREFIX_CD) runs in its own _bypass_targets
layer (_bypass_targets_cd_prefix): the answer before this row is computed
first, returned as it is when it holds None, and otherwise the targets
the walk with the reading places that it does not name yet are appended.
So the old answer stays a prefix and _bypass_hits_rc can only gain a
count. Only a WHOLE assignment word is stripped (_whole_assign_word); a
split `r=$(echo a)` value is read through the S144-Q-300 `r=_` reading.
"""
from __future__ import annotations

import contextvars
from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

# Run from <tmp>/caller; ../rc is RC, ../other another repo.
NOW_COUNTED = [
    # The filed shapes (S144-Q-303 body).
    "r=x cd ../rc; C='git commit -n'; sudo $C",
    "r=$(echo a) cd ../rc; C='git commit -n'; sudo $C",
    # A literal git statement after it.
    "r=x cd ../rc; git commit -n",
    "r=$(echo a) cd ../rc; git commit -n",
    "r=`echo a` cd ../rc; git commit -n",
    "r=$(echo a b) cd ../rc; git commit -n",
    'r="a b" cd ../rc; git commit -n',
    "a=1 b=2 cd ../rc; git commit -n",
    "a+=1 cd ../rc; git commit -n",
    # Every cd word, and the directory pops.
    "r=x pushd ../rc; git commit -n",
    "r=x chdir ../rc; git commit -n",
    "r=x Set-Location ../rc; git commit -n",
    "r=x sl ../rc; git commit -n",
    "r=x popd; git commit -n",
    "r=x Pop-Location; git commit -n",
    # No path, or one the walk cannot read.
    "r=x cd; git commit -n",
    "r=x cd $X; git commit -n",
    # Behind a keyword head, in a list, on its own line.
    "if true; then r=x cd ../rc; fi; git commit -n",
    "r=x cd ../rc && git commit -n",
    "r=x cd ../rc\ngit commit -n",
    # A held git command, a launcher, after it.
    "r=x cd ../rc; G=git; $G commit -n",
    "r=x cd ../rc; bash -c 'git commit -n'",
]
# Bash runs these at ../rc/../other = <tmp>/other, PowerShell at
# <caller>/../other = <tmp>/other: the same place, but the walk cannot
# tell (it keeps one HERE), so the relative path from an unknown HERE is
# None (fail closed), as after `then cd ../rc`.
FAIL_CLOSED_OVER_COUNT = [
    "r=x cd ../rc; git -C ../other commit -n",
]
UNCHANGED = [
    # Not a prefix assignment: an argument of a builtin or an echo.
    ("export r=x cd ../rc; git commit -n", ["caller"]),
    ("echo r=x cd ../rc; git commit -n", ["caller"]),
    ("r=x echo cd ../rc; git commit -n", ["caller"]),
    # An assignment statement, then a plain cd: HERE moves as before.
    ("r=x; cd ../rc; git commit -n", ["rc"]),
    ("cd ../rc; git commit -n", ["rc"]),
    # An assignment whose substitution only prints a cd: no cd runs.
    ("r=$(echo a=1 cd ../rc); git commit -n", ["caller"]),
    # A cd only inside a substitution runs in a subshell.
    ("r=$(cd ../rc) git -C ../other commit -n", ["other"]),
    # No bypass after it: nothing is placed.
    ("r=x cd ../rc; git commit -m x", []),
    # A literal git word behind a prefix assignment is unaffected.
    ("a=1 git -C ../rc commit -n", ["rc"]),
    # The old answer held None: it is kept exactly.
    ("cd $X; r=x cd ../rc; git commit -n", [None]),
    ("then cd ../rc; r=x cd ../other; git commit -n", [None]),
]
EXACT = [
    ("r=x cd ../rc; git commit -n", ["caller", None]),
    ("r=$(echo a) cd ../rc; git commit -n", ["caller", None]),
    ("cd ../rc; r=x cd ../other; git commit -n", ["rc", None]),
    ("r=x cd ../rc; git -C ../other commit -n", ["other", None]),
    # Only statements after the cd move; one before it keeps HERE.
    ("git -C ../other commit -n; r=x cd ../rc; git commit -n",
     ["other", "caller", None]),
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _old(func, *args, **kwargs):
    """FUNC(*ARGS) with the prefixed-cd reading off: the walk before this
    row."""
    def run():
        gate._PREFIX_CD.set(False)
        return func(*args, **kwargs)
    return contextvars.copy_context().run(run)


@pytest.mark.parametrize("shape", NOW_COUNTED + FAIL_CLOSED_OVER_COUNT)
def test_a_cd_behind_a_prefix_assignment_counts_at_rc(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert None in gate._bypass_targets(shape, caller)
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", NOW_COUNTED + FAIL_CLOSED_OVER_COUNT)
def test_the_old_answer_missed_it(shape, tmp_path):
    """The red half: the walk before this row placed it off RC."""
    caller, rc_common = _repos(tmp_path)
    assert None not in _old(gate._bypass_targets, shape, caller)
    assert _old(gate._bypass_hits_rc, shape, caller, rc_common) is False


@pytest.mark.parametrize(("shape", "expected"), EXACT + UNCHANGED)
def test_each_statement_is_placed_where_it_runs(shape, expected, tmp_path):
    caller, _rc_common = _repos(tmp_path)
    assert _names(gate._bypass_targets(shape, caller)) == expected


@pytest.mark.parametrize(("shape", "expected"), UNCHANGED)
def test_the_old_answer_already_held_these(shape, expected, tmp_path):
    caller, _rc_common = _repos(tmp_path)
    assert _names(_old(gate._bypass_targets, shape, caller)) == expected


@pytest.mark.parametrize(
    "shape",
    NOW_COUNTED + FAIL_CLOSED_OVER_COUNT
    + [shape for shape, _expected in EXACT + UNCHANGED],
)
def test_the_old_answer_is_a_prefix(shape, tmp_path):
    """_bypass_hits_rc can only gain a count: the answer before this row
    is a prefix of the new one, and _has_bypass is unchanged."""
    caller, rc_common = _repos(tmp_path)
    old = _old(gate._bypass_targets, shape, caller)
    new = gate._bypass_targets(shape, caller)
    assert new[:len(old)] == old
    assert gate._has_bypass(shape) is _old(gate._has_bypass, shape)
    if _old(gate._bypass_hits_rc, shape, caller, rc_common):
        assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize(("words", "expected"), [
    (["r=x", "cd", "../rc"], True),
    (["a=1", "b=2", "pushd", "x"], True),
    (["a+=1", "popd"], True),
    (["r=x", "Set-Location", "x"], True),
    (["r=_", "cd", "x"], True),
    # No assignment stripped: a plain cd is the walk's own branch.
    (["cd", "x"], False),
    # A split substitution fragment is no whole assignment word.
    (["r=$(echo", "a)", "cd", "x"], False),
    (["r=`echo", "a`", "cd", "x"], False),
    # Its body only prints `a=1 cd x`: no cd runs (bash reads the
    # statement as one assignment).
    (["r=$(echo", "a=1", "cd", "x)"], False),
    # Not a cd after the assignments, or no command at all.
    (["r=x", "echo", "cd"], False),
    (["r=x", "cd=1"], False),
    (["r=x"], False),
    (["export", "r=x", "cd", "x"], False),
    ([], False),
])
def test_prefixed_cd_reads_whole_prefix_assignments_only(words, expected):
    assert gate._prefixed_cd([words]) is expected


def test_any_reading_counts():
    """A keyword reading and its PowerShell brace reading are both read."""
    assert gate._prefixed_cd([["x"], ["r=x", "cd", "y"]]) is True
    assert gate._prefixed_cd([["x"], ["y"]]) is False


def test_the_reading_is_on_by_default():
    assert gate._PREFIX_CD.get() is True
