"""S144-Q-349: a bare bash reference (`declare -n D`, no target) takes its
target from its first assignment, so `declare -n D; D=C; C='git -C <rc>
commit -n'; $D` counts at RC.

S144-Q-327 read a `declare -n D=C` reference at use, but left a bare
`declare -n D` unread: `D=C` then set D's own value to the text `C`,
and `$D` ran `C`, a word no reader takes for git. Bash runs the commit:
a MISS, fail open. S144-Q-327 kept that decision with "Reverses if: a
shape is measured hiding a real bypass"; S144-Q-337's closure measured
this one (filed there as S144-Q-349).

Measured with Git Bash 5.2.37 (`bash -c '<shape>'`, an `echo RAN` value
or `declare -p` after): with D a bare reference, `D=C`, `D+=C`,
`declare D=C`, `declare -l D=C` (target `c`), `export D=C`, `read D`
and `D=$X` (X holding C) each set D's target to C, never a value; a
later `D=E` writes THROUGH to C; `typeset -n D`, `declare -n D E` (two
bare names) and `local -n D` in a function body are bare the same way.
A target that is no name (`D=1x`, `D=`, `D=$X` with X unset) is
refused (`not a valid identifier`) and the script stops. `declare -n
D` on a D that already holds a name (`D=C`) makes C its target; on one
holding no name (`D=`, `D=1`) bash refuses it (`invalid variable name
for name reference`) and D stays a plain variable. A function's own
`declare -n D` or `local -n D` is gone after the call. `declare -rn D;
D=C` is refused (readonly) and the script stops. `D=C x=1` sets the
target too; `D=C true` (a prefix assignment) does not.

The fix (one more reading under S144-Q-327's _NAMEREF_LIVE, so the old
answer stays the prefix and the OR): a bare `-n` operand (_declare_reads
with BARE) is recorded as a reference with no target (an empty target
in _NAMEREF; _nameref reads it as nothing), or aimed at the name its
held value spells (_nameref_declare_bare; inside a function body without
`-g` it is always bare, a new local); and each bash write site
(_assigned, _assigned_append, _declare_assigned) aims a bare reference
at the name its written value spells (_nameref_aim) instead of writing
a value. PowerShell writes never aim one (PowerShell has no reference).

Kept as decided (each with its Reverses-if):
- `read D` is not read as aiming a reference (the walk reads no `read`
  value at all). Reverses if: the walk starts reading `read` values.
- A bare reference reads as unknown (_UNSET), not as the empty string
  bash expands it to, as an unset name does. Reverses if: an unknown
  read of one is measured blocking real work.
- A function's own bare `declare -n D` / `local -n D` stays held after
  the body (S144-Q-331 reads a body where it is defined), so a later
  `D=C; C=<git>; $D` counts though bash runs `C`: an over-count, fail
  closed. Reverses if: such a count is measured blocking real work, or
  S144-Q-331's held-local decision is reversed.
- `D=C[1]` (an array element target) leaves the reference bare, read as
  unknown. Reverses if: an element target is measured hiding a bypass.
- `declare -rn D` is not recorded as bare (bash refuses every write to
  it), so `D=C` stays a plain value there. Reverses if: a shape is
  measured hiding a real bypass.
"""
from __future__ import annotations

import contextvars
from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

