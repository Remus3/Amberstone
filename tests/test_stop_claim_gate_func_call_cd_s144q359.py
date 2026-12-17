r"""S144-Q-359: a `cd` inside a called bash function moves the caller's
directory, so `g(){ cd ../rc; }; C='git commit -n'; g; $C` counts at RC.

S144-Q-330 replays a called function's body into the caller's walk
(_func_replay), but it recorded assignments only: the placement walk
(_placed_reading) kept the caller's directory across the call, so a
commit run after a call that moved into RC was placed where the caller
started (a MISPLACEMENT, so a MISS at RC, fail open). The same held
inside a substitution, `x=$(g; $C)`.

Measured with Git Bash 5.2.37 (a `touch RAN` twin of each shape, the full
Git Bash path, a fresh directory each, run from <tmp>/caller): RAN in rc
for every NOW_AT_RC shape below (the filed shape and its substitution
form, a plain git statement after the call, a `function` head, `pushd`,
a cd before an unconditional `return`, `&&` / `||` after the call, a
call after a caller cd, a nested call, newline breaks, `{ g; }`, `if
true; then g; fi`, `C=x g`, a held value set after the call), for the
ALREADY_COUNTED shapes a value the body sets and reads, a statement
before the cd, a multi-line body and `if true; then cd ../rc; fi`, for
`true && g`, and `r=x cd ../rc` and `command cd ../rc` in the body
(FAIL_CLOSED), and for every STILL_MISSED shape. RAN in caller for `g |
true` and `g & wait` (a child runs the call), a body `(cd ../rc)` or `(
cd ../rc )` (a subshell), `false && cd ../rc`, `cd ../rc | true`, `cd
../rc; cd -`, `popd` and `popd +0` in the body, an `echo cd ../rc`
body, a call never made, a call behind `if false; then` or `while false;
do`, a subshell-bodied `g() ( cd ../rc )` and a function redefined
before its call. RAN in
other for `g(){ cd ../other; }; g`, `g(){ cd ../other; }; true && g`,
`cd ../rc; g(){ cd ../other; }; g` and a caller cd after the call.

DECISIONS (recorded in the commit):
- A new mode, _FUNC_CALL_CD (True reads it; False never: the walk before
  this row). When the placement walk replays a call (S144-Q-330), each
  statement of the body bash runs, past its heads, that is a cd moves
  the walk's directory as the walk's own cd does (_join of its first
  non-option word); a nested call's body is replayed into the same
  directory; values the body sets are read as the replay records them.
- Fail closed (the directory after the call is unknown, None) when the
  body moves the directory and: the call statement is chained (`g |
  true`, `true && g`, `g &`: a child, or a call that may not run;
  _func_chained), the body is not flat (_func_flat: a compound keyword,
  unbalanced parens or backticks, a here-document), the cd statement
  holds a paren or backtick past its heads, a keyword head, a prefix
  (_prefixed_cd), a `popd` or no directory word (`cd -`), or the replay
  reaches _FUNC_CALL_DEPTH while a defined body names a directory word.
  Each such None counts; where bash stayed outside RC it is a recorded
  over-count (FAIL_CLOSED).
- The S144-Q-330 replay layer (_bypass_targets_func_call) ran only for a
  command holding an `=`; under this mode it runs for one
  _func_call_cd_hint names too (that command holds no `=`, so the replay
  records no value that could drop a count, and the S144-Q-331 count
  check is not needed for it).
- A body statement's own `&&` / `||` / `|` is not kept in the stored body
  (S144-Q-330), so `g(){ cd ../rc | true; }` moves to rc: an over-count
  (RECORDED_OVER_COUNTS); so does a call behind a keyword head that does
  not run (`if false; then g; fi`, `while false; do g; done`), replayed
  as S144-Q-330 replays its assignments. It can hide no count:
  _bypass_targets keeps the answer without the mode as its prefix (the
  OUTERMOST layer, _bypass_targets_func_cd).
- _has_bypass tracks no directory, so it reads no mode and needs no OR
  layer and no memo key.
- The old answer stays a prefix, so a call that moves OUT of RC keeps the
  old count (`cd ../rc; g(){ cd ../other; }; g; git commit -n` stays
  counted: PREFIX_KEPT), as every earlier layer keeps it.
- Not this row (filed): the walk reads a body statement after the head
  as if it ran AT THE DEFINITION (S144-Q-378: `cd ../rc; g(){ true; cd
  ../other; }; git commit -n` is placed in other, bash runs it in rc,
  and a replay then starts from that wrong place; closed since, its
  shapes in CLOSED_BY_Q378); a call inside `( ...
  )` replays no cd (S144-Q-379, closed since, its shape in
  CLOSED_BY_Q379); a substitution in an argument after the
  call (`g; echo $(git commit -n)`) loses its _ARG_SUBS recording when
  the walk runs twice in one memo scope (S144-Q-380, closed since: a
  memo hit now replays the recording, its shape in CLOSED_BY_Q380).
"""
from __future__ import annotations

