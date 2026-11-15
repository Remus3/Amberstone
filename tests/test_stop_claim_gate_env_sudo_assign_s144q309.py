"""S144-Q-309: `env` and `sudo` read their assignment words with their own
grammar, wider than bash's NAME+?=, so the launcher or held git command
after such a word is read (`env 'a b=1' bash -c 'git -C <rc> commit -n'`).

Measured with Git Bash (GNU env 8.32): `env 'a b=1' cmd`, `env 1a=1 cmd`,
`env a-b=1 cmd`, `env =x cmd`, `env '=' cmd` and `env -- =x cmd` all run
cmd, so GNU env takes ANY word holding `=` as an assignment. sudo 1.9 has
no binary on this box; its rule is read from its source
(src/parse_args.c, macro `is_envar`): a word holding `=` that does not
start with `/` or `=`, read between its options (getopt resumes after
each one) until a `--`. So `sudo a=1 -u root cmd` runs cmd, `sudo =x cmd`
and `sudo /x=1 cmd` run the word itself, and after `--` no word is one.

Every prefix strip of the gate read env's and sudo's words with the bash
grammar (_prefix_assign), so such a word was read as the command and the
launcher or held head after it was never read (a MISS, fail open). The
literal `git ... -n` twins already counted (the walk finds a later git
word), so the misses are the launcher (`bash -c`) and held-head (`$C`)
shapes.

The fix: _env_assign in _env_options, _sudo_assign in _prefix_unwrapped
(interleaved with sudo's options; past a `--` the bash-grammar strip the
walk before this row made is kept, a conservative over-count, so no new
count is added there). `time` keeps bash's grammar (it is a bash keyword
in front of a simple command). A stripped word was never a command the
walk read, so only readings after it are added.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

# Run from <tmp>/caller; ../rc is RC, ../other another repo.
HELD = "C='git -C ../rc commit -n'; "
LAUNCH = "bash -c 'git -C ../rc commit -n'"
NOW_AT_RC = [
    # env: any word holding `=`.
    "env 'a b=1' " + LAUNCH,
    "env 1a=1 " + LAUNCH,
    "env a-b=1 " + LAUNCH,
    "env =x " + LAUNCH,
    "env '=' " + LAUNCH,
    "env -- =x " + LAUNCH,
    "env -i 'a.b=1' " + LAUNCH,
    "env a=1 'b c=2' " + LAUNCH,
    HELD + "env =x $C",
    HELD + "env 'a b=1' $C",
    HELD + "env 1a=1 $C",
    "env 'a b=1' nohup " + LAUNCH,
    "nohup env 1a=1 " + LAUNCH,
    "r=$(env 1a=1 " + LAUNCH + ")",
    # sudo: a word holding `=` not starting with `/` or `=` ...
    "sudo 1a=1 " + LAUNCH,
    "sudo 'a b=1' " + LAUNCH,
    "sudo a-b=1 " + LAUNCH,
    "sudo x/y=1 " + LAUNCH,
    HELD + "sudo 'a b=1' $C",
    HELD + "sudo 1a=1 $C",
    # ... read between its options.
    "sudo a=1 -u root " + LAUNCH,
    "sudo -u root a=1 -n " + LAUNCH,
    "sudo 1a=1 -u root 'b c=2' " + LAUNCH,
    HELD + "sudo a=1 -u root $C",
    HELD + "sudo a=1 -n $C",
]
# A move behind an interleaved option is read: placed None (fail closed).
MOVED = [
    ("sudo a=1 -D x bash -c 'git commit -n'", [None]),
    ("cd ../rc; sudo a=1 -D /x git commit -n", [None]),
    ("sudo a=1 -i " + LAUNCH, [None]),
    ("sudo a=1 --chdir=/tmp " + LAUNCH, [None]),
]
NO_BYPASS = [
    # sudo runs a word that starts with `=` or `/` as its command.
    "sudo =x " + LAUNCH,
    "sudo /x=1 " + LAUNCH,
    HELD + "sudo =x $C",
    # Past `--` sudo takes no VAR=value word; the old bash-grammar strip
    # does not reach `1a=1`, so it stays the command.
    HELD + "sudo -- 1a=1 $C",
    # A held whole command handed to a command that does not run it.
    HELD + "env 1a=1 echo $C",
    HELD + "sudo 'a b=1' echo $C",
    # No bypass in the launched command.
    "env 'a b=1' bash -c 'git -C ../rc commit -m x'",
    "sudo a=1 -u root bash -c 'git -C ../rc commit -m x'",
    # `time` keeps bash's grammar: `1a=1` is its command.
    HELD + "time 1a=1 $C",
]
OTHER_ONLY = [
    "env 1a=1 bash -c 'git -C ../other commit -n'",
    "sudo a=1 -u root bash -c 'git -C ../other commit -n'",
]
# Answers that must not move.
UNCHANGED = [
    ("env 1a=1 git -C ../rc commit -n", ["rc"]),
    ("env a=1 " + LAUNCH, ["rc"]),
    ("sudo a=1 " + LAUNCH, ["rc"]),
    # The kept over-count past sudo's `--` (sudo would run `a=1`).
    ("sudo -- a=1 " + LAUNCH, ["rc"]),
    ("env -C x " + LAUNCH, [None]),
    # An option word holding `=` is an option, never a VAR=value word.
    ("sudo --chdir=/tmp " + LAUNCH, [None]),
    ("sudo --chdir=/tmp git push --no-verify", [None]),
    ("sudo -h=host bash -c 'git commit -n'", [None]),
    ("GIT_DIR=x git -C ../rc commit -n", [None]),
    ("env GIT_DIR=x git -C ../rc commit -n", [None]),
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _old(func, *args, **kwargs):
    """FUNC(*ARGS) as the walk before this row read it: env's and sudo's
    words in bash's grammar, no interleave (the gate's memo lives for
    one top-level call, so the swap reaches the whole walk)."""
    saved = gate._ENV_ASSIGN, gate._SUDO_ASSIGN, gate._SUDO_INTERLEAVE
    gate._ENV_ASSIGN = gate._SUDO_ASSIGN = gate._BASH_PREFIX_ASSIGN
    gate._SUDO_INTERLEAVE = False
    try:
        return func(*args, **kwargs)
    finally:
        gate._ENV_ASSIGN, gate._SUDO_ASSIGN, gate._SUDO_INTERLEAVE = saved


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_a_command_behind_an_env_or_sudo_word_counts_at_rc(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["rc"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", NOW_AT_RC + [s for s, _e in MOVED[:1] + MOVED[2:]])
def test_the_old_answer_missed_it(shape, tmp_path):
    """The red half: the walk before this row did not count it."""
    caller, rc_common = _repos(tmp_path)
    assert _old(gate._has_bypass, shape) is False
    assert _old(gate._bypass_targets, shape, caller) == []
    assert _old(gate._bypass_hits_rc, shape, caller, rc_common) is False


@pytest.mark.parametrize(("shape", "expected"), MOVED + UNCHANGED)
def test_each_statement_is_placed_where_it_runs(shape, expected, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _names(gate._bypass_targets(shape, caller)) == expected
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


def test_the_moved_literal_twin_was_placed_at_its_repo_before(tmp_path):
    """The one placement this row moves: from its repo to None."""
    caller, rc_common = _repos(tmp_path)
    shape = "cd ../rc; sudo a=1 -D /x git commit -n"
    assert _names(_old(gate._bypass_targets, shape, caller)) == ["rc"]
    assert _old(gate._bypass_hits_rc, shape, caller, rc_common) is True


@pytest.mark.parametrize(("shape", "expected"), UNCHANGED)
def test_the_old_answer_already_held_these(shape, expected, tmp_path):
    caller, _rc_common = _repos(tmp_path)
    assert _names(_old(gate._bypass_targets, shape, caller)) == expected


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


@pytest.mark.parametrize(
    "shape",
    NOW_AT_RC + NO_BYPASS + OTHER_ONLY
    + [shape for shape, _expected in MOVED + UNCHANGED],
)
def test_counts_only_grow(shape, tmp_path):
    """_has_bypass and _bypass_hits_rc can only gain a count, and every
    target the walk before this row placed is still placed (a moved one
    as None)."""
    caller, rc_common = _repos(tmp_path)
    if _old(gate._has_bypass, shape):
        assert gate._has_bypass(shape) is True
    if _old(gate._bypass_hits_rc, shape, caller, rc_common):
        assert gate._bypass_hits_rc(shape, caller, rc_common) is True
    old = _names(_old(gate._bypass_targets, shape, caller))
    new = _names(gate._bypass_targets(shape, caller))
    for target in old:
        assert target in new or None in new


@pytest.mark.parametrize(("word", "env_name", "sudo_name"), [
    ("a=1", "a", "a"),
    ("a b=1", "a b", "a b"),
    ("1a=1", "1a", "1a"),
    ("a-b=1", "a-b", "a-b"),
    ("a+=1", "a+", "a+"),
    ("x/y=1", "x/y", "x/y"),
    ("=x", "", None),
    ("=", "", None),
    ("/x=1", "/x", None),
    ("a=b=c", "a", "a"),
    ("a", None, None),
    ("", None, None),
])
def test_the_assignment_words(word, env_name, sudo_name):
    env = gate._env_assign(word)
    sudo = gate._sudo_assign(word)
    assert (env.group(1) if env else None) == env_name
    assert (sudo.group(1) if sudo else None) == sudo_name


@pytest.mark.parametrize(("name", "rest", "expected"), [
    ("sudo", ["a=1", "-u", "root", "git"], (["git"], False)),
    ("sudo", ["-u", "root", "1a=1", "-n", "git"], (["git"], False)),
    ("sudo", ["a=1", "-D", "x", "git"], (["git"], True)),
    # getopt reads an option word first, `=` or not (q309 corpus diff).
    ("sudo", ["--chdir=/tmp", "git"], (["git"], True)),
    ("sudo", ["a=1", "--chdir=/tmp", "b=2", "git"], (["git"], True)),
    ("sudo", ["-u", "root", "-", "git"], (["-", "git"], False)),
    ("sudo", ["=x", "git"], (["=x", "git"], False)),
    ("sudo", ["/x=1", "git"], (["/x=1", "git"], False)),
    # Past `--`: the old bash-grammar strip only.
    ("sudo", ["--", "1a=1", "git"], (["1a=1", "git"], False)),
    ("sudo", ["--", "a=1", "git"], (["git"], False)),
    ("sudo", ["--", "-u", "git"], (["-u", "git"], False)),
    # A lone VAR=value word: sudo runs nothing.
    ("sudo", ["a=1"], ([], False)),
    # `time` keeps bash's grammar.
    ("time", ["1a=1", "git"], (["1a=1", "git"], False)),
    ("time", ["a=1", "git"], (["git"], False)),
])
def test_the_prefix_unwrap(name, rest, expected):
    assert gate._prefix_unwrapped(name, rest) == expected


@pytest.mark.parametrize(("rest", "expected"), [
    (["1a=1", "=x", "a b=1", "git"], (["git"], [], False)),
    (["--", "=x", "git"], (["git"], [], False)),
    (["-i", "a.b=1", "git"], (["git"], [], False)),
    # env's options stop at its first non-option word (getopt `+`).
    (["1a=1", "-C", "x", "git"], (["-C", "x", "git"], [], False)),
])
def test_the_env_options(rest, expected):
    assert gate._env_options(rest) == expected


def test_the_old_walk_reads_bash_grammar_only():
    """Positive control for _old: with the swap, env's and sudo's own
    words are no assignment and sudo does not interleave."""
    def run():
        return (gate._env_assign("1a=1"), gate._sudo_assign("a b=1"),
                gate._env_options(["1a=1", "git"])[0],
                gate._prefix_unwrapped("sudo", ["a=1", "-u", "root", "git"]))
    assert _old(run) == (None, None, ["1a=1", "git"], (["-u", "root", "git"], False))
    assert gate._env_options(["1a=1", "git"])[0] == ["git"]
    assert gate._SUDO_INTERLEAVE is True
    assert gate._ENV_ASSIGN is not gate._BASH_PREFIX_ASSIGN