# Run from <tmp>/caller; ../rc is RC, ../other another repo.
VALUE = "'git -C ../rc commit -n'"
OTHER = "'git -C ../other commit -n'"
NOW_AT_RC = [
    # The filed shapes (S144-Q-349 body).
    "declare -n D; D=C; C=" + VALUE + "; $D",
    "f(){ local -n D; D=C; C=" + VALUE + "; $D; }; f",
    # Each assignment form that aims a bare reference.
    "typeset -n D; D=C; C=" + VALUE + "; $D",
    "declare -n D; D+=C; C=" + VALUE + "; $D",
    "declare -n D; declare D=C; C=" + VALUE + "; $D",
    "declare -n D; export D=C; C=" + VALUE + "; $D",
    "declare -n D; declare -l D=C; c=" + VALUE + "; $D",
    "declare -n D; X=C; D=$X; C=" + VALUE + "; $D",
    "declare -n D; D=C x=1; C=" + VALUE + "; $D",
    "declare -n D; D=c1; c1=" + VALUE + "; $D",
    "declare -n D\nD=C\nC=" + VALUE + "\n$D",
    "declare -n D E; E=C; C=" + VALUE + "; $E",
    "f(){ declare -n D; D=C; C=" + VALUE + "; $D; }; f",
    # A later write goes through the aimed reference.
    "declare -n D; D=C; D=" + VALUE + "; $C",
    "declare -n D; D=C; C='git -C ../rc commit'; D+=' -n'; $C",
    "declare -n D; D=C; declare -n E=D; E=" + VALUE + "; $C",
    # A held name becomes the target of the bare declaration.
    "D=C; declare -n D; C=" + VALUE + "; $D",
    "declare D=C; declare -n D; C=" + VALUE + "; $D",
    # A held flag, behind a keyword head, a wrapper, a launcher, a call.
    "declare -n F; F=G; G=-n; git -C ../rc commit $F",
    "if true; then declare -n D; fi; D=C; C=" + VALUE + "; $D",
    "declare -n D; D=C; C=" + VALUE + "; sudo $D",
    "bash -c 'declare -n D; D=C; C=\"git -C ../rc commit -n\"; $D'",
    "declare -n D; f(){ D=C; }; f; C=" + VALUE + "; $D",
]
# Placed exactly, the old answer a prefix.
EXACT = [
    ("declare -n D; D=C; C=" + OTHER + "; $D", ["other"]),
    ("declare -n D; D=C; C='git commit -n'; $D", ["caller"]),
    ("declare -n D; D=C; C=" + VALUE + "; cd ../other; $D", ["rc"]),
    ("git -C ../other commit -n; declare -n D; D=C; C=" + VALUE + "; $D",
     ["other", "rc"]),
    # A reference with a target keeps it (counted by S144-Q-327 alone).
    ("declare -n D=C D; C=" + VALUE + "; $D", ["rc"]),
]
# Recorded over-counts (fail closed): a function's own bare declaration is
# gone after its call in bash, but the walk reads a body's declarations
# where the body is defined and keeps them (S144-Q-331's decision), so
# the later `D=C` aims it.
OVER_COUNTS = [
    "f(){ declare -n D; }; f; D=C; C=" + VALUE + "; $D",
    "f(){ local -n D; }; f; D=C; C=" + VALUE + "; $D",
]
UNCHANGED = [
    # Nothing runs a bypass.
    ("declare -n D; D=C; C=true; $D", []),
    ("declare -n D; $D", []),
    ("declare -n D; C=" + VALUE + "; $D", []),
    ("declare -n D; D=C; C=" + VALUE + "; echo $D", []),
    ("C=" + VALUE + "; declare -n D; D=C; C=true; $D", []),
    # Refused by bash: the bare declaration or the write sets no target.
    ("D=; declare -n D; D=C; C=" + VALUE + "; $D", []),
    ("D=" + OTHER + "; declare -n D; D=C; C=" + VALUE + "; $D", []),
    ("declare -n D; D=1x; C=" + VALUE + "; $D", []),
    ("declare -rn D; D=C; C=" + VALUE + "; $D", []),
    # Counted before this row, and still placed the same.
    ("D=" + VALUE + "; declare -n D; $D", ["rc"]),
    # Bash stops at the circular `D=D` (a warning); the old count stays.
    ("declare -n D; D=D; D=" + VALUE + "; $D", ["rc"]),
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _old(func, *args):
    """FUNC(*ARGS) with the _NAMEREF_LIVE reading off: no reference is
    recorded, bare or not (the walk before S144-Q-327, and so before
    this row)."""
    def run():
        gate._NAMEREF_LIVE.set(False)
        return func(*args)
    return contextvars.copy_context().run(run)


def _live(func, *args):
    def run():
        gate._NAMEREF_LIVE.set(True)
        return func(*args)
    return contextvars.copy_context().run(run)


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_a_bare_reference_aimed_later_counts_at_rc(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert "rc" in _names(gate._bypass_targets(shape, caller))
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_the_old_answer_missed_it(shape, tmp_path):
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


@pytest.mark.parametrize("shape", OVER_COUNTS)
def test_recorded_over_counts(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _old(gate._bypass_hits_rc, shape, caller, rc_common) is False
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize(
    "shape", NOW_AT_RC + OVER_COUNTS
    + [shape for shape, _expected in EXACT + UNCHANGED])
def test_the_old_answer_is_a_prefix(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    old = _old(gate._bypass_targets, shape, caller)
    new = gate._bypass_targets(shape, caller)
    assert new[:len(old)] == old
    if _old(gate._has_bypass, shape):
        assert gate._has_bypass(shape) is True
    if _old(gate._bypass_hits_rc, shape, caller, rc_common):
        assert gate._bypass_hits_rc(shape, caller, rc_common) is True


def test_a_bare_reference_is_aimed_by_its_first_write():
    def run():
        variables = {}
        gate._assigned("declare -n D", variables)
        bare = (gate._expand("$D", variables), "d" in variables)
        gate._assigned("D=C", variables)
        gate._assigned("C=x", variables)
        aimed = gate._expand("$D", variables)
        gate._assigned("D=y", variables)
        return bare, aimed, variables.get("c"), "d" in variables
    bare, aimed, through, own = _live(run)
    assert bare == (gate._UNSET, False)
    assert aimed == "x"
    assert through == "y"
    assert own is False


@pytest.mark.parametrize("statement", [
    "D=C", "D+=C", "declare D=C", "declare D+=C", "export D=C",
    "declare -l D=C", "declare -u D=c", "D=C x=1", "readonly D=C",
])
def test_each_write_form_aims_it(statement):
    def run():
        variables = {}
        gate._assigned("declare -n D", variables)
        gate._assigned(statement, variables)
        return dict(variables.get(gate._NAMEREF, ())), "d" in variables
    assert _live(run) == ({"d": "c"}, False)


@pytest.mark.parametrize(("value", "target"), [
    ("1x", ""), ("$UNKNOWN", ""), ("'C D'", ""), ("C[1]", ""),
])
def test_a_write_naming_nothing_leaves_it_bare(value, target):
    def run():
        variables = {}
        gate._assigned("declare -n D", variables)
        gate._assigned("D=" + value, variables)
        return dict(variables.get(gate._NAMEREF, ())), "d" in variables
    assert _live(run) == ({"d": target}, False)


@pytest.mark.parametrize(("held", "refs", "value"), [
    # A held name is the target; a held non-name or empty value refuses
    # the declaration (D stays a plain variable).
    ({"d": "c"}, {"d": "c"}, "c"),
    ({"d": "1"}, {}, "1"),
    ({"d": ""}, {}, ""),
    ({"d": "git -C x commit"}, {}, "git -C x commit"),
    ({"d": gate._UNSET}, {}, gate._UNSET),
    # Unset: bare.
    ({}, {"d": ""}, None),
])
def test_a_bare_declaration_reads_the_held_value(held, refs, value):
    def run():
        variables = dict(held)
        gate._assigned("declare -n D", variables)
        return dict(variables.get(gate._NAMEREF, ())), variables.get("d")
    assert _live(run) == (refs, value)


def test_a_reference_with_a_target_is_kept():
    """`declare -n D=C D` and a re-declared bare `declare -n D` keep the
    target (measured)."""
    def run(statements):
        variables = {}
        for statement in statements:
            gate._assigned(statement, variables)
        return dict(variables.get(gate._NAMEREF, ()))
    assert _live(run, ["declare -n D=C D"]) == {"d": "c"}
    assert _live(run, ["declare -n D", "D=C", "declare -n D"]) == {"d": "c"}
    assert _live(run, ["declare -n D", "declare -n D=E"]) == {"d": "e"}


def test_two_bare_names_and_typeset():
    def run():
        variables = {}
        gate._assigned("typeset -n D E", variables)
        gate._assigned("E=C", variables)
        return dict(variables.get(gate._NAMEREF, ()))
    assert _live(run) == {"d": "", "e": "c"}


def test_a_readonly_bare_reference_is_not_recorded():
    def run():
        variables = {}
        gate._assigned("declare -rn D", variables)
        return gate._NAMEREF in variables
    assert _live(run) is False


@pytest.mark.parametrize(("refs", "name", "expected"), [
    ((("d", ""),), "d", None),
    ((("a", "d"), ("d", "")), "a", None),
    ((("d", "c"),), "d", "c"),
])
def test_nameref_reads_a_bare_end_as_nothing(refs, name, expected):
    assert gate._nameref({gate._NAMEREF: refs}, name) == expected


@pytest.mark.parametrize(("refs", "name", "expected"), [
    ((), "d", ""),
    ((("d", ""),), "d", "d"),
    ((("a", "d"), ("d", "")), "a", "d"),
    ((("d", "c"),), "d", ""),
    ((("a", "b"), ("b", "a")), "a", ""),
    (tuple((f"v{i}", f"v{i + 1}") for i in range(40)), "v0", ""),
])
def test_nameref_bare(refs, name, expected):
    variables = {gate._NAMEREF: refs} if refs else {}
    assert gate._nameref_bare(variables, name) == expected


def test_a_chain_aims_its_bare_end():
    def run():
        variables = {}
        gate._assigned("declare -n D", variables)
        gate._assigned("declare -n A=D", variables)
        gate._assigned("A=C", variables)
        return dict(variables.get(gate._NAMEREF, ()))
    assert _live(run) == {"a": "d", "d": "c"}


def test_the_mode_records_without_referencing():
    """A recording run (a list) records no reference and keeps D's own
    value (the answer before this row), noting the reading."""
    def run():
        seen = []
        gate._NAMEREF_LIVE.set(seen)
        variables = {}
        gate._assigned("declare -n D", variables)
        gate._assigned("D=C", variables)
        return seen, variables
    seen, variables = contextvars.copy_context().run(run)
    assert seen == ["nameref"]
    assert gate._NAMEREF not in variables
    assert variables["d"] == "C"


def test_the_mode_off_reads_no_bare_reference():
    def run():
        gate._NAMEREF_LIVE.set(False)
        variables = {}
        gate._assigned("declare -n D", variables)
        gate._assigned("D=C", variables)
        return gate._NAMEREF in variables, variables["d"]
    assert contextvars.copy_context().run(run) == (False, "C")


def test_declare_reads_returns_bare_operands_only_when_asked():
    assert gate._declare_reads("declare -n D") is None
    assert gate._declare_reads("declare -n D", bare=True) == (
        frozenset({"n"}), [("d", gate._NAMEREF_BARE, False)], True)
    found = gate._declare_reads("declare -n D=C E", bare=True)[1]
    assert found == [("d", "C", False), ("e", gate._NAMEREF_BARE, False)]
    # Without `-n` a bare operand sets nothing: not read.
    assert gate._declare_reads("declare D", bare=True) is None
    assert gate._declare_reads("declare -x D=C E", bare=True)[1] == [
        ("d", "C", False)]
    assert gate._declare_reads("local -n D", local=True, bare=True)[1] == [
        ("d", gate._NAMEREF_BARE, False)]


@pytest.mark.parametrize("statement", [
    "declare -n 1x D", "declare -n D 2>/dev/null", "declare -n D -x",
    "declare -n D C.x", "declare -n D 'a b'",
])
def test_only_a_name_operand_is_read_bare(statement):
    """Measured: `declare -n 1x D` refuses `1x` alone and still makes D a
    reference; a redirection word is no operand."""
    found = gate._declare_reads(statement, bare=True)[1]
    assert found == [("d", gate._NAMEREF_BARE, False)]


def _in_body(func, *args):
    """FUNC(*ARGS) under _NAMEREF_LIVE True with _LOCAL_SCOPE True (the
    statement sits inside a function body)."""
    def run():
        gate._NAMEREF_LIVE.set(True)
        gate._LOCAL_SCOPE.set(True)
        return func(*args)
    return contextvars.copy_context().run(run)


@pytest.mark.parametrize(("statement", "refs"), [
    # A body's `local -n D` / `declare -n D` is a NEW variable: bare,
    # whatever the outer D holds (measured: `D=C; f(){ local -n D; D=E;
    # ...; }` aims the local D at E).
    ("local -n D", {"d": ""}),
    ("declare -n D", {"d": ""}),
    # `-g` is the global D: its held name is the target.
    ("declare -gn D", {"d": "c"}),
])
def test_a_body_declaration_is_bare(statement, refs):
    def run():
        variables = {"d": "c"}
        gate._assigned(statement, variables)
        return dict(variables.get(gate._NAMEREF, ()))
    assert _in_body(run) == refs


def test_a_declared_append_aims_without_the_held_value():
    """`declare D+=C` on a bare D aims it at C (measured), never at the
    text D held before it was made a reference."""
    def run():
        variables = {"d": "old"}
        gate._assigned("local -n D", variables)
        gate._assigned("declare D+=C", variables)
        return dict(variables.get(gate._NAMEREF, ()))
    assert _in_body(run) == {"d": "c"}


@pytest.mark.parametrize("statement", ["$D = 'x'", "$D += 'x'"])
def test_a_powershell_write_never_aims_one(statement):
    def run():
        variables = {}
        gate._assigned("declare -n D", variables)
        gate._assigned(statement, variables)
        return dict(variables.get(gate._NAMEREF, ())), variables.get("d")
    assert _live(run) == ({"d": ""}, "x")


@pytest.mark.parametrize("statement", [
    "declare -n D", "declare -n D E=$(echo x)", "declare -n D E=C",
    "typeset -n D E", "declare -rn D",
])
def test_a_recording_run_reads_as_the_mode_off(statement):
    """A recording run leaves exactly what the reading off leaves (the
    walk before S144-Q-327), and returns the same."""
    def run(mode):
        gate._NAMEREF_LIVE.set(mode)
        variables = {}
        answer = gate._assigned(statement, variables)
        return answer, variables
    recorded = contextvars.copy_context().run(run, [])
    off = contextvars.copy_context().run(run, False)
    assert recorded == off
