r"""S144-Q-386: a called body's commit is placed from the directory the
call runs it in, moved by the body's own earlier cd, so `f(){ cd
../rc; git commit -n; }; f` is placed at RC.

The call-time body walk (S144-Q-342, _func_body_placed: the body's text
walked from the walk's directory AT THE CALL) already placed such a
commit at rc, but _bypass_targets kept that walk's targets only for a
command reading a held value (_func_call_body_hint: an `=` and a `$`).
Every other command kept only the definition-time placement, and since
S144-Q-378 a body cd moves nothing there, so the commit was placed in
the caller: a MISS at RC, fail open. The S144-Q-357 shapes (a subshell
body, a call behind prefix words, a call in `( ... )`) and the S144-Q-377
case arm missed the same way.

Measured with Git Bash 5.2.37 (a `touch RAN` twin of each shape, a fresh
directory each, run from <tmp>/caller): RAN in rc for every NOW_AT_RC
and STILL_MISSED shape; in other, the caller or nowhere for every
PLACED_OTHER, CHILD_CD and BASE_WALK_CD shape; nowhere for the
DESIGN_OVER_COUNTS shapes (but in rc for the `f; f` twin of the base walk
shape). The PowerShell shapes were measured with Windows PowerShell 5.1
(`New-Item RAN` in place of the commit): RAN in rc.

DECISIONS (recorded in the commit):
- A new mode, _FUNC_BODY_PLACE (True reads it; False never: the walk
  before this row), read by one OUTERMOST layer,
  _bypass_targets_func_body_place. For a command with a function head
  and a directory word (_func_body_place_hint), it appends the targets
  of ONE _placed walk with every reading on, recording only what the
  call-time body walks add (_func_body_call_targets, _FUNC_BODY_SEEN).
  No _has_bypass layer reads it: _has_bypass places nothing.
- Not by widening the inner call-body layers' hints (the first design):
  their mode-on walks run inside the bases of the S144-Q-359, S144-Q-378
  and S144-Q-379 layers, where a directory reading is off, so `f(){ git
  commit -n; cd ../rc; }; f` reached its call in rc and counted (bash:
  caller; verifier round 2, BASE_WALK_CD).
- The old answer stays a prefix, so the definition-time placement is
  kept: `cd ../rc; f(){ cd ../other; git commit -n; }; f` keeps its
  count though bash ran it in other (KEPT_OVER_COUNTS, fail closed).
- The layer appends no None. A body cd the call-time walk cannot follow
  (`cd "$(echo ../rc)"`, `cd "$D"` with D unset, `popd`) keeps the
  answer before this row, where it counted nothing: STILL_MISSED and
  PLACED_OTHER, filed S144-Q-414 (alternative: keep the None, fail
  closed, but a new count for `cd "$D"`, which bash runs in the caller).
- The hint skips a command with a directory statement the S144-Q-359
  replay does not follow (_func_body_place_followed: a paren, a
  backtick, a keyword head, a chained statement, a piped or
  backgrounded group close): the call-time walk reads such a cd as
  moving, so `f(){ (cd ../rc); git commit -n; }; f` (bash: caller)
  counted (verifier round 1, CHILD_CD). The cost: two shapes bash runs
  in rc keep the miss (STILL_MISSED, S144-Q-414).
- A call under `false &&` or `if false`, an `exit` before the commit,
  a PowerShell cd word under bash, and a call inside another body now
  count (DESIGN_OVER_COUNTS): the walk evaluates no condition, reads
  both shells' cd words and replays a call inside a body at the
  definition (filed S144-Q-415), and each shape's twin was counted
  before this row by that same reading.
- A call the walk does not replay (`F=f; $F`) is still placed only at
  the definition: STILL_MISSED, the S144-Q-404 class.
"""
from __future__ import annotations

import os
from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

