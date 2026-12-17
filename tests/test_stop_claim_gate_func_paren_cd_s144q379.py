r"""S144-Q-379: a call inside `( ... )` moves the rest of that subshell by
the cd statements of the `{` body it runs, so `g(){ cd ../rc; }; C='git
commit -n'; (g; $C)` counts at RC.

S144-Q-359 replays a called body's cd into the placement walk
(_func_replay_placed), but only for a call _func_calls names. A call in
the statement a subshell `(` opens (`(g`) is recorded as "parencall"
(S144-Q-357 (c)) and no name is returned for it, so nothing was
replayed: the walk kept the caller's directory for the rest of the
subshell and placed the commit where the caller started (a MISPLACEMENT,
so a MISS at RC, fail open).

Measured with Git Bash 5.2.37 (a `touch RAN` twin of each shape, a fresh
directory each, run from <tmp>/caller): RAN in rc for every NOW_AT_RC
shape (the filed shape, a plain git statement after the call, blanks
inside the parens, `&&` / `||` after the call, a newline break, a
substitution `x=$( (g; ...) )`, `then` / `!` / `time` heads, a prefix
assignment `C=x g`, a nested `( ... )` after the call) and for the
CLOSED_BY_Q470 shape; RAN in caller for every STAYS_AT_CALLER shape (the
subshell's cd ends at its `)`: `(g); ...`, `(g; true); ...`, `(g; true)
&& ...`, `(g &); ...`) and for the RECORDED_OVER_COUNTS shapes (a child
runs the call); RAN in other for `(g; cd ../other; ...)`; RAN in both rc
and other for `cd ../other; ...; (g; git commit -n); git commit -n`; RAN
nowhere for `((g; ...))` (an arithmetic command).

DECISIONS (recorded in the commit):
- A new mode, _FUNC_PAREN_CD (True reads it; False never: the walk
  before this row). _func_paren_record records, as "parenopen", the
  depth of the parens left open (_paren_track's "parens") when the call
  is to a `{` body (not a subshell body: its cd never leaves it) and is
  made in a statement a subshell `(` opens and leaves open (`(g`, not
  `(g)`). The placement walk then replays that call as it replays a
  named one (S144-Q-359: its cd and its assignments, None when the call
  statement is chained), and when a later statement leaves fewer parens
  open than that depth (the subshell's `)`), HERE is put back to what it
  was before the call's statement.
- Read only while S144-Q-330, S144-Q-357 (c) and S144-Q-359 are on
  (_FUNC_CALL, _FUNC_PAREN_CALL, _FUNC_CALL_CD): with no cd replay the
  call would replay assignments only.
- The replayed assignments are kept past the `)`, as the walk keeps a
  subshell's own (`(C=x); $C`): an over-count at worst, never a dropped
  count (the old answer is the prefix).
- _has_bypass tracks no directory, so it reads no mode and needs no OR
  layer and no memo key; _bypass_targets keeps the answer without it as
  its prefix (the OUTERMOST layer, _bypass_targets_func_paren_cd).
- Not this row (filed): a function head right after a subshell `(`
  (`(h(){ g; }; h; git commit -n)`) defines nothing, so the call to it
  replays nothing (S144-Q-405; closed by S144-Q-470, which reads the
  head: the shape moves to CLOSED_BY_Q470, and `(h(){ g; }; git commit
  -n)` to GROUP_HEAD_OVER, as its top-level twin `h(){ g; }; git commit
  -n` reads). A substitution `x=$( (g; ...) )` was
  missed by a memo hit (S144-Q-406, closed since by S144-Q-380, its
  shape in CLOSED_BY_Q380).
"""
from __future__ import annotations

from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

_G = "g(){ cd ../rc; }; "

