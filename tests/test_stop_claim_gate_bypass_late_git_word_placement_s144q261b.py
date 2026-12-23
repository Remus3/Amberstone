"""S144-Q-261 (b): a bypass at a later git-named word is PLACED there too.

Slice (a) (7a04eae48) made the bypass predicate read each of a statement's
first GIT_WORD_CANDIDATES_MAX git-named words, but placement kept the
FIRST one, so a statement whose first git-named word is an option or
assignment value was placed at the wrong directory: run from outside RC,
`sudo -u git git -C <rc> commit --no-verify` and
`git -C ../other commit -n; sudo -u git git -C ../rc commit -n` were placed
at the caller / ../other only, and `_bypass_hits_rc` stayed False.

Slice (b) is ADDITIVE AT THE WALK LEVEL (the s144q363 split filing): the
base targets are computed exactly as before (first-word walk, its
fail-closed None logic untouched), and a SEPARATE late pass then APPENDS
the directory of each later git-named word that is a bypass. The late
pass never feeds `hit`, bodies, the env -S split, `expand` or a fallback
check, so the base answer is a prefix of the new one for every command
(structural, not a sweep), and `_bypass_hits_rc` can only gain a count.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from tests._timing_budget import best_pair, fleet_test_guard, scaling_ratio
from tools import stop_claim_gate as gate

# Run from <tmp>/caller; {rc} is the absolute RC path, ../rc the relative one.
PLACED_AT_RC = [
    "GIT=/usr/bin/git git -C {rc} commit --no-verify",
    "sudo -u git git -C {rc} commit --no-verify",
    "sudo -u git git -C {rc} push --no-verify origin HEAD",
    "git -C ../other commit -n; sudo -u git git -C ../rc commit -n",
    "git -C ../other commit -n; GIT=/usr/bin/git git -C ../rc commit -n",
    "F=-n; git -C ../other commit $F; sudo -u git git -C ../rc commit -n",
    "git -C ../other commit -n && cd ../rc && sudo -u git git commit -n",
    'git -C ../other commit -n; bash -c "sudo -u git git -C ../rc commit -n"',
    "git -C ../other commit -n; x=$(sudo -u git git -C ../rc commit -n)",
    "$o = git -C ../other commit -n; $p = sudo -u git git -C ../rc commit -n",
]
# A later git word behind a wrapper that moves it (S144-Q-136) is None.
PLACED_NONE = [
    "env -u git --chdir={rc} git commit --no-verify",
    "env -u git -C {rc} git commit --no-verify",
    "wsl -u git --cd {rc} git commit --no-verify",
    "git -C ../other commit -n; GIT_DIR=../rc/.git sudo -u git git commit -n",
]
# Counted, but no bypass statement acts on RC: still not an RC bypass.
OTHER_REPO_ONLY = [
    "sudo -u git git -C ../other commit --no-verify",
    "git -C ../other commit -n; sudo -u git git -C ../other commit -n",
    "git -C ../other commit -n; sudo -u git git -C ../rc log -n 3",
]
# The s144q363 refuting shapes (rounds 1-3) plus the q261 (a) corpus: the
# base answer must stay a prefix of the new one for each.
PREFIX_CORPUS = [
    *PLACED_AT_RC,
    *PLACED_NONE,
    *OTHER_REPO_ONLY,
    "if ($(git -C ../rc commit -n)) { sudo -u git git commit -n }",
    "r=$(git -C ../rc commit -n) GIT=/usr/bin/git git commit -n",
    "git -C ../other log git commit -n env -S 'git -C ../rc commit -n'",
    'F=-n; git -C ../other log git commit $F env -S "git -C ../rc commit $F"',
    "r=$(bash -c 'echo --no-verify | xargs git -C ../rc push; "
    "sudo -u git git -C ../other commit -n')",
    "printf -v F %s --no-verify; git -C ../rc push $F; "
    "sudo -u git git -C ../other commit -n",
    "{ echo --no-verify; } | xargs git -C ../rc push; "
    "sudo -u git git -C ../other commit -n",
    "x=$(sh -c 'true && GIT=/usr/bin/git git -C ../other commit -n')",
    'C="git commit -n"; GIT_DIR=../other/.git sudo -u git git commit -n; $C',
    "F=-n; git commit $F; bash -c 'sudo -u git git -C ../other commit -n'",
    "sudo -u git git -C ../other commit -n && git -C ../rc push --no-verify",
    "cd ../other; sudo -u git git commit -n",
    "sudo -u git git commit -n -m x",
    "git -C ../rc commit --no-verify",
    "git commit -n; git -C ../other push --no-verify",
    "sudo -u git git log -n 3",
    "echo git git",
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    rc = (tmp_path / "rc").as_posix()
    caller = (tmp_path / "caller").as_posix()
    return rc, caller, gate._git_common_dir(rc)


def _base(shape, caller, monkeypatch):
    """The answer without the late pass (the pre-slice-(b) walk).

    S144-Q-262: without its cut bodies too (that walk had none). The
    answer with them keeps the answer without them whole as its prefix and
    appends the rest, so with the cut bodies on here this base would hold
    a cut target the full answer carries only after the late targets."""
    with monkeypatch.context() as patch:
        patch.setattr(gate, "_late_targets", lambda command, here: [])
        patch.setattr(gate, "_assignment_cut_commands", lambda statement: [])
        return gate._bypass_targets(shape, caller)


@pytest.mark.parametrize("shape", PLACED_AT_RC)
def test_a_later_git_word_bypass_on_rc_counts_from_outside(shape, tmp_path):
    rc, caller, rc_common = _repos(tmp_path)
    command = shape.replace("{rc}", rc)
    targets = gate._bypass_targets(command, caller)
    assert None not in targets, targets
    assert any(gate._git_common_dir(t) == rc_common for t in targets), targets
    assert gate._bypass_hits_rc(command, caller, rc_common) is True


@pytest.mark.parametrize("shape", PLACED_NONE)
def test_a_later_git_word_behind_a_moving_wrapper_is_placed_none(shape, tmp_path):
    rc, caller, rc_common = _repos(tmp_path)
    command = shape.replace("{rc}", rc)
    assert None in gate._bypass_targets(command, caller)
    assert gate._bypass_hits_rc(command, caller, rc_common) is True


@pytest.mark.parametrize("shape", OTHER_REPO_ONLY)
def test_a_later_git_word_bypass_in_another_repo_does_not_count(shape, tmp_path):
    _rc, caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", PREFIX_CORPUS)
def test_the_base_answer_is_a_prefix_of_the_new_one(shape, tmp_path,
                                                    monkeypatch):
    rc, caller, rc_common = _repos(tmp_path)
    command = shape.replace("{rc}", rc)
    new = gate._bypass_targets(command, caller)
    base = _base(command, caller, monkeypatch)
    assert new[:len(base)] == base, (base, new)
    if None in base or not base:
        assert new == base, (base, new)
    old_hits = any(t is None or gate._git_common_dir(t) == rc_common
                   for t in base)
    if old_hits:
        assert gate._bypass_hits_rc(command, caller, rc_common) is True


# Exact answers: the base targets, then the late ones, nothing else (the
# late pass decides no first-word hit, so it never re-adds a base target).
EXACT = [
    ("git -C ../other commit -n; sudo -u git git -C ../rc commit -n",
     ["other", "rc"]),
    ("sudo -u git git -C {rc} commit --no-verify", ["caller", "rc"]),
    ("git -C ../other commit -n; "
     "if ($(sudo -u git git -C ../rc commit -n)) { true }", ["other", "rc"]),
    ("git -C ../other commit -n; if (sudo -u git git -C ../rc commit -n) "
     "{ true }", ["other", "rc"]),
    ("git -C ../other commit -n; "
     "if true; then cd $(sudo -u git git -C ../rc commit -n); fi",
     ["other", None]),
    ("git -C ../other commit -n; if true; then cd ../rc && "
     "sudo -u git git commit -n; fi", ["other", None]),
]


@pytest.mark.parametrize(("shape", "expected"), EXACT)
def test_exact_targets_are_base_then_late(shape, expected, tmp_path):
    rc, caller, _rc_common = _repos(tmp_path)
    targets = gate._bypass_targets(shape.replace("{rc}", rc), caller)
    names = [None if t is None else Path(t).name for t in targets]
    assert names == expected, targets


def test_late_git_targets_reads_only_the_later_bypass_words(tmp_path):
    rc, caller, _rc_common = _repos(tmp_path)
    late = gate._late_git_targets
    assert late(caller, gate._tokens(f"sudo -u git git -C {rc} commit -n")) == [rc]
    assert late(caller, gate._tokens(f"git -C {rc} commit -n")) == []
    assert late(caller, gate._tokens("sudo -u git git log -n 3")) == []
    assert late(caller, gate._tokens(f"env -u git -C {rc} git commit -n")) == [None]
    cap = gate.GIT_WORD_CANDIDATES_MAX
    past = gate._tokens("sudo " + "-u git " * cap + f"git -C {rc} commit -n")
    assert late(caller, past) == []  # past the candidate cap


def test_git_target_at_the_first_word_is_git_target(tmp_path):
    rc, caller, _rc_common = _repos(tmp_path)
    for shape in (f"git -C {rc} commit -n", "env -C x git commit -n",
                  "GIT_DIR=x git commit -n", "echo hi",
                  f"sudo -u git git -C {rc} commit -n"):
        words = gate._tokens(shape)
        starts = gate._git_word_starts(words)
        first = starts[0] if starts else None
        assert gate._git_target_at(caller, words, first) == \
            gate._git_target(caller, words), shape


def test_a_none_base_skips_the_late_pass(tmp_path, monkeypatch):
    """A None already counts every statement; the late pass is not run."""
    _rc, caller, _rc_common = _repos(tmp_path)
    calls = []
    monkeypatch.setattr(gate, "_late_targets",
                        lambda command, here: calls.append(command) or ["x"])
    assert gate._bypass_targets("sudo -u git git commit -n", caller) == [None]
    assert gate._bypass_targets(
        "git -C ../other commit -n; sudo -u git git commit -n",
        caller)[-1] == "x"
    assert len(calls) == 1


def test_one_git_word_skips_the_late_pass(tmp_path, monkeypatch):
    _rc, caller, _rc_common = _repos(tmp_path)
    monkeypatch.setattr(gate, "_placed", _guard_placed(gate._placed))
    assert gate._bypass_targets("git commit -n", caller) == [caller]


def _guard_placed(real):
    def placed(*args, **kwargs):
        assert not kwargs.get("late"), "late pass ran for one git word"
        return real(*args, **kwargs)
    return placed


@pytest.mark.parametrize("unit", ["git log -n 1 ", "sudo -u git git commit -n ",
                                  "git -C ../other commit -n; "])
def test_many_git_words_stay_cheap(unit, tmp_path):
    """The late pass is one more placement walk, run only when the base has
    no None and the command names git twice. Read as the time of one
    19000 character command against eight of 2375 (RM-2217: linear about 1,
    quadratic about 8), not as seconds: the old 2.0 s bar was 1.3x the third
    unit's time on a loaded box. Both runs take about as long, so a busy box
    slows both. The ceiling, under the Stop hook's 30 s, holds what the ratio
    cannot see."""
    _rc, caller, _rc_common = _repos(tmp_path)

    def run(size, times):
        command = (unit * (size // len(unit)))[:size]
        assert len(command) <= gate.COMMAND_PARSE_MAX
        return lambda: [gate._bypass_targets(command, caller) for _ in range(times)]

    t_small, t_big = best_pair(run(2375, 8), run(19000, 1))
    assert t_big < min(fleet_test_guard.budget(15.0), 25.0), (t_small, t_big)
    assert scaling_ratio(t_small, t_big) < 2.0, (t_small, t_big)
