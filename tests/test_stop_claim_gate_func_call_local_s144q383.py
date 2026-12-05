r"""S144-Q-383: a `local` in a called body's text is read in local scope.

tools/stop_claim_gate.py walks, at a bash function call, the text of the
body it calls with the walk's values at the call (S144-Q-342) and the
call's words bound to the positions (S144-Q-361). That text is walked as
a fresh top-level command, so a `local NAME=VALUE` in it was read as
outside any function (bash refuses `local` there and sets nothing:
S144-Q-331), and `f(){ local C=$1; $C; }; f 'git -C <rc> commit -n'` was
a MISS (fail open), while `f(){ local C; C=$1; $C; }` and `f(){ C=$1;
$C; }` counted. The definition-time walk reads the `local` (S144-Q-331)
but not the word the call passes. Measured with Git Bash 5.2.37 (a stub
`git` function printing its words, run from <tmp>/caller): bash runs the
commit in rc for each NOW_AT_RC shape, and for none of NO_BYPASS.

DECISIONS (recorded in the commit):
- The call-time body text is walked with _LOCAL_SCOPE True, as
  S144-Q-373 walks a substitution body a function body opens: every
  `local` in it sits inside the called function (or one it calls, whose
  text is put in it), so bash reads each.
- The text's own walk keeps its values to itself (as before), so a
  `local` read there never reaches the caller's later statements.
- A `local` that REPLACES a counted value (`C=<git>; f(){ local C=true;
  $C; }; f`, which bash does not run) stays counted: the OR layer keeps
  the answer without the reading (an over-count, fail closed).
- An escaped or quoted `local` (`\local C=$1`) is read as `declare` is
  read (`\declare C=$1` counted before this row): bash splits its value
  and runs no commit, so it is an over-count kept (OVER_COUNTS, fail
  closed; filed as S144-Q-411).
- The placement walk places the new counts; a command the old walk
  already counted but could not place keeps its [None] (the layer's
  prefix rule): `f(){ local d=$1; git -C $d commit -n; }; f <rc>`.

The fix is a mode (_FUNC_CALL_LOCAL): True reads it, False never (the
walk before this row). It moves _has_bypass, so the memo key reads it;
a top-level _has_bypass of a command _func_call_local_hint names is the
walk without it OR the walk with it (_has_bypass_call_local, the
OUTERMOST layer), and _bypass_targets keeps the answer without it as its
prefix (the OUTERMOST layer, _bypass_targets_call_local).
"""
from __future__ import annotations

import functools
from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

_GIT = "'git -C ../rc commit -n'"

