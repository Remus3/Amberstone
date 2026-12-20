r"""S144-Q-450: a default form on `$@` / `$*` a `shift` moved is read.

S144-Q-449 read a `${@:-WORD}` / `${@-WORD}` (`*` too) where a call bound
a count, but in a body a `shift` moved (S144-Q-382) _func_shift_text
rewrote it to `${@:N:-WORD}`, which no reader read: the word stayed an
unread `{` word, so `g(){ git -C <rc> commit $1; }; f(){ shift; g
${@:--n}; }; f a` was a MISS (fail open).

Measured with Git Bash 5.2.37 (each shape run from <tmp>/caller behind a
`git` function that prints its `-C` directory when it is given a bare
`-n`; harness `_scratch/q450/run.sh`, not kept): after N shifts bash reads
the form against the positions left, so it reads WORD when none is left,
or (with the colon) exactly one is left and it is empty; else the
positions left. A `shift` larger than the positions left FAILS and moves
nothing (`f(){ shift 2; g ${@:--n}; }; f -n` passes `-n`), so with no
position at all every `shift` fails and WORD is read (`f(){ shift; g
${@:--n}; }; f` runs the commit). A user-written `${@:2:--n}` is a bash
error (`substring expression < 0`), not a moved default form.

DECISIONS (recorded in the commit):
- No new mode or layer: the reading extends S144-Q-449's, under the same
  modes (_DEFAULT_EXPAND with _FUNC_CALL_ALL and a bound count;
  _FUNC_CALL_SHIFT writes the moved form).
- The moved form carries a sentinel (_FUNC_SHIFT_FROM_MARK) between its
  start and its sign, so a user-written `${@:2:--n}` / `${@:2-n}` is
  never read as a moved default form.
- Where the shifts moved past every position but a call bound some
  (bound count > 0 and offset > count, a `shift` that failed), how far
  the positions moved is unknown: WORD is not read, the positions from N
  are (as `${@:N}` reads them), so `f(){ shift 2; g ${@:--n}; }; f -n`
  stays a fail-open miss (STILL_MISSED).
- A bound position holding a `$` is a word the walk left unread (a
  `"$@"` or `"${a[@]}"` a reading passed on unexpanded, which bash may
  pass as any number of words), so the count is not known and WORD is
  not read: `h(){ shift; g ${@:--n}; }; f(){ h "$@"; }; f a b` passes
  `b` (the verifier's round-1 refutation). A single-quoted `h '$@'` is
  then a fail-open miss (STILL_MISSED).

S144-P-1345: one `_bypass_targets` walk of these shapes takes 3 to 9 s, and
the tests below ask for the same walk up to three times per reading, so each
(shape, reading) is walked once and its answer shared
(tests/_stop_claim_walks.py).
"""
from __future__ import annotations

from pathlib import Path

import pytest

from tests import _stop_claim_walks as walks
from tools import stop_claim_gate as gate

_G = "g(){ git -C ../rc commit $1; }; "
_H = _G + "h(){ shift; g ${@:--n}; }; "