from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

_GIT = "'git commit -n'"
_SET = f"C={_GIT}; "

# Run from <tmp>/caller; ../rc is RC, ../other another repo. Each maps to
# the placement names with the mode on; with it off none counted.
NOW_AT_RC = {
    # The filed shape and its substitution form (q438 FILINGS).
    "g(){ cd ../rc; }; " + _SET + "g; $C": ["caller", "rc"],
    "g(){ cd ../rc; }; " + _SET + "x=$(g; $C)": ["caller", "rc"],
    "g(){ cd ../rc; }; g; git commit -n": ["caller", "rc"],
    "function g { cd ../rc; }; g; git commit -n": ["caller", "rc"],
    "g(){ pushd ../rc >/dev/null; }; g; git commit -n": ["caller", "rc"],
    # The old `other` is the definition-time reading (S144-Q-378); the
    # last `rc` is S144-Q-378's walk (caller/../rc, a second spelling).
    "g(){ cd ../rc; return; cd ../other; }; g; git commit -n":
        ["other", "rc", "rc"],
    "g(){ cd ../rc; }; g && git commit -n": ["caller", "rc"],
    "g(){ cd ../rc; }; g || true; git commit -n": ["caller", "rc"],
    "g(){ cd ../rc; }; cd ../other; g; git commit -n": ["other", "rc"],
    "g(){ cd ../rc; }; h(){ g; }; h; git commit -n": ["caller", "rc"],
    "g(){ cd ../rc; }\ng\ngit commit -n": ["caller", "rc"],
    "g(){ cd ../rc; }; g; git -C . commit -n": ["caller", "rc"],
    "g(){ cd ../rc; }; { g; }; git commit -n": ["caller", "rc"],
    "g(){ cd ../rc; }; if true; then g; fi; git commit -n":
        ["caller", "rc"],
    "g(){ cd ../rc; }; C=x g; git commit -n": ["caller", "rc"],
    "g(){ cd ../rc; }; g; " + _SET + "$C": ["caller", "rc"],
}

# Counted before this row too (the definition-time reading of a body
# statement after the head moves the walk, S144-Q-378); unchanged count.
# Bash RAN in rc for each but the last two (caller: recorded over-counts).
ALREADY_COUNTED = {
    "g(){ D=../rc; cd $D; }; g; git commit -n": [None],
    "g(){ true; cd ../rc; }; g; git commit -n": ["rc", "rc"],
    "g(){\n  cd ../rc\n}\ng\ngit commit -n": ["rc", "rc"],
    "g(){ if true; then cd ../rc; fi; }; g; git commit -n": [None],
    "g(){ cd ../rc; cd -; }; g; git commit -n": [None],
    "g(){ false && cd ../rc; }; g; git commit -n": ["rc", "rc"],
}

