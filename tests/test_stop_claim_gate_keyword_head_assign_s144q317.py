"""S144-Q-317: an assignment behind a bash keyword head is recorded, so
`if true; then C='git -C <rc> commit -n'; fi; $C` counts at RC.

The walk recorded a statement's assignments only when its first word was
one (_assigned), so `then C='...'` (the statement past `if true;`) set
nothing and the `$C` after `fi` was an unknown word. `{ C='...'; }; $C`
already counted (_bare strips the group opener). Measured with Git Bash
(`bash -c '<shape>'`, `C` being `echo RAN`): each of `if true; then C=..;
fi`, `else C=..`, `if C=..; then`, `elif C=..`, `while C=..; do break`,
`until C=..`, `for i in 1; do C=..; done`, `! C=..`, `! ! C=..`, `if !
C=..`, `time C=..`, `time -p C=..`, `then { C=..; }`, `then export C=..`,
`then C+=..`, `then C=.. D=1`, a newline-split `if`, and `case x in x)
C=..;; esac` printed RAN after it; `( C=.. )`, `then C=.. true` (a prefix
assignment), `'then' C=..` (a command named then), `true | C=..` and
`while false; do C=..; done` did not.

The fix (_keyword_assigned, under _KEYWORD_ASSIGN) reads the statement
past its leading bash heads (_keyword_assign_rest: the keyword words, a
`time [-p] [--]` head, a case arm's pattern) and records it as _assigned
would. A branch that may not run is read as if it ran (fail closed), so
an assignment that would REPLACE a counted value must not drop a count:
_has_bypass walks the command with the reading off first (the answer
before S144-Q-317 exactly), and _bypass_targets keeps that answer as a
prefix (_bypass_targets_keyword_assign).

Kept as decided (fail closed, counted): an assignment in a branch that
does not run (`while false; do C=..; done; $C`). A subshell head `(` is
NOT read (bash keeps nothing it assigns); the older `( C=.. ); $C` count
(_bare's strip) is unchanged. Reverses if: such a shape is measured
hiding a real bypass the count would have reported.
"""
from __future__ import annotations

import contextvars
from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

