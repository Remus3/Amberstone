"""S144-Q-305: a bash `NAME+=VALUE` prefix assignment is stripped like a
`NAME=VALUE` one, so the wrapper, launcher or held git command after it
is read (`C='git -C <rc> commit -n'; r+=x sudo $C`).

Bash runs `r+=x sudo $C` as `sudo git -C <rc> commit -n` with `r`
appended to in its environment (measured with Git Bash: `a=1; a+=2 env`
prints `a=12`, `b+=x env` prints `b=x`), but every prefix strip of the
gate matched _BASH_ASSIGN (`NAME=` only), so `r+=x` was read as the
statement's command and nothing after it was (a MISS, fail open). The
q401 verifier found it; the q304 file pinned `a+=1 $C` as a strict
KNOWN_MISS.

The fix (_prefix_assign, reading _BASH_PREFIX_ASSIGN) is one predicate for the
four places that strip or read a PREFIX assignment word: the statement
head (_unwrap_lead, so _wrapped_head and _assigned_git_head too), `env`'s
NAME=VALUE words (_env_options), the `time` / `sudo` ones
(_prefix_unwrapped) and the git location check (_sets_git_location, so
`GIT_DIR+=x git ...` is placed None like `GIT_DIR=x git ...`, fail
closed). The word stripped was never a command or wrapper the walk read,
so only readings after it are added: _bypass_hits_rc can only gain a
count, and the one target that moves is a GIT_DIR one, from its repo to
None (which still counts at RC).

Not this row (filed as their own ids): _assigned does not record an
assignment-only `C+=' -n'` statement as an APPEND to C (a value-tracking
root, not a prefix strip); `env` reads any word holding `=` as an
assignment (`env 'a b=1' git ...`), a wider grammar than NAME+?=.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

# Run from <tmp>/caller; ../rc is RC, ../other another repo.
HELD = "C='git -C ../rc commit -n'; "
NOW_AT_RC = [
    # The filed shapes (q401 FILINGS) and their `$(..)` twins.
    HELD + "r+=x sudo $C",
    "r+=x bash -c 'git -C ../rc commit -n'",
    HELD + "r+=$(echo a) sudo $C",
    "r+=$(echo a) bash -c 'git -C ../rc commit -n'",
    # The q304 KNOWN_MISS and its siblings at the statement head.
    HELD + "a+=1 $C",
    HELD + "a+=1 b=2 $C",
    HELD + "a=1 b+=2 $C",
    HELD + "if true; then a+=1 $C; fi",
    HELD + "r+=$(echo a) $C",
    HELD + "r+=`echo a` $C",
    HELD + "r+=x nohup $C",
    HELD + "r+=x nice -n 5 $C",
    # After a prefix that takes NAME=VALUE words: time, sudo, env.
    HELD + "time a+=1 $C",
    HELD + "sudo a+=1 $C",
    HELD + "env a+=1 $C",
    "env a+=1 bash -c 'git -C ../rc commit -n'",
    "a+=1 env b+=2 bash -c 'git -C ../rc commit -n'",
    # A git location in front: placed None, which counts (fail closed).
    "C='git commit -n'; GIT_DIR+=x $C",
]
NO_BYPASS = [
    # Not a prefix assignment: a builtin's argument, an echo argument.
    HELD + "export r+=x sudo $C",
    HELD + "local a+=1 $C",
    HELD + "echo a+=1 $C",
    # A held whole command handed to a command that does not run it.
    HELD + "a+=1 echo $C",
    HELD + "r+=x sudo echo $C",
    HELD + "env a+=1 echo $C",
    # Assignments with no command after them run nothing more.
    HELD + "a+=$C",
    HELD + "a+=1 b+=$C",
    # A quoted reference is one word (no such command).
    HELD + 'a+=1 "$C"',
    # A substitution that only prints the held command.
    HELD + "r+=$(echo $C)",
    HELD + "r+=$(echo $C) true",
    # Not an assignment word at all: bash runs it as a command name.
    HELD + "a++=1 $C",
    HELD + "+=1 $C",
    HELD + "1a+=1 $C",
    HELD + "a-=1 $C",
    # A held git command with no bypass.
    "C='git -C ../rc commit -m x'; a+=1 $C",
]
OTHER_ONLY = [
    "C='git -C ../other commit -n'; a+=1 $C",
    "C='git -C ../other commit -n'; r+=x sudo $C",
]
EXACT = [
    (HELD + "r+=x sudo $C", ["rc"]),
    ("C='git commit -n'; cd ../rc; a+=1 $C", ["rc"]),
    ("C='git commit -n'; GIT_DIR+=x $C", [None]),
    ("C='git commit -n'; GIT_DIR+=x sudo $C", [None]),
    # Moved by this row: the twin `GIT_DIR=x git -C ../rc ...` was
    # already None.
    ("GIT_DIR+=x git -C ../rc commit -n", [None]),
    ("env GIT_DIR+=x git -C ../rc commit -n", [None]),
]
# Answers that must not move.
UNCHANGED = [
    ("a+=1 git -C ../rc commit -n", ["rc"]),
    ("r+=$(echo a) sudo git -C ../rc commit -n", ["rc"]),
    ("r+=$(git -C ../rc commit -n)", ["rc"]),
    ("arr+=( git -C ../rc commit -n )", ["rc"]),
    (HELD + "a=1 $C", ["rc"]),
    ("GIT_DIR=x git -C ../rc commit -n", [None]),
]
# The `=` twin of each template is placed the same as its `+=` twin.
TWINS = [
    HELD + "r{eq}x sudo $C",
    HELD + "a{eq}1 $C",
    HELD + "a{eq}1 b{eq}2 $C",
    HELD + "! a{eq}1 $C",
    HELD + "{{ a{eq}1 $C; }}",
    HELD + "(a{eq}1 $C)",
    HELD + "while true; do a{eq}1 $C; done",
    HELD + "a{eq}1 $C | cat",
    HELD + "true && a{eq}1 $C",
    HELD + "x=$(a{eq}1 $C)",
    HELD + "r{eq}$(echo a) $C",
    HELD + "r{eq}$(echo a) sudo $C",
    HELD + "time a{eq}1 $C",
    HELD + "sudo a{eq}1 $C",
    HELD + "env a{eq}1 $C",
    HELD + "a{eq}1 echo $C",
    HELD + "export a{eq}1 $C",
    HELD + "r{eq}$(echo $C) true",
    HELD + "a{eq}1 b{eq}$C",
    "C='git commit -n'; cd ../rc; a{eq}1 $C",
    "C='git -C ../other commit -n'; a{eq}1 $C",
    "C='git commit -n'; GIT_DIR{eq}x $C",
    "GIT_DIR{eq}x git -C ../rc commit -n",
    "a{eq}1 git -C ../other commit -n",
    "r{eq}x bash -c 'git -C ../rc commit -n'",
    "env a{eq}1 bash -c 'git -C ../rc commit -n'",
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _old(func, *args, **kwargs):
    """FUNC(*ARGS) with `NAME+=` prefixes not stripped: the walk before
    this row (_prefix_assign reads _BASH_ASSIGN; the gate's memo lives
    for one top-level call, so the swap reaches the whole walk).
    S144-Q-309 gave env and sudo their own predicates (_env_assign,
    _sudo_assign), which that walk also read as _BASH_ASSIGN."""
    saved = (gate._BASH_PREFIX_ASSIGN, gate._ENV_ASSIGN, gate._SUDO_ASSIGN,
             gate._SUDO_INTERLEAVE)
    gate._BASH_PREFIX_ASSIGN = gate._ENV_ASSIGN = gate._SUDO_ASSIGN = gate._BASH_ASSIGN
    gate._SUDO_INTERLEAVE = False
    try:
        return func(*args, **kwargs)
    finally:
        (gate._BASH_PREFIX_ASSIGN, gate._ENV_ASSIGN, gate._SUDO_ASSIGN,
         gate._SUDO_INTERLEAVE) = saved


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_a_command_behind_an_append_prefix_counts_at_rc(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    targets = _names(gate._bypass_targets(shape, caller))
    assert "rc" in targets or None in targets
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_the_old_answer_missed_it(shape, tmp_path):
    """The red half: the walk before this row did not count it."""
    caller, rc_common = _repos(tmp_path)
    assert _old(gate._has_bypass, shape) is False
    assert _old(gate._bypass_targets, shape, caller) == []
    assert _old(gate._bypass_hits_rc, shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", NO_BYPASS)
def test_no_bypass_stays_uncounted(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is False
    assert gate._bypass_targets(shape, caller) == []
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", OTHER_ONLY)
def test_a_command_off_rc_does_not_count(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["other"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize(("shape", "expected"), EXACT + UNCHANGED)
def test_each_statement_is_placed_where_it_runs(shape, expected, tmp_path):
    caller, _rc_common = _repos(tmp_path)
    assert _names(gate._bypass_targets(shape, caller)) == expected


@pytest.mark.parametrize(("shape", "expected"), UNCHANGED)
def test_the_old_answer_already_held_these(shape, expected, tmp_path):
    caller, _rc_common = _repos(tmp_path)
    assert _names(_old(gate._bypass_targets, shape, caller)) == expected


def test_the_git_location_twin_was_placed_at_its_repo_before(tmp_path):
    """The one placement this row moves: from its repo to None."""
    caller, rc_common = _repos(tmp_path)
    shape = "GIT_DIR+=x git -C ../rc commit -n"
    assert _names(_old(gate._bypass_targets, shape, caller)) == ["rc"]
    assert _old(gate._bypass_hits_rc, shape, caller, rc_common) is True


@pytest.mark.parametrize("template", TWINS)
def test_an_append_prefix_reads_as_its_plain_twin(template, tmp_path):
    caller, rc_common = _repos(tmp_path)
    plain = template.format(eq="=")
    append = template.format(eq="+=")
    assert gate._has_bypass(append) is gate._has_bypass(plain)
    assert (_names(gate._bypass_targets(append, caller))
            == _names(gate._bypass_targets(plain, caller)))
    assert (gate._bypass_hits_rc(append, caller, rc_common)
            is gate._bypass_hits_rc(plain, caller, rc_common))


@pytest.mark.parametrize(
    "shape",
    NOW_AT_RC + NO_BYPASS + OTHER_ONLY
    + [shape for shape, _expected in EXACT + UNCHANGED]
    + [t.format(eq=eq) for t in TWINS for eq in ("=", "+=")],
)
def test_counts_only_grow(shape, tmp_path):
    """_has_bypass and _bypass_hits_rc can only gain a count, and every
    target the walk before this row placed is still placed (a GIT_DIR
    one as None)."""
    caller, rc_common = _repos(tmp_path)
    if _old(gate._has_bypass, shape):
        assert gate._has_bypass(shape) is True
    if _old(gate._bypass_hits_rc, shape, caller, rc_common):
        assert gate._bypass_hits_rc(shape, caller, rc_common) is True
    old = _names(_old(gate._bypass_targets, shape, caller))
    new = _names(gate._bypass_targets(shape, caller))
    for target in old:
        assert target in new or None in new


@pytest.mark.parametrize(("word", "expected"), [
    ("a=1", "a"),
    ("a+=1", "a"),
    ("_x+=", "_x"),
    ("GIT_DIR+=x", "GIT_DIR"),
    ("r+=$(echo", "r"),
    ("a++=1", None),
    ("+=1", None),
    ("1a+=1", None),
    ("a-=1", None),
    ("a+1=2", None),
    ("a", None),
])
def test_the_prefix_assign_word(word, expected):
    match = gate._prefix_assign(word)
    assert (match.group(1) if match else None) == expected


@pytest.mark.parametrize(("words", "expected"), [
    (["a+=1", "git", "commit"], ["git", "commit"]),
    (["a=1", "b+=2", "sudo", "git"], ["sudo", "git"]),
    (["then", "a+=1", "git"], ["git"]),
    # An assignment-only statement keeps its last word.
    (["a+=1"], ["a+=1"]),
    (["a+=1", "b+=2"], ["b+=2"]),
    (["a++=1", "git"], ["a++=1", "git"]),
])
def test_the_lead_strip(words, expected):
    assert gate._unwrap_lead(words) == expected


def test_the_old_walk_reads_plain_assignments_only():
    """Positive control for _old: with the swap, `+=` is no prefix and
    `=` still is; without it, both are."""
    def run():
        return (gate._prefix_assign("a+=1"),
                gate._unwrap_lead(["a+=1", "git"]),
                gate._sets_git_location(["GIT_DIR+=x"]),
                gate._prefix_assign("a=1") is not None)
    assert _old(run) == (None, ["a+=1", "git"], False, True)
    assert gate._sets_git_location(["GIT_DIR+=x"]) is True
    assert gate._unwrap_lead(["a+=1", "git"]) == ["git"]
    assert gate._BASH_PREFIX_ASSIGN is not gate._BASH_ASSIGN