# Run from <tmp>/caller; ../rc is RC, ../other another repo. Each maps to
# the placement names with the mode on; with it off none counted.
NOW_AT_RC = {
    # The filed shape (q453 FILINGS, q359 STILL_MISSED).
    _G + "C='git commit -n'; (g; $C)": ["caller", "rc"],
    _G + "(g; git commit -n)": ["caller", "rc"],
    _G + "( g; git commit -n )": ["caller", "rc"],
    _G + "(g && git commit -n)": ["caller", "rc"],
    _G + "(g || true; git commit -n)": ["caller", "rc"],
    _G + "(g\ngit commit -n)": ["caller", "rc"],
    _G + "if true; then (g; git commit -n); fi": ["caller", "rc"],
    _G + "! (g; git commit -n)": ["caller", "rc"],
    _G + "time (g; git commit -n)": ["caller", "rc"],
    _G + "(C=x g; git commit -n)": ["caller", "rc"],
    _G + "(g; (git commit -n))": ["caller", "rc"],
    _G + "( { g; }; git commit -n )": ["caller", "rc"],
    _G + "(g x; git commit -n)": ["caller", "rc"],
    "function g { cd ../rc; }; (g; git commit -n)": ["caller", "rc"],
    "cd ../other; " + _G + "(g; git commit -n); git commit -n":
        ["other", "other", "rc"],
}

# Bash RAN in caller: the subshell's cd ends at its `)`. Same answer with
# the mode on and off, no count.
STAYS_AT_CALLER = [
    _G + "(g); git commit -n",
    _G + "(g; true); git commit -n",
    _G + "(g; true) && git commit -n",
    _G + "(g &); git commit -n",
    _G + "( (g; true); git commit -n )",
]

# S144-Q-470: a function head in front of the call opens h's body, read
# as its top-level twin `h(){ g; }; git commit -n` is: g's cd is placed
# for the body's statement too (counted at rc, fail closed; bash runs
# the commit in caller). Before S144-Q-470 the `(` hid the head.
GROUP_HEAD_OVER = [
    _G + "(h(){ g; }; git commit -n)",
]

# The directory after the call is unknown (None, counted), as for the
# same call outside the parens (`g ../rc; git commit -n`). Bash RAN in rc.
FAIL_CLOSED = [
    "g(){ cd $1; }; (g ../rc; git commit -n)",
]

# The directory after the call is unknown (None, counted): a child runs
# the call (_func_chained). Bash RAN in caller: recorded over-counts.
RECORDED_OVER_COUNTS = [
    _G + "(g | true; git commit -n)",
    _G + "(g & wait; git commit -n)",
]

# Same answer with the mode on and off (names).
UNCHANGED = {
    # A subshell body: its cd never leaves it (bash RAN in caller).
    "g() ( cd ../rc ); (g; git commit -n)": ["caller", None],
    # An arithmetic command calls nothing (bash RAN nowhere).
    _G + "((g; git commit -n))": ["caller"],
    # A call the old walk names already (bash RAN in rc).
    _G + "(if true; then g; fi; git commit -n)": ["caller", "rc"],
    # No call in the parens.
    _G + "(true; git commit -n)": ["caller"],
    "(cd ../rc; git commit -n)": ["rc"],
    "git commit -n": ["caller"],
}

# Placed only outside RC (bash RAN in other): no count. The new walk names
# other a second time (caller/../rc/../other).
PLACED_OTHER = {
    _G + "(g; cd ../other; git commit -n)": ["other", "other"],
}

# The old answer is kept as the prefix: the old walk's own subshell cd
# leaks past its `)` (bash RAN in caller, an over-count before this row);
# the new walk puts HERE back at the close.
PREFIX_KEPT = {
    _G + "(g; cd ../rc); git commit -n": ["rc", "caller"],
}

# Bash RAN in rc; missed until S144-Q-470 (S144-Q-405: a function head
# right after a subshell `(` defined nothing).
CLOSED_BY_Q470 = [
    _G + "(h(){ g; }; h; git commit -n)",
]