# Run from <tmp>/caller; ../rc is RC. Git Bash runs the commit in rc.
NOW_AT_RC = [
    _G + "f(){ shift; g ${@:--n}; }; f a",
    _G + "f(){ shift; g ${@:-x}; }; f a -n",
    _G + "f(){ shift; g ${@:--n}; }; f a ''",
    _G + "f(){ shift; g ${@--n}; }; f a",
    _G + "f(){ shift; g ${*:--n}; }; f a",
    _G + "f(){ shift; g ${*-x}; }; f a -n",
    _G + "f(){ shift 2; g ${@:--n}; }; f a b",
    _G + "f(){ shift; shift; g ${@:--n}; }; f a b",
    _G + "f(){ shift 3; g ${@:--n}; }; f a b c",
    _G + "f(){ shift; g ${@:--n}; }; f",
    _G + "f(){ shift; g ${@:-*}; }; f a -n",
    _G + "f(){ shift; g ${@:-1}; }; f a -n b",
    "f(){ shift; git -C ../rc commit ${@:--n}; }; f a",
    'f(){ shift; git -C ../rc commit "${@:--n}"; }; f a',
    "f(){ shift; git -C ../rc commit ${@:-x}; }; f a -n",
    "f(){ shift; git -C ../rc commit ${@:--n}; }; f",
    "f(){ shift; git -C ../rc commit ${*-x}; }; f a -n",
    "g(){ git -C ../rc commit $2; }; f(){ shift; g ${@:-x} -n; }; f a",
    # A blank in WORD: the call word is kept whole (S144-Q-451's
    # _CALL_DEFAULT_SPAN, which now names the moved form too).
    _G + "f(){ shift; g ${@:- -n}; }; f a",
    _G + 'f(){ shift; g "${@:- -n}"; }; f a',
    "g(){ git -C ../rc commit $2; }; f(){ shift; g ${@:-x -n}; }; f a",
    # Nested: f's `"$@"` passes one word, h shifts it away.
    _H + 'f(){ h "$@"; }; f a',
]
# Git Bash runs the commit in other: counted, not at rc.
NOW_AT_OTHER = [
    "g(){ git -C ../other commit $1; }; f(){ shift; g ${@:--n}; }; f a",
    "g(){ git -C ../other commit $1; }; f(){ shift; g ${*- -n}; }; f a",
]
# Bash runs no `-n` (or errors): not counted before this row, and still not.
NOT_RUN = [
    _G + "f(){ shift; g ${@:-x}; }; f -n",
    _G + "f(){ shift; g ${@--n}; }; f a ''",
    _G + "f(){ shift 2; g ${@:--n}; }; f a",
    _G + "f(){ shift; g ${@:--n}; }; f a b",
    _G + "f(){ shift; g ${@:--n}; }; f a '' ''",
    _G + "f(){ shift; g ${@:--x}; }; f -n",
    _G + "f(){ shift; g ${@:-x}; }; f a ''",
    _G + "f(){ shift; g ${@-x}; }; f a ''",
    _G + "f(){ shift; g ${@:- -n}; }; f a x",
    # Nested: an unread `"$@"` / `"${a[@]}"` is no known count.
    _H + 'f(){ h "$@"; }; f a b',
    _H + 'f(){ shift; h "$@"; }; f a b c',
    _H + 'f(){ a=(x y); h "${a[@]}"; }; f',
    _H + 'f(){ h "${@:2}"; }; f a b c',
    # User-written: a bash error, never a moved default form.
    _G + "f(){ g ${@:2:--n}; }; f a",
    _G + "f(){ g ${@:1:--n}; }; f",
    "f(){ shift; git -C ../rc commit '${@:--n}'; }; f a",
    "f(){ shift; git -C ../rc commit \\${@:--n}; }; f a",
]
# Counted at rc before this row and still (bash runs each in rc).
UNCHANGED_AT_RC = [
    'g(){ git -C ../rc commit $2; }; f(){ shift; g "${@-}" -n; }; f a',
]
# Bash runs the commit in rc; not counted. A `shift` that failed moved
# the positions an unknown way (see DECISIONS).
STILL_MISSED = [
    _G + "f(){ shift 2; g ${@:--n}; }; f -n",
    _H + "h '$@'",
]


@pytest.fixture(autouse=True)
def _shared_walks(monkeypatch):
    walks.share(monkeypatch)


@pytest.fixture(scope="module")
def repos(tmp_path_factory):
    return walks.repos(tmp_path_factory)


def _names(targets):
    return [Path(t).name for t in targets]


def _with(var, value, func, *args, **kwargs):
    token = var.set(value)
    try:
        return func(*args, **kwargs)
    finally:
        var.reset(token)


