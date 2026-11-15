"""S144-Q-307: a redirection before a held head is no command word, so the
held git command after it is read (`C='git -C <rc> commit -n'; a=1
>/dev/null $C` counts at RC).

Bash removes every unquoted redirection from a simple command before it
runs it, wherever the redirection stands, so `a=1 >/dev/null $C`, `a=1
2>&1 $C` and `>/dev/null $C` run `git -C <rc> commit -n` (Git Bash,
measured from a script file: the held `echo RAN` twin runs in every
shape in NOW_AT_RC). _bypass_targets answered [] for them (a MISS, fail
open): the S144-Q-275 / S144-Q-304 head readings stop at the first word
that is neither a keyword, a prefix assignment nor a wrapper, and a
redirection word is none of them.

The same root placed a cd behind a redirection at the caller only
(`>x cd ../rc; git commit -n`): bash moves (`>x cd sub; pwd` prints
`.../sub`), while Windows PowerShell 5.1 and PowerShell 7 read `>` as a
command name and stay, so the directory after it is unknown, as for the
S144-Q-303 cd behind a prefix assignment.

The fix (_without_redirects, under _LEAD_REDIRECT) drops a word only when
its RAW token opens with an unquoted redirection operator AND the word is
the statement's own text: bash parses redirections before expansion, so
a quoted or escaped operator (`'>x' $C`, `\\>x $C`) or one a variable
holds (`R='>x'; $R $C`) is a command name and nothing runs (measured:
`>x: command not found`). Keyword heads are read before the redirections
are removed: after a redirection bash reads `!`, `then` or `{` as a command
name (measured: `>x ! $C` fails with `!: command not found`). A
here-document `<<` and the `>|` clobber (split at its `|` by
_STATEMENT_BREAK, another root) are not read.

Decided, kept: `>x time $C` counts. After a redirection `time` is no bash
keyword but a command name; Git Bash has no `time` binary (measured:
`time: command not found`), a POSIX host's /usr/bin/time runs its
arguments. The gate already counts `sudo $C`, whose binary Git Bash lacks
too. Reverses if: the gate stops counting a wrapper it cannot find on
the host.
"""
from __future__ import annotations

import contextvars
from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

