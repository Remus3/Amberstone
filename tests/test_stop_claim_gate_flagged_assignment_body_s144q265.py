"""S144-Q-265: a statement the raw text flags (`--no-verify` spelled out)
is also placed from the command its assignment value runs, not only from
its own words.

`_placed_reading` placed a flagged ("hit") statement from its own words and
never walked its bodies. For an assignment that runs git in a substitution
the git word is glued to the opener (`r=$(git`), so `_git_target` found no
git word and placed the statement at the caller's directory: from outside
RC, `r=$(git -C <rc> commit --no-verify -m x)` (with or without a command
after it) and `r=$(git -C <rc> push --no-verify)` were placed at the caller
and `_bypass_hits_rc` said False. The `-n` spelling was right because the
raw text does not flag it, so its body was walked.

The fix walks a flagged statement's BOUNDED bodies too (`_hit_bodies`): an
assignment value's opening substitution cut at its matching close (the
whole value when it does not close or, in PowerShell, runs a bare command)
and each PowerShell condition substitution / pipeline. Never the uncut
body, which would carry a command written after the substitution
(`r=$(git -C <rc> status) git -C <other> push --no-verify`). These targets
come from a second walk (`_HIT_BODIES` on), and `_bypass_targets` keeps
the answer without them WHOLE as a prefix, appending only what the second
walk places beyond it, so `_bypass_hits_rc` can only gain a count.
"""
from __future__ import annotations

import contextvars
from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

