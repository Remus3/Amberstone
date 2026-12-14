r"""S144-Q-448: a `${@:N:L}` / `${*:N:L}` length slice is read.

S144-Q-382 reads a sliced `${@:N}` / `${*:N}` as the positions from N on
(_func_all_text, under _FUNC_CALL_SHIFT), and S144-Q-446 strips it from a
call word's glob check (_func_args_glob). A slice with a length,
`${@:N:L}`, was no form either reads: it stayed an unknown expansion in a
body, and its `{` made a call word's count unknown. So `g(){ git -C <rc>
commit $1; }; f(){ g ${@:2:1}; }; f a -n` and `f(){ git -C <rc> commit
${@:2:1}; }; f a -n` were MISSES (fail open).

Measured with Git Bash 5.2.37: each NOW_AT_RC shape run from <tmp>/caller
behind a `git` function that prints its `-C` directory when it is given
a bare `-n` runs the commit in rc; each NOW_AT_OTHER shape runs it in
other. NOT_RUN shapes bash runs with no `-n` (`${@:2:-1}` is an error,
`substring expression < 0`). STILL_MISSED shapes bash runs in rc; they
are forms this row does not read (see that list).

Bash reads `${@:N:L}` as the positions N .. N+L-1 that exist (none for an
L of 0), each its own word inside double quotes for `@`; `"${@:N:L}"`
holding none passes no word at all, and `"${*:N:L}"` holding none passes
one empty word. After a `shift`, the slice reads from the moved
positions (`f(){ shift; g ${@:2:1}; }; f a b -n` passes `-n`).

DECISIONS (recorded in the commit):
- The length form is a same-root sibling of S144-Q-382's `${@:N}`
  reading, so it is read under that row's own mode (_FUNC_CALL_SHIFT),
  as `${@:N}` is; with that mode off neither is read, as before this row.
  No new mode or layer: _FUNC_SHIFT_HINT already names `${@:` and
  S144-Q-427's hint already names a `${`.
- Only the length form `:L` with L from 0 to 99 written with no leading
  zero (bash reads `01` as octal), after an N from 1 to 99 (the N
  _FUNC_ALL_FROM_REF reads). Every other form (`${@:2:01}`, `${@: 2:1}`,
  `${@:2:1+0}`, `${@:2:-1}`) keeps its `{`, unread, as before.
- _func_shift_text moves the length form's start as it moves `${@:N}`'s
  (`${@:2:1}` after one `shift` is `${@:3:1}`), keeping its length.
- With an unknown count, a slice that ends at position 9 or before reads
  just its positions (each bound, or unknown past the last known word);
  one that runs past 9 reads as `${@:N}` did (the positions to 9 and one
  unknown word).
- A slice under a caller's unread `"$@"` reads as `$2` and `${@:2}`
  already do there (filed S144-Q-454). S144-Q-454 then made such a word's
  count unknown, so none of them counts any more (bash runs no `-n`).
"""
from __future__ import annotations

from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

