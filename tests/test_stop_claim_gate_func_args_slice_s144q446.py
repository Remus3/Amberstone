r"""S144-Q-446: a sliced `${@:N}` / `${*:N}` word a function call passes is read.

S144-Q-427 read a call word's `$@` / `$*` / `${@}` / `${*}` where the call
bound a count (_FUNC_ALL_COUNT), the only place _func_all_text reads it,
so its `*` or `{` no longer made the word's count unknown. The sliced
form `${@:N}` / `${*:N}` was left out of that strip (_FUNC_ARGS_ALL_REF),
though _func_all_text reads it under _FUNC_CALL_SHIFT (S144-Q-382), and
S144-Q-382 itself rewrites a body's `$@` after a `shift` as `${@:2}`. So
`g(){ git -C <rc> commit $1; }; f(){ g ${@:2}; }; f a -n` and `g(){ git
-C <rc> commit $1; }; f(){ shift; g ${@}; }; f a -n` were MISSES (fail
open).

Measured with Git Bash 5.2.37: each NOW_AT_RC shape run from <tmp>/caller
behind a `git` function that prints its `-C` directory when it is given
a bare `-n` runs the commit in rc; each NOW_AT_OTHER shape runs it in
other. NOT_RUN shapes bash runs with no `-n`. STILL_MISSED shapes bash
runs in rc; they are other root causes (see that list).

DECISIONS (recorded in the commit):
- The sliced form is a same-root sibling of S144-Q-427's `${@}` strip,
  so it is read under S144-Q-427's own mode (_FUNC_ARGS_PARAM), whose
  False is still the reading before S144-Q-427 exactly; no new mode or
  layer. Its hint (_func_args_param_hint) already names every new shape
  (a `${` or a `shift`).
- It is read only under _FUNC_CALL_SHIFT, the mode under which
  _func_all_text reads `${@:N}` (_func_all_ref); with that mode off the
  slice keeps its `{`, so its count stays unknown, as before this row.
- Only the form _FUNC_ALL_FROM_REF reads (`:N`, N from 1 to 99, then
  `}`); `${@:0}`, `${@:2:1}`, `${@: -1}` keep their `{`. (S144-Q-448
  later reads the length form `${@:2:1}` too; its own test file.)
"""
from __future__ import annotations

from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

