r"""S144-Q-449: a default form on `$@` / `$*` a function call bound is read.

S144-Q-429 read a bash default form `${NAME:-WORD}` / `${NAME-WORD}` of a
plain name or a position (_DEFAULT_REF), and S144-Q-368 read a `$@` /
`$*` / `${@}` / `${*}` as the positions a call bound (_func_all_text).
The default form on `@` / `*` was neither, so it stayed an unread word
whose `{` made a call word's count unknown (_func_args_glob): `g(){ git
-C <rc> commit $1; }; f(){ g ${@:-1}; }; f -n` and `f(){ git -C <rc>
commit ${@:--n}; }; f` were MISSES (fail open).

Measured with Git Bash 5.2.37 (each shape run from <tmp>/caller behind a
`git` function that prints its `-C` directory when it is given a bare
`-n`): bash reads `${@-WORD}` / `${*-WORD}` as WORD when the function
holds no position, else as `$@` / `$*`; `${@:-WORD}` / `${*:-WORD}` read
WORD also when it holds exactly one position and that one is empty (two
empty positions are no WORD: `f '' ''` passes no word unquoted, and two
empty words quoted). Quoted, `"${@-}"` with no position passes ONE empty
word (`"$@"` passes none), and `"${@:-x}"` keeps each position its own
word as `"$@"` does. NOW_AT_RC shapes run the commit in rc, NOW_AT_OTHER
in other, NOT_RUN shapes run no `-n`. STILL_MISSED shapes bash runs in
rc; they are not this row's reading (see that list).

DECISIONS (recorded in the commit):
- Read under S144-Q-429's own mode (_DEFAULT_EXPAND), as the row's
  acceptance names, and only where a call bound a count (_FUNC_ALL_COUNT,
  so only under _FUNC_CALL_ALL, where _func_all_text reads at all); the
  mode's False is still the reading before S144-Q-429 exactly, and its
  hint (_default_hint) now also names the `@` / `*` form. No new mode or
  layer: the form is a same-root sibling of S144-Q-429's position form.
- WORD is read only when the count is KNOWN and bash reads WORD for it;
  an unknown count reads the positions as `${@}` does (nine and an
  unknown word), so an unknown count stays unknown.
- Only a WORD of plain characters, as _DEFAULT_REF reads one; `${@:-$X}`
  stays unread (as `${1:-$X}` does under S144-Q-429).
- A default form in a body a `shift` moved is kept unread (rewritten by
  _func_shift_text to a form no reader reads), so `f(){ shift; g
  ${@:-x}; }; f -n` (bash passes x) is not misread as `-n`. Reading the
  moved form is filed separately (S144-Q-450).
"""
from __future__ import annotations

from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

