r"""S144-Q-462: a `set` whose words follow option words or a lone `-` rebinds.

S144-Q-447 read a body's `set -- WORDS` (_func_set_words) and nothing
else, so `f(){ set -o - -n; git -C <rc> commit $1; }; f a` and `f(){
set - -n; git -C <rc> commit $1; }; f a` were MISSES (fail open): bash
runs each commit with `-n` in <rc>. Bash's set_builtin applies its
leading flag words in turn, then binds the rest of its words: after a
lone `-` (when any word is left; it also turns x and v off), after a
`--` (always), or from the first word that is not a flag word.

Measured with Git Bash 5.2.37: each shape run from <tmp>/caller behind a
`git` function that prints its `-C` directory when it is given a bare
`-n` or `--no-verify`. NOW_AT_RC shapes run the commit in rc,
NOW_AT_OTHER in other, NOT_RUN shapes run no `-n`, UNCHANGED_AT_RC
shapes were counted at rc before and still are, STILL_MISSED shapes run
it in rc and stay uncounted (accepted residue, see that list).

DECISIONS (recorded in the commit):
- Read in _func_set_words (S144-Q-447's reader), so the S144-Q-447
  rewrite and the S144-Q-455 keep (with their loop and later-reference
  fences) read these `set`s as they read a `set -- WORDS`. No new mode
  or layer: the old answers stay a prefix.
- A `set` is read only when bash's check of its leading flag words
  passes (_func_set_refused, S144-Q-461) and every flag word before the
  bound words is one bash applies and that moves nothing else: letters
  of _FUNC_SET_OPTION_LETTERS, `+n`, an `-o` naming one of
  _FUNC_SET_OPTION_NAMES (or `+o noexec`), an `-o` that lists (no name,
  or a `-` / `+` word next: it takes no word), a lone `+`. `-n` /
  `-o noexec` (bash runs nothing), `r` (restricted), `i`, an unknown
  name (bash refuses the `set` and binds nothing) and a quoted flag word
  are not read.
- A lone `-` with no word after it binds nothing (S144-Q-458 keeps it as
  option-only); a `--` with none binds no word (clears the positions).
- The bound words are KNOWN words only, as S144-Q-447 reads them
  (_FUNC_SET_PLAIN, no reserved word).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

# Run from <tmp>/caller; ../rc is RC. Git Bash runs the commit in rc.
NOW_AT_RC = [
    "f(){ set - -n; git -C ../rc commit $1; }; f a",
    "f(){ set -o - -n; git -C ../rc commit $1; }; f a",
    "f(){ set -o - -n; git -C ../rc commit $1; }; f -n",
    "f(){ set -e - -n; git -C ../rc commit $1; }; f a",
    "f(){ set -e -- -n; git -C ../rc commit $1; }; f a",
    "f(){ set -x - a -n; git -C ../rc commit $2; }; f x",
    "f(){ set +e - -n; git -C ../rc commit $1; }; f a",
    "f(){ set -o pipefail - -n; git -C ../rc commit $1; }; f a",
    "f(){ set -o pipefail -- -n; git -C ../rc commit $1; }; f a",
    "f(){ set -oe - -n; git -C ../rc commit $1; }; f a",
    "f(){ set -eo pipefail -- -n; git -C ../rc commit $1; }; f a",
    "f(){ set + - -n; git -C ../rc commit $1; }; f a",
    "f(){ set -u - -n; git -C ../rc commit $1; }; f a",
    "f(){ set - - -n; git -C ../rc commit $2; }; f a",
    "f(){ set - -- -n; git -C ../rc commit $2; }; f a",
    "f(){ set -o -- -n; git -C ../rc commit $1; }; f a",
    "f(){ set +o - -n; git -C ../rc commit $1; }; f a",
    "f(){ set +n - -n; git -C ../rc commit $1; }; f a",
    "f(){ set +o noexec - -n; git -C ../rc commit $1; }; f a",
    "f(){ set -o posix -- -n; git -C ../rc commit $1; }; f a",
    "f(){ set -o vi - -n; git -C ../rc commit $1; }; f a",
    "g(){ git -C ../rc commit $1; }; f(){ set - -n; g $@; }; f a",
    'g(){ git -C ../rc commit $1; }; f(){ set -e -- -n; g "$@"; }; f a',
    "f(){ set -e - a -n; git -C ../rc commit ${@:2}; }; f x",
    "f(){ set - a -n; shift; git -C ../rc commit $1; }; f x",
    # From the first word that is not a flag word.
    "f(){ set -e a -n; git -C ../rc commit $2; }; f x",
    "f(){ set a -n; git -C ../rc commit $2; }; f x",
    "f(){ set -o pipefail a -n; git -C ../rc commit $2; }; f x",
    "f(){ set -eu a -n; git -C ../rc commit $2; }; f x",
    "f(){ set -o vi a -n; git -C ../rc commit $2; }; f x",
    "f(){ set -e + a -n; git -C ../rc commit $2; }; f x",
    # S144-Q-455 keeps such a `set` when no later statement reads around
    # it: the statement before it binds the call's words.
    "f(){ git -C ../rc commit $1; set - a; }; f -n",
    "f(){ git -C ../rc commit $1; set -e -- a; }; f -n",
    "f(){ git -C ../rc commit $1; set -e a; }; f -n",
    "f(){ git -C ../rc commit $1; set a; }; f -n",
    # S144-Q-447 reads the later `$1` as the set's word, so no reference
    # is left for S144-Q-455's fence (as for a `set -- a` there).
    ("f(){ git -C ../rc commit $1; set - a; echo $1 >/dev/null; }; "
     "f -n"),
]
# Git Bash runs the commit in other: counted, not at rc.
NOW_AT_OTHER = [
    "f(){ set - -n; git -C ../other commit $1; }; f a",
]
# Bash runs no `-n`: not counted before this row, and still not.
NOT_RUN = [
    "f(){ set - a; git -C ../rc commit $1; }; f -n",
    "f(){ set -e - a; git -C ../rc commit $1; }; f -n",
    "f(){ set -o - a; git -C ../rc commit $1; }; f -n",
    "f(){ set -e -- a; git -C ../rc commit $1; }; f -n",
    "f(){ set a; git -C ../rc commit $1; }; f -n",
    "f(){ set -n - -n; git -C ../rc commit $1; }; f a",
    "f(){ set -n a -n; git -C ../rc commit $2; }; f x",
    "f(){ set -s - -n; git -C ../rc commit $1; }; f a",
    "f(){ set -o noexec - -n; git -C ../rc commit $1; }; f a",
    "f(){ set -o bogus - -n; git -C ../rc commit $1; }; f a",
    "f(){ set -o a -n; git -C ../rc commit $2; }; f x",
    "f(){ set -e -o bogus - -n; git -C ../rc commit $1; }; f a",
    "f(){ set -i - -n; git -C ../rc commit $1; }; f a",
    "f(){ set - ; git -C ../rc commit $1; }; f a",
    "f(){ set -- -n; set - a; git -C ../rc commit $1; }; f x",
    "f(){ set - -n; set - a; git -C ../rc commit $1; }; f x",
    "f(){ set -e + -s - -n; git -C ../rc commit $1; }; f a",
    "f(){ set -? - -n; git -C ../rc commit $1; }; f a",
    "f(){ set -o - -n; shift; git -C ../rc commit $1; }; f a",
    "f(){ set -o pipefail -e -n; git -C ../rc commit $1; }; f x",
    "f(){ set +e -n; git -C ../rc commit $1; }; f x",
    "f(){ set + -n; git -C ../rc commit $1; }; f a",
    "f(){ set -o -e -n; git -C ../rc commit $1; }; f a",
    "f(){ set -e -n; git -C ../rc commit $1; }; f a",
    # Bash's check takes the `-` / `+` as the `-o`'s word and refuses at
    # `-s` before any word is bound (S144-Q-461).
    "f(){ set -o - -s -n; git -C ../rc commit $1; }; f a",
    "f(){ set -o + -s - -n; git -C ../rc commit $1; }; f a",
]
# Counted at rc before this row and still (bash runs each in rc).
UNCHANGED_AT_RC = [
    "f(){ set -s - a; git -C ../rc commit $1; }; f -n",
    "f(){ set -o bogus - a; git -C ../rc commit $1; }; f -n",
    "f(){ set -o a -n; git -C ../rc commit $1; }; f -n",
    "f(){ set -e -s a; git -C ../rc commit $1; }; f -n",
    "f(){ set -- - -n; git -C ../rc commit $2; }; f a",
    "f(){ set -o -; git -C ../rc commit $1; }; f -n",
    "f(){ set -o; git -C ../rc commit $1; }; f -n",
    "f(){ set -o - -s a; git -C ../rc commit $1; }; f -n",
    "f(){ set -; git -C ../rc commit $1; }; f -n",
    "f(){ set -e -; git -C ../rc commit $1; }; f -n",
]
# Bash runs the commit in rc; not counted, accepted residue: `r` stays a
# move (S144-Q-461), a quoted or expanded word is no known word (as in
# S144-Q-447), an earlier loop leaves the body's statements unflat
# (S144-Q-382), and a later loop or a position reference S144-Q-447
# does not rewrite keeps the `set` a move (S144-Q-455's fences).
STILL_MISSED = [
    "f(){ set -r - -n; git -C ../rc commit $1; }; f a",
    "f(){ set +r - -n; git -C ../rc commit $1; }; f a",
    "f(){ set -o 'pipefail' - -n; git -C ../rc commit $1; }; f a",
    "f(){ set '-e' - -n; git -C ../rc commit $1; }; f a",
    "f(){ set - '-n'; git -C ../rc commit $1; }; f a",
    "f(){ set -e - $1; git -C ../rc commit $1; }; f -n",
    "f(){ set -k - a=b -n; git -C ../rc commit $2; }; f x",
    ("f(){ for x in 1; do :; done; set - -n; git -C ../rc commit $1; }; "
     "f a"),
    # S144-Q-457 counts `f(){ git -C ../rc commit $1; for x in 1; do :;
    # done; set - a; }; f -n`, once listed here: its own file pins it.
    # S144-Q-456 counts `f(){ git -C ../rc commit $1; set - a; echo
    # ${1:-x} >/dev/null; }; f -n`, once listed here: its own file pins
    # it.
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
    # S144-Q-382's mode off: no `set` is read.
    return _with(gate._FUNC_CALL_SHIFT, False, func, *args, **kwargs)


def _q447(text):
    # S144-Q-447's reading, before this row: a `set -- WORDS` only.
    match = gate._FUNC_SET_WORD.fullmatch(text)
    if match is None:
        return None
    words = tuple(match.group(1).split())
    if all(gate._FUNC_SET_PLAIN.fullmatch(word)
           and word not in gate._FUNC_RESERVED for word in words):
        return words
    return None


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
def test_each_new_count_was_a_miss_under_the_q447_reading(
        shape, tmp_path, monkeypatch):
    caller, rc_common = _repos(tmp_path)
    monkeypatch.setattr(gate, "_func_set_words", _q447)
    assert gate._has_bypass(shape) is False
    assert gate._has_bypass_outer(shape) is False
    assert gate._bypass_targets(shape, caller) == []
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", NOW_AT_RC + NOW_AT_OTHER)
def test_with_the_mode_off_each_is_still_the_old_miss(shape, tmp_path):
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
def test_an_unchanged_shape_counted_before(shape, tmp_path, monkeypatch):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["rc"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True
    monkeypatch.setattr(gate, "_func_set_words", _q447)
    assert gate._has_bypass(shape) is True
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", STILL_MISSED)
def test_still_missed(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is False
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize(("text", "words"), [
    ("set - -n", ("-n",)),
    ("set - a b", ("a", "b")),
    ("set -o - -n", ("-n",)),
    ("set -o -- -n", ("-n",)),
    ("set +o - a", ("a",)),
    ("set -e - a", ("a",)),
    ("set -e --", ()),
    ("set -e -- a", ("a",)),
    ("set -x - a -n", ("a", "-n")),
    ("set + - a", ("a",)),
    ("set - - a", ("-", "a")),
    ("set - -- a", ("--", "a")),
    ("set -oe - a", ("a",)),
    ("set -eo pipefail -- a", ("a",)),
    ("set -o pipefail -o vi - a", ("a",)),
    ("set +n - a", ("a",)),
    ("set +o noexec - a", ("a",)),
    ("set +on noexec - a", ("a",)),
    ("set -abfhkmptuvxBCEHPT - a", ("a",)),
    ("set a", ("a",)),
    ("set a b", ("a", "b")),
    ("set -e a -n", ("a", "-n")),
    ("set -e a -s", ("a", "-s")),
    ("set -o pipefail a", ("a",)),
    ("set -e + a", ("a",)),
    ("set\t-e \t-\t a ", ("a",)),
    # S144-Q-447's own forms, unchanged.
    ("set -- -n", ("-n",)),
    ("set --", ()),
    ("set -- - a", ("-", "a")),
])
def test_the_bound_words_are_read(text, words):
    assert gate._func_set_words(text) == words


@pytest.mark.parametrize("text", [
    # Binds nothing, or bash refuses / runs nothing / restricts.
    "set", "set -", "set -e -", "set -o", "set -o -", "set -e",
    "set -n - a", "set -en - a", "set -o noexec - a", "set -on noexec - a",
    "set -r - a", "set +r - a", "set -i - a", "set -s - a", "set -e -s a",
    "set -o bogus - a", "set -o a b", "set -o Posix - a", "set -? - a",
    "set -e + -s - a", "set -o - -s a", "set -o + -s - a", "set -e-x - a", "set --x - a", "set -e -n a",
    # Not a known word, or not a `set` statement.
    "set - '-n'", 'set - "-n"', "set - $1", "set -e - ${x}", "set - a*",
    "set - if", "set - a=b", "set '-e' - a", "set -o 'pipefail' - a",
    "set -e '' a", "set $x a", "set - a;b", "set - a\nb",
    "builtin set - a", "sets - a", "set- a",
])
def test_any_other_set_is_not_read(text):
    assert gate._func_set_words(text) is None


@pytest.mark.parametrize("text", [
    "set -- a", "set --", "set -- \t a  b ", "set -- -n x",
])
def test_the_q447_answers_stay_a_prefix(text):
    assert _q447(text) is not None
    assert gate._func_set_words(text) == _q447(text)


@pytest.mark.parametrize(("statements", "moves"), [
    (("f(){ git commit $1", " set - a"), False),
    (("f(){ git commit $1", " set -e -- a"), False),
    (("f(){ git commit $1", " set a"), False),
    (("f(){ git commit $1", " set -n - a"), True),
    (("f(){ git commit $1", " set - a", " echo $1"), True),
    (("f(){ git commit $1", " set - $1"), True),
])
def test_moves_reads_the_body(statements, moves):
    assert gate._func_moves(statements) is moves
    assert _before(gate._func_moves, statements) is True
