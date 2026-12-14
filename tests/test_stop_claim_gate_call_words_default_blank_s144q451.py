r"""S144-Q-451: a call word's default form keeps a blank in its WORD whole.

S144-Q-384's _call_words split a function call's words at every blank
outside quotes, so a default form whose WORD holds a blank was cut in
two: `_call_words("${@:- -n}")` read `${@:-` and `-n}`, and the `{` of
the first half made the call word's count unknown (_func_args_glob).
`g(){ git -C <rc> commit $1; }; f(){ g ${1:- -n}; }; f` and its `$@`
sibling were MISSES (fail open), shared with S144-Q-429.

Measured with Git Bash 5.2.37 (each shape run from <tmp>/caller behind
a `git` function that prints its `-C` directory when it is given a bare
`-n`): bash reads the whole `${...}` span as one expansion, then splits
the WORD it yields at its blanks (unquoted), so `${1:-a -n}` passes `a`
and `-n` when no position is held. NOW_AT_RC shapes run the commit in
rc, NOW_AT_OTHER in other, NOT_RUN shapes run no `-n`. STILL_MISSED
shapes bash runs in rc; they are not this row's reading (see that list).

DECISIONS (recorded in the commit):
- No new mode or layer: the span is kept whole by S144-Q-384's own split
  (_call_words, under _FUNC_CALL_WORDS) and only under S144-Q-429's mode
  (_DEFAULT_EXPAND), because the span kept whole is exactly a form that
  mode reads (_DEFAULT_REF, or S144-Q-449's `@` / `*` form). Either
  mode's False is still that mode's old reading exactly. 429's hint
  (_default_hint) already names every new shape; 384's hint
  (_func_call_words_hint) now also names a default form whose WORD holds
  a blank (_CALL_DEFAULT_BLANK), so its outermost layer walks such a
  command again with the split (without OR with: it only adds).
- Cost, measured: a new shape's _bypass_targets takes about 2 to 7 s
  (both layers walk twice), the class S144-Q-438 files; not changed here.
- Only a WORD of the plain characters those forms read; a WORD with a
  quote, a `$`, a backslash or a `}`, and every other operator (`:+`,
  `:=`, ...), is split as before.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

# Run from <tmp>/caller; ../rc is RC. Git Bash runs the commit in rc.
NOW_AT_RC = [
    "g(){ git -C ../rc commit $1; }; f(){ g ${1:- -n}; }; f",
    "g(){ git -C ../rc commit $1; }; f(){ g ${@:- -n}; }; f",
    "g(){ git -C ../rc commit $2; }; f(){ g ${@:-a -n}; }; f",
    "g(){ git -C ../rc commit $1; }; f(){ g ${1- -n}; }; f",
    "g(){ git -C ../rc commit $2; }; f(){ g ${1:-a -n}; }; f",
    "g(){ git -C ../rc commit $2; }; f(){ g ${1:-a  -n}; }; f",
    "g(){ git -C ../rc commit $1; }; f(){ g ${1:- -n}; }; f ''",
    "g(){ git -C ../rc commit $1; }; f(){ g ${*:- -n}; }; f",
    "g(){ git -C ../rc commit $1; }; f(){ g ${@- -n}; }; f",
    "g(){ git -C ../rc commit $2; }; f(){ g x${1:-y -n}; }; f",
    "g(){ git -C ../rc commit $3; }; f(){ g ${1:- a} b -n; }; f",
    "g(){ git -C ../rc commit $1; }; f(){ g ${2:- -n}; }; f a",
]
# Git Bash runs the commit in other: counted, not at rc.
NOW_AT_OTHER = [
    "g(){ git -C ../other commit $1; }; f(){ g ${1:- -n}; }; f",
    "g(){ git -C ../other commit $2; }; f(){ g ${@:-a -n}; }; f",
]
# Bash runs no `-n`: not counted before this row, and still not.
NOT_RUN = [
    "g(){ git -C ../rc commit $1; }; f(){ g ${1:- -n}; }; f x",
    "g(){ git -C ../rc commit $1; }; f(){ g ${1:- -n}; }; f x y",
    "g(){ git -C ../rc commit $1; }; f(){ g ${1- -n}; }; f ''",
    "g(){ git -C ../rc commit $1; }; f(){ g '${1:- -n}'; }; f",
    "g(){ git -C ../rc commit $2; }; f(){ g ${1:- -n}; }; f x",
    "g(){ git -C ../rc commit $1; }; f(){ g ${@:- -n}; }; f a",
    "g(){ git -C ../rc commit $2; }; f(){ g ${1:-a -x} -n; }; f",
    "g(){ git -C ../rc commit $3; }; f(){ g ${1:- -n} x; }; f",
    "g(){ git -C ../rc commit $1; }; f(){ g \\${1:- -n}; }; f",
    "g(){ git -C ../rc commit $1; }; f(){ g ${1:+ -n}; }; f",
]
# Counted at rc before this row and still (bash runs each in rc).
UNCHANGED_AT_RC = [
    'g(){ git -C ../rc commit $1; }; f(){ g "${1:- -n}"; }; f',
    "f(){ git -C ../rc commit ${1:- -n}; }; f",
    "g(){ git -C ../rc commit $1; }; f(){ g ${1:--n}; }; f",
]
# Bash runs the commit in rc; not counted. A name the walk holds no value
# for reads unknown, blank or not (`${X:--n}` is missed before this row
# too); a default form in a body a `shift` moved is kept unread (filed
# S144-Q-450); a quoted WORD is no WORD _DEFAULT_REF reads (S144-Q-429).
STILL_MISSED = [
    "g(){ git -C ../rc commit $1; }; f(){ g ${X:- -n}; }; f",
    "g(){ git -C ../rc commit $1; }; f(){ g ${X:--n}; }; f",
    "g(){ git -C ../rc commit $1; }; f(){ shift; g ${@:- -n}; }; f a",
    'g(){ git -C ../rc commit $1; }; f(){ g ${1:-"-n x"}; }; f',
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
def test_the_hint_names_every_new_shape(shape):
    assert gate._default_hint(shape) is True
    assert gate._func_call_words_hint(shape) is True


@pytest.mark.parametrize("shape", NOW_AT_RC + NOW_AT_OTHER)
def test_each_new_count_needs_the_call_word_split(shape):
    # S144-Q-384's mode off: the call words are _TOKEN's, cut at a blank.
    assert _with(gate._FUNC_CALL_WORDS, False, gate._has_bypass,
                 shape) is False


@pytest.mark.parametrize("command", [
    "f(){ git commit $1; }; f ${1:--n}",
    "f(){ git commit $1; }; f ${1:+ -n}",
    "f(){ git commit $1; }; f ${1:-$X -n}",
    "f(){ git commit $1; }; f '${1:-a b'",
    "git commit ${1:- -n}",
])
def test_the_call_words_hint_names_no_other_form(command):
    assert gate._func_call_words_hint(command) is False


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


@pytest.mark.parametrize(("text", "words"), [
    ("${1:- -n}", ["${1:- -n}"]),
    ("${@:- -n}", ["${@:- -n}"]),
    ("${*-a -n} b", ["${*-a -n}", "b"]),
    ("x${NAME:-a  b}y z", ["x${NAME:-a  b}y", "z"]),
    ("${12:- -n}", ["${12:- -n}"]),
])
def test_call_words_keep_a_default_span_whole(text, words):
    assert [w for w, _ in gate._call_words(text)] == words
    assert gate._call_raw_words(text) == words
    assert _before(gate._call_words, text) != gate._call_words(text)


@pytest.mark.parametrize("text", [
    "${1:+ -n}", "${1:= -n}", "${1:? -n}", "${1:-$X -n}",
    "${1:-'a' -n}", "${1:-a\\ -n}", "${@:2 -n}", "${!X:- -n}",
    "$ {1:- -n}", "${1:- -n",
])
def test_other_spans_split_as_before(text):
    assert gate._call_words(text) == _before(gate._call_words, text)
    assert gate._call_raw_words(text) == _before(gate._call_raw_words, text)


@pytest.mark.parametrize("text", [
    "${1:--n}", "${@:-x}", "a b", "${1}", "${1:-a}b c",
])
def test_a_span_with_no_blank_reads_as_before(text):
    assert gate._call_words(text) == _before(gate._call_words, text)


@pytest.mark.parametrize("suffix", ["y", "q"])
def test_a_glued_suffix_reads_as_the_plain_command_does(suffix):
    # Bash passes `-ny` / `-nq` here: the WORD's last field takes the
    # glued text (verifier round 1 raised `${1:- -n}y`). The gate counts
    # the plain `git -C <rc> commit -n<x>` (its own fail-closed bundled-
    # flag reading; real git 2.x runs `commit -nq` as `-n -q`, measured),
    # and the HEAD-read `${1:--n}<x>` (S144-Q-429), so the form with a
    # blank reads as exactly that word, as S144-Q-449 pins for `${@:-1}x`.
    plain = "git -C ../rc commit -n" + suffix
    glued = "g(){ git -C ../rc commit $1; }; f(){ g ${1:--n}%s; }; f"
    blank = "g(){ git -C ../rc commit $1; }; f(){ g ${1:- -n}%s; }; f"
    assert gate._has_bypass(plain) is True
    assert gate._has_bypass(glued % suffix) is True
    assert gate._has_bypass(blank % suffix) is True
    assert _before(gate._has_bypass, blank % suffix) is False


@pytest.mark.parametrize(
    "shape", NOW_AT_RC + NOW_AT_OTHER + UNCHANGED_AT_RC + NOT_RUN)
def test_the_targets_keep_the_old_answer_as_prefix(shape, tmp_path):
    caller, _ = _repos(tmp_path)
    before = _before(gate._bypass_targets, shape, caller)
    assert gate._bypass_targets(shape, caller)[:len(before)] == before
