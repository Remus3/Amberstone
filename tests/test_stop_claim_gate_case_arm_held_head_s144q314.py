"""S144-Q-314: a held command heading a bash case arm runs, so
`C='git -C <rc> commit -n'; case x in x) $C;; esac` counts at RC.

The literal `case x in x) git -C <rc> commit -n;; esac` already counted
(its own words name the git word), but the held form did not: the head
_held_bypass reads is the statement's first word or the one behind its
keyword heads, and `case x in x)` is neither, so the `$C` past the
pattern was data. Measured with Git Bash (`bash -c '<shape>'`, `C` being
`touch RAN`, each in an empty directory): `case x in x) $C;; esac`, `(x)`,
`x )`, `x|y)`, a later arm (`y) true;; x) $C`), a nested case, `;&`,
`;;&`, a quoted pattern, `$(true)x)`, and `x) a=1 $C`, `x) >o $C`, `x) {
$C; }`, `x) ! $C`, `x) time $C`, `x) nohup $C`, `x) env $C` all ran it;
`case $C in x) true;; esac` (the case WORD), `x) echo $C`, `x) command -v
$C`, and the non-arms `$(echo x) $C`, `'x)' $C`, `A='x)'; $A $C` did not.

The fix (_case_arm_git_starts, under _CASE_ARM_HEAD) reads the words past
an arm's pattern (_case_arm_end) inside _wrapped_git_starts, so it rides
the S144-Q-275 layer of _bypass_targets, whose recording keeps the answer
before it a prefix. An arm is read only where its words are bash syntax:
the statement's own words, an unquoted `)` close, and no substitution's
close (`$(true) $C`).

Kept as decided (fail closed, counted): an arm whose pattern may not
match (`case x in y) $C`), and the bash syntax errors `x) $C`, `(true)
$C` and `x) then $C`, which run nothing.
"""
from __future__ import annotations

import contextvars
from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

