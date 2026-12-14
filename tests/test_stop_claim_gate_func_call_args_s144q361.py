r"""S144-Q-361: a bash function call binds the words it passes to `$1` ..
`$9`, so `f(){ C=$1; }; f 'git -C <rc> commit -n'; $C` counts at RC.

The S144-Q-330 call replay and the S144-Q-342 body text read a body
with the walk's values at the call, but no call bound its words to the
positions: `$1` read as unknown (_UNSET), so a body that runs or holds
the word its call passes was a MISS (fail open).

Measured with Git Bash 5.2.37 (each shape run from <tmp>/caller behind a
`git` function that touches RAN in its `-C` directory when it is given
`-n`): bash runs the commit in rc for every NOW_AT_RC and ADDED_RC
shape, in other for OTHER_ONLY, and runs nothing for any NO_BYPASS or
OVER_COUNTS shape; for STILL_MISSES see its comment.

DECISIONS (recorded in the commit):
- A call's words are its raw words past the one naming it (quotes kept,
  redirection words removed, _call_args), each read with the walk's
  values (_expand, then _tokens: an unquoted value splits). Position n
  is the n-th word; past the last word it is empty; at or past a word
  whose count is unknown (an _UNSET value, or a glob or brace character
  outside quotes) it is unknown. Only `$1` .. `$9` and `${1}` ..
  `${9}` are bound (the walk reads `$10` and `$1x` as other names).
- The replay binds the positions while it reads the called body and
  restores the caller's after it; a call inside the body binds its own
  words. It binds none for a body that reads no position outside single
  quotes (_assigned reads a value's `$` inside them, so `C='$1'` would
  hold the word passed, as `C='$X'` already holds X's value: a
  pre-existing over-count left as it is) or that holds a `shift` or
  `set` word.
- The body text binds the positions only when the body's own statements
  read one, none may move them, and no body it calls (whose text it
  inlines) reads one: that body's own call binds those. A prefix word
  that reads a position reads the caller's, so the text behind the
  prefix binds none.
- `$@`, `$*`, `shift` and a call's inlined body with its own words stay
  as they were (STILL_MISSES; filed as a residue row). `$@` / `$*`
  count since S144-Q-368, an unconditional `shift` since S144-Q-382, and
  a call's inlined body with its own words since S144-Q-426 (the call
  stays a statement in the body and binds its own words).
- A call in a pipeline or in the background binds as the replay already
  replays it (`f(){ C=<git>; }; f | true; $C` was counted before this
  row): OVER_COUNTS, fail closed. Reverses if: the replay learns that a
  pipeline or `&` call runs in a child.

The fix is a mode (_FUNC_CALL_ARGS): True binds, False never (the walk
before this row). It moves _has_bypass, so the memo key reads it; a
top-level _has_bypass of a command _func_args_hint names is the walk
without it OR the walk with it (_has_bypass_func_args, the OUTERMOST
layer), and _bypass_targets keeps the answer without it as its prefix
(the OUTERMOST layer, _bypass_targets_func_args).
"""
from __future__ import annotations

from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

_GIT = "'git -C ../rc commit -n'"

