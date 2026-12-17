r"""S144-Q-388 (quotes slice): an eval word holding an ANSI-C `$'...'` or a
locale `$"..."` span is read as the text it runs, so `eval $'F=-n'; git
-C <rc> commit $F` and `eval $'cd <rc>'; git commit -n` count at RC.

S144-Q-362 read an eval's literal words as the text bash runs in the
same shell (_eval_reading), but _eval_part read a `$` outside quotes as
an expansion it cannot follow, so an eval with a `$'...'` or `$"..."`
word stayed unread: its assignment or cd reached nothing after it, a
MISS (fail open). bash removes those quotes before eval joins its words:
`$'...'` with its escapes (a NUL ends the span's text), `$"..."` as
"..." (no message catalog).

An escape can also form the git word or the flag only in the reading
(`eval $'cd <rc>\ngit commit -n'`, `eval $'\x67it ...'`), so the
_has_bypass prechecks read such an eval too, as S144-Q-387 made them
read an iex string's backtick escapes.

Measured with Git Bash 5.2.37 (each shape run from <tmp>/caller behind a
`git` function that prints its `-C` directory, or the current one, when
it is given `-n`): bash runs the commit in rc for every NOW_AT_RC and
ADDED_RC shape, in other for ADDED_OTHER, and in the caller (or not at
all) for every NO_BYPASS and CALLER_ONLY shape. TWINS read exactly as
their plain single-quoted twins, recorded over-counts included.

DECISIONS (recorded in the commit):
- The span is read by S144-Q-384's _ansi_c_span (bash 5.2's escapes);
  its text is cut at a NUL, as bash cuts it (`$'F=-n\0'x` is `F=-nx`).
- The mode _EVAL_ANSI_C is folded into S144-Q-362's _EVAL_TEXT layer:
  it only widens which evals that reading reads, and no layer sets it
  inside a walk, so the walk memo is not keyed by it.
- A `$'...'` inside double quotes stays unread: bash keeps it literal.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

_GIT = "git -C ../rc commit $F"

# Run from <tmp>/caller; ../rc is RC, ../other another repo.
NOW_AT_RC = [
    "eval $'F=-n'; " + _GIT,
    'eval $"F=-n"; ' + _GIT,
    r"eval $'F=\x2dn'; " + _GIT,
    r"eval $'F=\055n'; " + _GIT,
    "eval F=$'-n'; " + _GIT,
    # A NUL ends the span's text.
    r"eval $'F=-n\0x'; " + _GIT,
    "eval -- $'F=-n'; " + _GIT,
    "command eval $'F=-n'; " + _GIT,
    "time eval $'F=-n'; " + _GIT,
    "eval $'F=-n; G=x'; " + _GIT,
    "eval $'F=-n;' 'G=x'; " + _GIT,
    "eval $'F=-n' > /dev/null; " + _GIT,
    r"eval $'C=\'git -C ../rc commit -n\''; $C",
    r"eval $'C=git\\ -C\\ ../rc'; $C commit -n",
    r"eval $'C=g\x69t'; $C -C ../rc commit -n",
    # The escape forms the git word or the flag only in the reading.
    r"eval $'\x67it -C ../rc commit -n'",
    r"eval $'git -C ../rc commit \x2dn'",
    r"eval $'cd ../rc\ngit commit -n'",
]
# Counted before but placed only in the caller: now placed where eval's
# cd moves the walk too.
ADDED_RC = [
    "eval $'cd ../rc'; git commit -n",
    'eval $"cd ../rc"; git commit -n',
    r"eval $'cd ../r\x63'; git commit -n",
    r"eval $'cd ../rc\0/x'; git commit -n",
    "f(){ eval $'cd ../rc'; }; f; git commit -n",
]
ADDED_OTHER = [
    "eval $'cd ../other'; git commit -n",
    r"eval $'cd ../other\0'; git commit -n",
]
# bash runs no commit for any of these: the value is not `-n`, a later
# word wins, eval runs in the background or a pipeline's child, the
# `$'` is inside double quotes or escaped, the span never closes, or
# eval is an echo's word.
NO_BYPASS = [
    r"eval $'F=-\cn'; " + _GIT,
    "eval $'F=-n' $'F=x'; " + _GIT,
    "eval $'F=x'; " + _GIT,
    "eval $'F=-n' & " + _GIT,
    "x | eval $'F=-n'; " + _GIT,
    "eval $'F=-n' | x; " + _GIT,
    "eval \"$'F=-n'\"; " + _GIT,
    "eval $'F=-n; " + _GIT,
    "echo eval $'F=-n'; " + _GIT,
    r"eval $'\\x67it -C ../rc commit -n'",
]
# bash runs the commit in the caller: eval never runs its cd here.
CALLER_ONLY = [
    "eval $'cd ../rc' & git commit -n",
    "x | eval $'cd ../rc'; git commit -n",
    "eval \"$'cd ../rc'\"; git commit -n",
]
# bash's cd fails (no ../rcx): the commit runs in the caller; the walk
# reads `cd ../rcx` as its plain twin does, never at rc.
NOT_AT_RC = [
    ("eval $'cd ../rc'x; git commit -n", ["caller", "rcx"]),
]
# (shape, its plain single-quoted twin): the reading is the twin's. Two
# are recorded over-counts of the walk, not of this slice: `git commit
# -nx` (bash's git refuses the `x` switch), and an eval behind `|&` (a
# pipeline's child; S144-Q-422's class).
TWINS = [
    ("eval $'F=-n'; " + _GIT, "eval 'F=-n'; " + _GIT),
    (r"eval $'F=-n\0'x; " + _GIT, "eval 'F=-nx'; " + _GIT),
    ("eval $'cd ../rc'; git commit -n", "eval 'cd ../rc'; git commit -n"),
    ("x |& eval $'cd ../rc'; git commit -n",
     "x |& eval 'cd ../rc'; git commit -n"),
    (r"eval $'cd ../rc\ngit commit -n'",
     "eval 'cd ../rc\ngit commit -n'"),
]
# Answers that must not move. The escaped quote is a recorded over-count
# from before this slice (bash runs a command named `F=-n`).
UNCHANGED = [
    (r"eval \$\'F=-n\'; " + _GIT, ["rc"]),
    ("eval 'cd ../rc'; git commit -n", ["caller", "rc"]),
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _before(func, *args):
    # The reading before this slice: a `$'` / `$"` word is not read.
    token = gate._EVAL_ANSI_C.set(False)
    try:
        return func(*args)
    finally:
        gate._EVAL_ANSI_C.reset(token)


def _old(func, *args):
    # The walk before S144-Q-362: no eval is read as its text.
    token = gate._EVAL_TEXT.set(False)
    try:
        return func(*args)
    finally:
        gate._EVAL_TEXT.reset(token)


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_an_ansi_c_eval_counts_at_rc(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["rc"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_each_new_count_was_a_miss_before_this_slice(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _before(gate._has_bypass, shape) is False
    assert _before(gate._bypass_targets, shape, caller) == []
    assert _before(gate._bypass_hits_rc, shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", ADDED_RC)
def test_an_ansi_c_eval_cd_places_at_rc(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _names(_before(gate._bypass_targets, shape, caller)) == [
        "caller"]
    assert _before(gate._bypass_hits_rc, shape, caller, rc_common) is False
    assert _names(gate._bypass_targets(shape, caller)) == ["caller", "rc"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", ADDED_OTHER)
def test_an_ansi_c_eval_cd_places_elsewhere(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _names(_before(gate._bypass_targets, shape, caller)) == [
        "caller"]
    assert _names(gate._bypass_targets(shape, caller)) == [
        "caller", "other"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", NO_BYPASS)
def test_no_bypass(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is False
    assert gate._bypass_targets(shape, caller) == []
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", CALLER_ONLY)
def test_placed_only_in_the_caller(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _names(gate._bypass_targets(shape, caller)) == ["caller"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize(("shape", "names"), NOT_AT_RC)
def test_placed_but_not_at_rc(shape, names, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _names(gate._bypass_targets(shape, caller)) == names
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize(("shape", "twin"), TWINS)
def test_read_as_its_plain_twin(shape, twin, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is gate._has_bypass(twin)
    assert gate._bypass_targets(shape, caller) == gate._bypass_targets(
        twin, caller)
    assert gate._bypass_hits_rc(shape, caller, rc_common) is (
        gate._bypass_hits_rc(twin, caller, rc_common))


@pytest.mark.parametrize(("shape", "names"), UNCHANGED)
def test_unchanged(shape, names, tmp_path):
    caller, _ = _repos(tmp_path)
    assert _names(_before(gate._bypass_targets, shape, caller)) == names
    assert _names(gate._bypass_targets(shape, caller)) == names


@pytest.mark.parametrize("shape", [
    *NOW_AT_RC, *ADDED_RC, *ADDED_OTHER, *NO_BYPASS, *CALLER_ONLY,
    *(s for s, _ in NOT_AT_RC), *(s for s, _ in TWINS),
    *(s for s, _ in UNCHANGED)])
def test_the_old_answers_are_a_prefix(shape, tmp_path):
    caller, _ = _repos(tmp_path)
    new = gate._bypass_targets(shape, caller)
    for old in (_before(gate._bypass_targets, shape, caller),
                _old(gate._bypass_targets, shape, caller)):
        assert new[:len(old)] == old
    assert _before(gate._has_bypass, shape) <= gate._has_bypass(shape)
    assert _old(gate._has_bypass, shape) <= gate._has_bypass(shape)


@pytest.mark.parametrize(("text", "value"), [
    (r"$'a\x41'b", "aAb"),
    (r"F=$'-n'", "F=-n"),
    (r"$'a\0b'c", "ac"),
    (r"$'it\'s'", "it's"),
    ('$"a b"', "a b"),
    ("$'open", None),
    ('$"$x"', None),
    ("$x", None),
])
def test_the_word_value(text, value):
    read = gate._eval_word_value(text, 0)
    assert (None if read is None else read[0]) == value


def test_the_word_value_before_this_slice():
    assert _before(gate._eval_word_value, "$'a'", 0) is None
    assert _before(gate._eval_word_value, '$"a"', 0) is None


@pytest.mark.parametrize(("text", "hinted"), [
    (r"eval $'cd x\ngit commit -n'", True),
    ("eval 'x'", False),
    ("echo $'x'", False),
    (r"evaluate $'x'", False),
])
def test_the_precheck_hint(text, hinted):
    assert gate._eval_ansi_c_hint(text) is hinted
    assert _before(gate._eval_ansi_c_hint, text) is False


def test_the_mode_is_on_by_default():
    assert gate._EVAL_ANSI_C.get() is True
