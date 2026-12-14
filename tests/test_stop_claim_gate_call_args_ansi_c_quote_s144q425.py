r"""S144-Q-425: a call word's `$'...'` span holding `\'` is split as bash splits it.

_call_args took the raw words a function call passes from _TOKEN, which
reads `$'...'` as plain single quotes: a `\'` inside the span closed it
there, and the span's real closing quote, left unpaired, was dropped. So
S144-Q-384's _call_words got `$'git -C <rc> commit -n \'x` (no closing
quote), read no words, and the call fell back to the reading before
S144-Q-384: `f(){ $1; }; f $'git -C <rc> commit -n \'x'` was a MISS (fail
open), and so was `f(){ git -C <rc> commit $2; }; f $'a\' b' -n`, whose
`b'` the fallback read as a word of its own.

Measured with Git Bash 5.2.37: each NOW_AT_RC shape run from
<tmp>/caller behind a `git` function that prints its `-C` directory, or
the current one, when it is given `-n`, runs the commit in rc; each
NOW_AT_OTHER shape runs it in other. UNCHANGED shapes held their answer
before this row and hold it after. KEPT_OVERCOUNT shapes bash does not
run with `-n`; the walk counted them before this row, and the mode layer
keeps that answer (fail closed).

Sibling sweep (same root cause: _TOKEN drops a quote an escaped quote
leaves unpaired): `\"` inside "..." and $"...", `\'` / `\"` outside
quotes and `\'` closing a '...' span. Each was measured in Git Bash; each
the walk already counted on the base (the fallback reading happened to
agree), so they are pinned UNCHANGED, and the one bash does not run with
`-n` is pinned NOT_RUN. A call in a body passing a position its caller
bound (`g(){ ...$1; }; f(){ g $2; }; f a -n`) missed with plain words
too: another root cause, filed S144-Q-426, which counts both
(NESTED_AT_RC; tests/test_stop_claim_gate_func_call_nested_s144q426.py).

DECISIONS (recorded in the commit):
- The words are split again from the call statement with _call_word_piece,
  the splitter S144-Q-384's _call_words uses, keeping each word's raw text
  (_call_raw_words), so the join _func_words re-splits gives the same
  words. They are used only when that split closes and agrees with
  _TOKEN's up to the word that names the call (the prefix and the name
  are found as before).
- The fix is a mode (_CALL_ARGS_SPLIT), as for S144-Q-424: False is the
  reading before this row exactly; a top-level _has_bypass of a command
  _call_args_split_hint names is the walk without it OR the walk with it,
  and _bypass_targets keeps the answer without it as its prefix. The memo
  key reads the mode.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

# Run from <tmp>/caller; ../rc is RC. Git Bash runs the commit in rc.
NOW_AT_RC = [
    "f(){ $1; }; f $'git -C ../rc commit -n \\'x'",
    "f(){ git -C ../rc commit $1; }; f $'-n' $'\\''",
    "f(){ git -C ../rc commit $2; }; f $'a\\'b c' -n",
    "f(){ git -C ../rc commit $3; }; f $'a\\' b' x -n",
    "f(){ git -C ../rc commit $2; }; f $'a\\' b' -n",
    "f(){ C=$1; }; f $'git -C ../rc commit -n \\'x'; $C",
    "f(){ git -C ../rc commit $2; }; f x$'\\''y -n",
    "f(){ git -C ../rc commit $2; }; f 2>/dev/null $'a\\' b' -n",
    "f(){ git -C ../rc commit $2; }; C=x f $'a\\' b' -n",
]
# Git Bash runs the commit in other: counted, not at rc.
NOW_AT_OTHER = [
    "f(){ $1; }; f $'git -C ../other commit -n \\'x'",
    "f(){ git -C ../other commit $2; }; f $'a\\' b' -n",
]
# Counted at rc before this row and still (bash runs each in rc).
UNCHANGED_AT_RC = [
    "f(){ git -C ../rc commit $1; }; f $'-n' $'\\x27'",
    "f(){ git -C ../rc commit $2; }; f $'a\\'b' -n",
    "f(){ $1; }; f $'git -C ../rc commit -n \\x27x'",
    "f(){ $1; }; f $'git -C ../rc commit -n \\c\\'x'",
    "f(){ git -C ../rc commit \"$@\"; }; f $'\\'' -n",
    "f(){ git -C ../rc commit $2; }; f $'\\\\' -n",
    "f(){ git -C ../rc commit $2; }; f $'\\\\\\'' -n",
    "f(){ git -C ../rc commit $2; }; f $'\\'' \"-n\"",
    # The sibling sweep: an escaped quote in "..." / $"..." / '...'.
    "f(){ git -C ../rc commit $2; }; f \"a\\\" b\" -n",
    "f(){ $1; }; f \"git -C ../rc commit -n \\\"x\"",
    "f(){ git -C ../rc commit $2; }; f $\"a\\\" b\" -n",
    "f(){ git -C ../rc commit $3; }; f 'a\\' b -n",
]
# The sibling sweep, outside quotes: bash runs each in rc; counted
# before this row with a target that cannot be placed too, and still.
UNCHANGED_HITS_RC = [
    "f(){ git -C ../rc commit $3; }; f a\\' b -n",
    "f(){ git -C ../rc commit $3; }; f a\\\" b -n",
    "f(){ git -C ../rc commit $2; }; f \\\" -n",
]
# bash's $3 is empty; counted before this row, kept by the mode layer.
KEPT_OVERCOUNT = [
    "f(){ git -C ../rc commit $3; }; f $'a\\' b' -n",
]
# bash runs no `-n` (`'a\'` closes at the `\'`, so $2 is `b`).
NOT_RUN = [
    "f(){ git -C ../rc commit $2; }; f 'a\\' b -n",
]
# bash runs the commit in rc; missed before S144-Q-426 (a call in a body
# passing a position the caller bound, another root cause), counted since.
# Its plain twin was the same miss.
NESTED_AT_RC = [
    "g(){ git -C ../rc commit $1; }; f(){ g $2; }; f $'a\\' b' -n",
    "g(){ git -C ../rc commit $1; }; f(){ g $2; }; f a -n",
]


def _repos(tmp_path):
    for name in ("caller", "rc", "other"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [Path(t).name for t in targets]


def _before(func, *args):
    token = gate._CALL_ARGS_SPLIT.set(False)
    try:
        return func(*args)
    finally:
        gate._CALL_ARGS_SPLIT.reset(token)


@pytest.mark.parametrize("shape", NOW_AT_RC + UNCHANGED_AT_RC)
def test_counts_at_rc(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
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
    assert _before(gate._bypass_targets, shape, caller) == []
    assert _before(gate._bypass_hits_rc, shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", UNCHANGED_AT_RC + KEPT_OVERCOUNT)
def test_an_unchanged_shape_counted_before(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _before(gate._has_bypass, shape) is True
    assert _names(_before(gate._bypass_targets, shape, caller)) == ["rc"]
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["rc"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", UNCHANGED_HITS_RC)
def test_an_unplaced_sibling_still_hits_rc(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _before(gate._bypass_hits_rc, shape, caller, rc_common) is True
    assert gate._has_bypass(shape) is True
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", NOT_RUN)
def test_a_shape_bash_does_not_run_is_not_counted(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _before(gate._has_bypass, shape) is False
    assert gate._has_bypass(shape) is False
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", NESTED_AT_RC)
def test_a_nested_call_counts_since_s144q426(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["rc"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize(("text", "args"), [
    ("f $'git -C ../rc commit -n \\'x'",
     ("$'git -C ../rc commit -n \\'x'",)),
    ("f $'-n' $'\\''", ("$'-n'", "$'\\''")),
    ("f $'a\\' b' -n", ("$'a\\' b'", "-n")),
    ("f 2>/dev/null $'a\\' b' -n", ("$'a\\' b'", "-n")),
    ("C=x f $'a\\' b' -n", ("$'a\\' b'", "-n")),
    ("f x$'\\''y -n", ("x$'\\''y", "-n")),
])
def test_the_call_words_split_as_bash_splits_them(text, args):
    assert gate._call_args(text) == args


@pytest.mark.parametrize("text", [
    "f $'a\\' b' -n", "f $'-n' $'\\''"])
def test_each_split_reads_back_through_call_words(text):
    words = gate._call_words(" ".join(gate._call_args(text)))
    assert words is not None
    assert len(words) == len(gate._call_args(text))


def test_the_old_split_is_kept_with_the_mode_off():
    # _TOKEN's reading: the `\'` closes, the last `'` is dropped.
    assert _before(gate._call_args, "f $'a\\' b' -n") == (
        "$'a\\'", "b", "-n")
    assert _before(gate._call_args, "f $'-n' $'\\''") == (
        "$'-n'", "$'\\'")


@pytest.mark.parametrize("text", [
    "f $'a\\' b", "f 'a b' -n", "f a -n", "f $'a b' -n",
    # The splits part before the name: _TOKEN's name word is kept.
    "C=$'a\\' b' f -n"])
def test_a_split_that_does_not_close_or_agree_reads_as_before(text):
    assert gate._call_args(text) == _before(gate._call_args, text)


def test_with_the_words_mode_off_the_old_split_is_kept():
    token = gate._FUNC_CALL_WORDS.set(False)
    try:
        assert gate._call_args("f $'a\\' b' -n") == ("$'a\\'", "b", "-n")
    finally:
        gate._FUNC_CALL_WORDS.reset(token)


@pytest.mark.parametrize("command", NOW_AT_RC + NOW_AT_OTHER)
def test_the_hint_names_every_new_shape(command):
    assert gate._call_args_split_hint(command) is True


@pytest.mark.parametrize("command", [
    "f(){ $1; }; f $'git -C ../rc commit -n'",
    "git commit -n \\'x",
    "eval $'git -C ../rc commit -n \\'x'",
])
def test_the_hint_skips_a_command_it_cannot_move(command):
    assert gate._call_args_split_hint(command) is False