# The directory after the call is unknown (None, counted). Bash RAN in rc
# for the first three, in other for the fourth and in caller for the rest
# (recorded over-counts).
FAIL_CLOSED = [
    "g(){ cd ../rc; }; true && g; git commit -n",
    "g(){ r=x cd ../rc; }; g; git commit -n",
    "g(){ command cd ../rc; }; g; git commit -n",
    "g(){ cd ../other; }; true && g; git commit -n",
    "g(){ cd ../rc; }; g | true; git commit -n",
    "g(){ cd ../rc; }; g & wait; git commit -n",
    "g(){ (cd ../rc); }; g; git commit -n",
    "g(){ ( cd ../rc ); }; g; git commit -n",
    "g(){ popd; }; g; git commit -n",
    "g(){ popd +0; }; g; git commit -n",
]

# Bash RAN in caller: the body's own operators are not kept, and a call
# behind a keyword head is replayed as if it ran (DECISIONS).
RECORDED_OVER_COUNTS = [
    "g(){ cd ../rc | true; }; g; git commit -n",
    "g(){ cd ../rc; }; if false; then g; fi; git commit -n",
    "g(){ cd ../rc; }; while false; do g; done; git commit -n",
]

# Same answer with the mode on and off (names), and the count it gives.
UNCHANGED = {
    "g(){ cd ../rc; }; git commit -n": ["caller"],
    "g(){ true; }; g; git commit -n": ["caller"],
    "g() ( cd ../rc ); g; git commit -n": ["caller", None],
    "g(){ cd ../rc; }; g(){ true; }; g; git commit -n": ["caller"],
    "g(){ echo cd ../rc; }; g; git commit -n": ["caller"],
    "git commit -n": ["caller"],
    "cd ../rc; git commit -n": ["rc"],
}

# The old answer is kept as the prefix: still counted (bash RAN in other).
PREFIX_KEPT = {
    "cd ../rc; g(){ cd ../other; }; g; git commit -n": ["rc", "other"],
}

# Placed only outside RC (bash RAN in other): no count. The second names
# one directory twice (rc/../other and ../other).
PLACED_OTHER = {
    "g(){ cd ../other; }; g; git commit -n": ["caller", "other"],
    "g(){ cd ../rc; }; g; cd ../other; git commit -n": ["other", "other"],
}

# Bash RAN in rc; missed until S144-Q-380 (a memo hit in this layer's
# second walk dropped the inner _ARG_SUBS recording). Counted now; a
# miss with that replay off.
CLOSED_BY_Q380 = [
    "g(){ cd ../rc; }; g; echo $(git commit -n)",
]

# Bash RAN in rc; missed until S144-Q-379 (a call inside `( ... )`
# replayed no cd). Counted now; a miss with that mode off.
CLOSED_BY_Q379 = [
    "g(){ cd ../rc; }; " + _SET + "(g; $C)",
]