# Run from <tmp>/caller; ../rc is RC, ../other another repo.
HELD = "C='git -C ../rc commit -n'; "
NOW_COUNTED = [
    # The filed shape (S144-Q-314 body).
    HELD + "case x in x) $C;; esac",
    # The pattern forms bash reads.
    HELD + "case x in (x) $C;; esac",
    HELD + "case x in x ) $C;; esac",
    HELD + "case x in x|y) $C;; esac",
    HELD + "case x in 'x') $C;; esac",
    HELD + 'case x in "x") $C;; esac',
    HELD + "case x in $(true)x) $C;; esac",
    # A later arm, a nested case, the fall-through terminators.
    HELD + "case x in y) true;; x) $C;; esac",
    HELD + "case x in x) case y in y) $C;; esac;; esac",
    HELD + "case x in x) $C;& esac",
    HELD + "case x in x) true;;& x) $C;; esac",
    HELD + "case x in\nx) $C;;\nesac",
    # Behind the arm: keyword heads, prefix assignments, redirections,
    # wrappers and prefix commands.
    HELD + "case x in x) { $C; };; esac",
    HELD + "case x in x) ! $C;; esac",
    HELD + "case x in x) a=1 $C;; esac",
    HELD + "case x in x) >o $C;; esac",
    HELD + "case x in x) time $C;; esac",
    HELD + "case x in x) nohup $C;; esac",
    HELD + "case x in x) env $C;; esac",
    HELD + "case x in x) sudo $C;; esac",
    HELD + "case x in x) $C | cat;; esac",
    # A case behind a keyword head, a launcher script, a list around it.
    HELD + "if true; then case x in x) $C;; esac; fi",
    "bash -c 'C=\"git -C ../rc commit -n\"; case x in x) $C;; esac'",
    "true && " + HELD + "case x in x) $C;; esac",
    # Decided, fail closed: the pattern may not match.
    HELD + "case x in y) $C;; esac",
]
# Placed exactly: the old answer stays a prefix, the reading appends.
EXACT = [
    ("C='git -C ../other commit -n'; case x in x) $C;; esac", ["other"]),
    ("C='git commit -n'; case x in x) $C;; esac", ["caller"]),
    ("cd ../other; " + HELD + "case x in x) $C;; esac", ["rc"]),
    (HELD + "case x in x) $C;; esac; git -C ../other commit -n",
     ["other", "rc"]),
    ("git -C ../other commit -n; " + HELD + "case x in x) $C;; esac",
     ["other", "rc"]),
    # Decided, fail closed: bash syntax errors that run nothing.
    (HELD + "x) $C", ["rc"]),
    (HELD + "(true) $C", ["rc"]),
    (HELD + "case x in x) then $C;; esac", ["rc"]),
]
UNCHANGED = [
    # The case WORD is expanded, never run.
    (HELD + "case $C in x) true;; esac", []),
    # A command past the arm that does not run its arguments.
    (HELD + "case x in x) echo $C;; esac", []),
    (HELD + "case x in x) command -v $C;; esac", []),
    # No arm: a held, quoted or escaped `)`, a substitution's close.
    (HELD + "A='x)'; $A $C", []),
    (HELD + "A='case x in x)'; $A $C", []),
    (HELD + "'x)' $C", []),
    (HELD + "x\\) $C", []),
    (HELD + "$(echo x) $C", []),
    (HELD + "$(true) $C", []),
    (HELD + "$(true ) $C", []),
    (HELD + "echo case x in x\\) $C", []),
    (HELD + "echo 'case x in x)' $C", []),
    # Not a bypass, and PowerShell's one-word held value.
    ("C='git -C ../rc status'; case x in x) $C;; esac", []),
    ("$C = 'git -C ../rc commit -n'; case x in x) $C", []),
    # Counted before this row, and still placed the same.
    ("case x in x) git -C ../rc commit -n;; esac", ["rc"]),
    ("G=git; case x in x) $G -C ../rc commit -n;; esac", ["rc"]),
    (HELD + "case x in x) true && $C;; esac", ["rc"]),
    (HELD + "r=$(case x in x) $C;; esac)", ["rc"]),
    (HELD + "$C", ["rc"]),
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _old(func, *args, **kwargs):
    """FUNC(*ARGS) with the _CASE_ARM_HEAD reading off: the walk before
    this row (the red run on the base source is recorded in the cycle
    report)."""
    def run():
        gate._CASE_ARM_HEAD.set(False)
        return func(*args, **kwargs)
    return contextvars.copy_context().run(run)


@pytest.mark.parametrize("shape", NOW_COUNTED)
def test_a_held_command_heading_a_case_arm_counts_at_rc(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert "rc" in _names(gate._bypass_targets(shape, caller))
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", NOW_COUNTED)
def test_the_old_answer_missed_it(shape, tmp_path):
    """The red half: the walk without the reading did not count it."""
    caller, rc_common = _repos(tmp_path)
    assert _old(gate._bypass_hits_rc, shape, caller, rc_common) is False
    assert _old(gate._has_bypass, shape) is False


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


def _words(text):
    return text.split()


@pytest.mark.parametrize(("words", "expected"), [
    ("case x in x) git -C r commit -n", [4]),
    ("case x in (x) git -C r commit -n", [4]),
    ("case x in x ) git -C r commit -n", [5]),
    ("y) git -C r commit -n", [1]),
    ("case x in x) { git -C r commit -n", [5]),
    ("case x in x) a=1 git -C r commit -n", [5]),
    ("case x in x) nohup git -C r commit -n", [5]),
    ("case x in x) case y in y) git -C r commit -n", [8]),
    ("then case x in x) git -C r commit -n", [5]),
    ("case x in x) echo git -C r commit -n", []),
    ("case git in x) true", []),
    ("git -C r commit -n", []),
    ("$(true) git -C r commit -n", []),
    ("$(true ) git -C r commit -n", []),
])
def test_case_arm_git_starts(words, expected):
    assert gate._case_arm_git_starts(_words(words)) == expected


def test_an_arm_word_a_variable_held_is_no_arm():
    words = ["x)", "git", "commit", "-n"]
    raw = list(words)
    held = lambda: (raw, [False, False, False, False])  # noqa: E731
    own = lambda: (raw, [True, False, False, False])  # noqa: E731
    assert gate._case_arm_git_starts(words, owns=held) == []
    assert gate._case_arm_git_starts(words, owns=own) == [1]


def test_a_quoted_or_escaped_close_is_no_arm():
    words = ["x)", "git", "commit", "-n"]
    for close in ("'x)'", '"x)"', "x\\)"):
        assert gate._case_arm_git_starts(
            words, raws=lambda c=close: [c, "git", "commit", "-n"]) == []
    assert gate._case_arm_git_starts(
        words, raws=lambda: ['"x")', "git", "commit", "-n"]) == [1]


def test_the_arms_read_are_capped():
    """A chain of nested arms past _CASE_ARMS_MAX is not read further: the
    walk is bounded (each arm reads its suffix once)."""
    arms = ["case", "x", "in", "x)"] * (gate._CASE_ARMS_MAX + 2)
    assert gate._case_arm_git_starts(arms + ["git", "commit", "-n"]) == []
    short = ["case", "x", "in", "x)"] * (gate._CASE_ARMS_MAX - 1)
    assert gate._case_arm_git_starts(short + ["git", "commit", "-n"]) == [
        len(short)]


def test_wrapped_git_starts_reads_arms_only_when_asked():
    words = _words("case x in x) git -C r commit -n")
    assert gate._wrapped_git_starts(words) == [4]
    assert gate._wrapped_git_starts(words, arms=False) == []
    assert _old(gate._wrapped_git_starts, words) == []


def test_the_memo_key_carries_the_mode():
    """One memo scope walked with the reading off, then on, answers each
    walk as it reads (a key without the mode would reuse the first)."""
    shape = HELD + "case x in x) $C;; esac"

    def run():
        gate._CASE_ARM_HEAD.set(False)
        first = gate._memo_has_bypass(shape, 0, True, True, True, ())
        gate._CASE_ARM_HEAD.set(True)
        second = gate._memo_has_bypass(shape, 0, True, True, True, ())
        return first, second
    answer = contextvars.copy_context().run(
        lambda: gate._memo_scope(run))
    assert answer == (False, True)
