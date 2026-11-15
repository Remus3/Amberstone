"""S144-Q-312: the bash `>|` (clobber) redirection is one operator, not a
`>` and a pipe, so `C='git -C <rc> commit -n'; a=1 >|x $C` counts at RC.

_STATEMENT_BREAK split `>|x` at its `|`, so the statement `a=1 >|x $C`
became `a=1 >` and `x $C`, and the held git command behind it was never
read. Measured with Git Bash (`bash -c '<shape>'`, the command being
`touch RAN`, each in an empty directory): `C='touch RAN'; a=1 >|x $C`,
`C='touch RAN'; >|x $C`, `>|x touch RAN`, `touch >|x RAN`, `>| x touch
RAN`, `2>|x touch RAN`, `>|x bash -c 'touch RAN'` and, under `set -o
noclobber` with x already there, `>|x touch RAN` all ran it.

A `|` after a `>` stays a pipe where bash reads one (measured the same
way): `echo \\>| touch RAN` (an escaped `>` is a word) and `echo
>`echo x`| touch RAN` (the `|` follows a backtick, not a `>`) ran the
command after the pipe. `echo a >>| touch RAN`, `echo a <>| touch RAN`,
`echo a &>| touch RAN` and `echo a >|| touch RAN` are bash syntax errors
and ran nothing; the split there is kept as it was (a fail-closed
reading). `echo >| touch RAN` ran nothing: `>|touch` is a redirection to
a file named touch, so `echo >| git -C <rc> commit -n` is an over-count,
kept (the answer before this row stays a prefix).

Not this row: `git >|x -C <rc> commit -n` stays uncounted, as `git >x -C
<rc> commit -n` already was (a redirection between git and its global
options; filed as S144-Q-321).

The reading rides a mode (_CLOBBER_SPLIT): _has_bypass at the top is the
walk without it OR the walk with it (a command holding `>|` only), and the
new outermost _bypass_targets layer computes the answer without it first,
returns it as it is when it holds None, and otherwise appends only the
targets it does not name yet, so _bypass_hits_rc can only gain a count.
"""
from __future__ import annotations

import contextvars
from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

