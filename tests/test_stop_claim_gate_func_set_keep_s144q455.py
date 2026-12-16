r"""S144-Q-455: a `set` that moves no position the body reads binds the call.

S144-Q-361 binds no position in a function body holding a `set` word
anywhere (_func_moves), and S144-Q-447 reads only the statements AFTER a
readable `set -- WORDS`. So `f(){ set -e; git -C <rc> commit $1; }; f -n`
(an option-only `set`) and `f(){ git -C <rc> commit $1; set -- a; }; f
-n` (a statement before the `set`) were MISSES (fail open): bash runs
each commit with `-n` in <rc>.

Measured with Git Bash 5.2.37: each shape run from <tmp>/caller behind a
`git` function that prints its `-C` directory when it is given a bare
`-n` or `--no-verify`. NOW_AT_RC shapes run the commit in rc,
NOW_AT_OTHER in other, NOT_RUN shapes run no `-n`, STILL_MISSED shapes
run it in rc and stay uncounted (accepted residue, see that list).

DECISIONS (recorded in the commit):
- Read under S144-Q-382's mode (_FUNC_CALL_SHIFT), whose False is still
  the reading before S144-Q-382 exactly, as S144-Q-447 is: no new mode
  or layer, and the old answers stay a prefix.
- An option-only `set` (_FUNC_SET_OPTIONS: one or more `-X` / `+X`
  words of a known letter, or an `-o` / `+o` with a known option name,
  nothing else) moves no position. Letters and names that change what
  bash runs or how it reads a word stay a move: `n` / `noexec` (bash
  runs nothing), `t` / `onecmd`, `k` / `keyword`, `f` / `noglob`, and
  every name not listed. A bare `set` (prints every variable), a lone
  `-`, a quoted or expanded option and any word after the options stay
  a move. (S144-Q-458 later read `t`, `k`, `f`, their names, a lone
  last `-` and a whole-quoted name: see its own test file.)
- A readable `set -- WORDS` (_func_set_words) moves no position a
  statement before it reads, so it binds the call's words there when no
  statement after it reads a position as written
  (_FUNC_SET_LATER_REF, any `$N` / `$@` / `$*` / `$#` / `${...}` of
  them, quoted or not, in the text the body holds: S144-Q-447 already
  rewrote the forms it reads into the words). A form S144-Q-447 does not
  rewrite (`${1:-x}`) or a statement after a word that ended its
  reading (`eval`) keeps its reference, so the call's word never reaches
  it: that body still binds none. (S144-Q-456 later reads `${N:-W}`,
  `${N-W}`, `${N:+W}` and `${N+W}` of a plain W: see its own test
  file.)
- No such `set` is kept in a body holding a loop word (`while`,
  `until`, `for`, `select`, `do`): a statement before the `set` runs
  again after it there. (S144-Q-457 later keeps one for the loop's
  first pass when no branch word or second loop head comes before
  it: see its own test file.)
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

# Run from <tmp>/caller; ../rc is RC. Git Bash runs the commit in rc.
NOW_AT_RC = [
    "f(){ git -C ../rc commit $1; set -- a; }; f -n",
    "f(){ set -e; git -C ../rc commit $1; }; f -n",
    "f(){ set +e; git -C ../rc commit $1; }; f -n",
    "f(){ set -eu; git -C ../rc commit $1; }; f -n",
    "f(){ set -o pipefail; git -C ../rc commit $1; }; f -n",
    "f(){ set -eo pipefail; git -C ../rc commit $1; }; f -n",
    "f(){ set -e -o pipefail -u; git -C ../rc commit $1; }; f -n",
    "f(){ set +o errexit; git -C ../rc commit $1; }; f -n",
    "f(){ set -x; git -C ../rc commit $1; } 2>/dev/null; f -n",
    ("f(){ git -C ../rc commit $1; set -- a; git -C ../other commit $1; }; "
     "f -n"),
    "f(){ git -C ../rc commit $2; set -- a; }; f x -n",
    "f(){ git -C ../rc commit $1; set -e; }; f -n",
    "f(){ set -e; git -C ../rc commit $1; set -- a; }; f -n",
    "g(){ git -C ../rc commit $1; }; f(){ g $1; set -- a; }; f -n",
    'f(){ git -C ../rc commit "$@"; set --; }; f -n',
    "f(){ git -C ../rc commit $1; set -- a; shift; }; f -n",
    "f(){ git -C ../rc commit $1; set -- a; echo x >/dev/null; }; f -n",
    "function f { set -e; git -C ../rc commit $1; }; f -n",
    "f() ( set -e; git -C ../rc commit $1 ); f -n",
    'f(){ set -e; git -C ../rc commit "$1"; }; f -n',
    "f(){ shift; git -C ../rc commit $1; set -- a; }; f x -n",
    # S144-Q-447 rewrote the later `$1` into `a`.
    "f(){ git -C ../rc commit $1; set -- a; echo $1 >/dev/null; }; f -n",
    # S144-Q-344: the `set` after `&&` is its own statement.
    "f(){ git -C ../rc commit $1; true && set -- a; }; f -n",
]
# Git Bash runs the commit in other: counted, not at rc.
NOW_AT_OTHER = [
    "f(){ set -e; git -C ../other commit $1; }; f -n",
    "f(){ git -C ../other commit $1; set -- a; }; f -n",
]
# Bash runs no `-n`: not counted before this row, and still not.
NOT_RUN = [
    "f(){ set -n; git -C ../rc commit $1; }; f -n",
    "f(){ set -o noexec; git -C ../rc commit $1; }; f -n",
    "f(){ set -e a; git -C ../rc commit $1; }; f -n",
    "f(){ set -e --; git -C ../rc commit $1; }; f -n",
    "f(){ set --; git -C ../rc commit $1; }; f -n",
    "f(){ set -o pipefail x; git -C ../rc commit $1; }; f -n",
    "f(){ set -e; set -- a; git -C ../rc commit $1; }; f -n",
    "f(){ git -C ../rc commit $1; set -- -n; }; f a",
    "f(){ set -e; git -C ../rc commit $1; }; f a",
    # A later reference left as written reads the set's words in bash,
    # never the call's: the `set` stays a move.
    "f(){ set -- a; git -C ../rc commit ${1:-x}; }; f -n",
    ("f(){ echo $1 >/dev/null; set -- a; "
     "eval 'git -C ../rc commit $1'; }; f -n"),
    ("f(){ echo $1 >/dev/null; set -- a; eval x; "
     "git -C ../rc commit $1; }; f -n"),
    # A loop runs the statement before the `set` again after it: the
    # second pass reads `a`, and the first runs no commit.
    ("f(){ for i in 1 2; do case $i in 2) git -C ../rc commit $1;; esac; "
     "set -- a; done; }; f -n"),
]
# Bash runs the commit in rc; not counted, accepted residue: a later
# form S144-Q-447 does not rewrite keeps the body binding none, an
# unreadable `set` is still a move, a loop keeps every `set`
# a move, and an option this row does not list (`-t`, `-k`, `-f`, a lone
# `-`, a quoted name) is still a move.
STILL_MISSED = [
    # S144-Q-456 counts the default-form shape once listed here (`git
    # ... $1; set -- a; git ... ${1:-x}`): its own test file pins it.
    "f(){ git -C ../rc commit $1; set -- '-n'; }; f -n",
    # S144-Q-457 counts the loop shape once listed here (`while true; do
    # git ... $1; set -- a; break; done`): its own test file pins it.
    ('f(){ x=; while true; do [ -n "$x" ] && git -C ../rc commit $1; '
     '[ -n "$x" ] && break; x=1; set -- -n; done; }; f a'),
    # S144-Q-458 counts the `-t`, `-k`, `-f`, lone `-` and quoted-name
    # shapes once listed here: its own test file pins them.
]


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


@pytest.mark.parametrize("shape", STILL_MISSED)
def test_still_missed(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is False
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize("text", [
    "set -e", "set +e", "set -eu", "set -x", "set -e -u -x",
    "set -o pipefail", "set +o errexit", "set -eo pipefail",
    "set -e -o pipefail -u", "set -o nounset -o xtrace",
    "set \t-e\t", "set -abhmpuvxBCEHPT",
])
def test_an_option_only_set_is_read(text):
    assert gate._FUNC_SET_OPTIONS.fullmatch(text) is not None


# S144-Q-458 reads `set -`, `set -t`, `set -k`, `set -f`, `set -o
# onecmd` / `keyword` / `noglob`, `set -oe pipefail` and a whole-quoted
# name (`set -o 'pipefail'`, `set -o "pipefail"`), once pinned here: its
# own test file pins them.
@pytest.mark.parametrize("text", [
    "set", "set --", "set -e --", "set -e a", "set -e -- a",
    "set -n", "set -en", "set -o noexec", "set -o posix",
    "set -o", "set -o pipefail x", "set -o $x", "set -$x", "set -e;x",
    "sets -e", "builtin set -e", "set -e\n-u", "set -o pipefailx",
])
def test_any_other_set_is_not_option_only(text):
    assert gate._FUNC_SET_OPTIONS.fullmatch(text) is None


@pytest.mark.parametrize(("statements", "moves"), [
    (("f(){ set -e", " git commit $1"), False),
    (("f(){ git commit $1", " set -- a"), False),
    (("f(){ git commit $1", " set -- a", " git commit a"), False),
    (("f(){ git commit $1", " set -- a", " git commit ${1:-x}"), True),
    (("f(){ git commit $1", " set -- a", " echo $#"), True),
    (("f(){ git commit $1", " set -- a", " echo '$1'"), True),
    (("f(){ git commit $1", " set -- a", ' echo "$@"'), True),
    (("f(){ git commit $1", " set -- a", " echo ${!1}"), True),
    (("f(){ git commit $1", " set -- '-n'"), True),
    (("f(){ git commit $1", " set -- $2"), True),
    (("f(){ git commit $1", " set -n"), True),
    (("f(){ git commit $1", " shift"), True),
    # S144-Q-457 keeps a loop body's `set` for the first pass, but not
    # past a branch word (its own test file pins the rest).
    (("f(){ for i in 1", " do case $i in 2) git commit $1", " esac",
      " set -- a", " done"), True),
    (("f(){ for i in 1", " do set -e", " git commit $1", " done"), False),
    (("f(){ git commit $1", " echo set"), True),
])
def test_moves_reads_the_body(statements, moves):
    assert gate._func_moves(statements) is moves
    assert _before(gate._func_moves, statements) is True


def test_with_the_mode_off_every_set_word_still_moves():
    assert _before(gate._func_moves, ("f(){ set -e", " git commit $1")) is True
    assert _before(gate._func_moves, ("f(){ git commit $1",)) is False
