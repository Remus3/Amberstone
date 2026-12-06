"""S144-Q-262: a command substitution that opens an assignment is read to
its matching close, not to the end of the statement.

S144-Q-135 walks the command an assignment runs (`r=$(git commit -n)`),
but `_substituted` took the body as everything after the opener with one
trailing `)` removed. When the substitution is followed by more text in
the same statement - an assignment PREFIX before a command
(`r=$(git -C ../rc commit -n) true`), a suffix (`r=$(cmd)x`), or a
PowerShell expression (`$r = (git -C ../rc commit -n) + 1`) - the body
kept that text: `git -C ../rc commit -n) true`, whose `-n)` word is not
`-n`, so the bypass was not counted at all.

The fix ADDS a body cut at the matching close (quote-aware, nested
substitutions skipped whole) after the bodies read before. `_bypass_targets`
computes the answer without the cut bodies first (the walk before this fix)
and keeps it WHOLE as a prefix, appending only what the walk with them
places beyond it, so `_bypass_hits_rc` can only gain a count. Verifier
round 1 refuted an earlier cut that walked the cut bodies in place: a cut
body let the first-word walk count a command whose S144-Q-261 (a)
fail-closed `[None]` was then replaced by placements that missed RC.
"""
from __future__ import annotations

import time
from pathlib import Path

import pytest

from tests._timing_budget import best_pair, fleet_test_guard, scaling_ratio
from tools import stop_claim_gate as gate

