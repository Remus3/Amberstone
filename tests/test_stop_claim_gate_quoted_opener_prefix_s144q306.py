"""S144-Q-306: a prefix assignment whose value holds a QUOTED or ESCAPED
substitution opener is a whole word, so the held head or cd after it is
read (`C='git -C <rc> commit -n'; b='$(x' $C` counts at RC).

Bash runs `b='$(x' $C` as `git -C <rc> commit -n` with b set to the
literal `$(x` (Git Bash, measured: the held `echo RAN` twin prints RAN),
but _bypass_targets answered [] for it (a MISS, fail open). _tokens
removes quotes before _whole_assign_word (S144-Q-304) reads the word, so
`b='$(x'` reached it as `b=$(x` and was read as the fragment _tokens
splits off an unquoted `r=$(echo $C)`. The same root hid a cd behind
such a prefix from the S144-Q-303 reading (`b='$(x' cd ../rc; git commit
-n` was placed at the caller only; Git Bash moves: `b='$(x' cd sub; pwd`
prints `.../sub`).

The fix (_raw_whole_word, under _QUOTED_OPEN) reads the word's RAW token
(quotes and backslashes in place): an opener inside single quotes, an
ANSI-C `$'...'` or behind a backslash is data, so the word is whole. It
only ever turns a non-whole word whole, so counts only grow.

Measured NOT to run in Git Bash (a syntax error, nothing runs), so they
stay uncounted although the filed row listed two of them: a double-quoted
opener opens a real substitution (`b="$(x" $C`, `b="`x" $C`), and
`a=\\$(x $C` escapes the `$` but leaves an unquoted `(`. PowerShell runs
none of these shapes either (`b=...` is a command name there).
"""
from __future__ import annotations

import contextvars
from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

# Run from <tmp>/caller; ../rc is RC, ../other another repo.
HELD = "C='git -C ../rc commit -n'; "
NOW_AT_RC = [
    # The filed shape.
    HELD + "b='$(x' $C",
    # Single-quoted, ANSI-C quoted or escaped openers are data.
    HELD + "b='$(' $C",
    HELD + "b='`x' $C",
    HELD + "b=\\`x $C",
    HELD + "b=$'$(x' $C",
    HELD + 'b="\\$(x" $C',
    HELD + 'b="\\`x" $C',
    HELD + "b=a'$('b $C",
    # Behind other prefixes and keyword heads, in a pipeline.
    HELD + "a=1 b='$(x' $C",
    HELD + "b='$(x' a=1 $C",
    HELD + "b='$(x' $C | cat",
    HELD + "if true; then b='$(x' $C; fi",
    # A subshell's leading `(` is no opener of the word.
    HELD + "(b='$(x' $C)",
    HELD + "{ b='$(x' $C; }",
    # A close later in the command does not decide it.
    HELD + "b='$(x' $C -m ')'",
]
NO_BYPASS = [
    # Bash syntax errors (measured): nothing runs.
    HELD + 'b="$(x" $C',
    HELD + 'b="`x" $C',
    HELD + "a=\\$(x $C",
    # The S144-Q-304 fragments stay fragments: these only print.
    HELD + "r=$(echo $C)",
    HELD + "r=$(echo $C) true",
    HELD + "r=`echo $C` true",
    # A quoted opener before a command that does not run the held one.
    HELD + "b='$(x' echo $C",
    # A held git command with no bypass.
    "C='git -C ../rc commit -m x'; b='$(x' $C",
]
OTHER_ONLY = [
    "C='git -C ../other commit -n'; b='$(x' $C",
]
EXACT = [
    (HELD + "b='$(x' $C", ["rc"]),
    # The answer before this row stays the prefix: the held read is
    # appended after it (the S144-Q-275 recording layer).
    (HELD + "b='$(x' $C; git -C ../other commit -n", ["other", "rc"]),
    # The cd sibling (S144-Q-303 reading): the directory after it is
    # unknown (bash moves, PowerShell does not), appended after the old
    # answer.
    ("b='$(x' cd ../rc; git commit -n", ["caller", None]),
    ("b=\\`x cd ../rc; git commit -n", ["caller", None]),
    ("then b='$(x' cd ../rc; git commit -n", ["caller", None]),
    ("b='$(x' pushd ../rc; git commit -n", ["caller", None]),
]
# Answers that must not move.
UNCHANGED = [
    ("b='$(x' git -C ../rc commit -n", ["rc"]),
    ("G=git; b='$(x' $G -C ../rc commit -n", ["rc"]),
    (HELD + "b='$(x' sudo $C", ["rc"]),
    (HELD + "a=1 $C", ["rc"]),
    ("r=x cd ../rc; git commit -n", ["caller", None]),
    ('b="$(x" cd ../rc; git commit -n', ["caller"]),
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _old(func, *args, **kwargs):
    """FUNC(*ARGS) with the raw-token reading off: the walk before this
    row."""
    def run():
        gate._QUOTED_OPEN.set(False)
        return func(*args, **kwargs)
    return contextvars.copy_context().run(run)


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_a_held_head_behind_a_quoted_opener_counts_at_rc(shape, tmp_path):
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


def test_the_old_answer_placed_the_cd_sibling_at_the_caller(tmp_path):
    caller, _rc_common = _repos(tmp_path)
    assert _names(_old(gate._bypass_targets,
                       "b='$(x' cd ../rc; git commit -n", caller)) == ["caller"]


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


@pytest.mark.parametrize(("raw", "expected"), [
    # Unquoted openers left open: the split fragment (S144-Q-304).
    ("r=$(echo", False),
    ("r=`echo", False),
    # Double-quoted openers are real substitutions in bash.
    ('b="$(x"', False),
    ('b="`x"', False),
    # An escaped `$` leaves a bare unquoted `(` open.
    ("a=\\$(x", False),
    # Quoted, ANSI-C quoted or escaped openers are data.
    ("b='$(x'", True),
    ("b='`x'", True),
    ("b=\\`x", True),
    ("b=$'$(x'", True),
    ('b="\\$(x"', True),
    ('b="\\`x"', True),
    ("b=a'$('b", True),
    ("(b='$(x'", True),
    # Closed and opener-free words are whole.
    ("r=$(echo)", True),
    ("r=`echo`", True),
    ("a=1", True),
    ("b=\\(", True),
])
def test_raw_whole_word(raw, expected):
    assert gate._raw_whole_word(raw) is expected
