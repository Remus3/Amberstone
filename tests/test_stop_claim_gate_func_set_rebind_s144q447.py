r"""S144-Q-447: a body's `set -- WORDS` rebinds the positions it reads later.

S144-Q-361 binds no position in a function body holding a `shift` or
`set` word (_func_moves), and S144-Q-382 reads an unconditional `shift`
by moving the body's later position references. A `set -- WORDS` was
read by neither, so `g(){ git -C <rc> commit $1; }; f(){ set -- -n; g
${@}; }; f a` and `f(){ set -- -n; git -C <rc> commit $1; }; f a` were
MISSES (fail open): bash runs each commit with `-n` in <rc>.

Measured with Git Bash 5.2.37: each shape run from <tmp>/caller behind a
`git` function that prints its `-C` directory when it is given a bare
`-n` or `--no-verify`. NOW_AT_RC shapes run the commit in rc, NOW_AT_OTHER
in other, NOT_RUN shapes run no `-n`, STILL_MISSED shapes run it in rc
and stay uncounted (accepted residue, see that list).

DECISIONS (recorded in the commit):
- Read where S144-Q-382 reads a `shift` (_func_shift_entry, under
  _FUNC_CALL_SHIFT, whose False is still the reading before S144-Q-382
  exactly): an unchained `set -- WORDS`, the innermost frame the function
  body itself, every earlier statement of the body flat. No new mode or
  layer; the shift hint (_FUNC_SHIFT_HINT) now also names a `set` word,
  so the OUTERMOST shift layer ORs the reading in and the old answers
  stay a prefix.
- Only KNOWN words: each a plain word (_FUNC_SET_PLAIN: no quote,
  expansion, glob, brace, `=`, `#` or `~`) and no reserved word. Any
  other `set` binds none, as before (`set -n`, `set -- '-n'`, `set --
  $1`).
- The later statements of that body read the words themselves
  (_func_set_text): `$N` / `${N}`, `$#` / `${#}`, and `$@` / `$*` /
  `${@}` / `${*}` / `${@:N}` / `${@:N:L}` (`*` too), quote-aware (a
  double-quoted `$@` passes each word as its own word, a double-quoted
  `$*` one word). A double-quoted `$@` with no word, a statement holding
  a command substitution, a `$'...'`, a here-document or a process
  substitution, and every other form (`${1:-x}`, `${#1}`) are left as
  written. (S144-Q-456 later reads `${N:-W}`, `${N-W}`, `${N:+W}` and
  `${N+W}` of a plain W: see its own test file.)
- The `set` word stays in the body, so S144-Q-361 still binds no
  position there: what is not rewritten reads exactly as before.
- A later `shift` the reading reads drops words (none when it asks for
  more than there are, as bash's `shift` then fails); a later statement
  that may move the positions in any other way (a `set`, `shift`,
  `eval`, `source` or `.` word anywhere in it) ends the reading until
  the next readable `set --`.
- A `set` before `&&` / `||` always runs (S144-Q-344 reads it as not
  chained), so it is read; one before `|` / `&` runs in a child and is
  not. The right side of `set -- -n || ...` never runs in bash, but the
  walk reads both sides of a `||` as runnable (it counts `true || git -C
  <rc> commit -n` too), so that shape counts: the walk's static reading
  of `||`, pinned in STATIC_OR, not a new false positive class.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

# Run from <tmp>/caller; ../rc is RC. Git Bash runs the commit in rc.
NOW_AT_RC = [
    "g(){ git -C ../rc commit $1; }; f(){ set -- -n; g ${@}; }; f a",
    "g(){ git -C ../rc commit $1; }; f(){ set -- -n; g $@; }; f a",
    'g(){ git -C ../rc commit $1; }; f(){ set -- -n; g "$@"; }; f a',
    "f(){ set -- -n; git -C ../rc commit $1; }; f a",
    'f(){ set -- -n; git -C ../rc commit "$1"; }; f a',
    "f(){ set -- -n; git -C ../rc commit ${1}; }; f a",
    "f(){ set -- a -n; git -C ../rc commit $2; }; f x",
    'f(){ set -- a -n; git -C ../rc commit "$2"; }; f x',
    "f(){ set -- a b -n; git -C ../rc commit ${3}; }; f x",
    "f(){ set -- a -n; shift; git -C ../rc commit $1; }; f x",
    "f(){ set -- a -n; git -C ../rc commit $*; }; f x",
    "f(){ set -- a -n; git -C ../rc commit ${@:2}; }; f x",
    "f(){ set -- a -n; git -C ../rc commit ${*:2}; }; f x",
    'f(){ set -- a -n; git -C ../rc commit "${@:2:1}"; }; f x',
    "f(){ shift; set -- -n; git -C ../rc commit $1; }; f x",
    "f(){ set -- -n; shift 2; git -C ../rc commit $1; }; f a",
    "f(){ set -- -n; shift 0; git -C ../rc commit $1; }; f a",
    "f(){ set -- x; set -- -n; git -C ../rc commit $1; }; f a",
    'f(){ set -- -n; git -C ../rc commit "$@"; }; f a',
    "f(){ set -- commit -n; git -C ../rc $@; }; f a",
    "f(){ set -- -n; if true; then git -C ../rc commit $1; fi; }; f a",
    ("f(){ set -- -n; echo $# >/dev/null; git -C ../rc commit $1; }; "
     "f a"),
    "function f { set -- -n; git -C ../rc commit $1; }; f a",
    "f() ( set -- -n; git -C ../rc commit $1 ); f a",
    "f(){ set -- -n; g(){ git -C ../rc commit $1; }; g $1; }; f a",
    ("f(){ set -- a b c d e f g h i -n; git -C ../rc commit ${10}; }; "
     "f x"),
    # The `set` before a `&&` always runs (S144-Q-344: not chained).
    "f(){ set -- -n && git -C ../rc commit $1; }; f a",
]
# Bash runs no `-n` (the right side of a `||` after a `set --` never
# runs), but the walk reads both sides of a `||` as runnable, as it reads
# `true || git -C <rc> commit -n` (counted, also not run by bash): the
# same static reading, not a new one.
STATIC_OR = [
    "f(){ set -- -n || git -C ../rc commit $1; }; f a",
]
STATIC_OR_REFERENCE = "true || git -C ../rc commit -n"
# Git Bash runs the commit in other: counted, not at rc.
NOW_AT_OTHER = [
    "f(){ set -- -n; git -C ../other commit $1; }; f a",
    "g(){ git -C ../other commit $1; }; f(){ set -- -n; g $@; }; f a",
]
# Bash runs no `-n`: not counted before this row, and still not.
NOT_RUN = [
    "f(){ set -- -n a; shift; git -C ../rc commit $1; }; f x",
    "f(){ set -- a; git -C ../rc commit $1; }; f -n",
    'f(){ set -- a -n; git -C ../rc commit "$*"; }; f x',
    'f(){ set -- -n x; git -C ../rc commit "$*"; }; f a',
    "f(){ set -n; git -C ../rc commit $1; }; f a",
    "f(){ set -- -n; set -- a; git -C ../rc commit $1; }; f a",
    "f(){ set -- a; git -C ../rc commit ${1:--n}; }; f -n",
    "f(){ set -- a; git -C ../rc commit $2; }; f x -n",
    "f(){ set -- -n; g(){ git -C ../rc commit $1; }; g x; }; f a",
    "f(){ set -- -n; git -C ../rc commit '$1'; }; f a",
    "f(){ set -- -n; git -C ../rc commit \\$1; }; f a",
    "f(){ set -- -n; eval 'set -- a'; git -C ../rc commit $1; }; f a",
    "f(){ set -- -n; builtin set -- a; git -C ../rc commit $1; }; f a",
    "f(){ set -- -n; true && set -- a; git -C ../rc commit $1; }; f a",
    "f(){ set -- -n; shift; git -C ../rc commit $1; }; f a",
    "f(){ set -- -n; git -C ../rc commit $$1; }; f a",
    'f(){ set -- -n; git -C ../rc commit "${@:2}"; }; f a',
    "f(){ set -- a -n; git -C ../rc commit ${@:2:0}; }; f x",
    ("f(){ set -- -n; git -C ../rc commit ${10}; }; "
     "f a b c d e f g h i -n"),
]
# Counted at rc before this row and still (bash runs each in rc).
UNCHANGED_AT_RC = [
    "f(){ set -- -n; git -C ../rc commit -n; }; f a",
    "f(){ set -e; git -C ../rc commit -n; }; f",
]
# Bash runs the commit in rc; not counted, accepted residue: a `set`
# this row does not read binds none (a quoted or
# expanded word, a chained or conditional `set`, a `set` in a subshell or
# a substitution ends the reading), and `${1:-x}` is no form it rewrites.
STILL_MISSED = [
    "f(){ set -- '-n'; git -C ../rc commit $1; }; f a",
    "f(){ set -- -n; set -- $1; git -C ../rc commit $1; }; f a",
    "f(){ true && set -- -n; git -C ../rc commit $1; }; f a",
    "f(){ set -- -n; (set -- a); git -C ../rc commit $1; }; f a",
    ("f(){ set -- -n; if false; then set -- a; fi; "
     "git -C ../rc commit $1; }; f a"),
    ("f(){ set -- -n; echo $(set -- a) >/dev/null; "
     "git -C ../rc commit $1; }; f a"),
    # S144-Q-456 counts `f(){ set -- -n; git -C ../rc commit ${1:-x}; };
    # f a`, once listed here: its own test file pins it.
]


# Was STILL_MISSED here: S144-Q-455 binds the call's words in the
# statement before a readable `set` no later statement reads around
# (Git Bash 5.2.37 runs the commit in rc).
COUNTED_SINCE_S144Q455 = [
    "f(){ git -C ../rc commit $1; set -- a; }; f -n",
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
    # S144-Q-382's mode off: the reading before S144-Q-382 exactly, and
    # no `set` is read with it.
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


@pytest.mark.parametrize("shape", STATIC_OR)
def test_a_static_or_reads_as_the_walk_reads_one(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(STATIC_OR_REFERENCE) is True
    assert _before(gate._has_bypass, shape) is False
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["rc"]


@pytest.mark.parametrize("shape", [
    "f(){ set -- -n | git -C ../rc commit $1; }; f a",
    "f(){ set -- -n & git -C ../rc commit $1; }; f a",
])
def test_a_set_in_a_child_is_not_read(shape, tmp_path):
    # Bash runs no `-n`: a `set` before a `|` or `&` runs in a child.
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is False
    assert gate._bypass_targets(shape, caller) == []


@pytest.mark.parametrize("shape", STILL_MISSED)
def test_still_missed(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is False
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", COUNTED_SINCE_S144Q455)
def test_counted_since_s144q455(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _before(gate._has_bypass, shape) is False
    assert gate._has_bypass(shape) is True
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


def test_the_hint_names_a_set_word():
    shape = "f(){ set -- -n; git -C ../rc commit $1; }; f a"
    assert gate._func_shift_hint(shape) is True
    assert gate._func_shift_hint("f(){ setx; git commit $1; }; f a") is False
    assert gate._func_shift_hint("set -- -n; git commit -n") is False


@pytest.mark.parametrize(("text", "words"), [
    ("set -- -n", ("-n",)),
    ("set -- a -n", ("a", "-n")),
    ("set --", ()),
    ("set -- \t a  b ", ("a", "b")),
    ("set -- --no-verify x/y.z:1@%+,", ("--no-verify", "x/y.z:1@%+,")),
])
def test_a_set_of_known_words_is_read(text, words):
    assert gate._func_set_words(text) == words


# S144-Q-462 reads `set -e -- a` and `set a b` (each binds its words in
# Git Bash 5.2.37): pinned in tests/test_stop_claim_gate_func_set_ended_
# s144q462.py, no longer here.
@pytest.mark.parametrize("text", [
    "set -n", "set -- '-n'", 'set -- "-n"',
    "set -- $1", "set -- ${x}", "set -- a*", "set -- a?", "set -- [a]",
    "set -- {a,b}", "set -- a=b", "set -- #a", "set -- ~", "set -- if",
    "set -- a\\b", "set -- `x`", "set -- a;b", "builtin set -- a",
    "set --a", "sets -- a", "set -- a\nb",
])
def test_any_other_set_is_not_read(text):
    assert gate._func_set_words(text) is None


@pytest.mark.parametrize(("text", "words", "expected"), [
    ("g $1", ("-n",), "g -n"),
    ("g ${1}", ("-n",), "g -n"),
    ('g "$1"', ("-n",), 'g "-n"'),
    ("g $2", ("-n",), "g "),
    ('g "$2"', ("-n",), 'g ""'),
    ("g $1x $10", ("a",), "g ax a0"),
    ("g ${10}", tuple("abcdefghij"), "g j"),
    ("g $@", ("a", "-n"), "g a -n"),
    ("g ${@}", ("a", "-n"), "g a -n"),
    ('g "$@"', ("a", "-n"), 'g "a" "-n"'),
    ('g "x$@y"', ("a", "-n"), 'g "xa" "-ny"'),
    ("g $*", ("a", "-n"), "g a -n"),
    ('g "$*"', ("a", "-n"), 'g "a -n"'),
    ('g "${*}"', ("a", "-n"), 'g "a -n"'),
    ("g ${@:2}", ("a", "-n"), "g -n"),
    ("g ${*:2}", ("a", "-n"), "g -n"),
    ("g ${@:2:1}", ("a", "-n", "b"), "g -n"),
    ("g ${@:3}", ("a", "-n"), "g "),
    ("g $# ${#}", ("a", "-n"), "g 2 2"),
    ("g $@", (), "g "),
    ('g "$*"', (), 'g ""'),
    ("g '$1' \\$1 $$1", ("-n",), "g '$1' \\$1 $$1"),
    ('g "a\\"$1"', ("-n",), 'g "a\\"-n"'),
    ('g "\'$1\'"', ("-n",), 'g "\'-n\'"'),
    # S144-Q-456 reads `${1:-x}` (_func_set_default).
    ("g ${1:-x} ${#1} ${@:0} ${@:-x} $0", ("-n",),
     "g -n ${#1} ${@:0} ${@:-x} $0"),
    ('g "$@"', (), 'g "$@"'),
    ('g "${@:3}"', ("a", "-n"), 'g "${@:3}"'),
    ("g $(echo $1) $1", ("-n",), "g $(echo $1) $1"),
    ("g `echo` $1", ("-n",), "g `echo` $1"),
    ("g $'x' $1", ("-n",), "g $'x' $1"),
    ("g <<EOF $1", ("-n",), "g <<EOF $1"),
    ("g <(x) $1", ("-n",), "g <(x) $1"),
])
def test_the_later_text_reads_the_words(text, words, expected):
    assert gate._func_set_text(text, words) == expected


@pytest.mark.parametrize("statement", [
    "set -- a", "shift", "eval x", "source x", ". x", "builtin set -- a",
    "echo $(set -- a)", "(set -- a)", "x && shift",
])
def test_a_statement_that_may_move_the_positions_ends_the_reading(statement):
    assert gate._func_set_lost(statement) is True


@pytest.mark.parametrize("statement", [
    "git -C ../rc commit $1", "settle x", "x.y", "cd ../a", "reset x",
    "my-set x", "set-up x",
])
def test_a_statement_that_does_not_move_them_keeps_it(statement):
    assert gate._func_set_lost(statement) is False