# Run from <tmp>/caller; ../rc is RC, ../other another repo.
VALUE = "'git -C ../rc commit -n'"
NOW_COUNTED = [
    # The filed shape (S144-Q-317 body).
    "if true; then C=" + VALUE + "; fi; $C",
    "if true; then C=" + VALUE + "\nfi\n$C",
    # The other keyword heads bash runs an assignment behind.
    "if false; then :; else C=" + VALUE + "; fi; $C",
    "if C=" + VALUE + "; then :; fi; $C",
    "if false; then :; elif C=" + VALUE + "; then :; fi; $C",
    "while C=" + VALUE + "; do break; done; $C",
    "until C=" + VALUE + "; do :; done; $C",
    "for i in 1; do C=" + VALUE + "; done; $C",
    "! C=" + VALUE + "; $C",
    "! ! C=" + VALUE + "; $C",
    "if ! C=" + VALUE + "; then :; fi; $C",
    "if true; then { C=" + VALUE + "; }; fi; $C",
    # time, a case arm.
    "time C=" + VALUE + "; $C",
    "time -p C=" + VALUE + "; $C",
    "case x in x) C=" + VALUE + ";; esac; $C",
    "case x in (x) C=" + VALUE + ";; esac; $C",
    "case x in y) true;; x) C=" + VALUE + ";; esac; $C",
    # What follows the head: export, an append, several assignments.
    "if true; then export C=" + VALUE + "; fi; $C",
    "if true; then D=1 C=" + VALUE + "; fi; $C",
    "C='git -C ../rc commit'; if true; then C+=' -n'; fi; $C",
    "if true; then G=git; fi; $G -C ../rc commit -n",
    "if true; then F=-n; fi; git -C ../rc commit $F",
    # Run behind a wrapper, a launcher script, a list.
    "if true; then C=" + VALUE + "; fi; sudo $C",
    "bash -c 'if true; then C=\"git -C ../rc commit -n\"; fi; $C'",
    "true && if true; then C=" + VALUE + "; fi; $C",
    # Decided, fail closed: a branch that does not run.
    "while false; do C=" + VALUE + "; done; $C",
    "if false; then C=" + VALUE + "; fi; $C",
]
# Placed exactly: the old answer stays a prefix, the reading appends.
EXACT = [
    ("if true; then C='git -C ../other commit -n'; fi; $C", ["other"]),
    ("if true; then C='git commit -n'; fi; $C", ["caller"]),
    ("if true; then C=" + VALUE + "; fi; cd ../other; $C", ["rc"]),
    ("git -C ../other commit -n; if true; then C=" + VALUE + "; fi; $C",
     ["other", "rc"]),
    ("if true; then C=" + VALUE + "; fi; $C; git -C ../other commit -n",
     ["other", "rc"]),
    # A branch value that replaces a counted one keeps the count (the
    # walk without the reading runs first).
    ("C=" + VALUE + "; if false; then C=true; fi; $C", ["rc"]),
    ("F=-n; if true; then F=-x; fi; git -C ../rc commit $F", ["rc"]),
    # The same behind a head no keyword word names (the precheck reads the
    # `!` and the arm's `)`): bash replaces the value, the old count stays
    # (monotone, as for S144-Q-308's `C+=x`).
    ("C=" + VALUE + "; ! C=true; $C", ["rc"]),
    ("C=" + VALUE + "; case x in x) C=true;; esac; $C", ["rc"]),
    # ... and a value that only drops a count adds no fail-closed None.
    ("C='git -C ../other commit -n'; if false; then C=true; fi; $C",
     ["other"]),
    ("C=" + VALUE + "; if true; then C='git -C ../other commit -n'; fi; $C",
     ["rc", "other"]),
]
UNCHANGED = [
    # Not an assignment-only statement past the head: a prefix
    # assignment, a command named by a quoted keyword, a pipeline part.
    ("if true; then C=" + VALUE + " true; fi; $C", []),
    ("'then' C=" + VALUE + "; $C", []),
    ("\\then C=" + VALUE + "; $C", []),
    # Counted before this row, fail closed (a pipeline part read as its
    # own statement; bash runs it in a subshell): not this row's reading.
    ("true | C=" + VALUE + "; $C", ["rc"]),
    # A subshell head keeps nothing (the old `( C=.. )` count stands).
    ("if true; then ( C=" + VALUE + " ); fi; $C", []),
    # Keywords are case-sensitive in bash.
    ("If true; Then C=" + VALUE + "; fi; $C", []),
    # No arm: a quoted close.
    ("case x in 'x)' C=" + VALUE + ";; esac; $C", []),
    # The held value is printed, not run; not a bypass.
    ("if true; then C=" + VALUE + "; fi; echo $C", []),
    ("if true; then C='git -C ../rc status'; fi; $C", []),
    # Counted before this row, and still placed the same.
    ("{ C=" + VALUE + "; }; $C", ["rc"]),
    ("C=" + VALUE + "; if true; then $C; fi", ["rc"]),
    ("if true; then git -C ../rc commit -n; fi", ["rc"]),
    ("C=" + VALUE + "; $C", ["rc"]),
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _old(func, *args, **kwargs):
    """FUNC(*ARGS) with the _KEYWORD_ASSIGN reading off: the walk before
    this row (the red run on the base source is recorded in the cycle
    report)."""
    def run():
        gate._KEYWORD_ASSIGN.set(False)
        return func(*args, **kwargs)
    return contextvars.copy_context().run(run)


@pytest.mark.parametrize("shape", NOW_COUNTED)
def test_a_keyword_head_assignment_counts_at_rc(shape, tmp_path):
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


@pytest.mark.parametrize(("statement", "expected"), [
    ("then C=x", "C=x"),
    ("then  C='a b'", "C='a b'"),
    ("if ! C=x", "C=x"),
    ("! ! C=x", "C=x"),
    ("do { C=x", "C=x"),
    ("else export C=x", "export C=x"),
    ("time -p C=x", "C=x"),
    ("time -- C=x", "C=x"),
    ("time ! C=x", "C=x"),
    ("case x in x) C=x", "C=x"),
    ("case x in (x) C=x", "C=x"),
    ("case x in x ) C=x", "C=x"),
    ("y) C=x", "C=x"),
    ("then case x in x) C=x", "C=x"),
    ("C=x", None),
    ("then", None),
    ("'then' C=x", None),
    ('"then" C=x', None),
    ("Then C=x", None),
    ("( C=x", None),
    ("case x in 'x)' C=x", None),
    ("case x in $(true) C=x", None),
    ("echo then C=x", None),
])
def test_keyword_assign_rest(statement, expected):
    assert gate._keyword_assign_rest(statement) == expected


def test_the_mode_records_without_assigning():
    """A recording run (a list) changes no variable and notes the reading
    only where it would assign."""
    def run():
        seen = []
        gate._KEYWORD_ASSIGN.set(seen)
        variables = {}
        assert gate._keyword_assigned("then C=x", variables) is False
        assert gate._keyword_assigned("then echo x", variables) is False
        return seen, variables
    seen, variables = contextvars.copy_context().run(run)
    assert seen == ["keyword"]
    assert "c" not in variables


def test_the_mode_off_and_on():
    def run(mode):
        gate._KEYWORD_ASSIGN.set(mode)
        variables = {}
        found = gate._keyword_assigned("then C=x", variables)
        return found, variables.get("c")
    assert contextvars.copy_context().run(run, False) == (False, None)
    assert contextvars.copy_context().run(run, True) == (True, "x")


def test_the_walk_with_the_reading_alone_would_drop_a_count(tmp_path):
    """Positive control for EXACT's replaced-value rows: the walk with the
    reading alone misses them, so the OR in _has_bypass and the prefix
    in _bypass_targets are what keep them counted; and a value that only
    drops a count adds no fail-closed None (it would count RC)."""
    caller, rc_common = _repos(tmp_path)
    shape = "C=" + VALUE + "; if false; then C=true; fi; $C"
    assert gate._memo_scope(gate._has_bypass_unkeyed, shape, True, True,
                            True) is False
    assert _old(gate._has_bypass, shape) is True
    assert gate._has_bypass(shape) is True
    other = "C='git -C ../other commit -n'; if false; then C=true; fi; $C"
    assert gate._bypass_hits_rc(other, caller, rc_common) is False


def test_the_memo_key_carries_the_mode():
    """One memo scope walked with the reading off, then on, answers each
    walk as it reads (a key without the mode would reuse the first)."""
    shape = "if true; then C=" + VALUE + "; fi; $C"

    def run():
        gate._KEYWORD_ASSIGN.set(False)
        first = gate._memo_has_bypass(shape, 0, True, True, True, ())
        gate._KEYWORD_ASSIGN.set(True)
        second = gate._memo_has_bypass(shape, 0, True, True, True, ())
        return first, second
    answer = contextvars.copy_context().run(
        lambda: gate._memo_scope(run))
    assert answer == (False, True)