def _before(func, *args, **kwargs):
    # S144-Q-429's mode off: the reading before S144-Q-429 exactly.
    return _with(gate._DEFAULT_EXPAND, False, func, *args, **kwargs)


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_counts_at_rc(shape, repos):
    caller, rc_common = repos
    assert gate._has_bypass(shape) is True
    assert gate._has_bypass_outer(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["rc"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", NOW_AT_OTHER)
def test_counts_at_other_not_rc(shape, repos):
    caller, rc_common = repos
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["other"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", NOW_AT_RC + NOW_AT_OTHER)
def test_each_new_count_was_a_miss_before(shape, repos):
    caller, rc_common = repos
    assert _before(gate._has_bypass, shape) is False
    assert _before(gate._bypass_targets, shape, caller) == []
    assert _before(gate._bypass_hits_rc, shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", NOW_AT_RC + NOW_AT_OTHER)
def test_each_new_count_needs_the_shift_reading(shape):
    # The moved form is written only under _FUNC_CALL_SHIFT, and read
    # only where a call bound a count (_FUNC_CALL_ALL).
    assert _with(gate._FUNC_CALL_SHIFT, False, gate._has_bypass,
                 shape) is False
    assert _with(gate._FUNC_CALL_ALL, False, gate._has_bypass,
                 shape) is False


@pytest.mark.parametrize("shape", NOT_RUN)
def test_a_shape_bash_does_not_run_is_not_counted(shape, repos):
    caller, rc_common = repos
    assert gate._has_bypass(shape) is False
    assert gate._bypass_targets(shape, caller) == []
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", UNCHANGED_AT_RC)
def test_an_unchanged_shape_counted_before(shape, repos):
    caller, rc_common = repos
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["rc"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", STILL_MISSED)
def test_still_missed(shape, repos):
    caller, rc_common = repos
    assert gate._has_bypass(shape) is False
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize(
    "shape", NOW_AT_RC + NOW_AT_OTHER + UNCHANGED_AT_RC + NOT_RUN)
def test_the_targets_keep_the_old_answer_as_prefix(shape, repos):
    caller, _ = repos
    before = _before(gate._bypass_targets, shape, caller)
    assert gate._bypass_targets(shape, caller)[:len(before)] == before


def _bound(*values):
    bound = {"#": str(len(values))}
    bound.update({str(n): v for n, v in enumerate(values, 1)})
    return bound


@pytest.mark.parametrize(("text", "offset", "values", "expected"), [
    # None left: WORD for every form.
    ("${@:-W}", 1, ("a",), "W"),
    ("${@-W}", 1, ("a",), "W"),
    ("${*:-W}", 2, ("a", "b"), "W"),
    ("${*-W}", 1, ("a",), "W"),
    ('"${@-}"', 1, ("a",), '""'),
    # No position at all: every shift failed, WORD.
    ("${@:-W}", 1, (), "W"),
    ("${@:-W}", 3, (), "W"),
    # One empty position left: WORD only with the colon.
    ("${@:-W}", 1, ("a", ""), "W"),
    ("${@-W}", 1, ("a", ""), "${2}"),
    # Two empty positions left: never WORD.
    ("${@:-W}", 1, ("a", "", ""), "${2} ${3}"),
    # Positions left: the `${@:N}` reading.
    ("${@:-W}", 1, ("a", "-n"), "${2}"),
    ('"${@:-W}"', 1, ("a", "b", "-n"), '"${2}" "${3}"'),
    ('"${*:-W}"', 1, ("a", "b", "-n"), '"${2} ${3}"'),
    ("x${@-W}y", 1, ("a",), "xWy"),
    # A shift that failed (offset past a count above 0): never WORD.
    ("${@:-W}", 2, ("a",), ""),
    # Kept: single-quoted, escaped, a WORD the form does not read.
    ("'${@:-W}'", 1, ("a",), "'${@:-W}'"),
    ("\\${@:-W}", 1, ("a",), "\\${@:-W}"),
])
def test_the_moved_form_reads_as_bash_reads_it(text, offset, values,
                                               expected):
    moved = gate._func_shift_text(text, offset)
    assert gate._func_all_text(moved, _bound(*values)) == expected


@pytest.mark.parametrize("text", ["${@:2:-W}", "${@:2-W}", "${*:3:--n}"])
def test_a_user_written_slice_is_no_moved_form(text):
    # Bash reads `${@:2:-W}` as a slice whose length is `-W`, not as a
    # default form; it stays unread.
    bound = _bound("a", "b")
    assert gate._func_all_text(text, bound) == text
    assert gate._func_args_glob(text, bound) is True


@pytest.mark.parametrize("value", ["$@", "${a[@]}", "${@:2}", "x$Y"])
def test_a_position_holding_a_dollar_is_no_known_count(value):
    moved = gate._func_shift_text("${@:-W}", 1)
    assert gate._func_all_text(moved, _bound(value)) == ""
    assert gate._func_all_default_word(_bound(value), ":", 2) is False
    assert gate._func_all_default_word(_bound("a"), ":", 2) is True


def test_the_moved_form_carries_the_sentinel():
    moved = gate._func_shift_text("g ${@:-x} ${*-y}", 1)
    assert moved == ("g ${@:2" + gate._FUNC_SHIFT_FROM_MARK + ":-x} ${*:2"
                     + gate._FUNC_SHIFT_FROM_MARK + "-y}")
    assert _before(gate._func_shift_text, "g ${@:-x}", 1) == "g ${@:-x}"


def test_an_unknown_count_reads_the_positions():
    bound = {"#": gate._UNSET}
    moved = gate._func_shift_text("${@:-W}", 1)
    assert gate._func_all_text(moved, bound) == gate._func_all_text(
        gate._func_shift_text("${@}", 1), bound)


@pytest.mark.parametrize(("raw", "offset", "values", "glob"), [
    ("${@:-1}", 1, ("a", "-n"), False),
    ("${@:-1}", 1, ("a",), False),
    ("${@:-*}", 1, ("a", "-n"), False),
    ("${@:-*}", 1, ("a",), True),
    ("${@:-*}", 1, (), True),
    ("${@:-*}", 2, ("a",), False),
    ("${@-x}*", 1, ("a", "-n"), True),
])
def test_the_glob_reads_the_word_bash_uses(raw, offset, values, glob):
    moved = gate._func_shift_text(raw, offset)
    assert gate._func_args_glob(moved, _bound(*values)) is glob
    assert gate._func_args_glob(moved, {}) is True


def test_a_moved_form_with_a_blank_is_one_call_word():
    moved = gate._func_shift_text("g ${@:- -n} b", 1)
    assert [w for w, _ in gate._call_words(moved)] == [
        "g", "${@:2" + gate._FUNC_SHIFT_FROM_MARK + ":- -n}", "b"]


def test_the_words_read_past_a_moved_default_form():
    moved = gate._func_shift_text("${@:-x}", 1)
    assert gate._func_words(_bound("a", "-n"), (moved, "b")) == (
        ["-n", "b"], True)
    assert gate._func_words(_bound("a"), (moved, "b")) == (
        ["x", "b"], True)
