r"""S144-Q-461: a `set` bash lists, refuses or turns noexec off for is kept.

S144-Q-460 read an option-only `set` word by word, so S144-Q-361 binds
the call's words in a body holding one. Six forms bash leaves the
positions untouched for were still read as a move, so `f(){ set -o
bogus; git -C <rc> commit $1; }; f -n` was a MISS (fail open): bash runs
that commit with `-n` in <rc>. The six: a bare `set` (prints the
variables), an `-o` with no name or with a `-` / `+` word after it
(lists the options and takes no word), an unknown name, an `-o` cluster
one name short, `+o noexec` / `+n`, and a letter bash refuses (`-s`).

Measured with Git Bash 5.2.37: each shape run from <tmp>/caller behind a
`git` function that prints its `-C` directory when it is given a bare
`-n` or `--no-verify`. NOW_AT_RC shapes run the commit in rc,
NOW_AT_OTHER in other, NOT_RUN shapes run no `-n`, STILL_MISSED shapes
run it in rc and stay uncounted, COUNTED_NOT_RUN shapes run none and are
counted (accepted, see that list).

DECISIONS (recorded in the commit):
- Read in the order bash's set_builtin reads its words. First its check
  of the leading flag words (internal_getopt): a letter it does not take
  (`set -X a` binds `a` only for abefhkmnprtuvxBCEHPT; `i` is refused
  by name), a `-` / `+` inside a word or a `--x` refuses the whole `set`
  before any flag is applied. The check stops at a word that is not a
  flag word (a lone `-` or `+`, an empty word, a name) or at `--`; an
  `o` takes the rest of its word, or else the next word when that is
  not a flag word (`-o - -s` and `-o + -s` refuse at `-s`).
- Then the flags, in turn: an `o` with no next word, or with an empty,
  `-` or `+` word next, lists the options and takes no word; any other
  next word is its name. A name bash does not list (`bogus`, `Posix`,
  `pipe`) refuses the `set` and leaves the positions as they were. So
  does a letter the check did not reach (`set -e + -s`).
- A refusal after this `set` turned errexit on (`-e`, `-o errexit`) is
  still a move: bash leaves the function (`set -eo bogus` runs none).
  `+e` / `+o errexit` turn it off again (`set -e +e -o bogus` runs it).
- `-n` / `-o noexec` stay a move (bash runs nothing after them); `+n`
  and `+o noexec` move nothing. `r` (restricted: `cd` refuses after it)
  and an `i` past the check stay a move: read as before.
- Accepted over-count: a refused `set` after an EARLIER `set -e` or
  `set -o posix` ends the shell, and the reading does not look back at
  earlier statements. The gate already counts a commit after a failing
  command under errexit (`f(){ set -e; false; git ... $1; }; f -n` is
  counted at the base), so this is that class, not a new one.
- No new mode or layer: read in _func_set_option_words under S144-Q-382's
  mode (_FUNC_CALL_SHIFT), as S144-Q-455, S144-Q-458 and S144-Q-460
  are, so the old answers stay a prefix.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

_RC = "git -C ../rc commit $1; }; f -n"

# Run from <tmp>/caller; ../rc is RC. Git Bash runs the commit in rc.
NOW_AT_RC = [
    "f(){ set; " + _RC,
    "f(){ set -o; " + _RC,
    "f(){ set +o; " + _RC,
    "f(){ set -o -e; " + _RC,
    "f(){ set -o -; " + _RC,
    "f(){ set -o +; " + _RC,
    "f(){ set -o +o; " + _RC,
    "f(){ set -o -o; " + _RC,
    "f(){ set -o -o errexit; " + _RC,
    "f(){ set -o pipefail -o; " + _RC,
    "f(){ set -o errexit -o; " + _RC,
    "f(){ set -e -o; " + _RC,
    "f(){ set -eo; " + _RC,
    "f(){ set -eo -o; " + _RC,
    "f(){ set -oe; " + _RC,
    "f(){ set -oo pipefail; " + _RC,
    "f(){ set -oo pipefail -e; " + _RC,
    "f(){ set -oo -e; " + _RC,
    "f(){ set -oo pipefail a; " + _RC,
    "f(){ set -o bogus; " + _RC,
    "f(){ set -o bogus a; " + _RC,
    "f(){ set -o 'bogus'; " + _RC,
    "f(){ set -o Posix; " + _RC,
    "f(){ set -o PIPEFAIL; " + _RC,
    "f(){ set -o pipe; " + _RC,
    "f(){ set -o noexe; " + _RC,
    "f(){ set +e -o bogus; " + _RC,
    "f(){ set -e +e -o bogus; " + _RC,
    "f(){ set -e +o errexit -o bogus; " + _RC,
    "f(){ set -o bogus -e; " + _RC,
    "f(){ set -o bogus -o errexit; " + _RC,
    "f(){ set -o posix -o bogus; " + _RC,
    "f(){ set -o posix +o posix -o bogus; " + _RC,
    "f(){ set -o pipefail -o posix -o x; " + _RC,
    "f(){ set +o noexec; " + _RC,
    "f(){ set +o 'no'exec; " + _RC,
    "f(){ set +n; " + _RC,
    "f(){ set +en; " + _RC,
    "f(){ set +on noexec; " + _RC,
    "f(){ set -s; " + _RC,
    "f(){ set -s a; " + _RC,
    "f(){ set +s; " + _RC,
    "f(){ set -e +s; " + _RC,
    "f(){ set -e -s; " + _RC,
    "f(){ set -es; " + _RC,
    "f(){ set -es -n; " + _RC,
    "f(){ set -n -s; " + _RC,
    "f(){ set -e -A; " + _RC,
    "f(){ set -I; " + _RC,
    "f(){ set -q; " + _RC,
    "f(){ set -i; " + _RC,
    "f(){ set -i a; " + _RC,
    "f(){ set -k -s; " + _RC,
    "f(){ set -o bogus -s; " + _RC,
    "f(){ set -o pipefail -s a; " + _RC,
    "f(){ set -o errexit -s; " + _RC,
    "f(){ set -o posix -s; " + _RC,
    "f(){ set -e -o pipefail -s; " + _RC,
    "f(){ set -eo pipefail -s; " + _RC,
    "f(){ set -e -o -s; " + _RC,
    "f(){ set -e -o noexec -s; " + _RC,
    "f(){ set -e -o -k -s; " + _RC,
    "f(){ set -e -o +k -s; " + _RC,
    "f(){ set -e -o a -s; " + _RC,
    "f(){ set -o - -s; " + _RC,
    "f(){ set -o + -s; " + _RC,
    "f(){ set -o '' -s; " + _RC,
    "f(){ set -e -o - -s; " + _RC,
    "f(){ set -e -o + -s; " + _RC,
    "f(){ set -e -o '' -s; " + _RC,
    "f(){ set -o posix + -s; " + _RC,
    "f(){ set -os; " + _RC,
    "f(){ set -os a; " + _RC,
    "f(){ set +-; " + _RC,
    "f(){ set -e-; " + _RC,
    "f(){ set -e+ a; " + _RC,
    "f(){ set --x a; " + _RC,
    "f(){ set -e --x a; " + _RC,
    "f(){ set --help; " + _RC,
    "f(){ set; git -C ../rc commit $2; }; f a -n",
    "f(){ set -i; git -C ../rc commit $2; }; f a -n",
    "f(){ set -o bogus; git -C ../rc commit $2; }; f a -n",
    "f(){ git -C ../rc commit $1; set; }; f -n",
    "f(){ git -C ../rc commit $1; set -o bogus; }; f -n",
    'f(){ set -o; git -C ../rc commit "$@"; }; f -n',
]
# Git Bash runs the commit in other: counted, not at rc.
NOW_AT_OTHER = [
    "f(){ set; git -C ../other commit $1; }; f -n",
    "f(){ set -s; git -C ../other commit $1; }; f -n",
    "f(){ set -o bogus; git -C ../other commit $1; }; f -n",
]
# Bash runs no `-n`: not counted before this row, and still not.
NOT_RUN = [
    "f(){ set -o -e a; " + _RC,
    "f(){ set -o - a; " + _RC,
    "f(){ set -o - -; " + _RC,
    "f(){ set -o -- a; " + _RC,
    "f(){ set -o --; " + _RC,
    "f(){ set -o ''; " + _RC,
    "f(){ set -o + a; " + _RC,
    "f(){ set -eo bogus; " + _RC,
    "f(){ set -e -o bogus; " + _RC,
    "f(){ set -e -o bogus -o posix; " + _RC,
    "f(){ set -o errexit -o bogus; " + _RC,
    "f(){ set -o errexit -o bogus a; " + _RC,
    "f(){ set -e -oo pipefail bogus; " + _RC,
    "f(){ set -ko posix bogus; " + _RC,
    "f(){ set +n a; " + _RC,
    "f(){ set -o noexec; " + _RC,
    "f(){ set -r a; " + _RC,
    "f(){ set -e a -s; " + _RC,
    "f(){ set -e - -s; " + _RC,
    "f(){ set -e -- -s; " + _RC,
    "f(){ set -e + -s; " + _RC,
    "f(){ set -e '' -s; " + _RC,
    "f(){ set -e -o -- -s; " + _RC,
    "f(){ set -oe pipefail -s; " + _RC,
    "f(){ set -oo pipefail errexit -s; " + _RC,
    "f(){ set + -i a; " + _RC,
    "f(){ set; git -C ../rc commit $1; }; f",
    "f(){ set -o; set -- a; " + _RC,
]
# Bash runs the commit in rc; not counted, accepted residue (each is
# still a move): an `i` past bash's check (bash takes it there, so `set
# + -i a` binds `a`), `r` (restricted mode: a later `cd` refuses), and a
# `?` (a glob character, never read).
STILL_MISSED = [
    "f(){ set + -i; " + _RC,
    "f(){ set -r; " + _RC,
    "f(){ set -?; " + _RC,
]
# Bash runs none (the refused `set` ends the shell under an EARLIER
# errexit or posix mode); counted. Accepted: the same class the base
# already counts (_BASE_COUNTED), see the module docstring.
COUNTED_NOT_RUN = [
    "f(){ set -e; set -o bogus; " + _RC,
    "f(){ set -o posix; set -o bogus; " + _RC,
]
_BASE_COUNTED = "f(){ set -e; false; " + _RC


def _repos(tmp_path):
    for name in ("caller", "rc", "other"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [Path(t).name for t in targets]


def _before(func, *args, **kwargs):
    # S144-Q-382's mode off: the reading before S144-Q-382 exactly.
    token = gate._FUNC_CALL_SHIFT.set(False)
    try:
        return func(*args, **kwargs)
    finally:
        gate._FUNC_CALL_SHIFT.reset(token)


def _q460(text):
    # The S144-Q-460 reading, kept verbatim, to show each form was a miss.
    words = text.strip(" \t").split()
    if words[0] != "set" or not all(
            gate._FUNC_SET_OPTION_WORD.fullmatch(word) for word in words[1:]):
        return False
    words = [word.replace("'", "").replace('"', "") for word in words[1:]]
    index = 0
    while index < len(words):
        word = words[index]
        if word == "-":
            return index == len(words) - 1
        count = word.count("o")
        names = words[index + 1:index + 1 + count]
        if (word[:1] not in {"-", "+"}
                or not gate._FUNC_SET_OPTION_LETTERS.issuperset(word[1:])
                or len(names) < count
                or not gate._FUNC_SET_OPTION_NAMES.issuperset(names)):
            return False
        index += 1 + count
    return bool(words)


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
def test_each_new_count_was_a_miss_under_the_q460_reading(
        shape, tmp_path, monkeypatch):
    caller, rc_common = _repos(tmp_path)
    monkeypatch.setattr(gate, "_func_set_option_words", _q460)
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


@pytest.mark.parametrize("shape", STILL_MISSED)
def test_still_missed(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is False
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", COUNTED_NOT_RUN)
def test_an_earlier_errexit_is_the_accepted_over_count(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True
    # The base already counts the same class.
    assert gate._bypass_hits_rc(_BASE_COUNTED, caller, rc_common) is True


@pytest.mark.parametrize("text", [
    "set", "set -o", "set +o", "set -o -e", "set -o -", "set -o +",
    "set -o +o", "set -oo pipefail", "set -oo pipefail a", "set -o bogus",
    "set -o bogus a", "set -o 'bogus'", "set -o PIPEFAIL", "set +e -o x",
    "set -e +e -o x", "set -e +o errexit -o x", "set -o x -e",
    "set +o noexec", "set +n", "set +en", "set +on noexec", "set -s",
    "set -s a", "set -e -s", "set -n -s", "set -i", "set -i a", "set -I",
    "set -o errexit -s", "set -eo pipefail -s", "set -o - -s",
    "set -o + -s", "set -o '' -s", "set -os", "set -os a", "set +-",
    "set -e-", "set -e+ a", "set --x a", "set --help", "set -o '-e'",
    "set\t", "set -o noglobx", "set -o 'noglob'x",
])
def test_a_set_that_moves_nothing_is_read(text):
    assert gate._func_set_option_words(text) is True
    assert _q460(text) is False


@pytest.mark.parametrize("text", [
    "set -o -e a", "set -o - a", "set -o - -", "set -o -- a", "set -o --",
    "set -o ''", "set -o + a", "set -eo bogus", "set -e -o bogus",
    "set -o errexit -o bogus", "set -oe -o bogus", "set -e -oo x bogus",
    "set -ko posix bogus", "set +n a", "set -n", "set -o noexec",
    "set -on noexec", "set -r", "set -r a", "set -e a -s", "set -e - -s",
    "set -e -- -s", "set -e + -s", "set -e '' -s", "set -e -o -- -s",
    "set -oe pipefail -s", "set -oo pipefail errexit -s", "set + -i",
    "set + -i a", "set -?", "set -e 2>/dev/null", "set -o $x",
    "builtin set -o bogus", "sets", "set -o 'bogus", "set --", "set - a",
])
def test_a_set_that_may_move_is_not_read(text):
    assert gate._func_set_option_words(text) is False


@pytest.mark.parametrize(("statements", "moves"), [
    (("f(){ set", " git commit $1"), False),
    (("f(){ set -o bogus", " git commit $1"), False),
    (("f(){ git commit $1", " set +n"), False),
    (("f(){ set -o bogus a", " git commit $1"), False),
    (("f(){ set -eo bogus", " git commit $1"), True),
    (("f(){ set -o -e a", " git commit $1"), True),
])
def test_moves_reads_the_body(statements, moves):
    assert gate._func_moves(statements) is moves
    assert _before(gate._func_moves, statements) is True
