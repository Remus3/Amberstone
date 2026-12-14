r"""S144-Q-454: a call word holding an unread `$@` has an unknown count.

S144-Q-361 binds a called function's positions to the words its call
passes (_func_positions, read by _func_words). A word holding a `$@` /
`${@...}` (or an unquoted `$*` / `${*...}`) that the walk's expansion
leaves unread (no reading bound the caller's own count, so _expand keeps
the reference as it is) was read as ONE literal word. Bash passes it as
any number of words (none when the caller got none), so the words after
it moved: `g(){ git -C <rc> commit $1; }; h(){ g $2; }; f(){ h "$@" -n;
}; f a b` counted, since `h`'s `$2` read `-n`, though bash passes `b`.
That was a FALSE POSITIVE (fail closed).

Measured with Git Bash 5.2.37 behind a `git` function that prints its
words: every NOT_RUN shape runs the commit with no `-n`; every STILL_RUN
shape runs it with `-n` in <rc>.

DECISIONS (recorded in the commit):
- Such a word stops the reading, as a glob or an _UNSET value already
  does (_func_words): its own position and every later one are unknown
  (_UNSET), and so is the bound count. The positions before it stay
  known (`h -n "$@"` still binds `$1` to `-n`).
- A double-quoted `$*` / `${*...}` is always exactly one word in bash,
  so it keeps its known count; a single-quoted or backslash-escaped
  reference is literal text, one word, as before.
- The word counts as unread only when its expansion still holds the
  reference (_FUNC_ALL_HINT): a reading that bound the caller's count
  (S144-Q-368) has already replaced it, so that reading is unchanged.
- No new mode or layer: the row only removes counts, so there is no
  answer to OR back in. Counts that bash really runs stay counted
  (STILL_RUN), each through a reading that binds the caller's count.
- Accepted residue: a caller passing the literal text `$@` (`f '$@'`)
  into a `"$@"` is read as an unknown count (no count, fail open on a
  contrived shape).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

# Bash runs the commit with no `-n`: no longer counted.
NOT_RUN = [
    'g(){ git -C ../rc commit $1; }; h(){ g $2; }; f(){ h "$@" -n; }; f a b',
    ("g(){ git -C ../rc commit $1; }; h(){ g ${@:2}; }; "
     'f(){ h "$@" -n; }; f a b'),
    ("g(){ git -C ../rc commit $1; }; h(){ g ${@:2:1}; }; "
     'f(){ h "$@" -n; }; f a b'),
    'g(){ git -C ../rc commit $1; }; h(){ g $2; }; f(){ h "$@" -n; }; f',
    'g(){ git -C ../rc commit $2; }; g "$@" -n',
    'g(){ git -C ../rc commit $2; }; f(){ g "${@:5:1}" -n; }; f a',
    'g(){ git -C ../rc commit $2; }; f(){ g "${@:2:0}" -n; }; f a',
]
# Bash runs the commit in rc with `-n`: still counted.
STILL_RUN = [
    'g(){ git -C ../rc commit $2; }; f(){ g "$*" -n; }; f',
    'g(){ git -C ../rc commit $1; }; h(){ g $2; }; f(){ h "$@" -n; }; f a',
    'g(){ git -C ../rc commit $2; }; f(){ g "$@"; }; f a -n',
    'g(){ git -C ../rc commit $2; }; f(){ g "$@" -n; }; f a',
    "g(){ git -C ../rc commit $2; }; f(){ g '$@' -n; }; f",
    "g(){ git -C ../rc commit $2; }; f(){ g \\$@ -n; }; f",
    "g(){ git -C ../rc commit $2; }; f(){ g \"$@\" -n; }; f '$x'",
    'g(){ git -C ../rc commit $1; }; h(){ g $3; }; f(){ h "$@" -n; }; f a b',
    'g(){ git -C ../rc commit $1; }; h(){ g $1; }; f(){ h -n "$@"; }; f a',
    'g(){ git -C ../rc commit $2; }; f(){ g "$*" -n; }; f a',
    'g(){ git -C ../rc commit $1; }; h(){ g $2; }; f(){ h $@ -n; }; f a',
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


@pytest.mark.parametrize("shape", NOT_RUN)
def test_a_shape_bash_runs_without_the_flag_is_not_counted(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is False
    assert gate._has_bypass_outer(shape) is False
    assert gate._bypass_targets(shape, caller) == []
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", STILL_RUN)
def test_a_shape_bash_runs_with_the_flag_is_still_counted(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert gate._has_bypass_outer(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["rc"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("words", [True, False])
@pytest.mark.parametrize(("args", "read"), [
    (('"$@"', "-n"), ([], False)),
    (("$@", "-n"), ([], False)),
    (('"${@}"', "-n"), ([], False)),
    (('"${@:2}"', "-n"), ([], False)),
    (('"${@:2:1}"', "-n"), ([], False)),
    (("$*", "-n"), ([], False)),
    (("${*:2}", "-n"), ([], False)),
    (("-n", '"$@"', "x"), (["-n"], False)),
    (('"$*"', "-n"), (["$*", "-n"], True)),
    (('"${*:2}"', "-n"), (["${*:2}", "-n"], True)),
    (("'$@'", "-n"), (["$@", "-n"], True)),
    (("a", "-n"), (["a", "-n"], True)),
])
def test_the_words_stop_at_an_unread_all(args, read, words):
    assert _with(gate._FUNC_CALL_WORDS, words, gate._func_words,
                 {}, args) == read


@pytest.mark.parametrize("words", [True, False])
def test_an_escaped_all_is_one_known_word(words):
    # The two readings spell the escaped word differently (pre-existing);
    # both keep it one word with a known count, so `-n` stays `$2`.
    values, known = _with(gate._FUNC_CALL_WORDS, words, gate._func_words,
                          {}, ("\\$@", "-n"))
    assert known is True
    assert len(values) == 2
    assert values[1] == "-n"


def test_a_bound_count_reads_the_all_as_before():
    bound = {"#": "2", "1": "a", "2": "b"}
    assert gate._func_words(bound, ('"$@"', "-n")) == (["a", "b", "-n"],
                                                        True)


def test_the_positions_after_an_unread_all_are_unknown():
    bound = gate._func_positions({}, ("-n", '"$@"', "x"))
    assert bound["1"] == "-n"
    assert bound["2"] == gate._UNSET
    assert bound["3"] == gate._UNSET
    assert gate._func_all_count({}, ("-n", '"$@"', "x")) == gate._UNSET


@pytest.mark.parametrize(("raw", "unread"), [
    ('"$@"', True),
    ("$@", True),
    ("${@}", True),
    ('"${@:3}"', True),
    ("$*", True),
    ("x${*}y", True),
    ('"$*"', False),
    ('"${*:2}"', False),
    ("'$@'", False),
    ("\\$@", False),
    ("'x'\"$@\"", True),
    ('"a $* b"', False),
    ("a", False),
])
def test_an_unread_all_reference(raw, unread):
    assert gate._func_args_unread(raw) is unread