# Run from <tmp>/caller; ../rc is RC, ../other another repo.
NOW_AT_RC = [
    "r=$(git -C ../rc commit --no-verify -m x) true",
    "r=$(git -C ../rc commit --no-verify -m x)",
    "r=$(git -C ../rc push --no-verify)",
    "r=$(git -C ../rc push --no-verify) true",
    "export r=$(git -C ../rc commit --no-verify)",
    "local r=$(git -C ../rc commit --no-verify)",
    "r=`git -C ../rc push --no-verify`",
    "r=`git -C ../rc push --no-verify` true",
    # An unclosed substitution runs the rest of the statement.
    "r=$(git -C ../rc push --no-verify",
    "r=$(git -C ../rc commit -c core.hooksPath=/dev/null -m x) true",
    "r=$(git -C ../rc commit --no-gpg-sign -n) true",
    # Same root cause, a PowerShell condition: a flagged statement's
    # condition substitution / pipeline is walked too.
    "if ($(git -C ../rc push --no-verify)) { echo }",
    "while (git -C ../rc push --no-verify) { break }",
    # Behind a PowerShell brace head or a shell keyword head.
    "if ($x) { $r = $(git -C ../rc push --no-verify)",
    "if ($x) { $r = (git -C ../rc push --no-verify) + 1",
    "if ($x) { r=$(git -C ../rc push --no-verify)",
    "then r=$(git -C ../rc push --no-verify)",
]
# A statement after the substitution is NOT read into the body: the
# substitution here bypasses nothing, the bypass is at ../other.
NOT_AT_RC = [
    # S144-Q-279 (a multiplicity only; was ["other", "other"]): the plain
    # glued uncut body is read split at its close.
    ("r=$(git -C ../rc status) git -C ../other push --no-verify",
     ["other"]),
    ("r=$(git -C ../other push --no-verify) true", ["caller", "other"]),
    ("r=$(git -C ../other push --no-verify)", ["caller", "other"]),
    ("r=$(git -C ../rc log --oneline) true; git -C ../other push --no-verify",
     ["other"]),
    # Own words name no git word, so the bodies are walked: the cut one
    # bypasses nothing, and the uncut one (which would read `x --no-verify`
    # into the body) is never walked.
    ("r=$(git -C ../rc status) x --no-verify", ["caller"]),
]
# Answers that must not move.
UNCHANGED = [
    ("$r = git -C ../rc commit --no-verify", ["rc", None]),
    ("$r = (git -C ../rc push --no-verify) + 1", ["caller", None]),
    ("$r = bash -c 'git -C ../rc push --no-verify'", ["rc"]),
    ('r="$(git -C ../rc push --no-verify)"', ["rc"]),
    ("git -C ../rc push --no-verify", ["rc"]),
    ("git -C ../other push --no-verify", ["other"]),
    # Own words that name a git word place the statement as before; its
    # body is not walked again (no duplicate target).
    ("$r = git -C ../rc commit -n", ["rc"]),
    ("$o = git -C ../other commit -n", ["other"]),
    # S144-Q-262's answers keep their multiplicity and a fail-closed base.
    ("r=$(git -C ../rc commit -n 'a)b') true", ["rc", "rc"]),
    ("r=$(git -C ../other commit -n) x; r=$(echo a ; sudo -u git git -C"
     " ../rc commit -n) y; sudo -u git git -C ../other commit -n", [None]),
]
# S144-Q-268 (filed here as a strict xfail, now shipped): own words naming
# a LATER git word place the statement from it, so the bodies before that
# word are walked too (tests/test_stop_claim_gate_hit_body_before_git_word_
# s144q268.py holds its shapes).
OWN_GIT_WORD_RESIDUAL = [
    "r=$(git -C ../rc push --no-verify) git status",
]
NO_BYPASS = [
    "r=$(git -C ../rc log -m x) true",
    "r='$(git -C ../rc push --no-verify)' true",
    "git -C ../rc status",
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _old(func, *args):
    """FUNC(*ARGS) with the S144-Q-265 hit bodies off: the walk before this
    row exactly (its last walk then adds nothing; it had no S144-Q-283 (a)
    split bodies either)."""
    def run():
        gate._HIT_BODIES.set(False)
        gate._SPLIT_SUBS.set(False)
        return func(*args)
    return contextvars.copy_context().run(run)


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_a_flagged_assignment_body_on_rc_counts(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    targets = gate._bypass_targets(shape, caller)
    assert "rc" in _names(targets), targets
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_the_old_answer_missed_rc(shape, tmp_path):
    """The red half: the walk before this row placed each at the caller."""
    caller, rc_common = _repos(tmp_path)
    assert _names(_old(gate._bypass_targets, shape, caller)) == ["caller"]
    assert _old(gate._bypass_hits_rc, shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", OWN_GIT_WORD_RESIDUAL)
def test_a_substitution_before_a_git_command_counts(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize(("shape", "expected"), NOT_AT_RC)
def test_a_command_after_the_substitution_is_not_its_body(
        shape, expected, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _names(gate._bypass_targets(shape, caller)) == expected
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize(("shape", "expected"), UNCHANGED)
def test_answers_right_before_are_unchanged(shape, expected, tmp_path):
    caller, _rc_common = _repos(tmp_path)
    assert _names(gate._bypass_targets(shape, caller)) == expected
    assert _names(_old(gate._bypass_targets, shape, caller)) == expected


@pytest.mark.parametrize("shape", NO_BYPASS)
def test_no_bypass_stays_uncounted(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._bypass_targets(shape, caller) == []
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize(
    "shape",
    NOW_AT_RC + NO_BYPASS
    + [shape for shape, _expected in NOT_AT_RC + UNCHANGED]
    + [
        "r=$(git -C ../other commit --no-verify) x; git -C ../rc push -n",
        "cd ../rc; r=$(git push --no-verify) true; cd ../other",
        "r=$(git -C ../rc push --no-verify) x; sudo -u git git -C ../other"
        " commit -n",
        "r=$(git -C ../other push --no-verify) x; r=$(echo a; sudo -u git"
        " git -C ../rc commit -n) y",
        "r=$(git -C ../rc commit -n) x; $r = (git -C ../other push"
        " --no-verify) + 1",
        # Differential fuzz shapes where one walk with both body kinds
        # reordered the S144-Q-262 cut targets (the cut walk now runs
        # before the hit walk, each appended in turn).
        "r=$(GIT=/usr/bin/git git -C ../rc commit --no-verify) true &&"
        " r=$(git -C ../other log --no-gpg-sign)",
        "r=$(git -C ../rc status --no-gpg-sign) true; r=$(sudo -u git git -C"
        " ../other commit -c core.hooksPath=/dev/null) true;"
        ' r="$(git -C ../other log -c core.hooksPath=/dev/null)"',
        "r=$(git -C ../other status --no-gpg-sign) && $r = (GIT=/usr/bin/git"
        " git -C . push --no-verify -m x) + 1 && r=$(GIT=/usr/bin/git git -C"
        " ../other status) true",
    ],
)
def test_the_old_answer_is_a_prefix(shape, tmp_path):
    """Differential: the answer with the hit bodies off (the answer before
    this row) is a PREFIX of the new one, and an old count is never lost."""
    caller, rc_common = _repos(tmp_path)
    new = gate._bypass_targets(shape, caller)
    old = _old(gate._bypass_targets, shape, caller)
    assert new[:len(old)] == old, (old, new)
    assert (gate._bypass_hits_rc(shape, caller, rc_common)
            or not _old(gate._bypass_hits_rc, shape, caller, rc_common))


@pytest.mark.parametrize(
    ("statement", "expected"),
    [
        ("r=$(git -C x push --no-verify) true", ["git -C x push --no-verify"]),
        ("r=$(git -C x push --no-verify)", ["git -C x push --no-verify"]),
        ("r=$(a (b) c) d", ["a (b) c"]),
        ("r=`a b` c", ["a b"]),
        ("r=$(a b", ["a b"]),
        ("$r = (a) + 1", ["a"]),
        ("$r = bash -c 'x'", ["bash -c 'x'"]),
        ("if ($(a)) { b }", ["a"]),
        ("r=x git push --no-verify", []),
        ("r='$(a) b'", []),
        ("git push --no-verify", []),
    ],
)
def test_hit_bodies(statement, expected):
    assert gate._hit_bodies(statement) == expected


def test_the_hit_walk_runs_only_when_a_hit_body_is_seen(tmp_path, monkeypatch):
    """The walk with the hit bodies runs LAST and only for a command whose
    flagged statement has one; the walks before it are the walks before
    this row exactly (the S144-Q-262 cut walk still runs on its own gate).
    S144-Q-268: this row's walk reads the "own" kind only, and a fourth
    walk with both kinds (True) runs after it only for a "later" one."""
    caller, _rc_common = _repos(tmp_path)
    calls = []
    real = gate._bypass_targets_once

    def once(command, cwd):
        mode = gate._HIT_BODIES.get()
        calls.append((gate._CUT_BODIES.get(),
                       mode is True or mode == "own"))
        return real(command, cwd)

    monkeypatch.setattr(gate, "_bypass_targets_once", once)
    cases = [
        ("git -C ../rc push --no-verify", [(False, False)]),
        # S144-Q-266: the substitution closes at the statement's end, so
        # it has no cut body and the S144-Q-262 cut walk is skipped.
        ("r=$(git -C ../rc push --no-verify)",
         [(False, False), (True, True)]),
        ("while (git -C ../rc push --no-verify) { break }",
         [(False, False), (True, True)]),
        # S144-Q-300: a split substitution prefix value before a command,
        # so the same walks run again with it collapsed
        # (_bypass_targets_prefix).
        ("r=$(git -C ../rc commit -n) true",
         [(False, False), (True, False)] * 2),
        # A fail-closed base answer is final.
        ("$r = git -C ../rc commit --no-verify", [(False, False)]),
        # Own words name a git word: no "own" hit body is walked; it lies
        # after the body, so S144-Q-268's fourth walk runs. S144-Q-279: a
        # plain glued uncut body, so the same walks run again with it
        # split (the outermost layer, _bypass_targets_glue). S144-Q-300:
        # and each of those twice, the split prefix value collapsed in the
        # second (_bypass_targets_prefix, inside the glue layer).
        ("r=$(git -C ../rc status) git -C ../other push --no-verify",
         [(False, False), (True, False), (True, True)] * 4),
        # Own words name a git word inside the body: nothing more is walked.
        ("$r = git -C ../rc commit -n", [(False, False)]),
    ]
    for command, expected in cases:
        calls.clear()
        gate._bypass_targets(command, caller)
        assert calls == expected, command