# Run from <tmp>/caller; ../rc is RC, ../other another repo. Bash ran the
# commit in rc; the walk before this row placed it only outside RC.
NOW_AT_RC = [
    # The two filed shapes (q456 FILINGS; q362 pinned them as
    # PLACEMENT_STILL_MISSED, now CLOSED_BY_Q386).
    "f(){ cd ../rc; git commit -n; }; f",
    "f(){ eval 'cd ../rc'; git commit -n; }; f",
    "f(){ pushd ../rc; git commit -n; }; f",
    "function f { cd ../rc; git commit -n; }; f",
    "f(){ cd ../rc && git commit -n; }; f",
    "f(){ cd ../rc; git commit -n; }; g(){ f; }; g",
    "f(){ cd ../rc; git commit -n; }; f; cd ../other",
    "f(){ cd ../rc; git commit -n; }; cd ../other; f",
    "f(){ cd ../rc; git commit -n; }; if true; then f; fi",
    "f(){ cd ../rc; git commit -n; }; f && true",
    "f(){ cd ../rc; git commit -n; }; { f; }",
    "f(){ cd ../rc; git commit -n; }; f | cat",
    "f(){ cd ../rc; git commit -n; }; f 2>/dev/null",
    "f(){ cd ../rc; git commit -n; } >/dev/null; f",
    "f(){ cd ../rc; git commit -n; }; eval f",
    "f(){ cd ../rc; git commit -n; cd ../other; }; f; f",
    "f(){ git commit -n; cd ../rc; }; f; f",
    # The call's own directory, not the definition's.
    "f(){ git commit -n; }; cd ../rc; f",
    "f(){ true; git commit -n; }; cd ../rc; f",
    "f(){ git commit -n; }; cd ../rc && f",
    "f(){ git commit -n; }; cd ../other; cd ../rc; f",
    # A directory word that moves nothing in a chained statement.
    "f(){ git commit -n; }; echo cd | cat; cd ../rc; f",
    # The S144-Q-357 (c) sibling: a call in `( ... )`.
    "f(){ cd ../rc; git commit -n; }; (f)",
    "f(){ cd ../rc; git commit -n; }; (f; true)",
    "f(){ git commit -n; }; cd ../rc; (f)",
    # The S144-Q-357 (b) sibling: a call behind prefix words.
    "f(){ cd ../rc; git commit -n; }; X=1 f",
    "f(){ cd ../rc; git commit -n; }; X=1 f; true",
    "f(){ git commit -n; }; cd ../rc; X=1 f",
    # The S144-Q-357 (a) sibling: a subshell body.
    "f() ( git commit -n ); cd ../rc; f",
    "f() ( true; git commit -n ); cd ../rc && f",
    # The S144-Q-377 sibling: a call in `( ... )` in a case arm.
    "f(){ cd ../rc; git commit -n; }; case a in a) (f) ;; esac",
    # Windows PowerShell 5.1.
    "function f { Set-Location ../rc; git commit -n }; f",
    "function f { cd ../rc; git commit -n }; f",
]

# Bash ran the commit in rc; the walk (old and new) places it only at
# the definition: a call it does not replay (S144-Q-404).
STILL_MISSED = [
    "f(){ cd ../rc; git commit -n; }; F=f; $F",
    # A body cd the call-time walk cannot follow: no None is appended
    # (S144-Q-414).
    "f(){ cd \"$(echo ../rc)\"; git commit -n; }; f",
    # A directory statement the S144-Q-359 replay does not follow (a
    # subshell), or a group close piped: the hint keeps the answer before
    # (S144-Q-414).
    "f(){ git commit -n; }; (cd ../rc; f)",
    "f(){ cd ../rc; git commit -n; }; (f) | cat",
]

# Bash ran the commit in the caller: the cd runs in a child (a subshell,
# a pipe, the background). The call-time walk reads such a cd as moving,
# so the hint leaves each to the answer before (verifier round 1 found
# the first). No count with the mode on or off.
CHILD_CD = [
    "f(){ (cd ../rc); git commit -n; }; f",
    "f(){ (cd ../rc; true); git commit -n; }; f",
    "f(){ cd ../rc | true; git commit -n; }; f",
    "f(){ { cd ../rc; } | true; git commit -n; }; f",
    "f(){ cd ../rc & wait; git commit -n; }; f",
]

