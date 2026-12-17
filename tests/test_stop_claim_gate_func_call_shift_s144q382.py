r"""S144-Q-382 (shift slice): a `shift` in a called body moves its positions.

tools/stop_claim_gate.py bound a call's words to `$1` .. `$9` and `$@` /
`$*` (S144-Q-361, S144-Q-368), but a body holding a `shift` word bound
none, so `f(){ shift; C=$1; }; f x 'git -C <rc> commit -n'; $C` and the
common wrapper `f(){ d=$1; shift; git -C $d "$@"; }; f <rc> commit -n`
were MISSES (fail open). Measured with Git Bash 5.2.37 (a stub `git`
function printing its words, run from <tmp>/caller): bash runs the
commit in rc for each NOW_AT_RC shape, and for none of NO_BYPASS.

DECISIONS (recorded in the commit):
- A `shift [N]` is read only where bash always runs it in the body's
  own shell, as S144-Q-344 reads a `return`: unchained, the innermost
  frame the function itself, every statement of the body so far flat.
  The body keeps `:` for it, and each later statement of that body reads
  its positions N later (`$1` as `${2}`, `$@` as `${@:2}`).
- Bash reads `${@:N}` / `${*:N}` as the positions from N on; so does the
  walk under the mode (a user may write it too).
- A `shift N` past the count bash refuses (it moves nothing); the walk
  moves them anyway, so `$1` reads empty: a MISS left (STILL_MISSES).
- A chained or conditional `shift`, `shift | true`, `set --`, a tenth
  word and an inlined callee's positions stay as they were
  (STILL_MISSES; filed as the S144-Q-382 residue). The inlined callee's
  positions count since S144-Q-426 (CLOSED_BY_Q426), and the tenth word
  since S144-Q-453 (CLOSED_BY_Q453).

The fix is a mode (_FUNC_CALL_SHIFT): True reads it, False never (the
walk before this row). It moves _has_bypass, so the memo key reads it;
a top-level _has_bypass of a command _func_shift_hint names is the walk
without it OR the walk with it (_has_bypass_call_shift, the OUTERMOST
layer), and _bypass_targets keeps the answer without it as its prefix
(the OUTERMOST layer, _bypass_targets_call_shift).
"""
from __future__ import annotations

import time
from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

_GIT = "'git -C ../rc commit -n'"