# Run from <tmp>/caller; ../rc is RC, ../other another repo.
HELD = "C='git -C ../rc commit -n'; "
NOW_AT_RC = [
    # The filed shapes.
    HELD + "a=1 >/dev/null $C",
    HELD + "a=1 2>&1 $C",
    # No prefix assignment at all (the measure-first half of the row).
    HELD + ">/dev/null $C",
    HELD + "2>&1 $C",
    # A target in its own word, input, here-string, fd forms.
    HELD + "a=1 > out.txt $C",
    HELD + "< in.txt $C",
    HELD + "<<< hi $C",
    HELD + "3>&- $C",
    HELD + "&>o3 $C",
    HELD + "a=1 &>o4 $C",
    HELD + "a=1 >>log $C",
    HELD + "a=1 {fd}>o5 $C",
    # Interleaved with prefix assignments, either order.
    HELD + ">/dev/null a=1 $C",
    HELD + "a=1 2>/dev/null b=2 $C",
    # Behind and after a wrapper (bash removes it before nohup reads argv).
    HELD + "2>&1 nohup $C",
    HELD + "nohup >x $C",
    HELD + ">x time $C",
    # Behind keyword heads, a group, a subshell, in a pipeline.
    HELD + "if true; then >x $C; fi",
    HELD + "{ >x $C; }",
    HELD + "(>x $C)",
    HELD + "if true; then (>x $C); fi",
    HELD + "! (>x $C)",
    HELD + ">x $C | cat",
]
NO_BYPASS = [
    # The filed negative: the held command is only printed.
    HELD + ">/dev/null echo $C",
    HELD + "a=1 >/dev/null echo $C",
    HELD + "2>&1 echo $C",
    # A quoted, escaped or variable-held operator is a command name
    # (bash: `>x: command not found`).
    HELD + "'>x' $C",
    HELD + "\\>x $C",
    HELD + "R='>x'; $R $C",
    # An ambiguous redirect runs nothing (bash: `$F: ambiguous redirect`).
    HELD + "F='a b'; > $F $C",
    # A redirection inside a substitution that only prints the command.
    HELD + "r=$(echo >x $C)",
    # A process substitution is no redirection (bash runs /dev/fd/63).
    HELD + ">(cat) $C",
    # A keyword after a redirection is a command name (bash: `!: command
    # not found`, `then: command not found`, `{ ... }` a syntax error).
    HELD + ">x ! $C",
    HELD + ">x ! a=1 $C",
    HELD + ">x ! nohup $C",
    HELD + "2>&1 then $C",
    HELD + ">x { $C; }",
    HELD + "a=1 >x { $C; }",
    # A held git command with no bypass.
    "C='git -C ../rc commit -m x'; >x $C",
]
OTHER_ONLY = [
    "C='git -C ../other commit -n'; >x $C",
]
EXACT = [
    (HELD + "a=1 >/dev/null $C", ["rc"]),
    # The answer before this row stays the prefix: the held read is
    # appended after it (the S144-Q-275 recording layer).
    (HELD + ">x $C; git -C ../other commit -n", ["other", "rc"]),
    # The cd sibling (the S144-Q-303 reading): the directory after it is
    # unknown (bash moves, PowerShell does not), appended after the old
    # answer.
    (">x cd ../rc; git commit -n", ["caller", None]),
    ("> x cd ../rc; git commit -n", ["caller", None]),
    ("a=1 2>&1 cd ../rc; git commit -n", ["caller", None]),
    (">/dev/null a=1 cd ../rc; git commit -n", ["caller", None]),
    ("2>&1 pushd ../rc; git commit -n", ["caller", None]),
    ("then >x cd ../rc; git commit -n", ["caller", None]),
]
# Answers that must not move.
UNCHANGED = [
    (">/dev/null git -C ../rc commit -n", ["rc"]),
    ("a=1 2>&1 git -C ../rc commit -n", ["rc"]),
    (HELD + "$C >/dev/null", ["rc"]),
    (HELD + "a=1 $C", ["rc"]),
    ("r=x cd ../rc; git commit -n", ["caller", None]),
    # Bash runs `>x` as a command name: no cd runs.
    ("'>x' cd ../rc; git commit -n", ["caller"]),
    ("R='>x'; $R cd ../rc; git commit -n", ["caller"]),
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _old(func, *args, **kwargs):
    """FUNC(*ARGS) with the redirection reading off: the walk before this
    row."""
    def run():
        gate._LEAD_REDIRECT.set(False)
        return func(*args, **kwargs)
    return contextvars.copy_context().run(run)


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_a_held_head_behind_a_redirection_counts_at_rc(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert "rc" in _names(gate._bypass_targets(shape, caller))
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_the_old_answer_missed_it(shape, tmp_path):
    """The red half: the walk before this row did not place it at RC."""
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


@pytest.mark.parametrize("shape", [
    ">x cd ../rc; git commit -n",
    "a=1 2>&1 cd ../rc; git commit -n",
])
def test_the_old_answer_placed_the_cd_sibling_at_the_caller(shape, tmp_path):
    caller, _rc_common = _repos(tmp_path)
    assert _names(_old(gate._bypass_targets, shape, caller)) == ["caller"]


@pytest.mark.parametrize(
    "shape",
    NOW_AT_RC + NO_BYPASS + OTHER_ONLY
    + [shape for shape, _expected in EXACT + UNCHANGED],
)
def test_the_old_answer_is_a_prefix(shape, tmp_path):
    """_bypass_hits_rc can only gain a count: the answer before this row
    is a prefix of the new one."""
    caller, rc_common = _repos(tmp_path)
    old = _old(gate._bypass_targets, shape, caller)
    new = gate._bypass_targets(shape, caller)
    assert new[:len(old)] == old
    if _old(gate._has_bypass, shape):
        assert gate._has_bypass(shape) is True
    if _old(gate._bypass_hits_rc, shape, caller, rc_common):
        assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize(("words", "raw", "own", "expected"), [
    # A glued target, a target in its own word, fd forms.
    (["a=1", ">x", "git"], ["a=1", ">x", "git"], [True] * 3,
     (["a=1", "git"], [0, 2])),
    ([">", "x", "git"], [">", "x", "git"], [True] * 3, (["git"], [2])),
    (["2>&1", "{fd}>y", "git"], ["2>&1", "{fd}>y", "git"], [True] * 3,
     (["git"], [2])),
    # A glued subshell `(` is the caller's to strip first.
    (["(>x", "git"], ["(>x", "git"], [True, True], (["(>x", "git"], [0, 1])),
    # Quoted or variable-held operators are command words.
    ([">x", "git"], ["'>x'", "git"], [True, True], ([">x", "git"], [0, 1])),
    ([">x", "git"], [">x", "git"], [False, True], ([">x", "git"], [0, 1])),
    # A process substitution is a word.
    ([">(cat)", "git"], [">(cat)", "git"], [True, True],
     ([">(cat)", "git"], [0, 1])),
    # A here-document or a dangling operator is not read at all.
    (["<<EOF", "git"], ["<<EOF", "git"], [True, True], None),
    (["git", ">"], ["git", ">"], [True, True], None),
])
def test_without_redirects(words, raw, own, expected):
    got = gate._without_redirects(words, raw, own)
    if expected is None:
        assert got is None
    else:
        kept, _kept_raw, index = got
        assert (kept, index) == expected


def test_a_statement_opening_with_a_named_fd_redirection(tmp_path):
    """S144-Q-311 (shipped): _bare keeps a lead `{` that opens a named-fd
    redirection word (tests/test_stop_claim_gate_named_fd_lead_s144q311.py
    holds the row's own tests)."""
    caller, rc_common = _repos(tmp_path)
    assert gate._bypass_hits_rc(HELD + "{fd}>o5 $C", caller, rc_common)


def test_the_mode_is_in_the_memo_key():
    """An answer memoised with the reading on is not reused with it off."""
    shape = HELD + ">x $C"

    def both():
        on = gate._has_bypass(shape)
        gate._LEAD_REDIRECT.set(False)
        return on, gate._has_bypass(shape)

    assert gate._memo_scope(
        lambda: contextvars.copy_context().run(both)) == (True, False)