# Bash ran the commit in the caller (the cd after it). A layer base with a
# directory reading off reached the call in rc (verifier round 2): no
# count with the mode on or off. Its twin calling twice ran in rc too.
BASE_WALK_CD = [
    "f(){ git commit -n; cd ../rc; }; f",
]

# (shape, twin): bash ran neither commit in rc; each twin was counted
# before this row by the same reading (no condition or `exit` is
# evaluated; both shells' cd words are read; a call inside a body is
# replayed at the definition), and now each shape is counted too.
DESIGN_OVER_COUNTS = [
    ("f(){ cd ../rc; exit; git commit -n; }; f",
     "cd ../rc; exit; git commit -n"),
    ("f(){ cd ../rc; git commit -n; }; false && f",
     "cd ../rc; false && git commit -n"),
    ("f(){ cd ../rc; git commit -n; }; if false; then f; fi",
     "cd ../rc; if false; then git commit -n; fi"),
    ("f(){ Push-Location ../rc; git commit -n; }; f",
     "Push-Location ../rc; git commit -n"),
    # The walk replays a call inside a body at the definition, so g's
    # call starts in rc (S144-Q-415; bash ran both in the caller).
    ("f(){ git commit -n; cd ../rc; }; g(){ f; }; g",
     "f(){ cd ../rc; }; g(){ f; }; git commit -n"),
]

# Bash ran the commit in other (or not at all for `command f`): no count
# with the mode on or off.
PLACED_OTHER = [
    "f(){ cd ../other; git commit -n; }; cd ../rc; f",
    "f(){ cd ../rc; cd ../other; git commit -n; }; f",
    "f(){ cd ../rc; git commit -n; }; command f",
    "f(){ cd ../rc; git commit -n; }",
    # A position the call binds (S144-Q-361), and `cd ""` (D unset: bash
    # stays in the caller): no None is appended.
    "f(){ cd \"$1\"; git commit -n; }; f ../other",
    "f(){ cd \"$D\"; git commit -n; }; f",
]

# Counted with the mode on and off. Bash ran the first two in other / not
# at all (the definition-time placement, kept as the prefix: over-counts,
# fail closed) and the rest in rc (counted before this row already).
KEPT_OVER_COUNTS = [
    "cd ../rc; f(){ cd ../other; git commit -n; }; f",
    "cd ../rc; f(){ git commit -n; }",
]
ALREADY_COUNTED = [
    "f(){\n cd ../rc\n git commit -n\n}\nf",
    "f(){ cd ../other; cd ../rc; git commit -n; }; f",
    "f(){ cd ../rc; }; f; git commit -n",
    # An `=` and a `$`: the S144-Q-342 hint read it already.
    "f(){ cd ../rc; git commit -n; }; x=$(f)",
    "f() ( cd ../rc; git commit -n ); f",
    "f() ( cd ../rc; git commit -n ); X=1 f",
    "f() ( cd ../rc; git commit -n ); (f)",
]

# No directory word: the mode reads nothing (same targets on and off).
UNCHANGED = [
    "f(){ git commit -n; }; f",
    "f(){ git -C ../rc commit -n; }; f",
    "git commit -n",
    "cd ../rc; git commit -n",
]

ALL = [*NOW_AT_RC, *STILL_MISSED, *PLACED_OTHER, *KEPT_OVER_COUNTS,
       *ALREADY_COUNTED, *UNCHANGED, *CHILD_CD, *BASE_WALK_CD,
       *(shape for shape, _twin in DESIGN_OVER_COUNTS)]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _rel(targets, tmp_path):
    """TARGETS as normalised paths relative to TMP_PATH (None kept)."""
    return [None if t is None else Path(os.path.relpath(
        os.path.normpath(t), tmp_path)).as_posix() for t in targets]


