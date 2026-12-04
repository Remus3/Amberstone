"""S144-Q-327: a bash `declare -n` reference is read at use, so a target
assigned AFTER the declaration counts at RC.

S144-Q-315 read `declare -n D=C` as the value C held at the declaration
(the walk holds one value per name), so `declare -n D=C; declare
C='git -C <rc> commit -n'; $D` and `declare -n C=D; D='git -C <rc>
commit -n'; $C` ran nothing the walk could see: a miss, fail open.

Measured with Git Bash 5.2 (`bash -c '<shape>'`, values `echo RAN`):
a reference reads its target at use (`C=OLD; declare -n D=C; C=NEW; $D`
ran NEW), follows a chain (`declare -n A=B; declare -n B=C; C=..; $A`),
and an assignment through it sets the target (`declare -n D=C; D=..;
$C`, `declare D=..`, `declare -l D=..` lower-cased, `D+=..` appends to
C); `declare -n D=E` on a reference re-points it (no write-through); a
self reference (`declare -n D=D`) is refused and the old one kept; a
circular chain reads nothing (`warning: A: circular name reference`); a
reference whose target is a substitution (`declare -n D=$(echo E)`)
read nothing in the measured shape.

The fix (_NAMEREF_LIVE, one layer inside S144-Q-315's _DECLARE_ASSIGN)
records each reference in the walk's variables (_NAMEREF) and resolves
every read and bash write through it (_nameref). A live read can drop a
value the declaration-time read counted (`C=<git>; declare -n D=C;
C=true; $D`), so it must not drop a count: _has_bypass walks with the
live reading off first (the answer before S144-Q-327 exactly), and
_bypass_targets keeps that answer as a prefix
(_bypass_targets_nameref).

Kept as decided (each with its Reverses-if):
- A count the declaration-time read made stays (the OR / prefix), so
  `C=<git>; declare -n D=C; C=true; $D` is still counted though bash
  runs true: fail closed. Reverses if: such a count is measured blocking
  real work.
- `declare +n D` is not read: the reference stays as the walk holds it
  (`declare -n D=C; declare +n D; C=<git>; $D` is counted though bash
  runs `C`): fail closed. Reverses if: a shape is measured hiding a real
  bypass, or such a count blocks real work. (A bare `declare -n D`, no
  `=`, was kept unread here too; S144-Q-349 measured `declare -n D; D=C;
  C=<git>; $D` hiding a real bypass, and now reads it.)
- PowerShell assignments never write through a reference (PowerShell
  has none). Reverses if: a PowerShell nameref-like form is measured.
"""
from __future__ import annotations

import contextvars
from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

