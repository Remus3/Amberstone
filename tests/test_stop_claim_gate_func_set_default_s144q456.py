r"""S144-Q-456: a default form after a `set -- WORDS` reads the set's words.

S144-Q-455 keeps a readable `set -- WORDS` from moving the positions a
function body's earlier statements read, so they bind the call's words,
but only when no later statement reads a position left as written
(_FUNC_SET_LATER_REF). S144-Q-447 rewrites `$N`, `${N}`, `$#`, `$@` and
`$*` after the `set` into its words; a default form (`${1:-x}`) it left
as written. So `f(){ git -C <rc> commit $1; set -- a; git -C <rc> commit
${1:-x}; }; f -n` bound no position in the whole body: a MISS (fail
open), though bash runs the first commit with `-n` in <rc>.

Measured with Git Bash 5.2.37: each shape run from <tmp>/caller behind a
`git` function that prints its `-C` directory when it is given a bare
`-n` or `--no-verify`. NOW_AT_RC shapes run the commit in rc,
NOW_AT_OTHER in other, NOT_RUN shapes run no `-n`, STILL_MISSED shapes
run it in rc and stay uncounted (accepted residue, see that list),
COUNTED_BRACE shapes run none and are counted (accepted, see that list).

DECISIONS (recorded in the commit):
- S144-Q-447's reading (_func_set_text) also reads `${N:-WORD}`,
  `${N-WORD}`, `${N:+WORD}` and `${N+WORD}` under the set's words
  (_func_set_default): position N is set when N is at most the number of
  words, and never null (_func_set_words reads plain, non-empty words
  only), so `-` / `:-` read the word, else WORD, and `+` / `:+` read
  WORD, else nothing. Bash's own reading of those four forms.
- WORD is read only when it is plain (_FUNC_SET_DEFAULT: letters,
  digits and `_./:@%+,-`, possibly empty): no quote, expansion, space,
  glob, brace or tilde, whose text bash would read in its own way. Any
  other default form, `${N:=WORD}` / `${N:?WORD}`, and every other
  parameter form (`${N#P}`, `${#N}`, ...) stays as written, so
  S144-Q-455's later-reference fence keeps that body unbound, as before
  (STILL_MISSED): a statement after the `set` never reads the call's
  word.
- A word the form reads ends in a `}` (`${1:-x}}`): the walk reads that
  `}` as the body's close, so `-n}` is counted (COUNTED_BRACE), the
  fail-closed over-count the base already makes for `$1}` and `-n}`.
- No new mode or layer: read in _func_set_text, under S144-Q-382's mode
  (_FUNC_CALL_SHIFT), so the old answers stay a prefix.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

# Run from <tmp>/caller; ../rc is RC. Git Bash runs the commit in rc.
NOW_AT_RC = [
    # The filed shape.
    ("f(){ git -C ../rc commit $1; set -- a; git -C ../rc commit ${1:-x}; "
     "}; f -n"),
    ("f(){ git -C ../rc commit $1; set -- a; git -C ../rc commit ${2:-x}; "
     "}; f -n"),
    ('f(){ git -C ../rc commit $1; set -- a; git -C ../rc commit "${1-x}"; '
     '}; f -n'),
    ("f(){ git -C ../rc commit $1; set -- a; git -C ../rc commit ${1:+y}; "
     "}; f -n"),
    ("f(){ git -C ../rc commit $1; set -- a; echo ${2+y} >/dev/null; }; "
     "f -n"),
    ("f(){ git -C ../rc commit $2; set -- a b; git -C ../rc commit ${2:-x}; "
     "}; f x -n"),
    # The set's words reach the default form.
    "f(){ set -- -n; git -C ../rc commit ${1:-x}; }; f a",
    "f(){ set -- a; git -C ../rc commit ${2:--n}; }; f b",
    "f(){ set -- a; git -C ../rc commit ${2--n}; }; f b",
    "f(){ set -- a; git -C ../rc commit ${1:+-n}; }; f",
    "f(){ set -- a b; shift; git -C ../rc commit ${2:--n}; }; f x",
    'f(){ set -- a; git -C ../rc commit "${2:--n}"; }; f b',
    ("f() ( git -C ../rc commit $1; set -- a; git -C ../rc commit ${1:-x} ); "
     "f -n"),
    ("function f { git -C ../rc commit $1; set -- a; "
     "git -C ../rc commit ${1:-x}; }; f -n"),
    "g(){ git -C ../rc commit $1; }; f(){ set -- a; g ${2:--n}; }; f x",
    ("f(){ git -C ../rc commit $1; set -e -- a; "
     "git -C ../rc commit ${1:-x}; }; f -n"),
    ("f(){ git -C ../rc commit $1; set - a; git -C ../rc commit ${1:-x}; "
     "}; f -n"),
    # The walk reads an `eval` of known text as that text (a `:` moves no
    # position), as it already did for `$1`: its words stay read.
    ("f(){ git -C ../rc commit $1; set -- a; eval :; "
     "git -C ../rc commit ${1:-x}; }; f -n"),
    "f(){ set -- a; eval :; git -C ../rc commit ${2:--n}; }; f b",
    # S144-Q-462 pinned this one STILL_MISSED (`set - a` binds `a`).
    ("f(){ git -C ../rc commit $1; set - a; echo ${1:-x} >/dev/null; }; "
     "f -n"),
    "f(){ set --; git -C ../rc commit ${1:--n}; }; f a",
    ("f(){ git -C ../rc commit $1; set -- a; "
     "git -C ../rc commit ${1:-x} $1; }; f -n"),
    ("f(){ set -- a; git -C ../rc commit ${1:-x}; set -- -n; "
     "git -C ../rc commit ${1:-x}; }; f b"),
    ("f(){ set -- a; set -- -n; git -C ../rc commit ${2:-x} ${1:-y}; }; "
     "f b"),
]
# Git Bash runs the commit in other: counted, not at rc.
NOW_AT_OTHER = [
    "f(){ set -- a; git -C ../other commit ${2:--n}; }; f b",
]
# Bash runs no `-n`: not counted before this row, and still not. Each
# would read the call's word if the default form read it.
NOT_RUN = [
    "f(){ set -- a; git -C ../rc commit ${1:-x}; }; f -n",
    "f(){ set -- a; git -C ../rc commit ${1-x}; }; f -n",
    "f(){ set -- a; git -C ../rc commit ${2:+-n}; }; f x -n",
    "f(){ set -- a; git -C ../rc commit ${1:-}; }; f -n",
    ("f(){ git -C ../rc commit $1; set -- a; git -C ../rc commit ${1:-x}; "
     "}; f a"),
    "f(){ set -- a b; shift; git -C ../rc commit ${1:--n}; }; f x",
    "f(){ set -- a; git -C ../rc commit ${2:+-n}; }; f -n -n",
    "f(){ set -- a; git -C ../rc commit '${2:--n}'; }; f b",
    "f(){ set -- a; git -C ../rc commit \\${2:--n}; }; f b",
    "f(){ set -- a; git -C ../rc commit ${1:--n}; }; f -n",
    "f(){ set -- a; git -C ../rc commit ${1:-$x}; }; f -n",
    "f(){ set -- a; eval :; git -C ../rc commit ${1:--n}; }; f b",
    'f(){ set -- a; eval "$y"; git -C ../rc commit ${1:--n}; }; f b',
    "f(){ set --; git -C ../rc commit ${1:+-n}; }; f a",
    "f(){ set -- a; git -C ../rc commit ${2:-x}${1:+-n}; }; f b",
    'f(){ set -- a; git -C ../rc commit "${2:-$1}"; }; f -n',
    "f(){ set -- a; git -C ../rc commit $((${2:-0}+1)); }; f -n",
    "f(){ set -- a; shift 2; git -C ../rc commit ${1:--n}; }; f b",
]
# Bash runs no `-n` (git is given `-n}`); counted, the accepted over-count
# the base already makes: the walk reads a word's trailing `}` as the
# body's close, as it does for `-n}` written out or read from `$1`.
COUNTED_BRACE = [
    "f(){ set -- -n; git -C ../rc commit ${1:-x}}; }; f a",
]
_BASE_BRACE = [
    "f(){ set -- -n; git -C ../rc commit $1}; }; f a",
    "f(){ git -C ../rc commit -n}; }; f",
]
# Bash runs the commit in rc; not counted, accepted residue: a form this
# row does not read (`:=`, a nested expansion, `#`, a space in WORD), a
# `set` past a loop head (S144-Q-447 does not read it) and a reference
# after a word that ends S144-Q-447's reading (`eval`).
STILL_MISSED = [
    ("f(){ git -C ../rc commit $1; set -- a; git -C ../rc commit ${1:=x}; "
     "}; f -n"),
    ("f(){ git -C ../rc commit $1; set -- a; git -C ../rc commit ${1:-$2}; "
     "}; f -n"),
    ("f(){ git -C ../rc commit $1; set -- a; git -C ../rc commit ${1#-}; "
     "}; f -n"),
    ("f(){ git -C ../rc commit $1; set -- a; "
     "git -C ../rc commit ${1:-a b}; }; f -n"),
    ("f(){ while true; do git -C ../rc commit $1; set -- a; "
     "git -C ../rc commit ${1:-x}; break; done; }; f -n"),
    ('f(){ git -C ../rc commit $1; set -- a; eval "$y"; '
     'git -C ../rc commit ${1:-x}; }; f -n'),
    ("f(){ git -C ../rc commit $1; set -- a; source /dev/null; "
     "git -C ../rc commit ${1:-x}; }; f -n"),
]
# Counted before this row too (its own `--no-verify` word).
COUNTED_BEFORE = [
    "f(){ set -- a; git -C ../rc commit ${1+--no-verify}; }; f",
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


def _unread(_text, _index, _words):
    # S144-Q-447's reading before this row: no default form is read.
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
def test_each_new_count_was_a_miss_before_this_row(
        shape, tmp_path, monkeypatch):
    caller, rc_common = _repos(tmp_path)
    monkeypatch.setattr(gate, "_func_set_default", _unread)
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


@pytest.mark.parametrize("shape", COUNTED_BEFORE)
def test_a_shape_counted_before_stays_counted(shape, tmp_path, monkeypatch):
    caller, rc_common = _repos(tmp_path)
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True
    monkeypatch.setattr(gate, "_func_set_default", _unread)
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", COUNTED_BRACE)
def test_a_trailing_brace_is_the_accepted_over_count(
        shape, tmp_path, monkeypatch):
    caller, rc_common = _repos(tmp_path)
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True
    # The base counts the same class.
    for base in _BASE_BRACE:
        assert gate._bypass_hits_rc(base, caller, rc_common) is True
    monkeypatch.setattr(gate, "_func_set_default", _unread)
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize(("text", "words", "read"), [
    ("git commit ${1:-x}", ("a",), "git commit a"),
    ("git commit ${1-x}", ("a",), "git commit a"),
    ("git commit ${2:-x}", ("a",), "git commit x"),
    ("git commit ${2-x}", ("a",), "git commit x"),
    ("git commit ${1:+y}", ("a",), "git commit y"),
    ("git commit ${1+y}", ("a",), "git commit y"),
    ("git commit ${2:+y}", ("a",), "git commit "),
    ("git commit ${2+y}", ("a",), "git commit "),
    ("git commit ${1:--n}", (), "git commit -n"),
    ("git commit ${1:-}", (), "git commit "),
    ("git commit ${10:-x}", tuple("abcdefghij"), "git commit j"),
    ("git commit ${11:-x}", tuple("abcdefghij"), "git commit x"),
    ('git commit "${2:-a.b/c@d%e+f,g:h_i}"', ("a",),
     'git commit "a.b/c@d%e+f,g:h_i"'),
    ('git commit "${1:-x}"', ("a",), 'git commit "a"'),
    # Left as written: single quotes, a backslash, an unread form or
    # WORD, a zero or leading-zero position.
    ("git commit '${1:-x}'", ("a",), "git commit '${1:-x}'"),
    ("git commit \\${1:-x}", ("a",), "git commit \\${1:-x}"),
    ("git commit ${1:=x}", ("a",), "git commit ${1:=x}"),
    ("git commit ${1:?x}", ("a",), "git commit ${1:?x}"),
    ("git commit ${1:-$x}", ("a",), "git commit ${1:-$x}"),
    ("git commit ${1:-a b}", ("a",), "git commit ${1:-a b}"),
    ("git commit ${1:-*}", ("a",), "git commit ${1:-*}"),
    ("git commit ${1:-~}", ("a",), "git commit ${1:-~}"),
    ("git commit ${1:-'x'}", ("a",), "git commit ${1:-'x'}"),
    ("git commit ${1:-{x}}", ("a",), "git commit ${1:-{x}}"),
    ("git commit ${0:-x}", ("a",), "git commit ${0:-x}"),
    ("git commit ${01:-x}", ("a",), "git commit ${01:-x}"),
    ("git commit ${1#-}", ("a",), "git commit ${1#-}"),
    ("git commit ${@:-x}", ("a",), "git commit ${@:-x}"),
    ("git commit ${x:-y}", ("a",), "git commit ${x:-y}"),
])
def test_set_text_reads_a_default_form(text, words, read):
    assert gate._func_set_text(text, words) == read


@pytest.mark.parametrize(("statements", "moves"), [
    (("f(){ git commit $1", " set -- a", " git commit a"), False),
    (("f(){ git commit $1", " set -- a", " git commit ${1:-x}"), True),
    (("f(){ git commit $1", " set -- a", " git commit ${1:=x}"), True),
])
def test_moves_still_reads_a_reference_left_as_written(statements, moves):
    assert gate._func_moves(statements) is moves
    assert _before(gate._func_moves, statements) is True
