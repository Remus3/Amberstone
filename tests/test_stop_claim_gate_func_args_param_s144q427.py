r"""S144-Q-427: a `${NAME}` / `${N}` word a function call passes is read.

_func_words and _func_words_read stop at a call word whose count is
unknown, and one such word was any word holding a glob or brace character
outside quotes (_FUNC_ARGS_GLOB `[*?\[{]`). The `{` of a parameter
expansion matched it, so `f(){ git -C <rc> commit $1; }; X=-n; f ${X}`
and `g(){ git -C <rc> commit $1; }; f(){ g ${2}; }; f a -n` were MISSES
(fail open), and so was S144-Q-382's `shift` body, whose `$1` that row
reads as `${2}`.

Measured with Git Bash 5.2.37: each NOW_AT_RC shape run from <tmp>/caller
behind a `git` function that prints its `-C` directory when it is given
`-n` runs the commit in rc; each NOW_AT_OTHER shape runs it in other.
NOT_RUN shapes bash runs with no `-n`. STILL_MISSED shapes bash runs in
rc; they are other forms (see that list).

DECISIONS (recorded in the commit):
- Under a new mode (_FUNC_ARGS_PARAM), a call word's parameter
  expansions the walk's expansion reads are not glob or brace characters:
  a `${NAME}` / `${N}` not behind a backslash, and, under _DEFAULT_EXPAND
  (S144-Q-429), a `${NAME:-WORD}` / `${NAME-WORD}` of a plain WORD, whose
  WORD is still read for glob characters (bash globs the expanded word).
  Every other form (`${X,,}`, `${#X}`, `${!X}`, a WORD with a quote) keeps
  its `{`, so its count stays unknown, as before this row.
- The same-root sibling: a `$*` / `${@}` / `${*}` call word read its `*`
  or `{` the same way (`g(){ git -C <rc> commit $1; }; f(){ g ${@}; }; f
  -n` runs in rc). It is read too, but only where the call bound a count
  (_FUNC_ALL_COUNT), the only place _func_all_text reads it; elsewhere it
  stays unknown, as before this row.
- The fix is a mode, as for S144-Q-429: False is the reading before this
  row exactly; a top-level _has_bypass of a command _func_args_param_hint
  names (a function head, a positional reference, and a `${` or a `shift`
  / `set`) is the walk without it OR the walk with it, and
  _bypass_targets keeps the answer without it as its prefix. The memo key
  reads the mode.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

# Run from <tmp>/caller; ../rc is RC. Git Bash runs the commit in rc.
NOW_AT_RC = [
    "f(){ git -C ../rc commit $1; }; X=-n; f ${X}",
    "g(){ git -C ../rc commit $1; }; f(){ g ${2}; }; f a -n",
    # S144-Q-382 reads a `shift` body's `$1` as `${2}`.
    "g(){ git -C ../rc commit $1; }; f(){ shift; g $1; }; f a -n",
    "g(){ git -C ../rc commit $1; }; f(){ g ${1}; }; f -n",
    "g(){ git -C ../rc commit $2; }; f(){ g ${1} ${2}; }; f a -n",
    "f(){ git -C ../rc commit $1; }; X=; f ${X} -n",
    "f(){ git -C ../rc commit $2; }; X=a; f ${X} -n",
    "f(){ git -C ../rc commit $2; }; X='a -n'; f ${X}",
    "f(){ git -C ../rc commit $1; }; X=-; f ${X}n",
    # A brace group beside it is still expanded (S144-Q-384).
    "f(){ git -C ../rc commit $3; }; X=a; f ${X}{b,c} -n",
    # The S144-Q-429 default forms in a call word.
    "f(){ git -C ../rc commit $1; }; X=; f ${X:-} -n",
    "f(){ git -C ../rc commit $1; }; X=; f ${X:--n}",
    "g(){ git -C ../rc commit $1; }; f(){ g ${2:-}; }; f a -n",
    # The sibling sweep: every position, read where a count is bound.
    "g(){ git -C ../rc commit $1; }; f(){ g ${@}; }; f -n",
    "g(){ git -C ../rc commit $1; }; f(){ g ${*}; }; f -n",
    "g(){ git -C ../rc commit $1; }; f(){ g $*; }; f -n",
    "g(){ git -C ../rc commit $2; }; f(){ g a ${@}; }; f -n",
    "g(){ git -C ../rc commit $2; }; f(){ g ${*}; }; f 'a -n'",
    "g(){ git -C ../rc commit $1; }; f(){ g ${@} -n; }; f",
]
# Git Bash runs the commit in other: counted, not at rc.
NOW_AT_OTHER = [
    "f(){ git -C ../other commit $1; }; X=-n; f ${X}",
    "g(){ git -C ../other commit $1; }; f(){ g ${2}; }; f a -n",
    "g(){ git -C ../other commit $1; }; f(){ g ${@}; }; f -n",
]
# Bash runs no `-n`: not counted before this row, and still not.
NOT_RUN = [
    "f(){ git -C ../rc commit $1; }; X='a -n'; f ${X}",
    "f(){ git -C ../rc commit $2; }; X=a; f ${X}{b,c} -n",
    "f(){ git -C ../rc commit $1; }; X=-n; f x${X}",
    "f(){ git -C ../rc commit $1; }; X=x; f ${X,,} -n",
    "f(){ git -C ../rc commit $1; }; X=x; f ${#X} -n",
    "g(){ git -C ../rc commit $1; }; f(){ g ${2}; }; f a x",
    "g(){ git -C ../rc commit $1; }; f(){ shift; g $1; }; f -n a",
    "f(){ git -C ../rc commit $2; }; X='a -n'; f \"${X}\"",
    "g(){ git -C ../rc commit $1; }; f(){ g ${@}; }; f a -n",
    "g(){ git -C ../rc commit $1; }; f(){ g \\$*; }; f -n",
    "g(){ git -C ../rc commit $1; }; f(){ g '$*'; }; f -n",
    "g(){ git -C ../rc commit $1; }; f(){ g ${@} x; }; f",
    "g(){ git -C ../rc commit $2; }; f(){ g ${@} -n; }; f",
    "f(){ git -C ../rc commit $1; }; f $*",
]
# Counted at rc before this row and still (bash runs each in rc).
UNCHANGED_AT_RC = [
    "f(){ git -C ../rc commit $1; }; X=-n; f $X",
    'f(){ git -C ../rc commit $2; }; X=a; f "${X}" -n',
    "g(){ git -C ../rc commit $1; }; f(){ g $@; }; f -n",
    'g(){ git -C ../rc commit $1; }; f(){ g "$*"; }; f -n',
]
# Bash runs the commit in rc; not counted, other root causes. A case
# modification (`${X,,}`) is no form the expansion reads, so its `{`
# keeps the count unknown; an unassigned name in a default form is
# unknown (_UNSET) at top level (S144-Q-444's ruling half).
STILL_MISSED = [
    "f(){ git -C ../rc commit $2; }; X=x; f ${X,,} -n",
    "f(){ git -C ../rc commit $1; }; f ${X:-} -n",
]


def _repos(tmp_path):
    for name in ("caller", "rc", "other"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [Path(t).name for t in targets]


def _before(func, *args, **kwargs):
    token = gate._FUNC_ARGS_PARAM.set(False)
    try:
        return func(*args, **kwargs)
    finally:
        gate._FUNC_ARGS_PARAM.reset(token)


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


def test_a_bundled_flag_reads_as_the_plain_command_does():
    # The stub git reads only a bare `-n`; real git reads `-nv` as `-n -v`,
    # and the gate counts `git -C <rc> commit -nv` (its own reading).
    shape = "f(){ git -C ../rc commit $1; }; X=-n; f ${X}v"
    assert gate._has_bypass("git -C ../rc commit -nv") is True
    assert _before(gate._has_bypass, shape) is False
    assert gate._has_bypass(shape) is True


@pytest.mark.parametrize("shape", STILL_MISSED)
def test_still_missed(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is False
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize("raw", [
    "${X}", "${2}", "a${X}b", "${X}${Y}", "${X:-}", "${X:--n}", "${1-x}",
])
def test_a_read_expansion_is_no_glob(raw):
    assert gate._func_args_glob(raw) is False
    assert _before(gate._func_args_glob, raw) is True


@pytest.mark.parametrize("raw", ['"${X}"', "'*'", "'${X,,}'", "-n"])
def test_a_quoted_span_was_no_glob_and_still_is_not(raw):
    assert gate._func_args_glob(raw) is False
    assert _before(gate._func_args_glob, raw) is False


@pytest.mark.parametrize("raw", [
    "{a}", "*", "a?", "[ab]", "${X}*", "${X,,}", "${#X}", "${!X}",
    "\\${X}", "${X:-a*}", "${X:-{a}", "${X:+y}", "${X:-'a'}", "${X}{",
])
def test_every_other_form_keeps_its_glob(raw):
    assert gate._func_args_glob(raw) is True
    assert _before(gate._func_args_glob, raw) is True


def test_a_default_form_is_read_only_under_its_own_mode():
    token = gate._DEFAULT_EXPAND.set(False)
    try:
        assert gate._func_args_glob("${X:-}") is True
        assert gate._func_args_glob("${X}") is False
    finally:
        gate._DEFAULT_EXPAND.reset(token)


@pytest.mark.parametrize("raw", ["$*", "${@}", "${*}", "$@", "a$*"])
def test_every_position_is_no_glob_only_under_a_bound_count(raw):
    bound = {"#": "1", "1": "-n"}
    assert gate._func_args_glob(raw, bound) is False
    assert gate._func_args_glob(raw, {}) is (raw != "$@")
    assert gate._func_args_glob(raw) is (raw != "$@")
    assert _before(gate._func_args_glob, raw, bound) is (raw != "$@")


# S144-Q-446 reads a plain `${@:2}` and S144-Q-448 a length slice
# `${@:2:1}` (their own test files); a length with a leading zero,
# `${@:2:01}`, is no form _func_all_text reads and keeps its `{`.
@pytest.mark.parametrize("raw", ["\\$*", "$**", "${@:2:01}", "'$*'x*"])
def test_an_escaped_or_sliced_position_keeps_its_glob(raw):
    assert gate._func_args_glob(raw, {"#": "1", "1": "-n"}) is True


def test_a_plain_slice_is_read_by_a_later_row():
    # S144-Q-446: a `${@:2}` is read where a count is bound.
    assert gate._func_args_glob("${@:2}", {"#": "1", "1": "-n"}) is False


def test_every_position_is_read_only_under_its_own_mode():
    token = gate._FUNC_CALL_ALL.set(False)
    try:
        assert gate._func_args_glob("${@}", {"#": "1"}) is True
    finally:
        gate._FUNC_CALL_ALL.reset(token)


def test_the_words_read_past_a_braced_reference():
    variables = {"x": "-n", "1": "a", "2": "-n"}
    assert gate._func_words(variables, ("${X}", "b")) == (["-n", "b"], True)
    assert gate._func_words(variables, ("${2}",)) == (["-n"], True)
    assert _before(gate._func_words, variables, ("${X}", "b")) == ([], False)


@pytest.mark.parametrize("command", NOW_AT_RC + NOW_AT_OTHER)
def test_the_hint_names_every_new_shape(command):
    assert gate._func_args_param_hint(command) is True


@pytest.mark.parametrize("command", [
    "f(){ git -C ../rc commit $1; }; f -n",
    "X=-n; git -C ../rc commit ${X}",
    "f(){ git -C ../rc commit ${X}; }; f -n",
])
def test_the_hint_skips_a_command_it_cannot_move(command):
    assert gate._func_args_param_hint(command) is False


def test_the_hint_is_off_with_the_mode():
    assert _before(gate._func_args_param_hint, NOW_AT_RC[0]) is False


def test_the_layer_walks_without_the_reading_first(monkeypatch):
    seen = []
    real = gate._has_bypass_func_args_param_walk

    def spy(command, **kwargs):
        seen.append(gate._FUNC_ARGS_PARAM.get())
        return real(command, **kwargs)

    monkeypatch.setattr(gate, "_has_bypass_func_args_param_walk", spy)
    # Not counted without the reading, and hinted: walked again with it.
    assert gate._has_bypass(NOW_AT_RC[0]) is True
    assert seen == [False, True]
    # Counted without it: that answer stands.
    seen.clear()
    assert gate._has_bypass(UNCHANGED_AT_RC[0]) is True
    assert seen == [False]
    # Not hinted: the answer without it.
    seen.clear()
    assert gate._has_bypass("git -C ../rc commit -m x") is False
    assert seen == [False]


def test_the_outer_dispatch_reads_the_new_layer(monkeypatch):
    seen = []
    real = gate._has_bypass_func_args_param

    def spy(command, **kwargs):
        seen.append(command)
        return real(command, **kwargs)

    monkeypatch.setattr(gate, "_has_bypass_func_args_param", spy)
    assert gate._has_bypass_outer(NOW_AT_RC[0]) is True
    assert gate._has_bypass(NOW_AT_RC[0]) is True
    assert seen == [NOW_AT_RC[0], NOW_AT_RC[0]]


def test_the_targets_keep_the_old_answer_as_prefix(tmp_path):
    caller, _ = _repos(tmp_path)
    for shape in NOW_AT_RC + NOW_AT_OTHER + UNCHANGED_AT_RC:
        before = _before(gate._bypass_targets, shape, caller)
        assert gate._bypass_targets(shape, caller)[:len(before)] == before


def test_the_memo_key_reads_the_mode():
    shape = NOW_AT_RC[0]

    # Warm the memo with the mode off, inside one scope, then read on.
    def both():
        old = _before(gate._has_bypass, shape, 0, True, True, True,
                      (("y", "z"),))
        new = gate._has_bypass(shape, 0, True, True, True, (("y", "z"),))
        return old, new
    assert gate._memo_scope(both) == (False, True)