# Run from <tmp>/caller; ../rc is RC, ../other another repo.
HELD = "C='git -C ../rc commit -n'; "
NOW_COUNTED = [
    # The filed shape (S144-Q-312 body), and the bare clobber before $C.
    HELD + "a=1 >|x $C",
    HELD + ">|x $C",
    HELD + ">|x a=1 $C",
    HELD + ">| x $C",
    HELD + "2>|x $C",
    HELD + "a=1 >|x 2>&1 $C",
    # A git statement whose flag follows the clobber word.
    "git -C ../rc commit >|x -n",
    "git -C ../rc commit 2>|x -n",
    "git -C ../rc commit >| x -n",
    # A launcher behind it (S144-Q-313's reading, now reached).
    ">|x bash -c 'git -C ../rc commit -n'",
    ">|x pwsh -Command 'git -C ../rc commit -n'",
    "a=1 >|x bash -c 'git -C ../rc commit -n'",
    # A nested script, and a list around it.
    "bash -c 'C=\"git -C ../rc commit -n\"; >|x $C'",
    "true && " + HELD + ">|x $C",
]
# Placed exactly: the old answer stays a prefix, the reading appends.
EXACT = [
    ("git -C ../other commit -n; " + HELD + ">|x $C", ["other", "rc"]),
    (HELD + ">|x $C; git -C ../other commit -n", ["other", "rc"]),
    ("C='git -C ../other commit -n'; >|x $C", ["other"]),
    ("C='git commit -n'; >|x $C", ["caller"]),
    # `echo >| cd <rc>` runs no cd (Git Bash: pwd unchanged after it): the
    # old split's cd placement stays first, the true placement appends.
    ("echo >| cd ../rc; git commit -n", ["rc", "caller"]),
]
UNCHANGED = [
    # The acceptance: `a | b` stays a pipe.
    ("echo a | git -C ../rc commit -n", ["rc"]),
    ("echo a|git -C ../rc commit -n", ["rc"]),
    ("echo a || git -C ../rc commit -n", ["rc"]),
    # An escaped `>` or a backtick before the `|`: a pipe (measured).
    ("echo \\>| git -C ../rc commit -n", ["rc"]),
    ("echo >`echo x`| git -C ../rc commit -n", ["rc"]),
    # Bash syntax errors: the split is kept as it was.
    ("echo a >>| git -C ../rc commit -n", ["rc"]),
    ("echo a <>| git -C ../rc commit -n", ["rc"]),
    ("echo a &>| git -C ../rc commit -n", ["rc"]),
    ("echo a >|| git -C ../rc commit -n", ["rc"]),
    # A quoted `>|` is data: echo prints the rest (an over-count kept as
    # it is for a quoted `>x`, before and after this row).
    ("echo '>|' git -C ../rc commit -n", ["rc"]),
    # The over-count kept (a file named git): the old answer is a prefix.
    ("echo >| git -C ../rc commit -n", ["rc"]),
    # Counted before this row, and still placed the same.
    (HELD + "$C", ["rc"]),
    (HELD + "a=1 >x $C", ["rc"]),
    (">|x git -C ../rc commit -n", ["rc"]),
    (HELD + "$C >|x", ["rc"]),
    ("git -C ../rc commit -n >|x", ["rc"]),
    (HELD + ">|x echo $C", []),
    ("C='git -C ../rc status'; >|x $C", []),
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _old(func, *args, **kwargs):
    """FUNC(*ARGS) with the _CLOBBER_SPLIT reading off: the walk before
    this row (the red run on the base source is recorded in the cycle
    report)."""
    def run():
        gate._CLOBBER_SPLIT.set(False)
        return func(*args, **kwargs)
    return contextvars.copy_context().run(run)


@pytest.mark.parametrize("shape", NOW_COUNTED)
def test_a_command_behind_a_clobber_redirection_counts_at_rc(shape,
                                                              tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert "rc" in _names(gate._bypass_targets(shape, caller))
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", NOW_COUNTED)
def test_the_old_answer_missed_it(shape, tmp_path):
    """The red half: the walk without the reading did not count it."""
    caller, rc_common = _repos(tmp_path)
    assert _old(gate._bypass_hits_rc, shape, caller, rc_common) is False


@pytest.mark.parametrize(("shape", "expected"), EXACT + UNCHANGED)
def test_each_statement_is_placed_where_it_runs(shape, expected, tmp_path):
    caller, _rc_common = _repos(tmp_path)
    assert _names(gate._bypass_targets(shape, caller)) == expected


@pytest.mark.parametrize(("shape", "expected"), UNCHANGED)
def test_the_old_answer_already_held_these(shape, expected, tmp_path):
    caller, _rc_common = _repos(tmp_path)
    assert _names(_old(gate._bypass_targets, shape, caller)) == expected
    assert gate._has_bypass(shape) is _old(gate._has_bypass, shape)


@pytest.mark.parametrize(
    "shape", NOW_COUNTED + [shape for shape, _expected in EXACT + UNCHANGED])
def test_the_old_answer_is_a_prefix(shape, tmp_path):
    """_bypass_hits_rc and _has_bypass can only gain a count: the answer
    without the reading is a prefix of the new one."""
    caller, rc_common = _repos(tmp_path)
    old = _old(gate._bypass_targets, shape, caller)
    new = gate._bypass_targets(shape, caller)
    assert new[:len(old)] == old
    if _old(gate._has_bypass, shape):
        assert gate._has_bypass(shape) is True
    if _old(gate._bypass_hits_rc, shape, caller, rc_common):
        assert gate._bypass_hits_rc(shape, caller, rc_common) is True


def _pieces(raw, mode):
    def run():
        gate._CLOBBER_SPLIT.set(mode)
        return gate._statements(raw)
    return contextvars.copy_context().run(run)


@pytest.mark.parametrize(("raw", "expected"), [
    ("a >|x b", ["a >|x b"]),
    ("a 2>|x b", ["a 2>|x b"]),
    ("a >| x | b", ["a >| x ", " b"]),
    ("a | b", ["a ", " b"]),
    ("a|b", ["a", "b"]),
    ("a || b", ["a ", " b"]),
    ("a \\>| b", ["a \\>", " b"]),
    ("a >`x`| b", ["a >`x`", " b"]),
    ("a >>| b", ["a >>", " b"]),
    ("a <>| b", ["a <>", " b"]),
    ("a &>| b", ["a &>", " b"]),
    ("a >|| b", ["a >", " b"]),
    ("'a >|' b", ["'a >|' b"]),
    (">|x", [">|x"]),
    ("|", ["", ""]),
])
def test_statements_keep_a_clobber_operator_whole(raw, expected):
    assert _pieces(raw, True) == expected


@pytest.mark.parametrize("raw", ["a >|x b", "a >| x | b", "a | b",
                                 "a 2>|x; b"])
def test_statements_without_the_reading_split_as_before(raw):
    old = [piece for piece in _pieces(raw, False)]
    masked = gate._QUOTED.sub(lambda m: "x" * len(m.group(0)), raw)
    spans, start = [], 0
    for match in [*gate._STATEMENT_BREAK.finditer(masked), None]:
        stop, after = match.span() if match else (len(raw), len(raw))
        spans.append(raw[start:stop])
        start = after
    assert old == spans


@pytest.mark.parametrize(("words", "expected"), [
    ([">|x", "a"], ["a"]),
    ([">|", "x", "a"], ["a"]),
    (["2>|x", "a"], ["a"]),
    (["a", ">|x", "-n"], ["a", "-n"]),
    ([">x", "a"], ["a"]),
    ([">", "x", "a"], ["a"]),
    ([">|"], None),
])
def test_without_redirects_reads_the_clobber_operator(words, expected):
    found = gate._without_redirects(words, list(words), [True] * len(words))
    assert (None if found is None else found[0]) == expected


def test_a_command_without_the_operator_walks_once(monkeypatch):
    """_has_bypass walks a command with no `>|` once at the top, under the
    reading off: the answer it gave before this row, at its cost."""
    seen = []
    original = gate._has_bypass_walk

    def counted(command, depth, *args, **kwargs):
        if depth == 0:
            seen.append(gate._CLOBBER_SPLIT.get())
        return original(command, depth, *args, **kwargs)

    monkeypatch.setattr(gate, "_has_bypass_walk", counted)
    assert gate._has_bypass("git -C ../rc commit -n") is True
    assert seen == [False]
    seen.clear()
    assert gate._has_bypass(HELD + ">|x $C") is True
    assert seen == [False, True]