# Run from <tmp>/caller; ../rc is RC. Git Bash runs the commit in rc.
NOW_AT_RC = [
    "g(){ git -C ../rc commit $1; }; f(){ g ${@:-1}; }; f -n",
    "g(){ git -C ../rc commit $1; }; f(){ g ${@-1}; }; f -n",
    "g(){ git -C ../rc commit $1; }; f(){ g ${*:-1}; }; f -n",
    "g(){ git -C ../rc commit $1; }; f(){ g ${*-x}; }; f -n",
    "g(){ git -C ../rc commit $1; }; f(){ g ${@:--n}; }; f",
    "g(){ git -C ../rc commit $1; }; f(){ g ${@:--n}; }; f ''",
    "g(){ git -C ../rc commit $1; }; f(){ g ${*:--n}; }; f ''",
    "g(){ git -C ../rc commit $1; }; f(){ g ${@--n}; }; f",
    "g(){ git -C ../rc commit $2; }; f(){ g ${@:-x}; }; f a -n",
    "f(){ git -C ../rc commit ${@:-x}; }; f -n",
    "f(){ git -C ../rc commit ${@:--n}; }; f",
    'f(){ git -C ../rc commit "${@:--n}"; }; f',
    'g(){ git -C ../rc commit $1; }; f(){ g "${@:-x}"; }; f -n',
    "g(){ git -C ../rc commit $1; }; f(){ g ${@-}; }; f -n",
    "g(){ git -C ../rc commit $1; }; f(){ g ${@:-*}; }; f -n",
    "f(){ git -C ../rc commit ${@:--n} x; }; f",
]
# Git Bash runs the commit in other: counted, not at rc.
NOW_AT_OTHER = [
    "g(){ git -C ../other commit $1; }; f(){ g ${@:-1}; }; f -n",
    "g(){ git -C ../other commit $1; }; f(){ g ${@:--n}; }; f",
]
# Bash runs no `-n`: not counted before this row, and still not.
NOT_RUN = [
    "g(){ git -C ../rc commit $1; }; f(){ g ${@:-1}; }; f",
    "g(){ git -C ../rc commit $1; }; f(){ g ${@-x}; }; f ''",
    "g(){ git -C ../rc commit $1; }; f(){ g ${@:--n}; }; f a",
    "g(){ git -C ../rc commit $1; }; f(){ g ${@--n}; }; f ''",
    "g(){ git -C ../rc commit $1; }; f(){ g ${@:--n}; }; f '' ''",
    "g(){ git -C ../rc commit $1; }; f(){ g '${@:--n}'; }; f",
    "g(){ git -C ../rc commit $1; }; f(){ g \\${@:--n}; }; f",
    "g(){ git -C ../rc commit $1; }; f(){ g ${@:-x}; }; f",
    "g(){ git -C ../rc commit $1; }; f(){ shift; g ${@:-x}; }; f -n",
    "g(){ git -C ../rc commit $1; }; f(){ shift; g ${@:--x}; }; f -n",
]
# Counted at rc before this row and still (bash runs each in rc).
UNCHANGED_AT_RC = [
    'g(){ git -C ../rc commit $2; }; f(){ g "${@:-x}" -n; }; f',
    'g(){ git -C ../rc commit $2; }; f(){ g "${@-}" -n; }; f',
    "g(){ git -C ../rc commit $2; }; f(){ g \"${@:-x}\" -n; }; f ''",
    "g(){ git -C ../rc commit $1; }; f(){ g ${1:-x}; }; f -n",
]
# Bash runs the commit in rc; not counted. A default form in a body a
# `shift` moved is kept unread (filed S144-Q-450); a WORD holding a `$` is
# no WORD _DEFAULT_REF reads (as `${1:-$X}` under S144-Q-429); and a call
# word whose braces hold a blank is split at it (_call_words), as S144-Q-
# 429's `g ${1:- -n}` is too (filed S144-Q-451).
STILL_MISSED = [
    "g(){ git -C ../rc commit $1; }; f(){ shift; g ${@:--n}; }; f a",
    "g(){ git -C ../rc commit $1; }; f(){ shift; g ${@:-x}; }; f a -n",
    "g(){ git -C ../rc commit $1; }; f(){ g ${@:-$X}; }; X=-n; f",
    "g(){ git -C ../rc commit $1; }; f(){ g ${@:- -n}; }; f",
    "g(){ git -C ../rc commit $1; }; f(){ g ${1:- -n}; }; f",
]


