r"""S144-Q-453: a call passing more than 9 words binds its positions past 9.

S144-Q-361 bound a call's words to positions 1 to 9 only
(_FUNC_POSITIONS) and S144-Q-368 read their count as unknown past 9
words (_func_all_count), so a body reading `${10}` (or `${10:-x}`, or
`$@` / `${@:10}`) of a call passing 10 or more words read unknown, and
`g(){ git -C <rc> commit ${10}; }; g 1 2 3 4 5 6 7 8 9 -n` was a MISS
(fail open). A body whose only position reference was `${10}` was not
even bound (_FUNC_POS_REF read `${1}` .. `${9}` only).

Measured with Git Bash 5.2.37 (each shape run from <tmp>/caller behind
a `git` function that prints its `-C` directory when it is given a bare
`-n`): bash reads `${N}` for any N as the N-th word the call passed
(empty past the last, `${010}` is position 10), a `shift` moves `${10}`
to the 11th word, and a function call binds its own positions, so an
inner function never sees its caller's 10th word. BUT `$10` (no braces)
is `${1}0`, which the walk reads as the name "10" (_VAR_REF): a body
holding such a reference reads every position past 9 unknown
(_FUNC_POS_DIGITS), so it is never read as the 10th word (NOT_RUN).

NOW_AT_RC shapes run the commit in rc, NOW_AT_OTHER in other, NOT_RUN
shapes run no `-n`. STILL_MISSED shapes bash runs in rc; they are not
this row's reading (see that list).

DECISIONS (recorded in the commit):
- No new mode or layer: the reading is S144-Q-361's own binding
  (_FUNC_CALL_ARGS True) extended past 9; with _FUNC_CALL_ARGS False it
  is the walk before S144-Q-361 exactly, which these shapes miss.
- A position past 9 is bound only where the call passed that many words
  (or a caller's frame bound it, which the call then clears), so a
  position past the last word reads as before (unknown, or WORD for a
  default form past a known count, S144-Q-429 / S144-Q-452).
- A body with an unbraced `$NN` (`$10`, bash `${1}0`) reads every
  position past 9 unknown, so `${10} $10` stays a miss (STILL_MISSED)
  rather than read `$10` as the 10th word.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

N9 = "1 2 3 4 5 6 7 8 9"

# Run from <tmp>/caller; ../rc is RC. Git Bash runs the commit in rc.
NOW_AT_RC = [
    f"g(){{ git -C ../rc commit ${{10}}; }}; g {N9} -n",
    f"f(){{ git -C ../rc commit ${{10:-x}}; }}; f {N9} -n",
    "f(){ git -C ../rc commit ${12:--n}; }; f a b c d e f g h i j k",
    'f(){ git -C ../rc commit ${10:--n}; }; f "" "" "" "" "" "" "" "" "" ""',
    f"g(){{ git -C ../rc commit $1; }}; f(){{ g ${{11}}; }}; f {N9} 10 -n",
    f"f(){{ git -C ../rc commit ${{@:10}}; }}; f {N9} -n",
    "f(){ shift; git -C ../rc commit ${9}; }; f 0 1 2 3 4 5 6 7 8 -n",
    f'f(){{ git -C ../rc commit "$@"; }}; f {N9} -n',
    f"f(){{ git -C ../rc commit $@; }}; f {N9} -n",
    f'g(){{ git -C ../rc commit ${{10}}; }}; f(){{ g "$@"; }}; f {N9} -n',
    f'f(){{ git -C ../rc commit ${{10}}; }}; f {N9} "-n"',
    f"f(){{ git -C ../rc commit ${{10}}; }}; f {N9} '-n'",
]
# Git Bash runs the commit in other: counted, not at rc.
NOW_AT_OTHER = [
    f"f(){{ git -C ../other commit ${{10}}; }}; f {N9} -n",
]
# Bash runs no `-n`: not counted before this row, and still not.
NOT_RUN = [
    "f(){ shift; git -C ../rc commit ${10}; }; f 0 1 2 3 4 5 6 7 8 -n x",
    "f(){ git -C ../rc commit $10; }; f -x 2 3 4 5 6 7 8 9 -n",
    "f(){ git -C ../rc commit $10; }; f -n 2 3 4 5 6 7 8 9 x",
    f"g(){{ git -C ../rc commit ${{10}}; }}; f(){{ g x; }}; f {N9} -n",
    f"g(){{ git -C ../rc commit $10; }}; f(){{ g x; }}; f {N9} -n",
    f"f(){{ git -C ../rc commit ${{10}}; }}; f {N9} -x",
    f"f(){{ git -C ../rc commit ${{10}}; }}; f {N9}",
    f"f(){{ git -C ../rc commit ${{11}}; }}; f {N9} -n",
    'f(){ git -C ../rc commit ${10}; }; f 1 2 3 4 5 6 7 8 "9 -n"',
    f"f(){{ git -C ../rc commit '${{10}}'; }}; f {N9} -n",
    f"f(){{ git -C ../rc commit ${{10}}; }}; f {N9} x; git -C ../rc commit",
    # An inner call never reads its caller's position past 9.
    "g(){ if true; then shift; fi; git -C ../rc commit ${10}; };"
    f" f(){{ g x; }}; f {N9} -n",
    "g(){ if true; then shift; fi; git -C ../rc commit $10; };"
    f" f(){{ g x; }}; f {N9} -n",
    f"g(){{ set -- x; git -C ../rc commit ${{10}}; }}; f(){{ g x; }}; f {N9} -n",
    f"g(){{ git -C ../rc commit ${{10}}; }}; f(){{ g; }}; f {N9} -n",
]
# Counted at rc before this row and still (bash runs each in rc).
UNCHANGED_AT_RC = [
    "f(){ git -C ../rc commit $1; }; f -n",
    "f(){ git -C ../rc commit $9; }; f 1 2 3 4 5 6 7 8 -n",
    "f(){ git -C ../rc commit ${10:--n}; }; f",
    "g(){ git -C ../rc commit $1; }; f(){ g ${10:--n}; }; f a",
]
# Bash runs the commit in rc; not counted. A body that also reads an
# unbraced `$10` (every position past 9 reads unknown there), a word of
# unknown count before the 10th, and a position with a leading zero (no
# _FUNC_POS_REF reads one).
STILL_MISSED = [
    f"f(){{ git -C ../rc commit ${{10}} $10; }}; f {N9} -n",
    f"f(){{ git -C ../rc commit ${{10}}; }}; f {N9} $X -n",
    f"f(){{ git -C ../rc commit ${{010}}; }}; f {N9} -n",
]


def _repos(tmp_path):
    for name in ("caller", "rc", "other"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [Path(t).name for t in targets]


def _before(func, *args, **kwargs):
    # S144-Q-361's mode off: the walk before S144-Q-361 exactly.
    token = gate._FUNC_CALL_ARGS.set(False)
    try:
        return func(*args, **kwargs)
    finally:
        gate._FUNC_CALL_ARGS.reset(token)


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
def test_each_new_count_was_a_miss_before_s144q361(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _before(gate._has_bypass, shape) is False
    assert _before(gate._bypass_targets, shape, caller) == []
    assert _before(gate._bypass_hits_rc, shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", NOW_AT_RC + NOW_AT_OTHER)
def test_the_hint_names_every_new_shape(shape):
    assert gate._func_pos_hint(shape) is True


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
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["rc"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", STILL_MISSED)
def test_still_missed(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is False
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize(
    "shape", NOW_AT_RC + NOW_AT_OTHER + UNCHANGED_AT_RC + NOT_RUN)
def test_the_targets_keep_the_old_answer_as_prefix(shape, tmp_path):
    caller, _ = _repos(tmp_path)
    before = _before(gate._bypass_targets, shape, caller)
    assert gate._bypass_targets(shape, caller)[:len(before)] == before


def test_a_call_binds_every_word_past_nine():
    words = tuple(str(n) for n in range(1, 13))
    bound = gate._func_positions({}, words)
    assert [bound[str(n)] for n in range(1, 13)] == list(words)
    assert gate._func_all_count({}, words) == "12"


def test_a_call_clears_a_callers_position_past_nine():
    # The inner call passes one word: its `${10}` is empty in bash, not
    # the caller's 10th word.
    outer = gate._func_positions({}, tuple(str(n) for n in range(1, 11)))
    inner = gate._func_positions(outer, ("x",))
    assert inner["1"] == "x"
    assert inner["10"] == ""


def test_a_count_past_nine_reads_every_position():
    variables = {gate._FUNC_ALL_COUNT: "11"}
    piece = gate._func_all_piece(variables, quoted=False)
    assert piece.split() == ["${" + str(n) + "}" for n in range(1, 12)]
    assert gate._func_all_piece(variables, quoted=False, start=10).split() == [
        "${10}", "${11}"]


@pytest.mark.parametrize(("text", "reads"), [
    ("git commit ${10}", True),
    ("git commit ${99}", True),
    ("git commit $10", True),
    ("git commit '${10}'", False),
    ("git commit ${010}", False),
    ("git commit $1x", False),
])
def test_func_pos_refs_names_a_position_past_nine(text, reads):
    assert gate._func_pos_refs(text) is reads


def test_a_shift_moves_a_position_past_nine():
    assert gate._func_shift_text("git commit ${10}", 1) == "git commit ${11}"
    assert gate._func_shift_text("git commit $9", 1) == "git commit ${10}"
