r"""S144-Q-426: a call in a body passing a position its caller bound is read.

_func_body_text replaced a statement of a body that calls another defined
function with the callee's own text, so `f(){ g $2; }` read as g's body.
When that text read a position (`g(){ git -C <rc> commit $1; }`), the
`$1` belonged to g's call (`g $2`), not to f's, so _func_pos_bindable
refused to bind f's call at all: `g(){ git -C <rc> commit $1; }; f(){ g
$2; }; f a -n` was a MISS (fail open), and so were the `$1`, `"$1"`,
`"$@"` and three-deep forms.

Measured with Git Bash 5.2.37: each NOW_AT_RC shape run from <tmp>/caller
behind a `git` function that prints its `-C` directory, or the current
one, when it is given `-n`, runs the commit in rc; each NOW_AT_OTHER shape
runs it in other. NOT_RUN shapes bash runs with no `-n`. UNCHANGED shapes
held their answer before this row and hold it after.

DECISIONS (recorded in the commit):
- Under a new mode (_FUNC_CALL_NESTED), a body's call to a defined
  function whose own text reads a position is kept as its statement, not
  replaced by that text; the body's walk, which already gets the defined
  functions (S144-Q-343), makes the call and binds its words from the
  values the caller bound (S144-Q-361). _func_pos_bindable then no longer
  refuses a body for such a call: the callee's text is no longer in it.
- The fix is a mode, as for S144-Q-425: False is the reading before this
  row exactly; a top-level _has_bypass of a command _func_call_nested_hint
  names (two function heads and a positional reference) is the walk
  without it OR the walk with it, and _bypass_targets keeps the answer
  without it as its prefix. The memo key reads the mode.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

# Run from <tmp>/caller; ../rc is RC. Git Bash runs the commit in rc.
NOW_AT_RC = [
    "g(){ git -C ../rc commit $1; }; f(){ g $2; }; f a -n",
    "g(){ git -C ../rc commit $1; }; f(){ g $1; }; f -n",
    "g(){ $1; }; f(){ g \"$1\"; }; f 'git -C ../rc commit -n'",
    'g(){ git -C ../rc commit "$@"; }; f(){ g "$@"; }; f -n',
    "g(){ git -C ../rc commit $1; }; f(){ g $2; }; f $'a\\' b' -n",
    'g(){ git -C ../rc commit $1; }; f(){ g "$2"; }; f a -n',
    "g(){ git -C ../rc commit $2; }; f(){ g x $1; }; f -n",
    "h(){ git -C ../rc commit $1; }; g(){ h $1; }; f(){ g $2; }; f a -n",
    "g(){ git -C ../rc commit $1; }; f(){ echo hi; g $2; }; f a -n",
    "g(){ git -C ../rc commit $1; }; f(){ g $2; }; X=-n; f a $X",
    'g(){ git -C ../rc commit $2; }; f(){ g $1; }; f "a -n"',
    # The sibling sweep: other body and head shapes around the call.
    "g(){ git -C ../rc commit $1; }; f() ( g $2 ); f a -n",
    "g(){ git -C ../rc commit $1; }; f(){ C=x g $2; }; f a -n",
    "g(){ git -C ../rc commit $1; }; f(){ local X=$2; g $X; }; f a -n",
    "function g { git -C ../rc commit $1; }; function f { g $2; }; f a -n",
    "g(){ git -C ../rc commit ${1}; }; f(){ g $2; }; f a -n",
    "g(){ git -C ../rc commit $1; }; f(){ if true; then g $2; fi; }; f a -n",
    "g(){ git -C ../rc commit $1; }; f(){ g $2 && true; }; f a -n",
    "g(){ git -C ../rc commit $1; }; f(){ g $2; }; cd ../other; f a -n",
    "g(){ git -C ../rc commit $1; }; f(){ g $2; }; f a -n x",
    # A subshell callee: its body is handed on too (S144-Q-376's key).
    "g() ( git -C ../rc commit $1 ); f(){ g $2; }; f a -n",
    "g() ( git -C ../rc commit $1 ); f() ( g $2 ); f a -n",
]
# Bash runs the commit in rc; counted before this row with no target
# (the S144-Q-357 (c) paren call), placed at rc since.
NOW_PLACED_AT_RC = [
    "g(){ git -C ../rc commit $1; }; f(){ ( g $2 ); }; f a -n",
]
# Git Bash runs the commit in other: counted, not at rc.
NOW_AT_OTHER = [
    "g(){ git -C ../other commit $1; }; f(){ g $2; }; f a -n",
    "g(){ git -C ../other commit $1; }; f(){ g $1; }; f -n",
    "g() ( git -C ../other commit $1 ); f(){ g $2; }; f a -n",
]
# Bash runs no `-n`: not counted before this row, and still not.
NOT_RUN = [
    "g(){ git -C ../rc commit $1; }; f(){ g $2; }; f a x",
    "g(){ git -C ../rc commit $1; }; f(){ g $1; }; f",
    "g(){ git -C ../rc commit $1; }; f(){ g $1 -n; }; f x",
    'g(){ git -C ../rc commit $1; }; f(){ g $1; }; f "a -n"',
    "g(){ C=$1; }; f(){ g $2; }; f a 'git -C ../rc commit -n'; $C",
    "g() ( git -C ../rc commit $1 ); f(){ g $2; }; f a x",
]
# Counted at rc before this row and still (bash runs each in rc).
UNCHANGED_AT_RC = [
    "g(){ git -C ../rc commit $1; }; f(){ g -n; }; f a",
    "f(){ git -C ../rc commit $2; }; f a -n",
]
# Counted before this row with a target that cannot be placed, and still
# (bash runs each in rc).
UNCHANGED_HITS_RC = [
    "g(){ cd $1; }; f(){ g $2; git commit -n; }; f a ../rc",
    "g(){ cd $1; }; f(){ g $2; }; f a ../rc; git commit -n",
    "g(){ git -C $1 commit -n; }; f(){ g $2; }; f a ../rc",
]
# The shapes this row left missed for other root causes are counted
# since their own rows, and their pins moved there: a body defining the
# function it then calls (S144-Q-428) to
# tests/test_stop_claim_gate_func_self_redef_s144q428.py, and a `${N}`
# call word, read as a brace before S144-Q-427 (so was a `shift` body's
# `$1`, which S144-Q-382 reads as `${2}`), to
# tests/test_stop_claim_gate_func_args_param_s144q427.py.
NOW_COUNTED_BY_LATER_ROWS = [
    "g(){ git -C ../rc commit $1; }; f(){ g ${2}; }; f a -n",
    "g(){ git -C ../rc commit $1; }; f(){ shift; g $1; }; f a -n",
]


def _repos(tmp_path):
    for name in ("caller", "rc", "other"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [Path(t).name for t in targets]


def _before(func, *args, **kwargs):
    token = gate._FUNC_CALL_NESTED.set(False)
    try:
        return func(*args, **kwargs)
    finally:
        gate._FUNC_CALL_NESTED.reset(token)


def _state(*statements):
    state = gate._func_call_state()
    for statement in statements:
        gate._func_calls(state, statement)
    return state


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_counts_at_rc(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert gate._has_bypass_outer(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["rc"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", NOW_PLACED_AT_RC)
def test_a_counted_shape_is_now_placed_at_rc(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _before(gate._has_bypass, shape) is True
    assert _before(gate._bypass_targets, shape, caller) == []
    assert _before(gate._bypass_hits_rc, shape, caller, rc_common) is False
    assert gate._has_bypass(shape) is True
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


@pytest.mark.parametrize("shape", UNCHANGED_HITS_RC)
def test_an_unplaced_shape_still_hits_rc(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    before = _before(gate._bypass_targets, shape, caller)
    assert _before(gate._bypass_hits_rc, shape, caller, rc_common) is True
    assert gate._has_bypass(shape) is True
    # The answer before this row is the prefix of the answer after it.
    assert gate._bypass_targets(shape, caller)[:len(before)] == before
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", NOW_COUNTED_BY_LATER_ROWS)
def test_a_shape_a_later_row_counts(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["rc"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


def test_a_call_whose_callee_reads_a_position_is_kept():
    state = _state("g(){ git -C ../rc commit $1", " }",
                   "f(){ echo hi", " g $2", " }")
    assert gate._func_body_text(state, "f") == "echo hi\ng $2"
    assert _before(gate._func_body_text, state, "f") == (
        "echo hi\ngit -C ../rc commit $1")


def test_a_call_whose_callee_reads_no_position_is_still_replaced():
    state = _state("g(){ $C", " }", "f(){ g $2", " }")
    assert gate._func_body_text(state, "f") == "$C"


def test_a_kept_call_keeps_its_prefix_words():
    state = _state("g(){ git -C ../rc commit $1", " }",
                   "f(){ C=x g $2", " }")
    assert gate._func_body_text(state, "f") == "C=x g $2"
    assert gate._func_body_text(state, "f", prefix=True) == "C=x g $2"


def test_the_body_binds_when_its_callee_is_kept():
    state = _state("g(){ git -C ../rc commit $1", " }",
                   "f(){ g $2", " }")
    assert gate._func_pos_bindable(state, "f", sub=False) is True
    assert _before(gate._func_pos_bindable, state, "f", sub=False) is False


def test_with_the_args_mode_off_the_callee_is_replaced():
    state = _state("g(){ git -C ../rc commit $1", " }", "f(){ g $2", " }")
    token = gate._FUNC_CALL_ARGS.set(False)
    try:
        assert gate._func_body_text(state, "f") == "git -C ../rc commit $1"
    finally:
        gate._FUNC_CALL_ARGS.reset(token)


@pytest.mark.parametrize("command",
                         NOW_AT_RC + NOW_PLACED_AT_RC + NOW_AT_OTHER)
def test_the_hint_names_every_new_shape(command):
    assert gate._func_call_nested_hint(command) is True


@pytest.mark.parametrize("command", [
    "f(){ git -C ../rc commit $1; }; f -n",
    "g(){ $C; }; f(){ g; }; f",
    "git -C ../rc commit -n",
])
def test_the_hint_skips_a_command_it_cannot_move(command):
    assert gate._func_call_nested_hint(command) is False


@pytest.mark.parametrize("command", [
    c for c in NOW_AT_RC + NOW_AT_OTHER if c.startswith("g() (")])
def test_the_subshell_hint_names_each_subshell_callee(command):
    assert gate._func_nested_sdefs_hint(command) is True
    assert _before(gate._func_nested_sdefs_hint, command) is False


def test_the_subshell_hint_needs_a_subshell_head():
    assert gate._func_nested_sdefs_hint(NOW_AT_RC[0]) is False


def test_the_layer_walks_without_the_reading_first(monkeypatch):
    seen = []
    real = gate._has_bypass_func_call_nested_walk

    def spy(command, **kwargs):
        seen.append(gate._FUNC_CALL_NESTED.get())
        return real(command, **kwargs)

    monkeypatch.setattr(gate, "_has_bypass_func_call_nested_walk", spy)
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
    real = gate._has_bypass_func_call_nested

    def spy(command, **kwargs):
        seen.append(command)
        return real(command, **kwargs)

    monkeypatch.setattr(gate, "_has_bypass_func_call_nested", spy)
    assert gate._has_bypass_outer(NOW_AT_RC[0]) is True
    assert gate._has_bypass(NOW_AT_RC[0]) is True
    assert seen == [NOW_AT_RC[0], NOW_AT_RC[0]]


def test_the_memo_key_reads_the_mode():
    shape = NOW_AT_RC[0]
    # Warm the memo with the mode off, inside one scope, then read on.
    def both():
        old = _before(gate._has_bypass, shape, 0, True, True, True,
                      (("x", "y"),))
        new = gate._has_bypass(shape, 0, True, True, True, (("x", "y"),))
        return old, new
    assert gate._memo_scope(both) == (False, True)