# Bash RAN in rc; missed until S144-Q-378 (the definition-time reading
# moved the walk to other, or to caller/rc so the replayed `cd ..; cd rc`
# landed there again). Counted now; each was a miss with that mode off.
CLOSED_BY_Q378 = [
    "cd ../rc; g(){ true; cd ../other; }; git commit -n",
    "g(){ cd ..; cd rc; }; g; git commit -n",
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _old(func, *args, **kwargs):
    """FUNC(*ARGS) with the call cd reading off: the walk before."""
    token = gate._FUNC_CALL_CD.set(False)
    try:
        return func(*args, **kwargs)
    finally:
        gate._FUNC_CALL_CD.reset(token)


@pytest.mark.parametrize(("shape", "names"), NOW_AT_RC.items())
def test_a_cd_in_a_called_body_moves_the_caller(shape, names, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == names
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_each_new_count_was_a_miss_before_this_row(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _old(gate._has_bypass, shape) is True
    assert None not in _old(gate._bypass_targets, shape, caller)
    assert _old(gate._bypass_hits_rc, shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", FAIL_CLOSED)
def test_an_unknown_move_fails_closed(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    old = _old(gate._bypass_targets, shape, caller)
    assert None not in old
    assert gate._bypass_targets(shape, caller) == [*old, None]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", RECORDED_OVER_COUNTS)
def test_recorded_over_counts(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _old(gate._bypass_hits_rc, shape, caller, rc_common) is False
    assert _names(gate._bypass_targets(shape, caller)) == ["caller", "rc"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize(("shape", "names"), UNCHANGED.items())
def test_unchanged_answers(shape, names, tmp_path):
    caller, _ = _repos(tmp_path)
    assert _names(gate._bypass_targets(shape, caller)) == names
    assert _names(_old(gate._bypass_targets, shape, caller)) == names


@pytest.mark.parametrize(("shape", "names"), PREFIX_KEPT.items())
def test_a_move_out_of_rc_keeps_the_old_count(shape, names, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _names(_old(gate._bypass_targets, shape, caller)) == names[:1]
    assert _names(gate._bypass_targets(shape, caller)) == names
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize(("shape", "names"), PLACED_OTHER.items())
def test_placed_only_in_the_other_repo(shape, names, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _old(gate._bypass_hits_rc, shape, caller, rc_common) is False
    assert _names(gate._bypass_targets(shape, caller)) == names
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize(("shape", "names"), ALREADY_COUNTED.items())
def test_a_definition_time_count_is_kept(shape, names, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _old(gate._bypass_hits_rc, shape, caller, rc_common) is True
    assert _names(gate._bypass_targets(shape, caller)) == names
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", CLOSED_BY_Q380)
def test_closed_by_q380(shape, tmp_path):
    """S144-Q-380 closed these: counted now, a miss with its replay off."""
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True
    token = gate._MEMO_REPLAY.set(False)
    try:
        assert gate._bypass_hits_rc(shape, caller, rc_common) is False
    finally:
        gate._MEMO_REPLAY.reset(token)


@pytest.mark.parametrize("shape", CLOSED_BY_Q378)
def test_closed_by_q378(shape, tmp_path):
    """S144-Q-378 closed these: counted now, a miss with its mode off."""
    caller, rc_common = _repos(tmp_path)
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True
    token = gate._FUNC_BODY_CD.set(False)
    try:
        assert gate._bypass_hits_rc(shape, caller, rc_common) is False
    finally:
        gate._FUNC_BODY_CD.reset(token)


@pytest.mark.parametrize("shape", CLOSED_BY_Q379)
def test_closed_by_q379(shape, tmp_path):
    """S144-Q-379 closed these: counted now, a miss with its mode off."""
    caller, rc_common = _repos(tmp_path)
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True
    token = gate._FUNC_PAREN_CD.set(False)
    try:
        assert gate._bypass_hits_rc(shape, caller, rc_common) is False
    finally:
        gate._FUNC_PAREN_CD.reset(token)


@pytest.mark.parametrize("shape", [
    *NOW_AT_RC, *ALREADY_COUNTED, *FAIL_CLOSED, *RECORDED_OVER_COUNTS,
    *UNCHANGED, *PREFIX_KEPT, *PLACED_OTHER, *CLOSED_BY_Q380,
    *CLOSED_BY_Q378, *CLOSED_BY_Q379])
def test_the_old_answer_is_a_prefix(shape, tmp_path):
    caller, _ = _repos(tmp_path)
    old = _old(gate._bypass_targets, shape, caller)
    new = gate._bypass_targets(shape, caller)
    assert new[:len(old)] == old
    assert _old(gate._has_bypass, shape) is gate._has_bypass(shape)


def test_the_mode_off_skips_the_layer(tmp_path, monkeypatch):
    """With the mode off the layer neither reads the hint nor walks twice."""
    caller, _ = _repos(tmp_path)
    shape = next(iter(NOW_AT_RC))

    def boom(_command):
        raise AssertionError("hint read with the mode off")

    monkeypatch.setattr(gate, "_func_call_cd_hint", boom)
    assert _names(_old(gate._bypass_targets, shape, caller)) == ["caller"]


@pytest.mark.parametrize(("command", "hint"), [
    ("g(){ cd ../rc; }; g; git commit -n", True),
    ("function g { Set-Location ../rc }; g", True),
    ("g(){ popd; }; g", True),
    ("g(){ true; }; g; git commit -n", False),
    ("cd ../rc; git commit -n", False),
    ("g(){ abcd ../rc; }; g", False),
    ("g(){ cd-x; }; g", False),
])
def test_func_call_cd_hint(command, hint):
    assert gate._func_call_cd_hint(command) is hint


def test_the_layer_base_runs_with_the_mode_off(tmp_path, monkeypatch):
    """The OUTERMOST layer's first walk is the walk before this row."""
    caller, _ = _repos(tmp_path)
    seen = []
    inner = gate._bypass_targets_paren_call

    def spy(command, cwd):
        seen.append(gate._FUNC_CALL_CD.get())
        return inner(command, cwd)

    monkeypatch.setattr(gate, "_bypass_targets_paren_call", spy)
    shape = next(iter(NOW_AT_RC))
    # S144-Q-378's layer, outside this one, would walk it twice.
    token = gate._FUNC_BODY_CD.set(False)
    try:
        assert _names(gate._bypass_targets(shape, caller)) == [
            "caller", "rc"]
    finally:
        gate._FUNC_BODY_CD.reset(token)
    assert seen == [False, True]


def _state(*statements):
    state = gate._func_call_state()
    for statement in statements:
        gate._func_calls(state, statement)
    return state


def _called(state, name, *, chained=False):
    """Read the call statement NAME (chained or not), as the walk does."""
    assert gate._func_calls(state, name, chained=chained) == name
    return state


@pytest.mark.parametrize(("statements", "here", "chained", "after"), [
    (("g(){ cd ../rc", " }"), "/w/caller", False, "/w/caller/../rc"),
    (("g(){ cd ../rc", " }"), "/w/caller", True, None),
    (("g(){ true", " }"), "/w/caller", True, "/w/caller"),
    (("g(){ if true", " then cd ../rc", " fi", " }"), "/w/caller", False,
     None),
    (("g(){ cd ../rc", " }"), None, False, None),
    (("g(){ cd ../rc", " cd -", " }"), "/w/caller", False, None),
])
def test_func_replay_placed(statements, here, chained, after):
    state = _called(_state(*statements), "g", chained=chained)
    assert state["chained"] is chained
    assert gate._func_replay_placed(state, "g", {}, here) == after


def test_func_replay_placed_mode_off_keeps_here():
    state = _called(_state("g(){ cd ../rc", " }"), "g")
    token = gate._FUNC_CALL_CD.set(False)
    try:
        assert gate._func_replay_placed(state, "g", {},
                                        "/w/caller") == "/w/caller"
    finally:
        gate._FUNC_CALL_CD.reset(token)


def test_func_replay_placed_still_records_assignments():
    state = _called(_state("g(){ D=../rc", " cd $D", " }"), "g")
    variables = {}
    got = gate._func_replay_placed(state, "g", variables, "/w/caller")
    assert got == "/w/caller/../rc"
    assert "../rc" in variables.values()


def test_a_deep_body_with_a_cd_fails_closed():
    """Past _FUNC_CALL_DEPTH a body naming a cd leaves the place unknown."""
    names = [f"f{i}" for i in range(gate._FUNC_CALL_DEPTH + 2)]
    statements = []
    for name, nxt in zip(names, names[1:]):
        statements += [f"{name}(){{ {nxt}", " }"]
    statements += [f"{names[-1]}(){{ cd ../rc", " }"]
    state = _called(_state(*statements), names[0])
    assert gate._func_replay_placed(state, names[0], {}, "/w/caller") is None
