"""S144-Q-326: alternative branches no longer shadow each other, so
`if c; then C='git -C <rc> commit -n'; else C='git -C <other> commit -n';
fi; $C` counts at RC.

The walk holds one value per name and the last assignment wins, so the
else value replaced the then value (the answer was [<other>]), and
`case x in x) C='git -C <rc> commit -n';; *) C=true;; esac; $C` held
only `true` (the answer was [] / has_bypass False). Measured with Git
Bash (`bash -c '<shape>'`, the values being `echo RAN-rc` / `echo
RAN-other`): both filed shapes, a three-way `elif`, a middle case arm,
`C=<other>; if true; then C=<rc>; else C=true; fi` and `if C=<rc>;
false; then C=<other>; fi` printed RAN-rc; `{ C=<rc>; }; { C=true; };
$C` printed nothing.

The fix (_BRANCH_FINAL) walks the command once more per recorded
keyword-head assignment, reading that one as FINAL: every other one
behind a head that opens a body bash may not run (`then`, `else`,
`elif`, `do`, a case arm) that sets one of the same names is skipped,
as if its body did not run. Assignments behind `{`, `!`, `time`, an `if`
or `while` condition, and plain ones, always run in bash and are never
skipped. _has_bypass walks with the reading off first (the answer before
S144-Q-326 exactly) and _bypass_targets keeps that answer as a prefix
(_bypass_targets_branches).

Kept as decided (fail closed, counted): a later conditional body that
does run is read as one that may not (`for i in 1; do C=<rc>; done; for
i in 1; do C=true; done; $C` counts at RC; bash runs `true`), the same
fail-closed reading S144-Q-317 took for a branch that does not run.
Reverses if: such a shape is measured hiding a real bypass the count
would have reported, or the gate learns to evaluate a condition.
"""
from __future__ import annotations

import contextvars
from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