# Run from <tmp>/caller; ../rc is RC, ../other another repo.
NOW_AT_RC = [
    # The filed shape, and the other ways to read a position.
    "f(){ C=$1; }; f " + _GIT + "; $C",
    "f(){ C=\"$1\"; }; f " + _GIT + "; $C",
    "f(){ C=${1}; }; f " + _GIT + "; $C",
    "f(){ C=$2; }; f x " + _GIT + "; $C",
    "f(){ C=\"$1 $2\"; }; f git '-C ../rc commit -n'; $C",
    "f(){ C=$1; }; f \"git -C ../rc commit -n\"; $C",
    "X=" + _GIT + "; f(){ C=$1; }; f \"$X\"; $C",
    # The body runs the word (S144-Q-342's body text).
    "f(){ $1; }; f " + _GIT,
    "f(){ $1; }; f \"git -C ../rc commit -n\"",
    "f(){ $1; }; X=" + _GIT + "; f \"$X\"",
    "f(){ git -C ../rc commit $1; }; f -n",
    "f(){ git -C ../rc commit $2; }; f x -n",
    "f(){ $1 -C ../rc commit -n; }; f git",
    "f(){ D=$1; }; f '-n'; git -C ../rc commit $D",
    # A call in a body binds its own words.
    "g(){ C=$1; }; f(){ g \"$1\"; }; f " + _GIT + "; $C",
    "g(){ C=$2; }; f(){ g x \"$1\"; }; f " + _GIT + "; $C",
    # Chained, newline-separated, the `function` head, a `return`.
    "f(){ C=$1; }; f " + _GIT + " && $C",
    "f(){ C=$1; }\nf " + _GIT + "\n$C",
    "function f { C=$1; }; f " + _GIT + "; $C",
    "f(){ C=$1; return; }; f " + _GIT + "; $C",
    # Redirection words are not passed.
    "f(){ C=$1; }; f " + _GIT + " >/dev/null; $C",
    "f(){ C=$1; }; f 2>&1 " + _GIT + "; $C",
    # In a substitution (S144-Q-343), behind a prefix (S144-Q-357 (b)),
    # a later cd moves no `-C` path.
    "x=$(f(){ $1; }; f " + _GIT + ")",
    "f(){ $1; }; x=$(f " + _GIT + ")",
    "f(){ $1; }; C=x f " + _GIT,
    "f(){ C=$1; }; f " + _GIT + "; cd ../other; $C",
    # A subshell body (S144-Q-357 (a)), a call in `( ... )` (S144-Q-357
    # (c)).
    "f() ( $1 ); f " + _GIT,
    "f(){ $1; }; (f " + _GIT + ")",
]
# Counted before (placed only where the body is defined): now placed in
# the directory the passed word names too.
ADDED_RC = [
    ("f(){ cd \"$1\"; git commit -n; }; f ../rc", ["caller"],
     ["caller", "rc"]),
]
NO_BYPASS = [
    # The word passed is no commit; none is passed; the caller's $1.
    "f(){ C=$1; }; f x; $C",
    "f(){ C=$1; }; f; $C",
    "f(){ :; }; f " + _GIT + "; $1",
    "f(){ $C; }; C=$1 f x",
    "f(){ $C; : $1; }; C=$1 f " + _GIT,
    "f(){ $1; }; f 'git -C ../rc commit'",
    "f(){ $1 -C ../rc commit -n; }; f echo",
    "f(){ git -C ../rc commit $2; }; f -n x",
    "f(){ echo $1; }; f " + _GIT,
    "f(){ \"$1\"; }; f " + _GIT,
    "f(){ $1; }; f '*'",
    # Reassigned, local, called again, a subshell, a substitution.
    "f(){ C=$1; }; C=x; f " + _GIT + "; C=y; $C",
    "f(){ local C=$1; }; C=x; f " + _GIT + "; $C",
    "f(){ C=$1; }; f " + _GIT + "; f x; $C",
    "f(){ C=$1; }; (f " + _GIT + "); $C",
    "f(){ C=$1; }; x=$(f " + _GIT + "); $C",
    # Not a position: `$10`, single quotes.
    "f(){ C=$10; }; f " + _GIT + " 2 3 4 5 6 7 8 9 0; $C",
    "f(){ C='$1'; }; f " + _GIT + "; $C",
    # Moved positions bind none.
    "f(){ set -- x; C=$1; }; f " + _GIT + "; $C",
    "f(){ shift; C=$1; }; f " + _GIT + "; $C",
    # An unknown count; an inlined body's own call.
    "f(){ $1; }; f $X",
    "f(){ C=$2; }; f $UNKNOWN " + _GIT + "; $C",
    "f(){ g(){ $1; }; g x; }; f " + _GIT,
    "g(){ $1; }; f(){ g x; }; f " + _GIT,
    "g(){ C=$1; }; f(){ g x; }; f " + _GIT + "; $C",
]
OTHER_ONLY = [
    "f(){ C=$1; }; f 'git -C ../other commit -n'; $C",
]
# Answers that must not move: the walk already read these.
UNCHANGED = [
    ("f(){ C=\"$*\"; }; f git -C ../rc commit -n; $C", ["rc"]),
    ("f(){ C=\"$@\"; }; f git -C ../rc commit -n; $C", ["rc"]),
    ("f(){ $@; }; f git -C ../rc commit -n", ["rc"]),
    ("f(){ \"$@\"; }; f git -C ../rc commit -n", ["rc"]),
    ("f(){ $*; }; f git -C ../rc commit -n", ["rc"]),
    ("f(){ git -C \"$1\" commit -n; }; f ../rc", [None]),
    ("f(){ cd $1; }; f ../rc; git commit -n", ["caller", None]),
]
# Bash runs each in rc; the walk still misses each (filed residue): an
# inlined body reads its own call's words (bound by none); `shift` moves
# them; an unknown or glob word makes the count unknown. (`f(){ git -C
# ../rc commit "$@"; }; f -n` counts since S144-Q-368: pinned in
# tests/test_stop_claim_gate_func_call_all_s144q368.py.)
STILL_MISSES = [
    "f(){ C=$1; }; f $UNKNOWN " + _GIT + "; $C",
    "f(){ C=$2; }; f * " + _GIT + "; $C",
]
# Counted at rc since S144-Q-382 (a `shift` moves the positions; pinned
# in tests/test_stop_claim_gate_func_call_shift_s144q382.py).
CLOSED_BY_Q382 = [
    "f(){ shift; C=$1; }; f x " + _GIT + "; $C",
]
# Counted at rc since S144-Q-426 (a body's call to a body reading its own
# positions stays a statement; pinned in
# tests/test_stop_claim_gate_func_call_nested_s144q426.py).
CLOSED_BY_Q426 = [
    "g(){ $1; }; f(){ g \"$1\"; }; f " + _GIT,
]
# Over-counts recorded as decisions (fail closed; see the docstring).
OVER_COUNTS = [
    "f(){ C=$1; }; f " + _GIT + " | true; $C",
    "f(){ C=$1; }; f " + _GIT + " & $C",
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _old(func, *args, **kwargs):
    """FUNC under _FUNC_CALL_ARGS False: the gate's answer before this
    row (the gate's memo lives for one top-level call, so the mode
    reaches the whole walk)."""
    token = gate._FUNC_CALL_ARGS.set(False)
    try:
        return func(*args, **kwargs)
    finally:
        gate._FUNC_CALL_ARGS.reset(token)


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_a_passed_word_counts_at_rc(shape, tmp_path):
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


@pytest.mark.parametrize(("shape", "old", "new"), ADDED_RC)
def test_a_passed_directory_places_the_body(shape, old, new, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _names(_old(gate._bypass_targets, shape, caller)) == old
    assert _old(gate._bypass_hits_rc, shape, caller, rc_common) is False
    assert _names(gate._bypass_targets(shape, caller)) == new
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize(
    "shape",
    NOW_AT_RC + NO_BYPASS + OTHER_ONLY + STILL_MISSES + OVER_COUNTS
    + CLOSED_BY_Q382 + CLOSED_BY_Q426
    + [shape for shape, _old_names, _new in ADDED_RC]
    + [shape for shape, _names in UNCHANGED])
def test_the_old_answer_is_a_prefix(shape, tmp_path):
    caller, _ = _repos(tmp_path)
    old = _old(gate._bypass_targets, shape, caller)
    new = gate._bypass_targets(shape, caller)
    assert new[:len(old)] == old
    assert _old(gate._has_bypass, shape) <= gate._has_bypass(shape)


@pytest.mark.parametrize("shape", NO_BYPASS)
def test_no_bypass(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is False
    assert gate._bypass_targets(shape, caller) == []
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", OTHER_ONLY)
def test_placed_only_in_the_other_repo(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["other"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize(("shape", "names"), UNCHANGED)
def test_unchanged_answers(shape, names, tmp_path):
    caller, _ = _repos(tmp_path)
    assert gate._has_bypass(shape) is bool(names)
    assert _old(gate._has_bypass, shape) is bool(names)
    assert _names(gate._bypass_targets(shape, caller)) == names
    assert _names(_old(gate._bypass_targets, shape, caller)) == names


@pytest.mark.parametrize("shape", STILL_MISSES)
def test_still_misses(shape, tmp_path):
    caller, _ = _repos(tmp_path)
    assert gate._has_bypass(shape) is False
    assert gate._bypass_targets(shape, caller) == []


@pytest.mark.parametrize("shape", CLOSED_BY_Q382)
def test_closed_by_s144q382(shape, tmp_path):
    caller, _ = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["rc"]
    assert _old(gate._has_bypass, shape) is False


@pytest.mark.parametrize("shape", CLOSED_BY_Q426)
def test_closed_by_s144q426(shape, tmp_path):
    caller, _ = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["rc"]
    assert _old(gate._has_bypass, shape) is False


@pytest.mark.parametrize("shape", OVER_COUNTS)
def test_recorded_over_counts(shape, tmp_path):
    """Counted as the replay already counts the same call without a
    position (`f(){ C=<git>; }; f | true; $C`)."""
    caller, rc_common = _repos(tmp_path)
    assert _old(gate._has_bypass, shape) is False
    assert gate._has_bypass(shape) is True
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True
    twin = shape.replace("C=$1", "C=" + _GIT).replace(" " + _GIT + " ", " ")
    assert gate._has_bypass(twin) is True


@pytest.mark.parametrize(("text", "args"), [
    ("f 'a b' c", ("'a b'", "c")),
    ("f >x 'a' 2>&1 b", ("'a'", "b")),
    ("f > x a", ("a",)),
    ("C=1 f a", ("a",)),
    ("f", ()),
    ("(f a)", None),
    ("", None),
])
def test_call_args(text, args):
    assert gate._call_args(text) == args


def test_call_args_with_the_mode_off():
    assert _old(gate._call_args, "f a") is None


def test_call_parts_is_unchanged():
    assert gate._call_parts("C=1 >x f a") == (("C=1",), "f")
    assert gate._call_parts("(f a)") == ((), None)
    assert gate._call_parts("C=1") == (("C=1",), None)


def test_positions_split_fill_and_unknown():
    pos = gate._func_positions({"x": "a b"}, ("$x", "'c d'", '"$x"'))
    assert [pos[key] for key in "12345"] == ["a", "b", "c d", "a b", ""]
    unknown = gate._func_positions({}, ("a", "$nope", "b"))
    assert unknown["1"] == "a"
    assert unknown["2"] == gate._UNSET
    assert unknown["3"] == gate._UNSET
    glob = gate._func_positions({}, ("a", "*", "b"))
    assert (glob["1"], glob["2"]) == ("a", gate._UNSET)
    assert gate._func_positions({}, ("a", "'*'"))["2"] == "*"
    assert set(gate._func_positions({}, ())) == set("123456789")


def test_the_replay_restores_the_caller_positions():
    state = gate._func_call_state()
    gate._func_calls(state, "f(){ C=$1")
    gate._func_calls(state, " }")
    variables = {"1": "outer"}
    gate._func_replay_bound(state, ("f", ("'x y'",)), variables)
    assert variables["1"] == "outer"
    assert variables["c"] == "x y"
    assert "2" not in variables
    bare = {}
    gate._func_replay_bound(state, ("f", ("z",)), bare)
    assert bare["c"] == "z"
    assert not set(gate._FUNC_POSITIONS) & set(bare)


def test_the_replay_binds_none_without_args_or_a_reference():
    state = gate._func_call_state()
    for text in ("f(){ C=$1", " }", "g(){ C='$1'", " }"):
        gate._func_calls(state, text)
    variables = {}
    gate._func_replay(state, "f", variables)
    assert gate._UNSET in variables["c"]
    assert "1" not in variables
    variables = {}
    gate._func_replay_bound(state, ("g", ("x",)), variables)
    assert "1" not in variables


def test_a_call_records_its_args():
    state = gate._func_call_state()
    gate._func_calls(state, "f(){ $1")
    gate._func_calls(state, " }")
    assert gate._func_calls(state, " f 'a b' c") == "f"
    assert state["args"] == ("'a b'", "c")
    gate._func_calls(state, " true")
    assert state["args"] == ()
    gate._func_calls(state, " }")
    assert state["args"] is None


def _bodies():
    state = gate._func_call_state()
    for text in ("g(){ $1", " }", "f(){ g x", " }", "h(){ $1", " }",
                 "k(){ shift", " $1", " }", "m(){ g \"$1\"", " }"):
        gate._func_calls(state, text)
    return state


def test_the_body_text_binds_only_its_own_positions():
    # S144-Q-382 reads k's `shift` (its `$1` as `${2}`, bound); without
    # that mode a `shift` body binds none, as this row decided.
    token = gate._FUNC_CALL_SHIFT.set(False)
    try:
        state = _bodies()
    finally:
        gate._FUNC_CALL_SHIFT.reset(token)
    assert gate._func_pos_bindable(_bodies(), "k", sub=False) is True
    assert gate._func_pos_bindable(state, "h", sub=False) is True
    assert gate._func_pos_bindable(state, "g", sub=False) is True
    # No own reference; one that may move; an inlined body's own.
    assert gate._func_pos_bindable(state, "f", sub=False) is False
    assert gate._func_pos_bindable(state, "k", sub=False) is False
    # S144-Q-426 keeps m's call to g as a statement (g's own call binds
    # g's `$1`), so m binds; before that row g's text was in m's.
    assert gate._func_pos_bindable(state, "m", sub=False) is True
    token = gate._FUNC_CALL_NESTED.set(False)
    try:
        assert gate._func_pos_bindable(state, "m", sub=False) is False
    finally:
        gate._FUNC_CALL_NESTED.reset(token)
    assert _old(gate._func_pos_bindable, state, "h", sub=False) is False


def test_the_hints_widen_only_with_the_mode():
    command = "f(){ $1; }; f x"
    assert gate._func_args_hint(command) is True
    assert gate._func_call_hint(command) is True
    assert gate._func_call_body_hint(command) is True
    assert _old(gate._func_call_hint, command) is False
    assert _old(gate._func_call_body_hint, command) is False
    assert gate._func_args_hint("f(){ $C; }; f x") is False
    assert gate._func_args_hint("echo $1") is False


def test_the_memo_key_reads_the_mode():
    shape = NOW_AT_RC[7]
    assert _old(gate._has_bypass, shape) is False
    assert gate._has_bypass(shape) is True
    assert _old(gate._has_bypass, shape) is False