# Run from <tmp>/caller; ../rc is RC. Git Bash runs the commit in rc.
NOW_AT_RC = [
    # The filed shape.
    "f(){ local C=$1; $C; }; f " + _GIT,
    # Quoted, with options, two names, a later position.
    "f(){ local C=\"$1\"; $C; }; f " + _GIT,
    "f(){ local -r C=$1; $C; }; f " + _GIT,
    "f(){ local -x C=$1; $C; }; f " + _GIT,
    "f(){ local A=x C=$1; $C; }; f " + _GIT,
    "f(){ local C=$2; $C; }; f x " + _GIT,
    # A later statement builds on it.
    "f(){ local C=$1; C=\"$C -n\"; $C; }; f 'git -C ../rc commit'",
    # A value set after the definition, read at the call.
    "f(){ local C=$D; $C; }; D=" + _GIT + "; f",
    "f(){ local C; local C=$1; $C; }; f " + _GIT,
    # A word passed to a git command.
    "f(){ local F=$1; git -C ../rc commit $F; }; f -n",
    # A subshell body, a nested body, a body over several lines.
    "f() ( local C=$1; $C ); f " + _GIT,
    "f(){ g(){ local C=$1; $C; }; g " + _GIT + "; }; f",
    "f(){\nlocal C=$1\n$C\n}\nf " + _GIT,
    # The caller's own C is not the one the body runs.
    "f(){ local C=$1; $C; }; C=x; f " + _GIT + "; $C",
]
# Bash runs no commit for any of these.
NO_BYPASS = [
    "f(){ local C=$1; }; f " + _GIT + "; $C",
    "f(){ local C=$1; $C; }; f -n",
    "f(){ local C=$1; C=true; $C; }; f " + _GIT,
    "f(){ local C='$1'; $C; }; f " + _GIT,
    "f(){ local C=$2; $C; }; f " + _GIT + " x",
    "local C=" + _GIT + "; $C",
]
# Counted before this row and still: the walk without the reading counts
# them (a `local` that replaces a counted value, an over-count kept).
UNCHANGED_AT_RC = [
    "C=" + _GIT + "; f(){ local C=true; $C; }; f",
    "f(){ local C=" + _GIT + "; $C; }; f",
]
# Over-counts (fail closed): Git Bash runs `git` with no words for each
# (a quoted or escaped builtin name is no declaration, so `$1` is split
# and `C` holds `git`), while the walk reads the declaration as
# `declare` is read: `f(){ \declare C=$1; $C; }` counted before this
# row too. Filed as S144-Q-411.
OVER_COUNTS = [
    "f(){ \\local C=$1; $C; }; f " + _GIT,
    "f(){ 'local' C=$1; $C; }; f " + _GIT,
]
# Counted with a directory the walk cannot place (fail closed), before
# this row and still (the layer keeps the old answer as its prefix).
UNPLACED = [
    "f(){ local d=$1; git -C $d commit -n; }; f ../rc",
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _old(func, *args, **kwargs):
    """FUNC under _FUNC_CALL_LOCAL False: the gate's answer before this
    row (the gate's memo lives for one top-level call, so the mode
    reaches the whole walk)."""
    token = gate._FUNC_CALL_LOCAL.set(False)
    try:
        return func(*args, **kwargs)
    finally:
        gate._FUNC_CALL_LOCAL.reset(token)


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_a_called_local_counts_at_rc(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["rc"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_each_new_count_was_a_miss_before_this_row(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _old(gate._has_bypass, shape) is False
    assert _old(gate._bypass_targets, shape, caller) == []
    assert _old(gate._bypass_hits_rc, shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", NO_BYPASS)
def test_no_bypass(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is False
    assert gate._bypass_targets(shape, caller) == []
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", UNCHANGED_AT_RC)
def test_unchanged_at_rc(shape, tmp_path):
    caller, _ = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert _old(gate._has_bypass, shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["rc"]
    assert _names(_old(gate._bypass_targets, shape, caller)) == ["rc"]


@pytest.mark.parametrize("shape", OVER_COUNTS)
def test_an_escaped_local_is_an_over_count_kept(shape, tmp_path):
    caller, _ = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["rc"]


@pytest.mark.parametrize("shape", UNPLACED)
def test_an_unplaced_directory_stays_fail_closed(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert gate._bypass_targets(shape, caller) == [None]
    assert _old(gate._bypass_targets, shape, caller) == [None]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize(
    "shape", NOW_AT_RC + NO_BYPASS + UNCHANGED_AT_RC + OVER_COUNTS
    + UNPLACED)
def test_the_old_answer_is_a_prefix(shape, tmp_path):
    caller, _ = _repos(tmp_path)
    old = _old(gate._bypass_targets, shape, caller)
    new = gate._bypass_targets(shape, caller)
    assert new[:len(old)] == old
    assert _old(gate._has_bypass, shape) <= gate._has_bypass(shape)


def test_the_hint_names_only_a_function_local_assignment():
    assert gate._func_call_local_hint(NOW_AT_RC[0])
    assert gate._func_call_local_hint("f(){ local -r C=$1; $C; }; f x")
    assert not gate._func_call_local_hint("f(){ C=$1; $C; }; f x")
    assert not gate._func_call_local_hint("f(){ local C; $C; }; f x")
    assert not gate._func_call_local_hint("local C=x; $C")
    assert not gate._func_call_local_hint("f(){ locale C=$1; }; f x")


def test_the_memo_key_reads_the_mode():
    shape = NOW_AT_RC[0]
    assert gate._has_bypass(shape) is True
    assert _old(gate._has_bypass, shape) is False
    assert gate._has_bypass(shape) is True


def test_the_layer_base_is_the_walk_with_the_mode_off():
    for shape in NOW_AT_RC:
        assert gate._memo_scope(
            lambda command: _old(gate._has_bypass_call_local_walk, command,
                                 extra=True, expand=True, late=True),
            shape) is False


def test_the_outer_dispatch_reads_the_new_layer(monkeypatch):
    shape = NOW_AT_RC[0]
    assert gate._has_bypass_outer(shape) is True
    assert _old(gate._has_bypass_outer, shape) is False
    seen = []
    real = gate._has_bypass_call_local

    def spy(command, **kwargs):
        seen.append(command)
        return real(command, **kwargs)

    monkeypatch.setattr(gate, "_has_bypass_call_local", spy)
    assert gate._has_bypass_outer(shape) is True
    assert gate._has_bypass(shape) is True
    assert seen == [shape, shape]


# No measured shape tells the OR layer from the bare walk with the reading
# (each shape that drops a count under it is still counted by another
# reading), so the layer's contract is pinned on the layer itself.
def test_the_layer_walks_without_the_reading_first(monkeypatch):
    seen = []
    real = gate._has_bypass_call_local_walk

    def spy(command, **kwargs):
        seen.append(gate._FUNC_CALL_LOCAL.get())
        return real(command, **kwargs)

    monkeypatch.setattr(gate, "_has_bypass_call_local_walk", spy)

    def layer(command):
        return gate._memo_scope(functools.partial(
            gate._has_bypass_call_local, extra=True, expand=True,
            late=True), command)

    # Not counted without the reading, and hinted: walked again with it.
    assert layer(NO_BYPASS[1]) is False
    assert seen == [False, True]
    # Counted without it: that answer stands.
    seen.clear()
    assert layer(UNCHANGED_AT_RC[0]) is True
    assert seen == [False]
    # Not hinted: the answer without it.
    seen.clear()
    assert layer("f(){ C=$1; $C; }; f -n") is False
    assert seen == [False]


def test_the_targets_layer_needs_the_reading_walk_to_count(monkeypatch):
    """A reading that only drops a count must not add its targets."""
    def inner(command, cwd):
        return ["new"] if gate._FUNC_CALL_LOCAL.get() is True else ["old"]

    monkeypatch.setattr(gate, "_bypass_targets_call_shift", inner)
    shape = NOW_AT_RC[0]
    monkeypatch.setattr(gate, "_has_bypass_call_local_walk",
                        lambda command, **kwargs: False)
    assert gate._bypass_targets_call_local(shape, ".") == ["old"]
    monkeypatch.setattr(gate, "_has_bypass_call_local_walk",
                        lambda command, **kwargs: True)
    assert gate._bypass_targets_call_local(shape, ".") == ["old", "new"]
    assert _old(gate._bypass_targets_call_local, shape, ".") == ["old"]


def test_the_memo_key_reads_the_scope_under_the_mode():
    """With _SUB_LOCAL off and this mode on, a body walked in local scope
    must not reuse the entry the same body made out of scope."""
    body = "local C=" + _GIT + "; $C"

    def scoped():
        token = gate._LOCAL_SCOPE.set(True)
        try:
            return gate._has_bypass(body, depth=1)
        finally:
            gate._LOCAL_SCOPE.reset(token)

    def runs():
        return gate._has_bypass(body, depth=1), scoped()

    token = gate._SUB_LOCAL.set(False)
    try:
        assert gate._memo_scope(runs) == (False, True)
    finally:
        gate._SUB_LOCAL.reset(token)
