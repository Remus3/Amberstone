r"""S144-Q-378: a `cd` inside a function body moves no directory when the
function is DEFINED, so `cd ../rc; g(){ true; cd ../other; }; git commit
-n` is placed at RC.

The placement walk (_placed_reading) read each statement after a
function head as if it ran where it stands: `cd ../other;` inside `g(){
true; cd ../other; }` moved the walk to other, so the commit after the
definition was placed there (a MISPLACEMENT, so a MISS at RC, fail
open). It also spoiled the S144-Q-359 replay: `g(){ cd ..; cd rc; }; g;
git commit -n` moved the walk to caller/rc at the definition, and the
replayed `cd ..; cd rc` landed there again.

Measured with Git Bash 5.2.37 (a `touch RAN` twin of each shape, a fresh
directory each, run from <tmp>/caller): RAN in rc for every NOW_AT_RC
shape (a `{` body, a `function` head, `pushd`, a subshell body `g() (
... )`, a multi-line body, a nested function, a group inside the body,
`&&` after the call, a held command, two bodies, a later definition) and
for every UNCHANGED shape that names rc; RAN in caller for `g(){ true;
cd ../rc; }; git commit -n` (KEPT_OVER_COUNTS) and in other for
`cd ../rc; g(){ true; cd ../other; }; g; git commit -n` (the call runs
the body). The PowerShell shape was measured with Windows PowerShell
5.1 (`New-Item RAN` in place of the commit): RAN in rc.

DECISIONS (recorded in the commit):
- A new mode, _FUNC_BODY_CD (True reads it; False never: the walk before
  this row). A statement whose text past its heads sits inside a
  function body (S144-Q-331 _func_frames, a `{` body or an S144-Q-340
  subshell body) moves no directory in the placement walk: no cd, pushd,
  popd or cd behind a keyword head. A call still moves it (S144-Q-359
  replays the body at the call).
- The old answer stays a prefix (the OUTERMOST layer,
  _bypass_targets_func_body_cd), so the definition-time over-count
  `g(){ true; cd ../rc; }; git commit -n` keeps its count
  (KEPT_OVER_COUNTS; bash ran it in caller).
- The reading runs only in a walk that replays a call's cd (_FUNC_CALL
  and _FUNC_CALL_CD True): an inner layer's base with the replay off
  would otherwise drop the move the definition stood in for and place
  `cd ../rc; g(){ true; cd ../other; }; g; git commit -n` at rc (bash ran
  it in other).
- A call the walk does not replay (`eval g`, `$G`, a PowerShell call
  spelled in another case inside the S144-Q-369 layer's base) now leaves
  the walk where the definition found it: RECORDED_OVER_COUNTS (bash or
  PowerShell ran the commit in other), fail closed; filed S144-Q-404.
  The definition-time reading was right there only by accident: it is
  wrong for every function defined and never called.
- _has_bypass tracks no directory, so it reads no mode and needs no OR
  layer and no memo key.
"""
from __future__ import annotations

import os
from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

_GIT = "'git commit -n'"

# Run from <tmp>/caller; ../rc is RC, ../other another repo. Bash ran the
# commit in rc; the walk before this row placed it only outside RC.
NOW_AT_RC = [
    # The two filed shapes (q438 FILINGS).
    "cd ../rc; g(){ true; cd ../other; }; git commit -n",
    "g(){ cd ..; cd rc; }; g; git commit -n",
    "cd ../rc; g(){ true; pushd ../other; }; git commit -n",
    "cd ../rc; g() ( true; cd ../other ); git commit -n",
    "cd ../rc\ng(){\n  cd ../other\n}\ngit commit -n",
    "cd ../rc; function g { true; cd ../other; }; git commit -n",
    "cd ../rc; g(){ h(){ true; cd ../other; }; }; git commit -n",
    "cd ../rc; g(){ { true; }; cd ../other; }; git commit -n",
    "g(){ cd ..; cd rc; }; g && git commit -n",
    "cd ../rc; g(){ true; cd ../other; }; C=" + _GIT + "; $C",
    "cd ../rc; g(){ true; cd ../other; }; h(){ true; cd ../other; }; "
    "git commit -n",
    "cd ../rc; f(){ true; cd ../other; }; g(){ true; }; git commit -n",
    # Windows PowerShell 5.1: a function body runs at its call only.
    "cd ../rc; function g { true; Set-Location ../other }; git commit -n",
    # A call in a subshell, and `command g` (no function lookup), leave
    # the caller in rc.
    "cd ../rc; g(){ true; cd ../other; }; (g); git commit -n",
    "cd ../rc; g(){ true; cd ../other; }; x=$(g); git commit -n",
    "cd ../rc; g(){ true; cd ../other; }; command g; git commit -n",
]

