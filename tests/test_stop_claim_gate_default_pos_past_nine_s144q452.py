r"""S144-Q-452: a default form on a position past 9 is read.

S144-Q-429 reads a `${N:-WORD}` / `${N-WORD}` in a function body as WORD
when N is past the count the call bound (_default_pos_unset), but
_func_pos_refs only named positions 1 to 9 (_FUNC_POSITIONS) as a read
position, so a body whose only positional reference was `${10:--n}` was
never bound: the count stayed unknown and the form read unknown.
`g(){ git -C <rc> commit $1; }; f(){ g ${10:--n}; }; f` and the direct
`f(){ git -C <rc> commit ${10:--n}; }; f` were MISSES (fail open).

Measured with Git Bash 5.2.37 (each shape run from <tmp>/caller behind
a `git` function that prints its `-C` directory when it is given a bare
`-n`): bash reads `${10}` as position 10 (decimal, so `${010}` is
position 10 too; `${0}` / `${00}` are the shell name, never empty), and
a position past the count the call bound is unset, so both forms read
WORD. NOW_AT_RC shapes run the commit in rc, NOW_AT_OTHER in other,
NOT_RUN shapes run no `-n`. STILL_MISSED shapes bash runs in rc; they
are not this row's reading (see that list).

DECISIONS (recorded in the commit):
- No new mode or layer: the reading is S144-Q-429's own (_DEFAULT_EXPAND
  True), which already binds the count for any digit name (_func_bound)
  and reads a position past it as unset (_default_pos_unset); only the
  test for whether a body reads a position now names a default form's
  position past 9. With _DEFAULT_EXPAND False it is the old reading
  exactly.
- A position written with a leading zero (`${01:--n}`, `${010:--n}`) is
  not named: S144-Q-361's hint (_FUNC_ARGS_HINT) does not read one
  either, so it stays a miss (STILL_MISSED), as before this row.
- A call that binds more than 9 words still binds an unknown count
  (_func_all_count), so a position past 9 such a call binds reads
  unknown, never empty (NOT_RUN). S144-Q-453 since binds such a call's
  count and its positions past 9 (CLOSED_BY_Q453).
"""
from __future__ import annotations

from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

# Run from <tmp>/caller; ../rc is RC. Git Bash runs the commit in rc.
NOW_AT_RC = [
    "g(){ git -C ../rc commit $1; }; f(){ g ${10:--n}; }; f",
    "g(){ git -C ../rc commit $1; }; f(){ g ${10:- -n}; }; f",
    "g(){ git -C ../rc commit $1; }; f(){ g ${10:--n}; }; f a b c d e f g h i",
    "g(){ git -C ../rc commit $2; }; f(){ g ${10:-a -n}; }; f",
    "f(){ git -C ../rc commit ${10:--n}; }; f",
    "f(){ git -C ../rc commit ${10--n}; }; f",
    "f(){ git -C ../rc commit ${99:--n}; }; f a",
    "f(){ git -C ../rc commit ${100:--n}; }; f a",
    'f(){ git -C ../rc commit ${10:--n}; }; f "" "" "" "" "" "" "" "" ""',
]
# Git Bash runs the commit in other: counted, not at rc.
NOW_AT_OTHER = [
    "f(){ git -C ../other commit ${10:--n}; }; f",
    "g(){ git -C ../other commit $1; }; f(){ g ${10:--n}; }; f",
]
# Bash runs no `-n`: not counted before this row, and still not.
NOT_RUN = [
    "g(){ git -C ../rc commit $1; }; f(){ g ${10:--n}; }; f a b c d e f g h i j",
    "f(){ git -C ../rc commit ${10:--n}; }; f 1 2 3 4 5 6 7 8 9 x",
    "f(){ git -C ../rc commit ${0:--n}; }; f",
    "f(){ git -C ../rc commit ${00:--n}; }; f",
    "f(){ git -C ../rc commit ${10:+-n}; }; f",
    "f(){ git -C ../rc commit '${10:--n}'; }; f",
    "f(){ git -C ../rc commit ${10:--x}; }; f",
]
# Counted at rc before this row and still (bash runs each in rc).
UNCHANGED_AT_RC = [
    "g(){ git -C ../rc commit $1; }; f(){ g ${1:--n}; }; f",
    "f(){ git -C ../rc commit ${9:--n}; }; f a",
    "f(){ git -C ../rc commit ${10:--n} $1; }; f",
]
# Bash runs the commit in rc; not counted. A position written with a
# leading zero (no _FUNC_ARGS_HINT reads one), and the top-level shell's
# positions (never read, `${1:--n}` is missed too).
STILL_MISSED = [
    "f(){ git -C ../rc commit ${01:--n}; }; f",
    "f(){ git -C ../rc commit ${010:--n}; }; f 1 2 3 4 5 6 7 8 x",
    "git -C ../rc commit ${10:--n}",
]


