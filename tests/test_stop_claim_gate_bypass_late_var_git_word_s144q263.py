"""S144-Q-263: a git word held in a variable reaches the late placement pass.

S144-Q-261 (b) (f5cddcaed) appends the directory of each later git-named
word that is a bypass, but only for a command whose RAW text names git
twice (`_GIT_TWICE`). A git word held in a variable is named once, in its
assignment, so the late pass was skipped: run from outside RC,
`G=git; $G -C ../other commit -n; sudo -u $G $G -C ../rc commit -n` was
placed at ../other only and `_bypass_hits_rc` stayed False. With the
shortcut off the same walk places ['other', 'rc'].

The fix widens the shortcut, never the walk: the late pass also runs for a
command with a variable use (`_VAR_USE`), so a command the late pass ran
for before is answered exactly as before, and the base answer stays a
prefix of the new one.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from tests._timing_budget import best_pair, fleet_test_guard, scaling_ratio
from tools import stop_claim_gate as gate

# Run from <tmp>/caller; ../rc is RC, ../other another repo. Each names the
# literal `git` once (in its assignment), so only the variable reaches it.
PLACED_AT_RC = [
    "G=git; $G -C ../other commit -n; sudo -u $G $G -C ../rc commit -n",
    "G=git; $G -C ../other commit -n; sudo -u $G ${G} -C ../rc commit -n",
    "export G=git; $G -C ../other commit -n; sudo -u $G $G -C ../rc commit -n",
    "$G = 'git'; & $G -C ../other commit -n; sudo -u $G $G -C ../rc commit -n",
]
# Counted, but no bypass statement acts on RC.
OTHER_REPO_ONLY = [
    "G=git; $G -C ../other commit -n; sudo -u $G $G -C ../rc log -n 3",
    "G=git; $G -C ../other commit -n; sudo -u $G $G -C ../other commit -n",
]
EXACT = [
    ("G=git; $G -C ../other commit -n; sudo -u $G $G -C ../rc commit -n",
     ["other", "rc"]),
    ("G=git; $G -C ../other commit -n; sudo -u $G $G -C ../rc log -n 3",
     ["other"]),
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


@pytest.mark.parametrize("shape", PLACED_AT_RC)
def test_a_variable_held_later_git_word_on_rc_counts(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    targets = gate._bypass_targets(shape, caller)
    assert None not in targets, targets
    assert any(gate._git_common_dir(t) == rc_common for t in targets), targets
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", OTHER_REPO_ONLY)
def test_a_variable_held_git_word_off_rc_does_not_count(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize(("shape", "expected"), EXACT)
def test_exact_targets_are_base_then_late(shape, expected, tmp_path):
    caller, _rc_common = _repos(tmp_path)
    assert _names(gate._bypass_targets(shape, caller)) == expected


@pytest.mark.parametrize("shape", PLACED_AT_RC + OTHER_REPO_ONLY)
def test_the_base_answer_is_a_prefix_of_the_new_one(shape, tmp_path,
                                                    monkeypatch):
    caller, _rc_common = _repos(tmp_path)
    new = gate._bypass_targets(shape, caller)
    with monkeypatch.context() as patch:
        patch.setattr(gate, "_late_targets", lambda command, here: [])
        base = gate._bypass_targets(shape, caller)
    assert new[:len(base)] == base, (base, new)


def test_the_shortcut_still_skips_one_git_word_and_no_variable(tmp_path,
                                                               monkeypatch):
    """No second git word and no variable: the late pass is not run."""
    caller, _rc_common = _repos(tmp_path)
    real = gate._placed

    def placed(*args, **kwargs):
        assert not kwargs.get("late"), "late pass ran"
        return real(*args, **kwargs)

    monkeypatch.setattr(gate, "_placed", placed)
    assert gate._late_targets("git commit -n", caller) == []
    assert gate._late_targets("git -C ../rc commit -n -m x", caller) == []


def test_a_variable_use_runs_the_late_pass(tmp_path):
    caller, _rc_common = _repos(tmp_path)
    shape = "G=git; $G -C ../other commit -n; sudo -u $G $G -C ../rc commit -n"
    assert _names(gate._late_targets(shape, caller)) == ["rc"]


@pytest.mark.parametrize(("unit", "small"), [
    ("$G log -n 1 ", 4750), ("F=-n; git commit $F; ", 4750),
    ("G=git; $G commit -n; sudo -u $G $G commit -n; ", 2375),
    ("$a $b $c ", 4750)])
def test_many_variable_uses_stay_cheap(unit, small, tmp_path):
    """The late pass stays linear in the command length. Read as the
    19000/4750 character time ratio (s199 measured 3.0-4.2 over the four
    units; linear about 4, quadratic about 16), bound 8, not a seconds bar:
    the old fixed 2.0 s bar sat at the measured 2.4-2.7 s of the third unit
    and failed on any slow box with no slowdown in the gate. A big run under
    50 ms is cheap whatever its ratio (timer noise). A uniform slowdown the
    ratio cannot see is held by an absolute ceiling well under the Stop
    hook's 30 s timeout (ops/claude_settings.example.json).

    The third unit's linear cost is by far the largest, so it hides a
    quadratic one longest: its SMALL run is 2375 characters. The bound is
    twice the size step for every unit (8 for 4750, 16 for 2375)."""
    caller, _rc_common = _repos(tmp_path)

    def run(size):
        command = (unit * (size // len(unit)))[:size]
        assert len(command) <= gate.COMMAND_PARSE_MAX
        return lambda: gate._bypass_targets(command, caller)

    t_small, t_big = best_pair(run(small), run(19000))
    assert t_big < min(fleet_test_guard.budget(15.0), 25.0), (t_small, t_big)
    bound = 2 * 19000 / small
    assert t_big < 0.05 or scaling_ratio(t_small, t_big) < bound, (t_small, t_big)