# Bash (PowerShell for the last) ran the commit in other: the call runs
# the body, but the walk replays no call it spells so (S144-Q-404), and
# the definition no longer stands in for it. Over-counts, fail closed.
RECORDED_OVER_COUNTS = [
    "cd ../rc; g(){ true; cd ../other; }; eval g; git commit -n",
    "cd ../rc; g(){ true; cd ../other; }; G=g; $G; git commit -n",
    "cd ../rc; function g { $null; Set-Location ../other }; G; "
    "git commit -n",
]

# Same answer with the mode on and off (normalised paths under <tmp>, each
# named once: _bypass_hits_rc reads the targets as a set).
UNCHANGED = {
    # A cd after the body closed, or in a plain group, still moves.
    "g(){ true; }; cd ../rc; git commit -n": ["rc"],
    "{ true; cd ../rc; }; git commit -n": ["rc"],
    "g(){ true; cd ../other; }; cd ../rc; git commit -n": ["rc"],
    # Fail closed already (None): kept.
    "cd ../rc; g(){ true; popd; }; git commit -n": [None],
    "cd ../rc; g(){ if true; then cd ../other; fi; }; git commit -n":
        [None],
    # No function head: the mode reads nothing.
    "cd ../rc; git commit -n": ["rc"],
    "git commit -n": ["caller"],
}

# Bash ran the commit in other (the call runs the body): no count, with
# the mode on and off.
PLACED_OTHER = [
    "cd ../rc; g(){ true; cd ../other; }; g; git commit -n",
    "cd ../rc; g(){ true; cd ../other; }; if true; then g; fi; "
    "git commit -n",
    "cd ../rc; g(){ true; cd ../other; }; h(){ g; }; h; git commit -n",
    "cd ../rc; g(){ true; cd ../other; }; { g; }; git commit -n",
]

# Bash ran the commit in caller; the definition-time reading counted it
# and the old answer is kept as the prefix (an over-count, fail closed).
KEPT_OVER_COUNTS = {
    "g(){ true; cd ../rc; }; git commit -n": ["rc", "caller"],
}


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _rel(targets, tmp_path):
    """TARGETS as normalised paths relative to TMP_PATH (None kept)."""
    return [None if t is None else Path(os.path.relpath(
        os.path.normpath(t), tmp_path)).as_posix() for t in targets]


def _once(names):
    """NAMES with each kept once, first place first."""
    return list(dict.fromkeys(names))


