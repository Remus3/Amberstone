r"""S144-Q-380 (and S144-Q-406): a _has_bypass memo hit replays what the
walk it stands for recorded, so `g(){ cd ../rc; }; g; echo $(git commit
-n)` counts at RC.

The recording layers of _bypass_targets (S144-Q-269 onward: _ARG_SUBS,
_SUB_AWARE, _BRANCH_FINAL and the rest) set a fresh list, walk, and run
the walk with their reading only when the list came back non-empty. The
list is filled inside _has_bypass_walk, under _memo_has_bypass, whose key
reads each such mode as "recording" whatever list it holds. An outer
layer whose mode the key does not read (S144-Q-359's _FUNC_CALL_CD,
S144-Q-379's _FUNC_PAREN_CD) walks the command twice in one memo scope:
the second walk's recording layers hit the entries the first walk made,
nothing reached their fresh lists, and the reading they gate never ran
(a MISS at RC, fail open). With the memo off, both filed shapes counted.

Measured with Git Bash 5.2.37 (a `touch RAN` twin of each shape, a fresh
directory each, run from <tmp>/caller): RAN in rc for every NOW_AT_RC
shape; RAN in caller for `g | true; echo $(...)` (a child runs the
call) and for a call after the substitution; RAN in other for a body
that moves to other.

DECISIONS (recorded in the commit):
- A memo entry keeps, for each recording mode the key reads as
  "recording" (_MEMO_RECORDERS), what the walk appended to its list, and
  a hit appends it again (as S144-Q-266 does for _CUT_SEEN). So a
  recording walk records the same with the memo as without it: the
  answer is the unmemoized walk's answer.
- A new mode, _MEMO_REPLAY (True replays; False never: the memo before
  this row). It changes no _has_bypass answer, so the key does not read
  it.
- The old answer stays a prefix: the replay only fills a list a layer
  would otherwise see empty, and each layer keeps its own base whole.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

_G = "g(){ cd ../rc; }; "
_GIT = "git commit -n"

# Run from <tmp>/caller; ../rc is RC, ../other another repo. Each maps to
# the placement names with the replay on; with it off none counted.
NOW_AT_RC = {
    # The filed shape (q453 FILINGS, q359 STILL_MISSED).
    _G + "g; echo $(" + _GIT + ")": ["caller", "rc"],
    # S144-Q-406 (q472 FILINGS, q379 STILL_MISSED).
    _G + "x=$( (g; " + _GIT + ") )": ["caller", "rc"],
    _G + "g; echo $(" + _GIT + "); true": ["caller", "rc"],
    _G + "(g; echo $(" + _GIT + "))": ["caller", "rc"],
    _G + "C='" + _GIT + "'; g; echo $($C)": ["caller", "rc"],
}

# Counted before this row too; unchanged.
ALREADY_COUNTED = {
    _G + "echo $(g; " + _GIT + ")": ["caller", "rc"],
    "cd ../rc; echo $(" + _GIT + ")": ["rc"],
}

# Bash RAN in caller (a child runs the call): the walk's directory after
# the call is unknown, so it fails closed (S144-Q-359's _func_chained), a
# recorded over-count the lost recording hid until now.
FAIL_CLOSED = [
    _G + "g | true; echo $(" + _GIT + ")",
]

# Placed only outside RC: bash RAN in caller (the call comes after) and
# in other.
NOT_AT_RC = {
    _G + "echo $(" + _GIT + "); g": ["caller"],
    "g(){ cd ../other; }; g; echo $(" + _GIT + ")": ["caller", "other"],
}

_SHAPES = [*NOW_AT_RC, *ALREADY_COUNTED, *FAIL_CLOSED, *NOT_AT_RC]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _old(func, *args):
    """FUNC(*ARGS) with the replay off: the memo before this row."""
    token = gate._MEMO_REPLAY.set(False)
    try:
        return func(*args)
    finally:
        gate._MEMO_REPLAY.reset(token)


def _unmemoized(func, *args, monkeypatch):
    """FUNC(*ARGS) with every _has_bypass walk run (no memo hit)."""
    def walk(command, depth, extra, expand, late, seed):
        return gate._has_bypass_walk(command, depth, extra, expand, late,
                                     seed)

    with monkeypatch.context() as patch:
        patch.setattr(gate, "_memo_has_bypass", walk)
        return func(*args)


@pytest.mark.parametrize(("shape", "names"), NOW_AT_RC.items())
def test_a_memo_hit_keeps_the_recording(shape, names, tmp_path):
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


@pytest.mark.parametrize(("shape", "names"), ALREADY_COUNTED.items())
def test_already_counted_shapes_keep_their_answer(shape, names, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _names(gate._bypass_targets(shape, caller)) == names
    assert _names(_old(gate._bypass_targets, shape, caller)) == names
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", FAIL_CLOSED)
def test_an_unknown_move_now_fails_closed(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    old = _old(gate._bypass_targets, shape, caller)
    assert _names(old) == ["caller"]
    assert gate._bypass_targets(shape, caller) == [*old, None]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize(("shape", "names"), NOT_AT_RC.items())
def test_placed_only_outside_rc(shape, names, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _names(gate._bypass_targets(shape, caller)) == names
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", _SHAPES)
def test_the_answer_is_the_unmemoized_answer(shape, tmp_path, monkeypatch):
    caller, _ = _repos(tmp_path)
    plain = _unmemoized(gate._bypass_targets, shape, caller,
                        monkeypatch=monkeypatch)
    assert gate._bypass_targets(shape, caller) == plain


@pytest.mark.parametrize("shape", _SHAPES)
def test_the_old_answer_is_a_prefix(shape, tmp_path):
    caller, _ = _repos(tmp_path)
    old = _old(gate._bypass_targets, shape, caller)
    new = gate._bypass_targets(shape, caller)
    assert new[:len(old)] == old
    assert _old(gate._has_bypass, shape) is gate._has_bypass(shape)


def _walk_twice(var, statement):
    """Two _memo_has_bypass walks of STATEMENT in one memo scope, each with
    a fresh list in VAR; the two lists."""
    first, second = [], []

    def run():
        for seen in (first, second):
            token = var.set(seen)
            try:
                gate._memo_has_bypass(statement, 0, True, True, True, ())
            finally:
                var.reset(token)

    gate._memo_scope(run)
    return first, second


def test_a_hit_appends_what_the_miss_recorded():
    first, second = _walk_twice(gate._ARG_SUBS, "echo $(" + _GIT + ")")
    assert first == ["arg"]
    assert second == first


def test_a_hit_replays_only_what_the_walk_appended():
    """An item the list held before the stored walk is not replayed."""
    first, second = ["before"], ["other"]

    def run():
        for seen in (first, second):
            token = gate._ARG_SUBS.set(seen)
            try:
                gate._memo_has_bypass("echo $(" + _GIT + ")", 0, True, True,
                                      True, ())
            finally:
                gate._ARG_SUBS.reset(token)

    gate._memo_scope(run)
    assert first == ["before", "arg"]
    assert second == ["other", "arg"]


def test_a_hit_with_the_replay_off_records_nothing():
    first, second = _old(_walk_twice, gate._ARG_SUBS,
                         "echo $(" + _GIT + ")")
    assert first == ["arg"]
    assert second == []


def test_a_hit_replays_branch_alternatives_in_order():
    statement = ("if x; then C='" + _GIT + "'; else C=x; fi; $C")
    first, second = _walk_twice(gate._BRANCH_FINAL, statement)
    assert first
    assert all(isinstance(item, tuple) for item in first)
    assert second == first


def test_a_nested_hit_reaches_the_enclosing_entry():
    """An inner hit's replay lands in the list while the outer entry is
    measured, so a later hit on the outer entry replays it too."""
    inner = "echo $(" + _GIT + ")"
    outer = "true; " + inner
    lists = [[], [], []]

    def run():
        for seen, command in zip(lists, (inner, outer, outer)):
            token = gate._ARG_SUBS.set(seen)
            try:
                gate._memo_has_bypass(command, 0, True, True, True, ())
            finally:
                gate._ARG_SUBS.reset(token)

    gate._memo_scope(run)
    assert lists[0] == ["arg"]
    assert lists[1]
    assert lists[2] == lists[1]


def test_a_hit_on_a_non_recording_entry_records_nothing():
    """A walk with the mode True stores nothing to replay."""
    seen = []

    def run():
        gate._memo_has_bypass("echo $(" + _GIT + ")", 0, True, True, True,
                              ())
        token = gate._ARG_SUBS.set(seen)
        try:
            gate._memo_has_bypass("echo $(" + _GIT + ")", 0, True, True,
                                  True, ())
        finally:
            gate._ARG_SUBS.reset(token)

    gate._memo_scope(run)
    assert seen == ["arg"]


_SOURCE = Path(gate.__file__).read_text(encoding="utf-8")


def test_every_recording_layer_mode_is_replayed():
    """Each mode a _bypass_targets / _has_bypass layer records into (its
    `token = <MODE>.set(seen)`) is replayed, except _HIT_BODIES, which
    only the placement walk reads (no memo)."""
    layered = set(re.findall(r"(?<!\w)token = (_[A-Z_]+)\.set\(seen\)",
                             _SOURCE))
    assert len(layered) >= 30
    replayed = {name for name in dir(gate)
                if any(getattr(gate, name) is var
                       for var in gate._MEMO_RECORDERS)}
    assert layered == replayed
    assert len(gate._MEMO_RECORDERS) == len(replayed)


def test_every_replayed_mode_is_keyed_as_recording():
    """A hit replays only into a list the stored walk also recorded into:
    the key reads each replayed mode as "recording"."""
    body = _SOURCE.split("def _memo_has_bypass(", 1)[1]
    body = body.split("\ndef ", 1)[0]
    for var in gate._MEMO_RECORDERS:
        name = next(n for n in dir(gate) if getattr(gate, n) is var)
        local = re.search(r"(\w+) = " + re.escape(name) + r"\.get\(\)", body)
        assert local, name
        assert re.search(r"\b" + local.group(1) + r"\b if isinstance\(",
                         body), name