def _old(func, *args, **kwargs):
    """FUNC(*ARGS) with the body placement reading off: the walk before."""
    token = gate._FUNC_BODY_PLACE.set(False)
    try:
        return func(*args, **kwargs)
    finally:
        gate._FUNC_BODY_PLACE.reset(token)


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_a_called_body_places_its_commit_at_rc(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert "rc" in _rel(gate._bypass_targets(shape, caller), tmp_path)
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_each_new_count_was_a_miss_before_this_row(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert "rc" not in _rel(_old(gate._bypass_targets, shape, caller),
                            tmp_path)
    assert _old(gate._bypass_hits_rc, shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", STILL_MISSED)
def test_an_unreplayed_call_is_still_missed(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert _rel(gate._bypass_targets(shape, caller), tmp_path) == ["caller"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", [*PLACED_OTHER, *CHILD_CD, *BASE_WALK_CD])
def test_no_count_where_bash_ran_it_elsewhere(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False
    assert _old(gate._bypass_hits_rc, shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", [*KEPT_OVER_COUNTS, *ALREADY_COUNTED])
def test_a_count_made_before_is_kept(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _old(gate._bypass_hits_rc, shape, caller, rc_common) is True
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", UNCHANGED)
def test_no_directory_word_reads_nothing(shape, tmp_path):
    caller, _ = _repos(tmp_path)
    assert gate._bypass_targets(shape, caller) == _old(
        gate._bypass_targets, shape, caller)


@pytest.mark.parametrize("shape", ALL)
def test_the_old_answer_is_a_prefix(shape, tmp_path):
    caller, _ = _repos(tmp_path)
    old = _old(gate._bypass_targets, shape, caller)
    new = gate._bypass_targets(shape, caller)
    assert new[:len(old)] == old
    # _has_bypass reads no _FUNC_BODY_PLACE.
    assert _old(gate._has_bypass, shape) is gate._has_bypass(shape)


@pytest.mark.parametrize(("command", "hint"), [
    ("f(){ cd ../rc; git commit -n; }; f", True),
    ("function f { Set-Location ../rc; git commit -n }; f", True),
    ("f(){ git commit -n; }; pushd ../rc; f", True),
    ("f(){ git commit -n; }; f", False),
    ("cd ../rc; git commit -n", False),
    ("f(){ abcd ../rc; git commit -n; }; f", False),
    # A directory statement the replay does not follow, or a child.
    ("f(){ (cd ../rc); git commit -n; }; f", False),
    ("f(){ cd ../rc | true; git commit -n; }; f", False),
    ("f(){ true || cd ../rc; git commit -n; }; f", False),
    ("f(){ { cd ../rc; } | true; git commit -n; }; f", False),
    ("f(){ { cd ../rc; } & git commit -n; }; f", False),
    ("f(){ cd `echo ../rc`; git commit -n; }; f", False),
    # `&&` after a cd, `||` after a group, a redirect: followed.
    ("f(){ cd ../rc && git commit -n; }; f", True),
    ("f(){ { cd ../rc; } || true; git commit -n; }; f", True),
    ("f(){ cd ../rc; git commit -n; } >&2; f", True),
    ("f(){ git commit -n; }; echo cd | cat; cd ../rc; f", True),
])
def test_the_hint(command, hint):
    assert gate._func_body_place_hint(command) is hint


def test_the_outer_dispatch_reads_the_new_layer(monkeypatch):
    seen = []

    def layer(command, cwd):
        seen.append((command, cwd))
        return ["sentinel"]

    monkeypatch.setattr(gate, "_bypass_targets_func_body_place", layer)
    assert gate._bypass_targets("f(){ cd x; }; f # c", "here") == [
        "sentinel"]
    # Read with its comments removed, as every layer is.
    assert seen == [(gate._comment_free("f(){ cd x; }; f # c"), "here")]


@pytest.mark.parametrize(("shape", "twin"), DESIGN_OVER_COUNTS)
def test_a_design_over_count_matches_its_top_level_twin(shape, twin,
                                                        tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _old(gate._bypass_hits_rc, twin, caller, rc_common) is True
    assert _old(gate._bypass_hits_rc, shape, caller, rc_common) is False
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


def _stub(monkeypatch, base, extra):
    calls = []

    def inner(command, cwd):
        calls.append("inner")
        return list(base)

    def walk(command, cwd):
        calls.append("walk")
        return list(extra)

    monkeypatch.setattr(gate, "_bypass_targets_indirect", inner)
    monkeypatch.setattr(gate, "_func_body_call_targets", walk)
    return calls


def test_the_layer_appends_the_call_time_targets(monkeypatch):
    shape = "f(){ cd ../rc; git commit -n; }; f"
    calls = _stub(monkeypatch, ["old"], ["old", None, "new", "new"])
    # Only a target the answer does not name yet, and never a None.
    assert gate._bypass_targets_func_body_place(shape, ".") == [
        "old", "new"]
    assert calls == ["inner", "walk"]


@pytest.mark.parametrize(("shape", "base"), [
    # No hint: the answer before only.
    ("f(){ git commit -n; }; f", ["old"]),
    ("f(){ (cd ../rc); git commit -n; }; f", ["old"]),
    # A fail-closed None is kept as it is.
    ("f(){ cd ../rc; git commit -n; }; f", [None]),
    # _has_bypass reads no mode, so an empty answer stays empty.
    ("f(){ cd ../rc; git commit -n; }; f", []),
])
def test_the_layer_keeps_the_old_answer(monkeypatch, shape, base):
    calls = _stub(monkeypatch, base, ["new"])
    assert gate._bypass_targets_func_body_place(shape, ".") == base
    assert calls == ["inner"]


@pytest.mark.parametrize("mode", ["_FUNC_BODY_PLACE", "_FUNC_CALL",
                                  "_FUNC_CALL_BODY"])
def test_a_mode_off_skips_the_walk(monkeypatch, mode):
    shape = "f(){ cd ../rc; git commit -n; }; f"
    calls = _stub(monkeypatch, ["old"], ["new"])
    token = getattr(gate, mode).set(False)
    try:
        assert gate._bypass_targets_func_body_place(shape, ".") == ["old"]
    finally:
        getattr(gate, mode).reset(token)
    assert calls == ["inner"]


def test_the_walk_records_only_call_time_placements(tmp_path):
    caller, _ = _repos(tmp_path)
    shape = "cd ../other; f(){ cd ../rc; git commit -n; }; f; git commit -n"
    # The definition and the top-level commit place other and rc (after
    # the call's replayed cd); the walk records only the body's commit.
    assert _rel(gate._func_body_call_targets(shape, caller),
                tmp_path) == ["rc"]
    assert gate._func_body_call_targets("git -C ../rc commit -n",
                                        caller) == []
    assert gate._FUNC_BODY_SEEN.get() is None


def test_the_walk_starts_at_the_command_directory(tmp_path):
    caller, _ = _repos(tmp_path)
    assert _rel(gate._func_body_call_targets(
        "f(){ git commit -n; }; f", caller), tmp_path) == ["caller"]
    assert gate._func_body_call_targets("f(){ git commit -n; }; f",
                                        "") == [None]


def test_a_body_walk_records_while_recording_only(monkeypatch):
    targets = []
    monkeypatch.setattr(gate, "_placed", lambda *a, **k: ["t"])
    walk = (0, True, True, False, None)
    gate._func_body_placed(targets, ("here", {}), walk, "git commit -n")
    assert targets == ["t"]
    seen = []
    token = gate._FUNC_BODY_SEEN.set(seen)
    try:
        gate._func_body_placed(targets, ("here", {}), walk, "git commit -n")
    finally:
        gate._FUNC_BODY_SEEN.reset(token)
    assert targets == ["t", "t"]
    assert seen == ["t"]


@pytest.mark.parametrize("shape", PLACED_OTHER[-2:])
def test_an_unbound_body_cd_adds_no_none(shape, tmp_path):
    caller, _ = _repos(tmp_path)
    assert None not in gate._bypass_targets(shape, caller)