# Run from <tmp>/caller; ../rc is RC. Git Bash runs the commit in rc.
NOW_AT_RC = [
    "g(){ git -C ../rc commit $1; }; f(){ shift; g ${@}; }; f a -n",
    "g(){ git -C ../rc commit $1; }; f(){ shift; g $@; }; f a -n",
    "g(){ git -C ../rc commit $1; }; f(){ shift; g ${*}; }; f a -n",
    "g(){ git -C ../rc commit $1; }; f(){ shift; g $*; }; f a -n",
    "g(){ git -C ../rc commit $1; }; f(){ g ${@:2}; }; f a -n",
    "g(){ git -C ../rc commit $1; }; f(){ g ${*:2}; }; f a -n",
    "g(){ git -C ../rc commit $1; }; f(){ shift 2; g ${@}; }; f a b -n",
    "g(){ git -C ../rc commit $2; }; f(){ g a ${@:2}; }; f x -n",
    "g(){ git -C ../rc commit $1; }; f(){ g ${@:3}; }; f a b -n",
    "g(){ git -C ../rc commit $1; }; f(){ g ${@:2} x; }; f a -n",
    "g(){ git -C ../rc commit $1; }; f(){ shift; g ${@:2}; }; f a b -n",
    "g(){ git -C ../rc commit $2; }; f(){ g ${*:2}; }; f a 'b -n'",
]
# Git Bash runs the commit in other: counted, not at rc.
NOW_AT_OTHER = [
    "g(){ git -C ../other commit $1; }; f(){ shift; g ${@}; }; f a -n",
    "g(){ git -C ../other commit $1; }; f(){ g ${@:2}; }; f a -n",
]
# Bash runs no `-n`: not counted before this row, and still not.
NOT_RUN = [
    "g(){ git -C ../rc commit $1; }; f(){ shift; g ${@}; }; f -n a",
    "g(){ git -C ../rc commit $1; }; f(){ g ${@:3}; }; f a -n",
    "g(){ git -C ../rc commit $1; }; f(){ g ${@:2}; }; f -n a",
    "g(){ git -C ../rc commit $1; }; f(){ g x ${@:2}; }; f a -n",
    "g(){ git -C ../rc commit $1; }; f(){ g \\${@:2}; }; f a -n",
    "g(){ git -C ../rc commit $1; }; f(){ g '${@:2}'; }; f a -n",
    "g(){ git -C ../rc commit $1; }; f(){ g ${@:0}; }; f a -n",
    "g(){ git -C ../rc commit $1; }; f(){ g ${@:2}*; }; f a -n",
    "g(){ git -C ../rc commit $2; }; f(){ g ${@:2} -n; }; f a",
    "g(){ git -C ../rc commit $1; }; f(){ g ${@:2}; }; f a",
]
# Counted at rc before this row and still (bash runs each in rc).
UNCHANGED_AT_RC = [
    "g(){ git -C ../rc commit $1; }; f(){ g $@; }; f -n",
    'g(){ git -C ../rc commit $1; }; f(){ g "${@:2}"; }; f a -n',
    'g(){ git -C ../rc commit $1; }; f(){ shift; g "$@"; }; f a -n',
]
# Bash runs the commit in rc; other root causes, missed by this row. A
# `set --` in a body bound no position (S144-Q-361 reads it as a move and
# binds none); S144-Q-447 reads a `set -- WORDS` of known words, so these
# now count (its own test file). S144-Q-448 reads the `${@:N:L}` length
# form this list held (its own test file).
COUNTED_SINCE_S144Q447 = [
    "g(){ git -C ../rc commit $1; }; f(){ set -- -n; g ${@}; }; f a",
    "g(){ git -C ../rc commit $1; }; f(){ set -- -n; g $@; }; f a",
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
    # S144-Q-427's mode off: the reading before S144-Q-427 exactly.
    return _with(gate._FUNC_ARGS_PARAM, False, func, *args, **kwargs)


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
def test_each_new_count_needs_the_shift_reading(shape):
    # _func_all_text reads a `${@:N}` only under _FUNC_CALL_SHIFT.
    assert _with(gate._FUNC_CALL_SHIFT, False, gate._has_bypass,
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
    assert _before(gate._has_bypass, shape) is True
    assert _names(_before(gate._bypass_targets, shape, caller)) == ["rc"]
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["rc"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", COUNTED_SINCE_S144Q447)
def test_a_set_shape_counts_since_s144q447(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True
    # Not by this row: with S144-Q-382's mode off (no `set` read) it is
    # still a miss.
    assert _with(gate._FUNC_CALL_SHIFT, False, gate._has_bypass,
                 shape) is False


BOUND = {"#": "2", "1": "a", "2": "-n"}


@pytest.mark.parametrize("raw", [
    "${@:2}", "${*:2}", "${@:1}", "${*:9}", "${@:10}", "${@:99}",
    "a${@:2}", "${@:2}${*:3}", "${@:2}-n",
])
def test_a_slice_is_no_glob_under_a_bound_count(raw):
    assert gate._func_args_glob(raw, BOUND) is False
    assert gate._func_args_glob(raw, {}) is True
    assert gate._func_args_glob(raw) is True
    assert _before(gate._func_args_glob, raw, BOUND) is True
    assert _with(gate._FUNC_CALL_SHIFT, False, gate._func_args_glob,
                 raw, BOUND) is True
    assert _with(gate._FUNC_CALL_ALL, False, gate._func_args_glob,
                 raw, BOUND) is True


@pytest.mark.parametrize("raw", [
    "\\${@:2}", "${@:0}", "${@:2:01}", "${@: -1}", "${@:=x}", "${@:100}",
    "${@:2}*", "${@:2}{a,b}", "${@:x}", "${@:02}", "${#@}",
])
def test_every_other_slice_form_keeps_its_glob(raw):
    assert gate._func_args_glob(raw, BOUND) is True


def test_a_default_form_keeps_its_glob_only_with_its_mode_off():
    # S144-Q-449 reads `${@:-x}` (a default form, no slice) under
    # _DEFAULT_EXPAND; with that mode off it keeps its `{`, as here before.
    assert gate._func_args_glob("${@:-x}", BOUND) is False
    assert _with(gate._DEFAULT_EXPAND, False, gate._func_args_glob,
                 "${@:-x}", BOUND) is True


@pytest.mark.parametrize("raw", ["$@", "${@}", "${*}", "$*", '"${@:2}"'])
def test_the_unsliced_reading_is_unchanged(raw):
    assert gate._func_args_glob(raw, BOUND) is False
    assert _with(gate._FUNC_CALL_SHIFT, False, gate._func_args_glob,
                 raw, BOUND) is False


@pytest.mark.parametrize("suffix", ["x", "v"])
def test_a_glued_suffix_reads_as_the_plain_command_does(suffix):
    # Bash passes `-n<suffix>` here, a bundled flag. Real git runs `commit
    # -nv` with no verify and refuses `commit -nx` (rc 129, measured with
    # git 2.53); the gate counts both plain commands (its own reading,
    # fail-closed). The sliced word reads the same: it expands to exactly
    # that word, as S144-Q-427's `${@}x` already did before this row.
    plain = "git -C ../rc commit -n" + suffix
    unsliced = ("g(){ git -C ../rc commit $1; }; f(){ g ${@}" + suffix
                + "; }; f -n")
    sliced = ("g(){ git -C ../rc commit $1; }; f(){ g ${@:2}" + suffix
              + "; }; f a -n")
    assert gate._has_bypass(plain) is True
    assert gate._has_bypass(unsliced) is True
    assert gate._has_bypass(sliced) is True
    assert _before(gate._has_bypass, sliced) is False


def test_the_words_read_past_a_slice():
    words = gate._func_words(BOUND, ("${@:2}", "b"))
    assert words == (["-n", "b"], True)
    assert _before(gate._func_words, BOUND, ("${@:2}", "b")) == ([], False)


@pytest.mark.parametrize("command", NOW_AT_RC + NOW_AT_OTHER)
def test_the_hint_names_every_new_shape(command):
    assert gate._func_args_param_hint(command) is True


def test_the_targets_keep_the_old_answer_as_prefix(tmp_path):
    caller, _ = _repos(tmp_path)
    for shape in NOW_AT_RC + NOW_AT_OTHER + UNCHANGED_AT_RC + NOT_RUN:
        before = _before(gate._bypass_targets, shape, caller)
        assert gate._bypass_targets(shape, caller)[:len(before)] == before