# Run from <tmp>/caller; ../rc is RC, ../other another repo.
VALUE = "'git -C ../rc commit -n'"
OTHER = "'git -C ../other commit -n'"
NOW_COUNTED = [
    # The two filed shapes (S144-Q-326 body).
    "if true; then C=" + VALUE + "; else C=" + OTHER + "; fi; $C",
    "case x in x) C=" + VALUE + ";; *) C=true;; esac; $C",
    # A value held before the branches, a three-way elif, a middle arm.
    "C=" + OTHER + "; if true; then C=" + VALUE + "; else C=true; fi; $C",
    "if false; then C=true; elif true; then C=" + VALUE + "; else C="
    + OTHER + "; fi; $C",
    "case y in x) C=true;; y) C=" + VALUE + ";; *) C=" + OTHER
    + ";; esac; $C",
    # The condition's value when the body does not run.
    "if C=" + VALUE + "; false; then C=" + OTHER + "; fi; $C",
    "if C=" + VALUE + "; false; then C=true; fi; $C",
    # A held git word or flag, a launcher script, a wrapper.
    "if true; then G=git; else G=true; fi; $G -C ../rc commit -n",
    "if true; then F=-n; else F=-x; fi; git -C ../rc commit $F",
    "bash -c 'if true; then C=\"git -C ../rc commit -n\"; else C=true; "
    "fi; $C'",
    "if true; then C=" + VALUE + "; else C=true; fi; sudo $C",
    "while c; do C=" + VALUE + "; done; while c; do C=true; done; $C",
    # Decided, fail closed: a later body that does run, read as one that
    # may not.
    "for i in 1; do C=" + VALUE + "; done; for i in 1; do C=true; done; $C",
]
# Placed exactly: the old answer stays a prefix, the reading appends.
EXACT = [
    ("if true; then C=" + VALUE + "; else C=" + OTHER + "; fi; $C",
     ["other", "rc"]),
    ("if true; then C=" + OTHER + "; else C=" + VALUE + "; fi; $C",
     ["rc", "other"]),
    ("C=" + OTHER + "; if true; then C=" + VALUE + "; else C=true; fi; $C",
     ["other", "rc"]),
    ("case y in x) C=true;; y) C=" + VALUE + ";; *) C=" + OTHER
     + ";; esac; $C", ["other", "rc"]),
    ("if C=" + VALUE + "; false; then C=" + OTHER + "; fi; $C",
     ["other", "rc"]),
    ("case x in x) C=" + VALUE + ";; *) C=true;; esac; $C", ["rc"]),
    ("case x in x) C=" + VALUE + ";; *) C=true;; esac; cd ../other; $C",
     ["rc"]),
    # A branch value that only drops a count adds no fail-closed None.
    ("C=" + OTHER + "; if true; then C=true; else C=x; fi; $C", ["other"]),
]
UNCHANGED = [
    # Always run in bash: a group, `!`, an `if` condition, a plain
    # assignment after the head, another name.
    ("{ C=" + VALUE + "; }; { C=true; }; $C", []),
    ("! C=" + VALUE + "; ! C=true; $C", []),
    ("time C=" + VALUE + "; time C=true; $C", []),
    ("if C=" + VALUE + "; then :; fi; if C=true; then :; fi; $C", []),
    ("if true; then C=" + VALUE + "; C=true; fi; $C", []),
    ("if true; then C=" + VALUE + "; else D=true; fi; C=true; $C", []),
    ("C=" + VALUE + "; C=true; $C", []),
    # Printed, not run.
    ("if true; then C=" + VALUE + "; else C=x; fi; echo $C", []),
    # Counted before this row, and still placed the same.
    ("if true; then C=" + VALUE + "; fi; $C", ["rc"]),
    ("if true; then C=" + VALUE + "; else D=x; fi; $C", ["rc"]),
    ("C=" + VALUE + "; if false; then C=true; else C=x; fi; $C", ["rc"]),
    ("if true; then C=" + OTHER + "; else C=" + OTHER + "; fi; $C",
     ["other"]),
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _held(variables):
    """VARIABLES without the PowerShell-kind bookkeeping key."""
    return {k: v for k, v in variables.items() if k != gate._PS_HELD}


def _old(func, *args, **kwargs):
    """FUNC(*ARGS) with the _BRANCH_FINAL reading off: the walk before
    this row (the red run on the base source is recorded in the cycle
    report)."""
    def run():
        gate._BRANCH_FINAL.set(False)
        return func(*args, **kwargs)
    return contextvars.copy_context().run(run)


@pytest.mark.parametrize("shape", NOW_COUNTED)
def test_an_alternative_branch_counts_at_rc(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert "rc" in _names(gate._bypass_targets(shape, caller))
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", NOW_COUNTED)
def test_the_old_answer_missed_it(shape, tmp_path):
    """The red half: the walk without the reading did not count it at
    RC."""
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


@pytest.mark.parametrize(("statement", "expected"), [
    ("then C=x", ("C=x", True)),
    ("else C=x", ("C=x", True)),
    ("elif C=x", ("C=x", True)),
    ("do C=x", ("C=x", True)),
    ("then { C=x", ("C=x", True)),
    ("case x in x) C=x", ("C=x", True)),
    ("y) C=x", ("C=x", True)),
    ("if C=x", ("C=x", False)),
    ("while C=x", ("C=x", False)),
    ("until C=x", ("C=x", False)),
    ("! C=x", ("C=x", False)),
    ("{ C=x", ("C=x", False)),
    ("time -p C=x", ("C=x", False)),
    ("C=x", (None, False)),
    ("'then' C=x", (None, False)),
    ("then", (None, False)),
])
def test_keyword_assign_split(statement, expected):
    assert gate._keyword_assign_split(statement) == expected
    assert gate._keyword_assign_rest(statement) == expected[0]


def test_keyword_assign_names():
    assert gate._keyword_assign_names("C=x") == frozenset({"c"})
    assert gate._keyword_assign_names("D=1 C=x") == frozenset({"c", "d"})
    assert gate._keyword_assign_names("export C=x") == frozenset({"c"})
    assert gate._keyword_assign_names("echo x") == frozenset()


def test_the_alternatives_need_a_conditional_rival():
    """A rest text is an alternative only when another, conditional, one
    sets one of its names; at most _BRANCH_FINAL_MAX, in walk order."""
    alternatives = gate._branch_final_alternatives
    assert alternatives([("C=a", True), ("C=b", True)]) == ["C=a", "C=b"]
    # Only the one whose rival is conditional can read differently.
    assert alternatives([("C=a", False), ("C=b", True)]) == ["C=a"]
    assert alternatives([("C=a", True), ("C=b", False)]) == ["C=b"]
    assert alternatives([("C=a", False), ("C=b", False)]) == []
    assert alternatives([("C=a", True), ("D=b", True)]) == []
    assert alternatives([("C=a", True), ("C=a", True)]) == []
    many = [("C=" + str(i), True) for i in range(40)]
    assert alternatives(many) == ["C=" + str(i)
                                  for i in range(gate._BRANCH_FINAL_MAX)]


def test_the_final_mode_skips_only_conditional_rivals():
    def run(mode, statement, variables):
        gate._BRANCH_FINAL.set(mode)
        found = gate._keyword_assigned(statement, variables)
        return found, _held(variables)
    ctx = contextvars.copy_context
    assert ctx().run(run, "C=a", "else C=b", {}) == (False, {})
    assert ctx().run(run, "C=a", "then C=a", {}) == (True, {"c": "a"})
    # Not conditional, another name, the mode off: recorded.
    assert ctx().run(run, "C=a", "! C=b", {}) == (True, {"c": "b"})
    assert ctx().run(run, "C=a", "else D=b", {}) == (True, {"d": "b"})
    assert ctx().run(run, False, "else C=b", {}) == (True, {"c": "b"})
    assert ctx().run(run, True, "else C=b", {}) == (True, {"c": "b"})


def test_the_recording_mode_records_and_still_assigns():
    """A recording run (a list) notes each (rest, conditional) pair the
    walk records and assigns as the mode off does."""
    def run():
        seen = []
        gate._BRANCH_FINAL.set(seen)
        variables = {}
        assert gate._keyword_assigned("then C=x", variables) is True
        assert gate._keyword_assigned("then echo x", variables) is False
        assert gate._keyword_assigned("! D=y", variables) is True
        return seen, variables
    seen, variables = contextvars.copy_context().run(run)
    assert seen == [("C=x", True), ("D=y", False)]
    assert _held(variables) == {"c": "x", "d": "y"}


@pytest.mark.parametrize("statement", [
    "then C=x", "then echo x", "then declare C=$(x) D=y", "else export C=x",
    "! D=y", "then f(){ C=x; }"])
def test_the_recording_mode_answers_as_the_mode_off(statement):
    """A recording run returns what the walk without it returns and holds
    the same values (a declaration holding a substitution records and
    returns False: S144-Q-315)."""
    def run(mode):
        gate._BRANCH_FINAL.set(mode)
        variables = {}
        return gate._keyword_assigned(statement, variables), variables
    off = contextvars.copy_context().run(run, False)
    assert contextvars.copy_context().run(run, []) == off


def test_a_declaration_with_a_substitution_returns_false():
    """The row above pins a real difference: the declaration changes the
    variables yet returns False."""
    variables = {}
    assert gate._keyword_assigned("then declare C=$(x) D=y",
                                  variables) is False
    assert _held(variables)["d"] == "y"


def test_the_recording_mode_records_under_a_keyword_recording_run():
    def run():
        seen = []
        keyword = []
        gate._BRANCH_FINAL.set(seen)
        gate._KEYWORD_ASSIGN.set(keyword)
        variables = {}
        assert gate._keyword_assigned("then C=x", variables) is False
        return seen, keyword, variables
    assert contextvars.copy_context().run(run) == (
        [("C=x", True)], ["keyword"], {})


def test_a_walk_that_only_drops_a_count_adds_nothing(tmp_path):
    """Positive control for the layer's own-count check: an alternative
    walk that does not count COMMAND adds no target, so no fail-closed
    None lands at RC."""
    caller, rc_common = _repos(tmp_path)
    shape = "C=" + OTHER + "; if true; then C=true; else C=x; fi; $C"

    def run():
        gate._BRANCH_FINAL.set("C=true")
        return gate._memo_scope(gate._has_bypass_unkeyed, shape, True, True,
                                True)
    assert contextvars.copy_context().run(run) is False
    assert _names(gate._bypass_targets(shape, caller)) == ["other"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


def test_the_memo_key_carries_the_mode():
    """One memo scope walked with the reading off, then with an
    alternative final, answers each walk as it reads."""
    shape = "case x in x) C=" + VALUE + ";; *) C=true;; esac; $C"

    def run():
        gate._BRANCH_FINAL.set(False)
        first = gate._memo_has_bypass(shape, 0, True, True, True, ())
        gate._BRANCH_FINAL.set("C=" + VALUE)
        second = gate._memo_has_bypass(shape, 0, True, True, True, ())
        return first, second
    answer = contextvars.copy_context().run(
        lambda: gate._memo_scope(run))
    assert answer == (False, True)