# Bash RAN in rc; missed until S144-Q-380 (S144-Q-406: a memo hit in the
# S144-Q-359 layer's second walk dropped the inner recording, so no walk
# with this row's reading ran). Counted now; a miss with that replay off.
CLOSED_BY_Q380 = [
    _G + "x=$( (g; git commit -n) )",
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _q470_off(func, *args, **kwargs):
    """FUNC(*ARGS) with S144-Q-470's reading (_FUNC_CALL_WORDS) off."""
    token = gate._FUNC_CALL_WORDS.set(False)
    try:
        return func(*args, **kwargs)
    finally:
        gate._FUNC_CALL_WORDS.reset(token)


def _old(func, *args, **kwargs):
    """FUNC(*ARGS) with this row's reading off: the walk before."""
    token = gate._FUNC_PAREN_CD.set(False)
    try:
        return func(*args, **kwargs)
    finally:
        gate._FUNC_PAREN_CD.reset(token)


@pytest.mark.parametrize(("shape", "names"), NOW_AT_RC.items())
def test_a_call_in_parens_moves_the_rest_of_the_subshell(shape, names,
                                                         tmp_path):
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


@pytest.mark.parametrize("shape", STAYS_AT_CALLER)
def test_the_move_ends_at_the_subshell_close(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _names(gate._bypass_targets(shape, caller)) == ["caller"]
    assert _names(_old(gate._bypass_targets, shape, caller)) == ["caller"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", GROUP_HEAD_OVER)
def test_a_group_head_body_reads_as_its_top_level_twin(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _names(gate._bypass_targets(shape, caller)) == ["caller", "rc"]
    twin = shape.replace("(h(){", "h(){").replace("-n)", "-n")
    assert _names(gate._bypass_targets(twin, caller)) == ["caller", "rc"]
    assert _names(_q470_off(gate._bypass_targets, shape, caller)) == [
        "caller"]


@pytest.mark.parametrize("shape", RECORDED_OVER_COUNTS)
def test_recorded_over_counts(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _old(gate._bypass_hits_rc, shape, caller, rc_common) is False
    assert _names(gate._bypass_targets(shape, caller)) == ["caller", None]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", FAIL_CLOSED)
def test_an_unknown_move_fails_closed(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    old = _old(gate._bypass_targets, shape, caller)
    assert None not in old
    assert gate._bypass_targets(shape, caller) == [*old, None]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize(("shape", "names"), PLACED_OTHER.items())
def test_placed_only_in_the_other_repo(shape, names, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _old(gate._bypass_hits_rc, shape, caller, rc_common) is False
    assert _names(gate._bypass_targets(shape, caller)) == names
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize(("shape", "names"), PREFIX_KEPT.items())
def test_an_old_over_count_is_kept(shape, names, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _names(_old(gate._bypass_targets, shape, caller)) == names[:1]
    assert _names(gate._bypass_targets(shape, caller)) == names
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize(("shape", "names"), UNCHANGED.items())
def test_unchanged_answers(shape, names, tmp_path):
    caller, _ = _repos(tmp_path)
    assert _names(gate._bypass_targets(shape, caller)) == names
    assert _names(_old(gate._bypass_targets, shape, caller)) == names


@pytest.mark.parametrize("shape", CLOSED_BY_Q470)
def test_closed_by_q470(shape, tmp_path):
    """S144-Q-470 closed these: counted now, a miss with its mode off."""
    caller, rc_common = _repos(tmp_path)
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True
    assert _q470_off(gate._bypass_hits_rc, shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", CLOSED_BY_Q380)
def test_closed_by_q380(shape, tmp_path):
    """S144-Q-380 closed these: counted now, a miss with its replay off."""
    caller, rc_common = _repos(tmp_path)
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True
    token = gate._MEMO_REPLAY.set(False)
    try:
        assert gate._bypass_hits_rc(shape, caller, rc_common) is False
    finally:
        gate._MEMO_REPLAY.reset(token)


@pytest.mark.parametrize("shape", [
    *NOW_AT_RC, *STAYS_AT_CALLER, *FAIL_CLOSED, *RECORDED_OVER_COUNTS,
    *UNCHANGED, *PLACED_OTHER, *PREFIX_KEPT,
    *CLOSED_BY_Q380, *CLOSED_BY_Q470, *GROUP_HEAD_OVER])
def test_the_old_answer_is_a_prefix(shape, tmp_path):
    caller, _ = _repos(tmp_path)
    old = _old(gate._bypass_targets, shape, caller)
    new = gate._bypass_targets(shape, caller)
    assert new[:len(old)] == old
    assert _old(gate._has_bypass, shape) is gate._has_bypass(shape)


@pytest.mark.parametrize("mode", [
    "_FUNC_PAREN_CD", "_FUNC_CALL", "_FUNC_CALL_CD"])
def test_the_filed_shape_needs_every_mode(mode, tmp_path):
    """Each mode off reads the filed shape as the walk before this row."""
    caller, rc_common = _repos(tmp_path)
    shape = next(iter(NOW_AT_RC))
    var = getattr(gate, mode)
    token = var.set(False)
    try:
        assert gate._bypass_hits_rc(shape, caller, rc_common) is False
    finally:
        var.reset(token)


@pytest.mark.parametrize("shape", list(NOW_AT_RC)[:2])
def test_the_paren_call_mode_is_not_needed(shape, tmp_path):
    """S144-Q-357 (c)'s own layer walks only a command holding a `$`, so
    this reading records the call with that mode off too."""
    caller, rc_common = _repos(tmp_path)
    token = gate._FUNC_PAREN_CALL.set(False)
    try:
        assert gate._bypass_hits_rc(shape, caller, rc_common) is True
    finally:
        gate._FUNC_PAREN_CALL.reset(token)


def test_the_mode_off_skips_the_layer(tmp_path, monkeypatch):
    """With the mode off the layer neither reads the hint nor walks twice."""
    caller, _ = _repos(tmp_path)

    def boom(_command):
        raise AssertionError("hint read with the mode off")

    monkeypatch.setattr(gate, "_func_paren_cd_hint", boom)
    shape = next(iter(NOW_AT_RC))
    assert _names(_old(gate._bypass_targets, shape, caller)) == ["caller"]


def test_the_layer_base_runs_with_the_mode_off(tmp_path, monkeypatch):
    """The OUTERMOST layer's first walk is the walk before this row."""
    caller, _ = _repos(tmp_path)
    seen = []
    inner = gate._bypass_targets_func_body_cd

    def spy(command, cwd):
        seen.append(gate._FUNC_PAREN_CD.get())
        return inner(command, cwd)

    monkeypatch.setattr(gate, "_bypass_targets_func_body_cd", spy)
    shape = next(iter(NOW_AT_RC))
    assert _names(gate._bypass_targets(shape, caller)) == ["caller", "rc"]
    assert seen == [False, True]


def test_an_unhinted_command_walks_once(tmp_path, monkeypatch):
    """A command with no paren call is not walked a second time."""
    caller, _ = _repos(tmp_path)
    seen = []
    inner = gate._bypass_targets_func_body_cd

    def spy(command, cwd):
        seen.append(gate._FUNC_PAREN_CD.get())
        return inner(command, cwd)

    monkeypatch.setattr(gate, "_bypass_targets_func_body_cd", spy)
    assert _names(gate._bypass_targets(_G + "g; git commit -n",
                                       caller)) == ["caller", "rc"]
    assert seen == [False]


@pytest.mark.parametrize(("command", "hint"), [
    (_G + "(g; git commit -n)", True),
    (_G + "x=$( (g; git commit -n) )", True),
    (_G + "( { g; }; git commit -n )", True),
    ("function g { Set-Location ../rc }; (g)", True),
    (_G + "g; git commit -n", False),
    ("g(){ true; }; (g; git commit -n)", False),
    ("(cd ../rc; git commit -n)", False),
    (_G + "x=$(g; git commit -n)", False),
])
def test_func_paren_cd_hint(command, hint):
    assert gate._func_paren_cd_hint(command) is hint


def _state(*statements):
    state = gate._func_call_state()
    for statement in statements:
        gate._func_calls(state, statement)
    return state


@pytest.mark.parametrize(("define", "statement", "parenopen"), [
    ("g(){ cd ../rc", "(g", ("g", 1)),
    ("g(){ cd ../rc", "( (g", ("g", 2)),
    ("g(){ cd ../rc", "(C=x g", ("g", 1)),
    ("g(){ cd ../rc", "then (g", ("g", 1)),
    ("g(){ cd ../rc", "(g $(true) x", ("g", 1)),
    ("g(){ cd ../rc", "(g)", None),
    ("g(){ cd ../rc", "(g x) y", None),
    ("g(){ cd ../rc", "(h", None),
    ("g(){ cd ../rc", "( { g", ("g", 1)),
    ("g(){ cd ../rc", "(h(){ g", None),
    ("g(){ cd ../rc", "g", None),
    ("g() ( cd ../rc )", "(g", None),
])
def test_parenopen_is_recorded(define, statement, parenopen):
    state = _state(define, "}")
    # S144-Q-470: `(h(){ g` opens h's body, whose statement names g.
    assert (gate._func_calls(state, statement) is None
            or statement in {"g", "(h(){ g"})
    assert state["parenopen"] == parenopen


def test_parenopen_is_cleared_by_the_next_statement():
    state = _state("g(){ cd ../rc", "}", "(g")
    assert state["parenopen"] == ("g", 1)
    gate._func_calls(state, " true)")
    assert state["parenopen"] is None
    assert state["parens"] == []


def test_a_fresh_state_holds_no_parenopen():
    assert gate._func_call_state()["parenopen"] is None


@pytest.mark.parametrize("paren_call", [True, False])
def test_parenopen_records_the_words_passed(paren_call):
    """The words are recorded by this row's record itself (S144-Q-357
    (c)'s record sets them only with its own mode on)."""
    state = _state("g(){ cd $1", "}")
    token = gate._FUNC_PAREN_CALL.set(paren_call)
    try:
        gate._func_calls(state, "(g ../rc")
    finally:
        gate._FUNC_PAREN_CALL.reset(token)
    assert state["parenopen"] == ("g", 1)
    assert state["args"] == ("../rc",)


def test_the_mode_off_records_no_parenopen():
    """With this row's mode off and S144-Q-357 (c)'s on, the paren call is
    recorded as before and no parenopen is."""
    token = gate._FUNC_PAREN_CD.set(False)
    try:
        state = _state("g(){ cd ../rc", "}", "(g")
    finally:
        gate._FUNC_PAREN_CD.reset(token)
    assert state["parencall"] == ("g", False)
    assert state["parenopen"] is None


@pytest.mark.parametrize("paren_call", [True, False])
def test_parenopen_is_recorded_with_the_paren_call_mode_on_or_off(
        paren_call):
    token = gate._FUNC_PAREN_CALL.set(paren_call)
    try:
        state = _state("g(){ cd ../rc", "}", "(g")
    finally:
        gate._FUNC_PAREN_CALL.reset(token)
    assert state["parenopen"] == ("g", 1)
    assert state["parens"] == [True]


def test_the_mode_off_records_and_tracks_nothing():
    """With both paren modes off the record is the walk before both."""
    tokens = (gate._FUNC_PAREN_CALL.set(False), gate._FUNC_PAREN_CD.set(False))
    try:
        state = _state("g(){ cd ../rc", "}", "(g")
    finally:
        gate._FUNC_PAREN_CD.reset(tokens[1])
        gate._FUNC_PAREN_CALL.reset(tokens[0])
    assert state["parenopen"] is None
    assert state["parens"] == []