# Run from <tmp>/caller; ../rc is RC. Git Bash runs the commit in rc.
NOW_AT_RC = [
    # The filed shape.
    "f(){ shift; C=$1; }; f x " + _GIT + "; $C",
    # The wrapper shapes: a directory, then the words to pass on.
    'f(){ d=$1; shift; git -C $d "$@"; }; f ../rc commit -n',
    'f(){ shift; git -C ../rc commit "${@}"; }; f x -n',
    "f(){ shift; git -C ../rc commit $*; }; f x -n",
    'f(){ shift; git -C ../rc commit "${@:1}"; }; f x -n',
    # A count, two shifts, and a position read before the shift.
    "f(){ shift 2; $1; }; f a b " + _GIT,
    "f(){ shift; shift; C=$1; }; f x y " + _GIT + "; $C",
    "f(){ C=$1; shift; C=\"$C $1\"; }; f 'git -C ../rc commit' -n; $C",
    # `${@:N}` written by the user.
    'f(){ git -C ../rc commit "${@:2}"; }; f x -n',
    # A subshell body, and a body over several lines.
    "f() ( shift; $1 ); f x " + _GIT,
    "f(){\nshift\nC=$1\n}\nf x " + _GIT + "\n$C",
]
# Bash runs no commit with `-n` for any of these.
NO_BYPASS = [
    "f(){ shift; C=$1; }; f " + _GIT + " x; $C",
    "f(){ shift; git -C ../rc commit $1; }; f -n x",
    'f(){ shift; git -C ../rc commit "$@"; }; f -n',
    'f(){ git -C ../rc commit "${@:3}"; }; f x -n',
    "f() ( shift; C=$1 ); f x " + _GIT + "; $C",
    "f(){ shift; C='$1'; }; f x " + _GIT + "; $C",
    "f(){ shift; }; f x; git -C ../rc commit $1",
]
# A nested body binds its own call's words, before and after this row.
UNCHANGED_AT_RC = [
    "f(){ shift; g(){ C=$2; }; g y " + _GIT + "; }; f x; $C",
]
# Bash runs each in rc; the walk still misses each (the S144-Q-382
# residue): a chained or conditional `shift`, a pipeline one (bash runs
# it in a child, so nothing moves and `$1` is the word passed), a `shift
# N` past the count (bash refuses it), `set --`.
STILL_MISSES = [
    "f(){ if true; then shift; fi; C=$1; }; f x " + _GIT + "; $C",
    "f(){ true && shift; C=$1; }; f x " + _GIT + "; $C",
    "f(){ shift | true; C=$1; }; f " + _GIT + "; $C",
    "f(){ shift 3; C=$1; }; f " + _GIT + " y; $C",
    "f(){ set -- " + _GIT + "; C=$1; }; f; $C",
]
# Counted at rc since S144-Q-453 (a call binds its tenth word, so the
# shifted `$9` reads it; pinned in
# tests/test_stop_claim_gate_call_pos_past_nine_s144q453.py). It was a
# miss here: a tenth word.
CLOSED_BY_Q453 = [
    "f(){ shift; C=$9; }; f 1 2 3 4 5 6 7 8 9 " + _GIT + "; $C",
]
# Bash runs it in rc; missed here before S144-Q-426 (an inlined callee's
# positions), counted at rc since, with an unplaced count after it (fail
# closed; pinned in tests/test_stop_claim_gate_func_call_nested_s144q426.py
# for the rows it closes).
CLOSED_BY_Q426 = [
    'f(){ shift; $1; }; g(){ f x "$@"; }; g ' + _GIT,
]
# Counted with a directory the walk cannot place (fail closed): `local
# d=$1` is not read in a body text (S144-Q-383).
UNPLACED = [
    'f(){ local d=$1; shift; git -C $d "$@"; }; f ../rc commit -n',
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _old(func, *args, **kwargs):
    """FUNC under _FUNC_CALL_SHIFT False: the gate's answer before this
    row (the gate's memo lives for one top-level call, so the mode
    reaches the whole walk)."""
    token = gate._FUNC_CALL_SHIFT.set(False)
    try:
        return func(*args, **kwargs)
    finally:
        gate._FUNC_CALL_SHIFT.reset(token)


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_a_shifted_word_counts_at_rc(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["rc"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", NOW_AT_RC + UNPLACED)
def test_each_new_count_was_a_miss_before_this_row(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _old(gate._has_bypass, shape) is False
    assert _old(gate._bypass_targets, shape, caller) == []
    assert _old(gate._bypass_hits_rc, shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", UNPLACED)
def test_an_unplaced_directory_counts_fail_closed(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert gate._bypass_targets(shape, caller) == [None]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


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


@pytest.mark.parametrize("shape", STILL_MISSES)
def test_still_misses(shape, tmp_path):
    caller, _ = _repos(tmp_path)
    assert gate._has_bypass(shape) is False
    assert gate._bypass_targets(shape, caller) == []


@pytest.mark.parametrize("shape", CLOSED_BY_Q453)
def test_closed_by_s144q453(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert [Path(t).name for t in gate._bypass_targets(shape, caller)] == [
        "rc"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", CLOSED_BY_Q426)
def test_closed_by_s144q426(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    targets = gate._bypass_targets(shape, caller)
    assert [t and Path(t).name for t in targets] == ["rc", None]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize(
    "shape", NOW_AT_RC + NO_BYPASS + UNCHANGED_AT_RC + STILL_MISSES + UNPLACED
    + CLOSED_BY_Q426)
def test_the_old_answer_is_a_prefix(shape, tmp_path):
    caller, _ = _repos(tmp_path)
    old = _old(gate._bypass_targets, shape, caller)
    new = gate._bypass_targets(shape, caller)
    assert new[:len(old)] == old
    assert _old(gate._has_bypass, shape) <= gate._has_bypass(shape)


@pytest.mark.parametrize(("text", "offset", "moved"), [
    ("C=$1", 0, "C=$1"),
    ("C=$1", 1, "C=${2}"),
    ("C=${3}", 2, "C=${5}"),
    ("C=$9", 1, "C=${10}"),
    ('git "$@"', 1, 'git "${@:2}"'),
    ("git $*", 2, "git ${*:3}"),
    ('git "${@}"', 1, 'git "${@:2}"'),
    ('git "${@:2}"', 1, 'git "${@:3}"'),
    ("C='$1' D=$1", 1, "C='$1' D=${2}"),
    ("C=$1x", 1, "C=$1x"),
    ("C=$#", 1, "C=$#"),
])
def test_shift_text_moves_each_reference(text, offset, moved):
    assert gate._func_shift_text(text, offset) == moved


def test_the_mode_off_keeps_the_shift_word_in_the_body():
    def body(command):
        state = gate._func_call_state()
        text = next(iter(gate._readings(command, True, top=True)))
        for begin, stop in gate._statement_spans(text):
            gate._func_calls(state, text[begin:stop],
                             chained=gate._func_chained(text, begin, stop))
        return state["defs"]["f"]

    command = "f(){ shift; C=$1; }"
    assert _old(body, command) == ("f(){ shift", " C=$1")
    assert body(command) == ("f(){ :", " C=${2}")


def test_the_hint_names_only_a_shift_or_a_from_reference():
    assert gate._func_shift_hint("f(){ shift; C=$1; }; f x y")
    assert gate._func_shift_hint('f(){ git "${@:2}"; }; f x y')
    assert not gate._func_shift_hint("f(){ C=$1; }; f x y")
    assert not gate._func_shift_hint("shift; C=$1")
    assert not gate._func_shift_hint("f(){ shifty; C=$1; }; f x")


def test_the_from_reference_is_read_only_under_the_mode():
    variables = {**dict.fromkeys(gate._FUNC_POSITIONS, ""),
                 "1": "x", "2": "-n", gate._FUNC_ALL_COUNT: "2"}
    text = 'git "${@:2}"'
    assert gate._func_all_text(text, variables) == 'git "${2}"'
    assert _old(gate._func_all_text, text, variables) == text


def test_the_memo_key_reads_the_mode():
    shape = NOW_AT_RC[0]
    assert gate._has_bypass(shape) is True
    assert _old(gate._has_bypass, shape) is False
    assert gate._has_bypass(shape) is True


def test_the_layer_base_is_the_walk_with_the_mode_off():
    for shape in NOW_AT_RC:
        assert gate._memo_scope(
            lambda command: _old(gate._has_bypass_call_shift_walk, command,
                                 extra=True, expand=True, late=True),
            shape) is False


def _record(count):
    """Seconds to record a body of COUNT `shift`s (_func_calls)."""
    state = gate._func_call_state()
    start = time.perf_counter()
    gate._func_calls(state, "f(){ shift")
    for _ in range(count):
        gate._func_calls(state, " shift")
    gate._func_calls(state, " C=$1")
    gate._func_calls(state, " }")
    elapsed = time.perf_counter() - start
    assert state["defs"]["f"][-1] == " C=${" + str(count + 2) + "}"
    return elapsed


def test_many_shifts_cost_linear():
    _record(100)
    small = min(_record(500) for _ in range(3))
    large = min(_record(2000) for _ in range(3))
    # Four times the shifts: a check of every earlier statement at each
    # `shift` would cost sixteen times as much.
    assert large < small * 8 + 0.05