# Run from <tmp>/caller; ../rc is RC, ../other another repo.
VALUE = "'git -C ../rc commit -n'"
NOW_COUNTED = [
    # The filed shapes (S144-Q-327 body).
    "declare -n D=C; declare C=" + VALUE + "; $D",
    "declare -n C=D; D=" + VALUE + "; $C",
    # A later plain, exported, readonly or typeset target value.
    "declare -n D=C; C=" + VALUE + "; $D",
    "declare -n D=C; C=" + VALUE + "; ${D}",
    "declare -n D=C; export C=" + VALUE + "; $D",
    "declare -n D=C; readonly C=" + VALUE + "; $D",
    "typeset -n D=C; C=" + VALUE + "; $D",
    "declare -gn D=C; C=" + VALUE + "; $D",
    "declare -n D=C\nC=" + VALUE + "\n$D",
    # A chain, a re-pointed reference, a case-differing name.
    "declare -n A=B; declare -n B=C; C=" + VALUE + "; $A",
    "declare -n D=C; declare -n D=E; E=" + VALUE + "; $D",
    "declare -n d=C; C=" + VALUE + "; $d",
    # An assignment through the reference sets its target.
    "declare -n D=C; D=" + VALUE + "; $C",
    "declare -n D=C; declare D=" + VALUE + "; $C",
    "declare -n D=C; declare -n E=D; E=" + VALUE + "; $C",
    "declare -n D=C; C='git -C ../rc commit'; D+=' -n'; $C",
    "declare -n D=C; C='git -C ../rc commit'; declare D+=' -n'; $C",
    # A held flag or git word.
    "declare -n F=G; G=-n; git -C ../rc commit $F",
    "declare -n G=H; H=git; $G -C ../rc commit -n",
    # Behind a keyword head, a wrapper, a launcher, a function body.
    "if true; then declare -n D=C; fi; C=" + VALUE + "; $D",
    "declare -n D=C; C=" + VALUE + "; sudo $D",
    "bash -c 'declare -n D=C; C=\"git -C ../rc commit -n\"; $D'",
    "declare -n D=C; f(){ C=" + VALUE + "; }; f; $D",
]
# Placed exactly: the old answer stays a prefix, the reading appends.
EXACT = [
    ("declare -n D=C; C='git -C ../other commit -n'; $D", ["other"]),
    ("declare -n D=C; C='git commit -n'; $D", ["caller"]),
    ("declare -n D=C; C=" + VALUE + "; cd ../other; $D", ["rc"]),
    ("C='git -C ../other commit -n'; declare -n D=C; C=" + VALUE + "; $D",
     ["other", "rc"]),
    ("git -C ../other commit -n; declare -n D=C; C=" + VALUE + "; $D",
     ["other", "rc"]),
    # A live value that replaces a counted one keeps the count (the walk
    # without the reading runs first) ...
    ("C=" + VALUE + "; declare -n D=C; C=true; $D", ["rc"]),
    ("C=" + VALUE + "; declare -n D=C; declare +n D; $D", ["rc"]),
    # ... and a value that only drops a count adds no fail-closed None.
    ("C='git -C ../other commit -n'; declare -n D=C; C=true; $D",
     ["other"]),
    # Only the live walk counts the reference here; the walk reading it
    # at the declaration places nothing it counted, so its own
    # fail-closed None is not appended (found by the cycle's corpus).
    ("declare -n D=C; D+='git -C ../other commit -n'; $D -C ../rc commit"
     " -n", ["other"]),
    ("declare -gn D=C; D+='git -C ../rc commit'; $D -C ../rc commit -n",
     ["rc"]),
]
UNCHANGED = [
    # The held value is printed, not run, or runs no bypass.
    ("declare -n D=C; C=" + VALUE + "; echo $D", []),
    ("declare -n D=C; C='git -C ../rc status'; $D", []),
    # No reference is set.
    ("declare -n D=1x; C=" + VALUE + "; $D", []),
    ("declare -in D=C; C=" + VALUE + "; $D", []),
    ("declare -np D=C; C=" + VALUE + "; $D", []),
    ("export -n D=C; C=" + VALUE + "; $D", []),
    ("declare -n D; C=" + VALUE + "; $D", []),
    ("echo declare -n D=C; C=" + VALUE + "; $D", []),
    # A circular chain and a self reference read nothing new.
    ("declare -n A=B; declare -n B=A; $A", []),
    ("declare -n D=D; D=" + VALUE + "; $D", ["rc"]),
    # Counted before this row, and still placed the same.
    ("D=" + VALUE + "; declare -n C=D; $C", ["rc"]),
    ("declare -n D=C; C=" + VALUE + "; $C", ["rc"]),
    ("declare C=" + VALUE + "; $C", ["rc"]),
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
    """FUNC(*ARGS) with the _NAMEREF_LIVE reading off: the walk before
    this row (the red run on the base source is recorded in the cycle
    report)."""
    def run():
        gate._NAMEREF_LIVE.set(False)
        return func(*args, **kwargs)
    return contextvars.copy_context().run(run)


@pytest.mark.parametrize("shape", NOW_COUNTED)
def test_a_reference_read_at_use_counts_at_rc(shape, tmp_path):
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


def _live(func, *args):
    def run():
        gate._NAMEREF_LIVE.set(True)
        return func(*args)
    return contextvars.copy_context().run(run)


def test_a_reference_reads_its_target_at_use():
    def run():
        variables = {}
        assert gate._assigned("declare -n D=C", variables) is True
        before = gate._expand("$D", variables)
        assert gate._assigned("C=x", variables) is True
        return before, gate._expand("$D", variables), \
            gate._held_words("$D ${D}", variables)
    before, after, words = _live(run)
    assert before == gate._UNSET
    assert after == "x"
    assert words == ["x", "x"]


def test_an_assignment_through_a_reference_sets_its_target():
    def run():
        variables = {}
        gate._assigned("declare -n D=C", variables)
        gate._assigned("D=x", variables)
        first = variables.get("c")
        gate._assigned("declare D+=y", variables)
        second = variables.get("c")
        gate._assigned("D+=z", variables)
        third = variables.get("c")
        # Measured: `declare -n D=C; declare -l D="ECHO RAN"; $C` ran
        # `ran` (the case attribute applies to the value written).
        gate._assigned("declare -l D=ECHO", variables)
        return first, second, third, variables.get("c")
    assert _live(run) == ("x", "xy", "xyz", "echo")


def test_a_redeclared_reference_is_repointed_not_written_through():
    def run():
        variables = {"c": "c-value", "e": "e-value"}
        gate._assigned("declare -n D=C", variables)
        gate._assigned("declare -n D=E", variables)
        return variables["c"], gate._expand("$D", variables)
    assert _live(run) == ("c-value", "e-value")


@pytest.mark.parametrize(("refs", "name", "expected"), [
    ((), "d", "d"),
    ((("d", "c"),), "d", "c"),
    ((("d", "c"),), "c", "c"),
    ((("a", "b"), ("b", "c")), "a", "c"),
    ((("a", "b"), ("b", "a")), "a", None),
    (tuple((f"v{i}", f"v{i + 1}") for i in range(40)), "v0", None),
])
def test_nameref(refs, name, expected):
    variables = {gate._NAMEREF: refs} if refs else {}
    assert gate._nameref(variables, name) == expected


def test_a_self_reference_keeps_the_old_one():
    def run():
        variables = {"c": "x"}
        gate._assigned("declare -n D=C", variables)
        gate._assigned("declare -n D=D", variables)
        return gate._expand("$D", variables)
    assert _live(run) == "x"


def test_a_circular_chain_reads_unset():
    """The names' own declaration-time values ("y" here) are not read
    either: a circular chain reads nothing, and a write through it sets
    nothing."""
    def run():
        variables = {"b": "y"}
        gate._assigned("declare -n A=B", variables)
        gate._assigned("declare -n B=A", variables)
        gate._assigned("A=x", variables)
        return (gate._expand("$A", variables), gate._expand("$B", variables),
                variables["a"], variables["b"])
    assert _live(run) == (gate._UNSET, gate._UNSET, "y", "y")


def test_a_self_reference_writes_nothing_new():
    """`declare -n D=D` (refused by bash) neither re-points D nor
    changes what it reads."""
    def run():
        variables = {"c": "x", "d": "own"}
        gate._assigned("declare -n D=C", variables)
        gate._assigned("declare -n D=D", variables)
        return gate._expand("$D", variables), gate._NAMEREF_LIVE.get()
    assert _live(run) == ("x", True)


def test_a_substituted_target_drops_the_reference():
    """Measured: `declare -n D=C; C=x; declare -n D=$(echo E) F=G; echo
    "[$D]"` printed [] (D now names E). A declaration holding nothing but
    substituted values is not read at all (S144-Q-315's _declare_reads
    None), so there the reference stays as the walk held it: fail
    closed, as before this row."""
    def run(statement):
        variables = {"c": "x"}
        gate._assigned("declare -n D=C", variables)
        gate._assigned(statement, variables)
        return gate._expand("$D", variables)
    assert _live(run, "declare -n D=$(echo E) F=G") == gate._UNSET
    assert _live(run, "declare -n D=$(echo E)") == "x"


def test_the_mode_records_without_referencing():
    """A recording run (a list) records no reference, keeps the value
    the declaration read (the answer before this row), and notes the
    reading only where it would reference."""
    def run():
        seen = []
        gate._NAMEREF_LIVE.set(seen)
        variables = {"c": "old"}
        gate._assigned("declare D=x", variables)
        gate._assigned("declare -n D=C", variables)
        gate._assigned("C=new", variables)
        return seen, gate._expand("$D", variables), variables
    seen, value, variables = contextvars.copy_context().run(run)
    assert seen == ["nameref"]
    assert value == "old"
    assert gate._NAMEREF not in variables


def test_the_mode_off_reads_at_the_declaration():
    def run():
        gate._NAMEREF_LIVE.set(False)
        variables = {"c": "old"}
        gate._assigned("declare -n D=C", variables)
        gate._assigned("C=new", variables)
        return gate._expand("$D", variables), gate._NAMEREF in variables
    assert contextvars.copy_context().run(run) == ("old", False)


def test_the_walk_with_the_reading_alone_would_drop_a_count(tmp_path):
    """Positive control for EXACT's replaced-value rows: the walk with the
    reading alone misses them, so the OR in _has_bypass and the prefix in
    _bypass_targets are what keep them counted."""
    caller, rc_common = _repos(tmp_path)
    shape = "C=" + VALUE + "; declare -n D=C; C=true; $D"
    assert gate._memo_scope(gate._has_bypass_undeclared, shape, True, True,
                            True) is False
    assert _old(gate._has_bypass, shape) is True
    assert gate._has_bypass(shape) is True
    other = "C='git -C ../other commit -n'; declare -n D=C; C=true; $D"
    assert gate._bypass_hits_rc(other, caller, rc_common) is False


def test_the_memo_key_carries_the_mode():
    """One memo scope walked with the reading off, then on, answers each
    walk as it reads (a key without the mode would reuse the first)."""
    shape = "declare -n D=C; C=" + VALUE + "; $D"

    def run():
        gate._NAMEREF_LIVE.set(False)
        first = gate._memo_has_bypass(shape, 0, True, True, True, ())
        gate._NAMEREF_LIVE.set(True)
        second = gate._memo_has_bypass(shape, 0, True, True, True, ())
        return first, second
    answer = contextvars.copy_context().run(
        lambda: gate._memo_scope(run))
    assert answer == (False, True)


def test_a_reference_seeds_a_statement_body():
    """The references travel in the walk's variables, so a substitution
    body walked with them (S144-Q-269's seed) reads the target too, and
    the seed stays hashable."""
    def run():
        variables = {}
        gate._assigned("declare -n D=C", variables)
        gate._assigned("C='git -C x commit -n'", variables)
        seed = gate._seed(variables)
        hash(seed)
        return gate._seed_names_git(seed)
    assert _live(run) is True


def test_the_hint_names_only_declare_and_typeset():
    assert gate._NAMEREF_HINT.search("declare -n D=C")
    assert gate._NAMEREF_HINT.search("'typeset' -n D=C")
    assert not gate._NAMEREF_HINT.search("export -n D=C")
    assert not gate._NAMEREF_HINT.search("readonly D=C")
    assert not gate._NAMEREF_HINT.search("my-declare -n D=C")