# Run from <tmp>/caller; ../rc is RC, ../other another repo.
PLACED_AT_RC = [
    "r=$(git -C ../rc commit -n) true",
    'r="$(git -C ../rc commit -n)" true',
    "r=`git -C ../rc commit -n` true",
    "r=$(git -C ../rc commit -n)x",
    "r=$(git -C ../rc commit -n)$(echo y) true",
    "export r=$(git -C ../rc commit -n) true",
    "r=$(git -C ../rc commit -n 'a)b') true",
    'r=$(git -C ../rc commit -n "a)b") true',
    "r=$(git -C ../rc commit -n $(echo -m) x) true",
    "$r = (git -C ../rc commit -n) + 1",
    "$r = $(git -C ../rc commit -n) + 1",
    "$r = @(git -C ../rc commit -n) + 1",
]
# A statement the raw text flags (`--no-verify`) is placed from its own
# words, and `r=$(git` hides the `-C`: placed at the caller before and
# after this fix. S144-Q-265 walks its bounded bodies too, so it counts.
PLACED_FROM_OWN_WORDS = [
    "r=$(git -C ../rc commit --no-verify -m x) true",
    "r=$(git -C ../rc commit --no-verify -m x)",
]
# Only the later-git-word reading counts the body: placed None (fail
# closed), so it still counts against RC from outside RC.
FAIL_CLOSED = [
    "r=$(sudo -u git git -C ../rc commit -n) true",
]
NOT_COUNTED = [
    "r=$(git log -n 3) true",
    "r=$(git -C ../rc log -n 3) true",
    "r='$(git -C ../rc commit -n)' true",
    "r=$(git -C ../rc commit -m x) true",
]
OTHER_REPO_ONLY = [
    "r=$(git -C ../other commit -n) true",
    "$r = (git -C ../other commit -n) + 1",
]
# Verifier round 1 (S144-Q-262): the base answer is the S144-Q-261 (a)
# fail-closed [None] (only the later-git-word reading counts it); a cut
# body must not let a placement that misses RC replace it.
KEEP_FAIL_CLOSED = [
    "r=$(git -C ../other commit -n) x; r=$(echo a ; sudo -u git git -C ../rc"
    " commit -n) y; sudo -u git git -C ../other commit -n",
    "$r = (git -C ../other commit -n) + 1; $r = (echo a; sudo -u git git -C"
    " ../rc commit -n) + 1; sudo -u git git -C ../other commit -n",
]
# Answers that must not move (already right before the fix).
UNCHANGED = [
    ("r=$(git -C ../rc commit -n)", ["rc"]),
    ("r=$(git -C ../rc commit -n", ["rc"]),
    ("r=$(git -C ../other commit -n); git -C ../rc commit -n",
     ["other", "rc"]),
    ("$r = git -C ../rc commit -n", ["rc"]),
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


@pytest.mark.parametrize("shape", PLACED_AT_RC)
def test_a_cut_substitution_on_rc_is_placed_at_rc(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    targets = gate._bypass_targets(shape, caller)
    # The old body is still walked, so a shape whose old body was already
    # readable (`-n 'a)b'`) is placed twice, both at RC.
    assert targets, targets
    assert set(_names(targets)) == {"rc"}, targets
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", PLACED_FROM_OWN_WORDS)
def test_a_flagged_assignment_is_placed_from_its_body(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", FAIL_CLOSED)
def test_a_late_git_word_in_a_cut_body_counts_fail_closed(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", NOT_COUNTED)
def test_a_cut_body_with_no_bypass_is_not_counted(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is False
    assert gate._bypass_targets(shape, caller) == []
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", OTHER_REPO_ONLY)
def test_a_cut_body_off_rc_does_not_count(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["other"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", KEEP_FAIL_CLOSED)
def test_a_fail_closed_base_answer_is_kept(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    targets = gate._bypass_targets(shape, caller)
    assert targets[0] is None, targets
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


def test_the_cut_walk_is_skipped_with_no_candidate(tmp_path, monkeypatch):
    """A command with no assignment substitution is walked once (its answer
    is the base answer exactly)."""
    caller, _rc_common = _repos(tmp_path)
    calls = []
    real = gate._bypass_targets_once

    def once(command, cwd):
        calls.append(gate._CUT_BODIES.get())
        return real(command, cwd)

    monkeypatch.setattr(gate, "_bypass_targets_once", once)
    assert _names(gate._bypass_targets("git -C ../rc commit -n", caller)) == [
        "rc"]
    assert calls == [False]
    calls.clear()
    gate._bypass_targets("r=$(git -C ../rc commit -n) true", caller)
    # S144-Q-300: a split substitution prefix value before a command, so
    # the same walks run again with it collapsed (_bypass_targets_prefix).
    assert calls == [False, True] * 2


@pytest.mark.parametrize(("shape", "expected"), UNCHANGED)
def test_answers_right_before_are_unchanged(shape, expected, tmp_path):
    caller, _rc_common = _repos(tmp_path)
    assert _names(gate._bypass_targets(shape, caller)) == expected


@pytest.mark.parametrize(
    ("statement", "expected"),
    [
        ("r=$(git commit -n) true", ["git commit -n"]),
        ("r=$(a (b) c) d", ["a (b) c"]),
        ("r=$(a 'x)' \"y)\" \\) b) c", ["a 'x)' \"y)\" \\) b"]),
        ('r="$(a "$(b)" c)" d', ['a "$(b)" c']),
        # A `"` inside a substitution nested in double quotes opens its own
        # string: the nested substitution is followed whole.
        ('r=$(a "$(b ")")" c) d', ['a "$(b ")")" c']),
        ("r=`a b` c", ["a b"]),
        ("r=`a \\` b` c", ["a \\` b"]),
        ("$r = (a (b)) + 1", ["a (b)"]),
        ("$r = $(a `) b) + 1", ["a `) b"]),
        ("$r = (a 'x'')' b) + 1", ["a 'x'')' b"]),
        # S144-Q-158 brace head: only the BRACES reading is an assignment.
        ("if ($x) { $r = (a) + 1", ["a"]),
        # Nothing to cut: the old body is the whole story.
        ("r=$(git commit -n)", []),
        ("r=$(git commit -n", []),
        ("r=$(a 'b) c", []),
        ("r=x", []),
        ("r='$(a) b'", []),
        ("git commit -n", []),
    ],
)
def test_assignment_cut_commands(statement, expected):
    assert gate._assignment_cut_commands(statement) == expected


def test_the_old_bodies_come_first(tmp_path):
    """The cut body is APPENDED after the bodies read before."""
    statement = "r=$(git -C ../rc commit -n) true"
    bodies = gate._statement_bodies(statement)
    assert bodies == ["git -C ../rc commit -n) true",
                      "git -C ../rc commit -n"]


@pytest.mark.parametrize(
    "shape",
    PLACED_AT_RC + FAIL_CLOSED + NOT_COUNTED + OTHER_REPO_ONLY
    + PLACED_FROM_OWN_WORDS + KEEP_FAIL_CLOSED
    + [shape for shape, _expected in UNCHANGED]
    + [
        "r=$(git -C ../other commit -n) true; git -C ../rc commit -n",
        "r=$(git -C ../rc commit -n) true; git -C ../other commit -n",
        "cd ../other; r=$(git commit -n) true; cd ../rc; git commit -n",
        "r=$(git -C ../rc log) true && git -C ../other commit -n",
    ],
)
def test_the_old_answer_is_kept(shape, tmp_path, monkeypatch):
    """Differential: with the cut bodies switched off (the base walk), the
    base targets are a PREFIX of the new ones and a base count is never
    lost."""
    caller, rc_common = _repos(tmp_path)
    new = gate._bypass_targets(shape, caller)
    new_has = gate._has_bypass(shape)
    new_hits = gate._bypass_hits_rc(shape, caller, rc_common)
    with monkeypatch.context() as patch:
        patch.setattr(gate, "_assignment_cut_commands", lambda statement: [])
        base = gate._bypass_targets(shape, caller)
        base_has = gate._has_bypass(shape)
        base_hits = gate._bypass_hits_rc(shape, caller, rc_common)
    assert new[:len(base)] == base, (base, new)
    assert new_has or not base_has
    assert new_hits or not base_hits


@pytest.mark.parametrize("unit", [
    "r=$(", "r=$(a (b) c) d; ", 'r="$("', "$r = (", "r=$(git commit -n) x; ",
])
def test_deep_or_long_substitutions_stay_cheap(unit, tmp_path):
    """Cost stays linear up to COMMAND_PARSE_MAX: read as the 19000/6333
    character time ratio (linear about 3, quadratic about 9; s181 measured
    2.9-3.2 here), not a seconds bar. The `git commit` unit runs 1.5 s here
    and 2.0-2.35 s on CI runners, so the old single-shot 2.0 s bar tracked
    the machine (CI runs 47227470619 / 47497669412). A run that takes under
    50 ms at full size is cheap whatever its ratio (timer noise dominates)."""
    caller, _rc_common = _repos(tmp_path)

    def run(size):
        command = (unit * (size // len(unit)))[:size]
        assert len(command) <= gate.COMMAND_PARSE_MAX
        return lambda: (gate._bypass_targets(command, caller),
                        gate._assignment_cut_commands(command))

    t_small, t_big = best_pair(run(19000 // 3), run(19000))
    assert t_big < 0.05 or scaling_ratio(t_small, t_big) < 5.0, (t_small, t_big)


@pytest.mark.parametrize("depth", [8, 64, 400])
def test_nested_cut_substitutions_stay_cheap(depth, tmp_path):
    """Each level adds an old body and a cut body; the cut bodies of the
    levels below converge, so the walk does not double per level."""
    caller, rc_common = _repos(tmp_path)
    command = "r=$(" * depth + "git -C ../rc commit -n" + ") x" * depth
    assert len(command) <= gate.COMMAND_PARSE_MAX
    start = time.perf_counter()
    gate._bypass_hits_rc(command, caller, rc_common)
    assert time.perf_counter() - start < fleet_test_guard.budget(2.0)


def test_substitutions_nested_in_quotes_stop_at_the_cap(tmp_path):
    """Each `$(` inside double quotes is followed by a nested scan; past
    _SUB_CUT_MAX levels there is no cut (the old body still reads), never
    a RecursionError."""
    caller, rc_common = _repos(tmp_path)
    deep = "r=$(" + '"$(' * 3000 + "git commit -n" + ')"' * 3000 + ") x"
    assert len(deep) <= gate.COMMAND_PARSE_MAX
    assert gate._assignment_cut_commands(deep) == []
    gate._bypass_hits_rc(deep, caller, rc_common)
    shallow = "r=$(" + '"$(' * 3 + "git -C ../rc commit -n" + ')"' * 3 + ") x"
    assert gate._assignment_cut_commands(shallow) == [
        '"$("$("$(git -C ../rc commit -n)")")"']
