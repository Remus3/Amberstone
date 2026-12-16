r"""S144-Q-457: a `set -- WORDS` in a loop binds the call's first pass.

S144-Q-455 keeps no `set -- WORDS` in a function body holding a loop word
(`while`, `until`, `for`, `select`, `do`): a statement before the `set`
runs again after it there. So `f(){ while true; do git -C <rc> commit
$1; set -- a; break; done; }; f -n` was a MISS (fail open): bash runs
that commit with `-n` in <rc> on the loop's first pass.

Measured with Git Bash 5.2.37: each shape run from <tmp>/caller behind a
`git` function that prints its `-C` directory when it is given a bare
`-n` or `--no-verify`. NOW_AT_RC shapes run the commit in rc,
NOW_AT_OTHER in other, NOT_RUN shapes run no `-n`, STILL_MISSED shapes
run it in rc and stay uncounted, COUNTED_NOT_RUN shapes run none and are
counted (accepted, see that list).

DECISIONS (recorded in the commit):
- Read the first pass only: such a `set` is kept (_func_set_first_pass)
  when the statements before it hold at most one loop head word
  (`while`, `until`, `for`, `select`: _FUNC_SET_LOOP_HEAD) and no branch
  word (`if`, `then`, `elif`, `else`, `case`, `esac`: _FUNC_SET_BRANCH),
  read with quotes masked. The statements before it then run on the
  first pass with the call's words, as in a body with no loop. Later
  passes read the `set`'s words and are not read (STILL_MISSED).
- A branch or a second loop before the `set` keeps it a move: bash may
  skip a statement on the first pass that a later pass runs with the
  `set`'s words (S144-Q-455's measured `for` / `case` NOT_RUN shape,
  and its `if` / `while` / `until` siblings). Failing open there is the
  answer before this row.
- An `&&` / `||` chain is not in a body's statements (the walk splits
  it out), so a chained statement before the `set` reads as run on the
  first pass: the accepted over-count of COUNTED_NOT_RUN, the class the
  gate already counts for any condition it does not evaluate (`f(){
  false && git -C <rc> commit $1; }; f -n`). Counting is the fail-closed
  side.
- So is a loop condition or a `break` / `continue` the gate does not
  evaluate: a loop bash runs no pass of (`while false`, `while read x` at
  the end of its input, `for i in`, `select` with no input) or a
  statement after an unconditional `break` / `continue` reads as run on
  the first pass (COUNTED_NOT_RUN), as the base already counts the same
  body without the `set`.
- S144-Q-455's later-reference fence (_FUNC_SET_LATER_REF) is unchanged:
  a reference after the `set` keeps it a move. S144-Q-447 does not read
  a `set` past a loop head, so a reference after it stays as written.
- No new mode or layer: read in _func_set_kept under S144-Q-382's mode
  (_FUNC_CALL_SHIFT), so the old answers stay a prefix.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

# Run from <tmp>/caller; ../rc is RC. Git Bash runs the commit in rc.
NOW_AT_RC = [
    "f(){ while true; do git -C ../rc commit $1; set -- a; break; done; }; f -n",
    "f(){ for i in 1 2; do git -C ../rc commit $1; set -- a; done; }; f -n",
    "f(){ for i in 1; do git -C ../rc commit $1; set -- a; done; }; f -n",
    ("f(){ until false; do git -C ../rc commit $1; set -- a; break; done; "
     "}; f -n"),
    "f(){ git -C ../rc commit $1; for i in 1; do set -- a; done; }; f -n",
    "f(){ for i in 1; do git -C ../rc commit $1; done; set -- a; }; f -n",
    ("f(){ git -C ../rc commit $1; set -- a; "
     "for i in 1; do echo x >/dev/null; done; }; f -n"),
    ("f(){ while true; do git -C ../rc commit $2; set -- a b; break; done; "
     "}; f x -n"),
    "f(){ while git -C ../rc commit $1; do set -- a; break; done; }; f -n",
    'f(){ for i in 1 2; do git -C ../rc commit "$@"; set --; done; }; f -n',
    "f() ( while true; do git -C ../rc commit $1; set -- a; break; done ); f -n",
    ("function f { while true; do git -C ../rc commit $1; set -- a; break; "
     "done; }; f -n"),
    ("f(){ while true; do git -C ../rc commit $1; set -e -- a; break; done; "
     "}; f -n"),
    ("f(){ for i in 1 2; do git -C ../rc commit $1; true && set -- a; done; "
     "}; f -n"),
    # S144-Q-462 pinned this one STILL_MISSED (`set - a` binds `a`).
    ("f(){ git -C ../rc commit $1; for x in 1; do :; done; set - a; }; "
     "f -n"),
    # A branch AFTER the `set` does not touch the first pass.
    ("f(){ for i in 1 2; do git -C ../rc commit $1; set -- a; "
     "if true; then break; fi; done; }; f -n"),
]
# Git Bash runs the commit in other: counted, not at rc.
NOW_AT_OTHER = [
    ("f(){ while true; do git -C ../other commit $1; set -- a; break; done; "
     "}; f -n"),
]
# Bash runs no `-n`: not counted before this row, and still not.
NOT_RUN = [
    # S144-Q-455's measured shape: the first pass runs no commit, the
    # second reads `a`.
    ("f(){ for i in 1 2; do case $i in 2) git -C ../rc commit $1;; esac; "
     "set -- a; done; }; f -n"),
    ("f(){ for i in 1 2; do if [ $i = 2 ]; then git -C ../rc commit $1; fi; "
     "set -- a; done; }; f -n"),
    ("f(){ for i in 1 2; do if [ $i = 1 ]; then :; "
     "else git -C ../rc commit $1; fi; set -- a; done; }; f -n"),
    ("f(){ for i in 1 2; do if [ $i = 1 ]; then :; elif true; "
     "then git -C ../rc commit $1; fi; set -- a; done; }; f -n"),
    ("f(){ for i in 1 2; do while [ $i = 2 ]; do git -C ../rc commit $1; "
     "break; done; set -- a; done; }; f -n"),
    ("f(){ for i in 1 2; do until [ $i = 1 ]; do git -C ../rc commit $1; "
     "break; done; set -- a; done; }; f -n"),
    ("f(){ for i in 1 2; do for j in $i; do [ $j = 2 ] || break; "
     "git -C ../rc commit $1; done; set -- a; done; }; f -n"),
    "f(){ for i in 1 2; do set -- a; git -C ../rc commit $1; done; }; f -n",
    "f(){ set -- a; for i in 1; do git -C ../rc commit $1; done; }; f -n",
    "f(){ while true; do git -C ../rc commit $1; set -- a; break; done; }; f a",
]
# Bash runs the commit in rc; not counted, accepted residue: a later
# pass reading the `set`'s words, a reference after the `set` (S144-Q-447
# does not read a `set` past a loop head), and a branch or a second loop
# before the `set`.
STILL_MISSED = [
    "f(){ for i in 1 2; do git -C ../rc commit $1; set -- -n; done; }; f a",
    ('f(){ x=; while true; do [ -n "$x" ] && git -C ../rc commit $1; '
     '[ -n "$x" ] && break; x=1; set -- -n; done; }; f a'),
    ("f(){ for i in 1 2; do git -C ../rc commit $1; set -- a; "
     "echo $1 >/dev/null; done; }; f -n"),
    ('f(){ while true; do git -C ../rc commit $1; set -- a; '
     '[ -n "$1" ] && break; done; }; f -n'),
    ("f(){ for i in 1 2; do git -C ../rc commit $1; set -- a; done; "
     "git -C ../rc commit $1; }; f -n"),
    ("f(){ while true; do git -C ../rc commit $1; set -- a; "
     "git -C ../rc commit $1; break; done; }; f -n"),
    ("f(){ for i in 1 2; do case $i in 1) git -C ../rc commit $1;; esac; "
     "set -- a; done; }; f -n"),
    ("f(){ for i in 1; do echo x >/dev/null; done; while true; do "
     "git -C ../rc commit $1; set -- a; break; done; }; f -n"),
    ("f(){ if true; then git -C ../rc commit $1; fi; "
     "for i in 1; do set -- a; done; }; f -n"),
]
# Bash runs no `-n`; counted (accepted, fail closed), each beside a
# shape bash also runs no `-n` for that the base already counts.
_BASE_COUNTED = "f(){ false && git -C ../rc commit $1; }; f -n"
# A chained statement skipped on the first pass and run with `a` on the
# second.
COUNTED_CHAINED = [
    ("f(){ for i in 1 2; do [ $i = 2 ] && git -C ../rc commit $1; "
     "set -- a; done; }; f -n"),
    ("f(){ for i in 1 2; do [ $i = 1 ] || git -C ../rc commit $1; "
     "set -- a; done; }; f -n"),
]
# A loop bash runs no pass of, or a statement after an unconditional
# `break` / `continue`: the same body without `set -- a; ` is counted by
# the base (_without_set) and runs no `-n` in bash either.
COUNTED_UNRUN_LOOP = [
    ("f(){ for i in 1 2; do break; git -C ../rc commit $1; set -- a; done; "
     "}; f -n"),
    ("f(){ for i in 1 2; do continue; git -C ../rc commit $1; set -- a; "
     "done; }; f -n"),
    ("f(){ while read x; do git -C ../rc commit $1; set -- a; done "
     "</dev/null; }; f -n"),
    "f(){ while false; do git -C ../rc commit $1; set -- a; done; }; f -n",
    "f(){ for i in; do git -C ../rc commit $1; set -- a; done; }; f -n",
    ("f(){ select i in a b; do git -C ../rc commit $1; set -- a; break; "
     "done </dev/null; }; f -n"),
]
COUNTED_NOT_RUN = COUNTED_CHAINED + COUNTED_UNRUN_LOOP


def _without_set(shape):
    assert shape.count("set -- a; ") == 1
    return shape.replace("set -- a; ", "")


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
    # S144-Q-382's mode off: no `set` is kept.
    return _with(gate._FUNC_CALL_SHIFT, False, func, *args, **kwargs)


def _q455(statements, _index):
    # S144-Q-455's fence, before this row: no loop word anywhere.
    return not any(gate._FUNC_SET_LOOP.search(gate._QUOTED.sub("''", s))
                   for s in statements)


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
def test_each_new_count_was_a_miss_under_the_q455_fence(
        shape, tmp_path, monkeypatch):
    caller, rc_common = _repos(tmp_path)
    monkeypatch.setattr(gate, "_func_set_first_pass", _q455)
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


@pytest.mark.parametrize("shape", COUNTED_CHAINED)
def test_a_chained_statement_is_the_accepted_over_count(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True
    # The base already counts the same class.
    assert gate._bypass_hits_rc(_BASE_COUNTED, caller, rc_common) is True


@pytest.mark.parametrize("shape", COUNTED_UNRUN_LOOP)
def test_an_unrun_loop_pass_is_the_accepted_over_count(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True
    # The base counts the same body without the `set`.
    assert gate._bypass_hits_rc(_without_set(shape), caller,
                                rc_common) is True
    assert _before(gate._bypass_hits_rc, _without_set(shape), caller,
                   rc_common) is True


@pytest.mark.parametrize("shape", COUNTED_NOT_RUN)
def test_each_over_count_was_not_counted_under_the_q455_fence(
        shape, tmp_path, monkeypatch):
    caller, rc_common = _repos(tmp_path)
    monkeypatch.setattr(gate, "_func_set_first_pass", _q455)
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize(("statements", "index", "kept"), [
    (("f(){ git commit $1", " set -- a"), 1, True),
    (("f(){ while true", " do git commit $1", " set -- a", " break",
      " done"), 2, True),
    (("f(){ for i in 1", " do git commit $1", " set -- a", " done"), 2,
     True),
    (("f(){ set -- a", " for i in 1", " do echo", " done"), 0, True),
    (("f(){ git commit $1", " set -- a", " if true", " then :", " fi",
      " for i in 1", " do :", " done"), 1, True),
    (("f(){ echo 'for if case'", " while true", " do set -- a",
      " done"), 2, True),
    (("f(){ for i in 1 2", " do case $i in 2) git commit $1", " esac",
      " set -- a", " done"), 3, False),
    (("f(){ for i in 1", " do if true", " then git commit $1", " fi",
      " set -- a", " done"), 4, False),
    (("f(){ for i in 1", " do :", " else git commit $1", " set -- a",
      " done"), 3, False),
    (("f(){ for i in 1", " do while true", " do git commit $1", " done",
      " set -- a", " done"), 4, False),
    (("f(){ for i in 1", " do :", " done", " until false",
      " do set -- a", " done"), 4, False),
    (("f(){ select x in a", " do git commit $1", " set -- a", " done"),
     2, True),
    (("f(){ for i in 1", " do elif", " set -- a", " done"), 2, False),
])
def test_first_pass_reads_the_statements_before_the_set(
        statements, index, kept):
    assert gate._func_set_first_pass(statements, index) is kept


@pytest.mark.parametrize(("statements", "moves"), [
    (("f(){ while true", " do git commit $1", " set -- a", " break",
      " done"), False),
    (("f(){ for i in 1", " do git commit $1", " set -- a", " done"), False),
    (("f(){ for i in 1", " do git commit $1", " set -- a", " echo $1",
      " done"), True),
    (("f(){ for i in 1 2", " do case $i in 2) git commit $1", " esac",
      " set -- a", " done"), True),
    (("f(){ for i in 1", " do git commit $1", " set -- $2", " done"), True),
    (("f(){ for i in 1", " do git commit $1", " shift", " done"), True),
])
def test_moves_reads_a_loop_body(statements, moves):
    assert gate._func_moves(statements) is moves
    assert _before(gate._func_moves, statements) is True