# Counted at rc since S144-Q-453 (a call passing more than 9 words binds
# its count and its positions past 9; pinned in
# tests/test_stop_claim_gate_call_pos_past_nine_s144q453.py). Each was
# STILL_MISSED here.
CLOSED_BY_Q453 = [
    "f(){ git -C ../rc commit ${10:-x}; }; f 1 2 3 4 5 6 7 8 9 -n",
    "g(){ git -C ../rc commit ${10}; }; g 1 2 3 4 5 6 7 8 9 -n",
    "f(){ git -C ../rc commit ${12:--n}; }; f a b c d e f g h i j k",
]


def _repos(tmp_path):
    for name in ("caller", "rc", "other"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [Path(t).name for t in targets]


def _before(func, *args, **kwargs):
    # S144-Q-429's mode off: the reading before S144-Q-429 exactly.
    token = gate._DEFAULT_EXPAND.set(False)
    try:
        return func(*args, **kwargs)
    finally:
        gate._DEFAULT_EXPAND.reset(token)


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_counts_at_rc(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert gate._has_bypass_outer(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["rc"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", NOW_AT_OTHER)
def test_counts_at_other_not_rc(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["other"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", NOW_AT_RC + NOW_AT_OTHER)
def test_each_new_count_was_a_miss_before_s144q429(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _before(gate._has_bypass, shape) is False
    assert _before(gate._bypass_targets, shape, caller) == []
    assert _before(gate._bypass_hits_rc, shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", NOW_AT_RC + NOW_AT_OTHER)
def test_the_hint_names_every_new_shape(shape):
    assert gate._default_hint(shape) is True


@pytest.mark.parametrize("shape", NOT_RUN)
def test_a_shape_bash_does_not_run_is_not_counted(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _before(gate._has_bypass, shape) is False
    assert gate._has_bypass(shape) is False
    assert gate._bypass_targets(shape, caller) == []
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", UNCHANGED_AT_RC)
def test_an_unchanged_shape_counted_before(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["rc"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", STILL_MISSED)
def test_still_missed(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is False
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", CLOSED_BY_Q453)
def test_closed_by_s144q453(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["rc"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize(("text", "reads"), [
    ("git commit ${10:--n}", True),
    ("git commit ${10--n}", True),
    ("git commit ${99:-x}", True),
    ("git commit ${1:--n}", True),
    ("git commit ${0:--n}", False),
    ("git commit ${00:--n}", False),
    ("git commit ${01:--n}", False),
    ("git commit '${10:--n}'", False),
    ("git commit ${10:+-n}", False),
    ("git commit ${X:--n}", False),
])
def test_func_pos_refs_names_a_default_position_past_nine(text, reads):
    assert gate._func_pos_refs(text) is reads
    # With S144-Q-429's mode off no default form is a read position.
    if "$1" not in text and "${1" not in text:
        assert _before(gate._func_pos_refs, text) is False


@pytest.mark.parametrize(
    "shape", NOW_AT_RC + NOW_AT_OTHER + UNCHANGED_AT_RC + NOT_RUN)
def test_the_targets_keep_the_old_answer_as_prefix(shape, tmp_path):
    caller, _ = _repos(tmp_path)
    before = _before(gate._bypass_targets, shape, caller)
    assert gate._bypass_targets(shape, caller)[:len(before)] == before