def _repos(tmp_path):
    for name in ("caller", "rc", "other"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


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
def test_each_new_count_was_a_miss_before_this_row(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _before(gate._has_bypass, shape) is False
    assert _before(gate._has_bypass_outer, shape) is False
    assert _before(gate._bypass_targets, shape, caller) == []
    assert _before(gate._bypass_hits_rc, shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", NOW_AT_RC + NOW_AT_OTHER)
def test_each_new_count_needs_the_bound_count(shape):
    # The form is read only where a call bound a count (_FUNC_CALL_ALL).
    assert _with(gate._FUNC_CALL_ALL, False, gate._has_bypass,
                 shape) is False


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


def _bound(*values):
    bound = {"#": str(len(values))}
    bound.update({str(n): v for n, v in enumerate(values, 1)})
    return bound


@pytest.mark.parametrize(("text", "values", "expected"), [
    # No position: WORD for every form.
    ("${@:-W}", (), "W"),
    ("${@-W}", (), "W"),
    ("${*:-W}", (), "W"),
    ("${*-W}", (), "W"),
    ('"${@-}"', (), '""'),
    # One empty position: WORD only with the colon.
    ("${@:-W}", ("",), "W"),
    ("${*:-W}", ("",), "W"),
    ("${@-W}", ("",), "${1}"),
    # Two empty positions: never WORD.
    ("${@:-W}", ("", ""), "${1} ${2}"),
    # Positions held: the `$@` / `$*` reading.
    ("${@:-W}", ("-n",), "${1}"),
    ('"${@:-W}"', ("a", "-n"), '"${1}" "${2}"'),
    ('"${*:-W}"', ("a", "-n"), '"${1} ${2}"'),
    ("x${@-W}y", (), "xWy"),
    # Kept: single-quoted, escaped, a WORD the form does not read.
    ("'${@:-W}'", (), "'${@:-W}'"),
    ("\\${@:-W}", (), "\\${@:-W}"),
    ("${@:-$X}", (), "${@:-$X}"),
    ("${@:=W}", (), "${@:=W}"),
    ("${@:+W}", (), "${@:+W}"),
])
def test_the_form_reads_as_bash_reads_it(text, values, expected):
    assert gate._func_all_text(text, _bound(*values)) == expected
    assert _before(gate._func_all_text, text, _bound(*values)) == text


def test_an_unknown_count_reads_the_positions():
    bound = {"#": gate._UNSET}
    assert gate._func_all_text("${@:-W}", bound) == (
        gate._func_all_text("${@}", bound))


def test_no_bound_count_keeps_the_form():
    assert gate._func_all_text("${@:-W}", {}) == "${@:-W}"
    assert _with(gate._FUNC_CALL_ALL, False, gate._func_all_text,
                 "${@:-W}", _bound()) == "${@:-W}"


@pytest.mark.parametrize(("raw", "values", "glob"), [
    ("${@:-1}", ("-n",), False),
    ("${@:-1}", (), False),
    ("${*-x}", ("-n",), False),
    ("${@:-*}", ("-n",), False),
    ("${@:-*}", (), True),
    ("${@:-{a,b}}", (), True),
    ("${@-x}*", ("-n",), True),
    ("\\${@:-1}", (), True),
    ("${@:-$X}", (), True),
])
def test_the_glob_reads_the_word_bash_uses(raw, values, glob):
    assert gate._func_args_glob(raw, _bound(*values)) is glob
    assert _before(gate._func_args_glob, raw, _bound(*values)) is True
    assert gate._func_args_glob(raw, {}) is True


def test_the_words_read_past_a_default_form():
    assert gate._func_words(_bound("-n"), ("${@:-x}", "b")) == (
        ["-n", "b"], True)
    assert gate._func_words(_bound(), ("${@:-x}", "b")) == (
        ["x", "b"], True)
    assert _before(gate._func_words, _bound(), ("${@:-x}", "b")) == (
        [], False)


@pytest.mark.parametrize("offset", [1, 2])
def test_a_moved_default_form_is_kept_unread(offset):
    moved = gate._func_shift_text("g ${@:-x} ${*-y}", offset)
    assert gate._func_all_text(moved, _bound("a", "-n")) == moved
    assert gate._func_args_glob(moved, _bound("a", "-n")) is True
    assert _before(gate._func_shift_text, "g ${@:-x}", offset) == (
        "g ${@:-x}")


def test_a_glued_suffix_reads_as_the_plain_command_does():
    # Bash passes `-nx` here, a bundled flag (the stub git saw no bare
    # `-n`). The gate counts the plain `git -C <rc> commit -nx` (its own
    # fail-closed reading, see S144-Q-446), and the default form expands
    # to exactly that word.
    plain = "git -C ../rc commit -nx"
    shape = "g(){ git -C ../rc commit $1; }; f(){ g ${@:-1}x; }; f -n"
    assert gate._has_bypass(plain) is True
    assert gate._has_bypass(shape) is True
    assert _before(gate._has_bypass, shape) is False


@pytest.mark.parametrize("command", NOW_AT_RC + NOW_AT_OTHER)
def test_the_hint_names_every_new_shape(command):
    assert gate._default_hint(command) is True


@pytest.mark.parametrize("command", [
    "f(){ git commit $@; }", "f(){ git commit ${@:2}; }",
    "f(){ git commit ${@:=x}; }", "f(){ git commit ${#@}; }",
])
def test_the_hint_names_no_other_all_form(command):
    assert gate._default_hint(command) is False


@pytest.mark.parametrize(
    "shape", NOW_AT_RC + NOW_AT_OTHER + UNCHANGED_AT_RC + NOT_RUN)
def test_the_targets_keep_the_old_answer_as_prefix(shape, tmp_path):
    caller, _ = _repos(tmp_path)
    before = _before(gate._bypass_targets, shape, caller)
    assert gate._bypass_targets(shape, caller)[:len(before)] == before