def _old(func, *args, **kwargs):
    """FUNC(*ARGS) with the body cd reading off: the walk before."""
    token = gate._FUNC_BODY_CD.set(False)
    try:
        return func(*args, **kwargs)
    finally:
        gate._FUNC_BODY_CD.reset(token)


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_a_body_cd_moves_nothing_at_the_definition(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert "rc" in _rel(gate._bypass_targets(shape, caller), tmp_path)
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_each_new_count_was_a_miss_before_this_row(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _old(gate._has_bypass, shape) is True
    old = _old(gate._bypass_targets, shape, caller)
    assert old
    assert None not in old
    assert "rc" not in _rel(old, tmp_path)
    assert _old(gate._bypass_hits_rc, shape, caller, rc_common) is False


@pytest.mark.parametrize(("shape", "rel"), UNCHANGED.items())
def test_unchanged_answers(shape, rel, tmp_path):
    caller, _ = _repos(tmp_path)
    assert _once(_rel(gate._bypass_targets(shape, caller), tmp_path)) == rel
    assert _once(_rel(_old(gate._bypass_targets, shape, caller),
                      tmp_path)) == rel


@pytest.mark.parametrize("shape", RECORDED_OVER_COUNTS)
def test_recorded_over_counts(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _old(gate._bypass_hits_rc, shape, caller, rc_common) is False
    assert "rc" in _rel(gate._bypass_targets(shape, caller), tmp_path)
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", PLACED_OTHER)
def test_a_call_still_runs_the_body(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert set(_rel(gate._bypass_targets(shape, caller), tmp_path)) == {
        "other"}
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False
    assert _old(gate._bypass_hits_rc, shape, caller, rc_common) is False


@pytest.mark.parametrize(("shape", "rel"), KEPT_OVER_COUNTS.items())
def test_a_definition_time_over_count_is_kept(shape, rel, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _rel(_old(gate._bypass_targets, shape, caller),
                tmp_path) == rel[:1]
    assert _rel(gate._bypass_targets(shape, caller), tmp_path) == rel
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", [
    "cd ../rc; g(){ true; popd; }; git commit -n",
    "cd ../rc; g(){ if true; then cd ../other; fi; }; git commit -n",
    "cd ../rc; g(){ true; cd ../other; }; git commit -n",
])
def test_the_walk_itself_keeps_its_place_past_a_body(shape, tmp_path):
    """The placement walk (no layer): a body's popd, keyword-headed cd or
    cd leaves the walk where the definition found it; with the mode off
    it moved (None for the first two: _bypass_targets' base keeps that
    fail-closed None, so only the walk shows the change)."""
    caller, _ = _repos(tmp_path)
    assert _rel(gate._placed(shape, caller, {}, 0), tmp_path) == ["rc"]
    assert "rc" not in _rel(_old(gate._placed, shape, caller, {}, 0),
                            tmp_path)


def test_a_walk_replaying_no_cd_reads_no_body_cd(tmp_path):
    """With the call cd replay off (an inner layer's base), a body's cd
    still moves the walk at the definition, as before this row."""
    caller, _ = _repos(tmp_path)
    shape = PLACED_OTHER[0]
    token = gate._FUNC_CALL_CD.set(False)
    try:
        assert _rel(gate._bypass_targets(shape, caller),
                    tmp_path) == ["other"]
    finally:
        gate._FUNC_CALL_CD.reset(token)


@pytest.mark.parametrize("shape", [
    *NOW_AT_RC, *UNCHANGED, *PLACED_OTHER, *KEPT_OVER_COUNTS,
    *RECORDED_OVER_COUNTS])
def test_the_old_answer_is_a_prefix(shape, tmp_path):
    caller, _ = _repos(tmp_path)
    old = _old(gate._bypass_targets, shape, caller)
    new = gate._bypass_targets(shape, caller)
    assert new[:len(old)] == old
    assert _old(gate._has_bypass, shape) is gate._has_bypass(shape)


def test_the_mode_off_skips_the_layer(tmp_path, monkeypatch):
    """With the mode off the layer neither reads the hint nor walks twice."""
    caller, _ = _repos(tmp_path)
    shape = NOW_AT_RC[0]

    def boom(_command):
        raise AssertionError("hint read with the mode off")

    monkeypatch.setattr(gate, "_func_body_cd_hint", boom)
    assert _rel(_old(gate._bypass_targets, shape, caller),
                tmp_path) == ["other"]


@pytest.mark.parametrize(("command", "hint"), [
    ("cd ../rc; g(){ true; cd ../other; }; git commit -n", True),
    ("function g { true; Set-Location ../other }; git commit -n", True),
    ("g() ( true; pushd ../other ); git commit -n", True),
    ("g(){ true; }; git commit -n", False),
    ("cd ../rc; git commit -n", False),
    ("{ true; cd ../rc; }; git commit -n", False),
])
def test_the_hint(command, hint):
    assert gate._func_body_cd_hint(command) is hint