# Run from <tmp>/caller; ../rc is RC. Git Bash runs the commit in rc.
NOW_AT_RC = [
    "g(){ git -C ../rc commit $1; }; f(){ g ${@:2:1}; }; f a -n",
    "g(){ git -C ../rc commit $1; }; f(){ g ${*:2:1}; }; f a -n",
    "g(){ git -C ../rc commit $2; }; f(){ g ${@:1:2}; }; f a -n",
    "g(){ git -C ../rc commit $1; }; f(){ g ${@:1:1}; }; f -n b",
    "g(){ git -C ../rc commit $1; }; f(){ g ${@:3:5}; }; f a b -n",
    "g(){ git -C ../rc commit $1; }; f(){ g ${@:2:1}; }; f a '-n b'",
    'g(){ git -C ../rc commit $1; }; f(){ g "${@:2:1}"; }; f a -n',
    'g(){ git -C ../rc commit $3; }; f(){ g "${@:1:2}" -n; }; f a b',
    "g(){ git -C ../rc commit $1; }; f(){ shift; g ${@:2:1}; }; f a b -n",
    "g(){ git -C ../rc commit $1; }; f(){ shift; g ${@:1:1}; }; f a -n",
    "g(){ git -C ../rc commit $1; }; f(){ shift 2; g ${@:1:1}; }; f a b -n",
    "g(){ git -C ../rc commit $1; }; f(){ g ${@:10:1}; }; "
    "f 1 2 3 4 5 6 7 8 9 -n",
    "f(){ git -C ../rc commit ${@:2:1}; }; f a -n",
    'f(){ git -C ../rc commit "${@:2:1}"; }; f a -n',
]
# Git Bash runs the commit in other: counted, not at rc.
NOW_AT_OTHER = [
    "g(){ git -C ../other commit $1; }; f(){ g ${@:2:1}; }; f a -n",
]
# Bash runs no `-n`: not counted before this row, and still not.
NOT_RUN = [
    "g(){ git -C ../rc commit $1; }; f(){ g ${@:2:0}; }; f a -n",
    "g(){ git -C ../rc commit $2; }; f(){ g ${@:1:1}; }; f a -n",
    "g(){ git -C ../rc commit $1; }; f(){ g ${@:1:1}; }; f a -n",
    "g(){ git -C ../rc commit $1; }; f(){ g ${@:2:1}; }; f -n a",
    "g(){ git -C ../rc commit $1; }; f(){ g ${@:2:-1}; }; f a -n b",
    "g(){ git -C ../rc commit $2; }; f(){ g ${@:2:0} -n; }; f a",
    "g(){ git -C ../rc commit $1; }; f(){ g \\${@:2:1}; }; f a -n",
    "g(){ git -C ../rc commit $1; }; f(){ g '${@:2:1}'; }; f a -n",
    "g(){ git -C ../rc commit $1; }; f(){ g x${@:2:1}; }; f a -n",
    "g(){ git -C ../rc commit $1; }; f(){ g ${@:2:1}*; }; f a -n",
    "g(){ git -C ../rc commit $1; }; f(){ shift; g ${@:2:1}; }; f a -n b",
    "f(){ git -C ../rc commit ${@:1:1}; }; f a -n",
]
# Counted at rc before this row and still: bash runs each in rc (a
# `"${*:N:0}"` passes one empty word; the walk before read the quoted
# form as one unknown word, which is right here by chance).
UNCHANGED_AT_RC = [
    'g(){ git -C ../rc commit $2; }; f(){ g "${*:2:0}" -n; }; f a',
]
# Bash runs no `-n` (a `"${@:N:L}"` holding no position passes no word),
# but the walk before read the quoted form as one word, so it counted
# these at rc. This row's reading drops the span, and the outermost
# layer ORed in the reading without _FUNC_CALL_SHIFT (fail closed,
# _has_bypass_call_shift), so each stayed counted. S144-Q-454: that
# reading's unread `"${@:N:L}"` word now has an unknown count, so
# neither counts any more.
NO_LONGER_COUNTED = [
    'g(){ git -C ../rc commit $2; }; f(){ g "${@:2:0}" -n; }; f a',
    'g(){ git -C ../rc commit $2; }; f(){ g "${@:5:1}" -n; }; f a',
]
# Bash runs the commit in rc; not counted, forms this row does not read
# (a leading-zero length, a blank before N, an arithmetic length).
STILL_MISSED = [
    "g(){ git -C ../rc commit $1; }; f(){ g ${@:2:01}; }; f a -n",
    "g(){ git -C ../rc commit $1; }; f(){ g ${@: 2:1}; }; f a -n",
    "g(){ git -C ../rc commit $1; }; f(){ g ${@:2:1+0}; }; f a -n",
]
# Bash runs no `-n`. The walk read a caller's unread `"$@"` as one
# literal word, so `$2` and `${@:2}` counted this (fail closed) and the
# length slice read as they did; S144-Q-454 made that word's count
# unknown, so none of them counts now.
AS_ITS_SIBLINGS = [
    ("g(){ git -C ../rc commit $1; }; h(){ g ${@:2:1}; }; "
     'f(){ h "$@" -n; }; f a b'),
    ("g(){ git -C ../rc commit $1; }; h(){ g ${@:2}; }; "
     'f(){ h "$@" -n; }; f a b'),
    ("g(){ git -C ../rc commit $1; }; h(){ g $2; }; "
     'f(){ h "$@" -n; }; f a b'),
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
    # S144-Q-382's mode off: no `${@:N}` / `${@:N:L}` form is read.
    return _with(gate._FUNC_CALL_SHIFT, False, func, *args, **kwargs)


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
def test_each_new_count_needs_the_shift_reading(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _before(gate._has_bypass, shape) is False
    assert _before(gate._bypass_targets, shape, caller) == []
    assert _before(gate._bypass_hits_rc, shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", NOT_RUN)
def test_a_shape_bash_does_not_run_is_not_counted(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _before(gate._has_bypass, shape) is False
    assert gate._has_bypass(shape) is False
    assert gate._has_bypass_outer(shape) is False
    assert gate._bypass_targets(shape, caller) == []
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", UNCHANGED_AT_RC)
def test_a_shape_counted_before_is_still_counted(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _before(gate._has_bypass, shape) is True
    assert _names(_before(gate._bypass_targets, shape, caller)) == ["rc"]
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["rc"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", STILL_MISSED)
def test_still_missed(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is False
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", AS_ITS_SIBLINGS + NO_LONGER_COUNTED)
def test_a_slice_under_an_unread_all_reads_as_its_siblings(shape, tmp_path):
    # S144-Q-454: an unread `$@` word's count is unknown: not counted.
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is False
    assert _before(gate._has_bypass, shape) is False
    assert gate._bypass_targets(shape, caller) == []
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


BOUND = {"#": "3", "1": "a", "2": "-n", "3": "b"}


@pytest.mark.parametrize(("text", "read"), [
    ("${@:2:1}", "${2}"),
    ("${*:2:1}", "${2}"),
    ("${@:1:2}", "${1} ${2}"),
    ("${@:2:5}", "${2} ${3}"),
    ("${@:2:0}", ""),
    ("${@:4:1}", ""),
    ("${@:2:99}", "${2} ${3}"),
    ("${@:10:1}", ""),
    ('x "${@:1:2}"', 'x "${1}" "${2}"'),
    ('x "${*:1:2}"', 'x "${1} ${2}"'),
    ('x "${*:2:0}"', 'x ""'),
    ('x "${@:2:0}" y', "x  y"),
    ("a=${@:1:2}", "a=${1} ${2}"),
])
def test_the_text_reads_the_length_form(text, read):
    assert gate._func_all_text(text, BOUND) == read
    assert _before(gate._func_all_text, text, BOUND) == text


@pytest.mark.parametrize("text", [
    "${@:2:01}", "${@: 2:1}", "${@:2:1+0}", "${@:2:-1}", "${@:0:1}",
    "${@::1}", "${@:2:100}", "\\${@:2:1}", "'${@:2:1}'", "${@:02:1}",
])
def test_every_other_length_form_is_kept(text):
    assert gate._func_all_text(text, BOUND) == text


@pytest.mark.parametrize(("count", "text", "read"), [
    (gate._UNSET, "${@:2:1}", "${2}"),
    (gate._UNSET, "${@:8:2}", "${8} ${9}"),
    (gate._UNSET, "${@:8:3}", "${8} ${9} " + gate._UNSET),
    (gate._UNSET, "${@:2}", "${2} ${3} ${4} ${5} ${6} ${7} ${8} ${9} "
     + gate._UNSET),
])
def test_an_unknown_count_reads_the_slice_positions(count, text, read):
    assert gate._func_all_text(text, {**BOUND, "#": count}) == read


@pytest.mark.parametrize(("text", "offset", "moved"), [
    ("${@:2:1}", 1, "${@:3:1}"),
    ("${*:1:2}", 2, "${*:3:2}"),
    ("${@:2:0}", 1, "${@:3:0}"),
    ("'${@:2:1}'", 1, "'${@:2:1}'"),
    ("${@:2}", 1, "${@:3}"),
    ("$1 ${@:2:1}", 1, "${2} ${@:3:1}"),
])
def test_a_shift_moves_the_slice_start(text, offset, moved):
    assert gate._func_shift_text(text, offset) == moved


@pytest.mark.parametrize("raw", [
    "${@:2:1}", "${*:2:1}", "${@:1:0}", "${@:9:99}", "a${@:2:1}",
    "${@:2:1}-n", "${@:2:1}${*:3}",
])
def test_a_length_slice_is_no_glob_under_a_bound_count(raw):
    assert gate._func_args_glob(raw, BOUND) is False
    assert gate._func_args_glob(raw, {}) is True
    assert gate._func_args_glob(raw) is True
    assert _before(gate._func_args_glob, raw, BOUND) is True
    assert _with(gate._FUNC_CALL_ALL, False, gate._func_args_glob,
                 raw, BOUND) is True
    assert _with(gate._FUNC_ARGS_PARAM, False, gate._func_args_glob,
                 raw, BOUND) is True


@pytest.mark.parametrize("raw", [
    "\\${@:2:1}", "${@:2:01}", "${@: 2:1}", "${@:2:1+0}", "${@:2:-1}",
    "${@:0:1}", "${@::1}", "${@:2:100}", "${@:2:1}*", "${@:2:1}{a,b}",
])
def test_every_other_length_form_keeps_its_glob(raw):
    assert gate._func_args_glob(raw, BOUND) is True


def test_the_words_read_past_a_length_slice():
    words = gate._func_words(BOUND, ("${@:2:1}", "c"))
    assert words == (["-n", "c"], True)
    assert _before(gate._func_words, BOUND, ("${@:2:1}", "c")) == ([], False)


@pytest.mark.parametrize("command", NOW_AT_RC + NOW_AT_OTHER)
def test_the_hints_name_every_new_shape(command):
    assert gate._func_args_hint(command) is True
    assert gate._func_shift_hint(command) is True


def test_the_targets_keep_the_old_answer_as_prefix(tmp_path):
    caller, _ = _repos(tmp_path)
    for shape in (NOW_AT_RC + NOW_AT_OTHER + NOT_RUN + AS_ITS_SIBLINGS
                  + UNCHANGED_AT_RC + NO_LONGER_COUNTED):
        before = _before(gate._bypass_targets, shape, caller)
        assert gate._bypass_targets(shape, caller)[:len(before)] == before
