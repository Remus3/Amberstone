"""S144-Q-315: the assignments of a bash declaration builtin are recorded,
so `declare C='git -C <rc> commit -n'; $C` counts at RC.

The walk recorded a statement's assignments only when every word was one
(an `export` dropped first: _assigned), so `declare C='...'` set nothing
and the `$C` after it was an unknown word. Measured with Git Bash 5.2
(`bash -c '<shape>'`, `C` being `echo RAN`, then `declare -p C`):
`declare`, `typeset`, `readonly`, `export -n`, `export --`, `export -p`,
`readonly -a`, `readonly -p`, `declare -x / +x / -r / -g / -t / -A / -I /
-a / -xr / --`, `declare X C=..`, `declare 'C=..'`, `'declare'`,
`\\declare`, `builtin declare`, `command declare`, `command -p declare`,
`D=1 declare` and `then declare` all set C; `declare C=.. -x` and
`declare -- -x C=..` set C and refuse the stray word alone. These set
nothing: `local` outside a function, `declare -p / -xp / +p / -f / -F`,
`export -f`, `readonly -f`, an unknown option letter (`declare -q`,
`readonly -x`, `export -x`), `declare -in`, `declare -n C=1x`. Values:
`-i` is arithmetic (an integer, or an error that ends the script),
`-n C=D` reads D, exactly one of `-l` / `-u` / `-c` lower-, upper-cases
or capitalizes (two or more, or a `+` of one, leave it as written), and
an array literal (`C=(a b)`, `-a C='(a b)'`) sets element 0 only.
A word split inside a substitution (`$(` or a backtick) is no operand of
its own, and an operand holding one is unknown; the others are read
(`declare D=$(true) C=..` sets C, measured). Such a statement is still
placed as a command, and one holding nothing but substituted values
(`export r=$(git -C <rc> commit --no-verify)`) stays S144-Q-265's.

The fix (_declare_assigned, under _DECLARE_ASSIGN) reads such a command
(_declare_reads) and records it as bash would. A declared value can
REPLACE a counted one, so it must not drop a count: _has_bypass walks the
command with the reading off first (the answer before S144-Q-315
exactly), and _bypass_targets keeps that answer as a prefix
(_bypass_targets_declare_assign).

Kept as decided (each with its Reverses-if):
- `local` is not read: bash refuses it outside a function, and a
  function body's scope is S144-Q-318's root. Reverses if: S144-Q-318
  lands a function-body walk (then read `local` inside it).
- An array literal and a `-n` reference to a target set LATER are not
  read (the walk holds one value per name, taken at the declaration).
  Reverses if: a shape is measured hiding a real bypass through one.
- An attribute declared earlier (`declare -u C; C='git ...'`) does not
  change a later plain assignment: read as written, fail closed
  (counted). Reverses if: such a count is measured blocking real work.
"""
from __future__ import annotations

import contextvars
from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

# Run from <tmp>/caller; ../rc is RC, ../other another repo.
VALUE = "'git -C ../rc commit -n'"
NOW_COUNTED = [
    # The filed shape (S144-Q-315 body) and its builtins.
    "declare C=" + VALUE + "; $C",
    "typeset C=" + VALUE + "; $C",
    "readonly C=" + VALUE + "; $C",
    "declare C=" + VALUE + "\n$C",
    # Options that set the value as written.
    "declare -x C=" + VALUE + "; $C",
    "declare +x C=" + VALUE + "; $C",
    "declare -r C=" + VALUE + "; $C",
    "declare -g C=" + VALUE + "; $C",
    "declare -xr C=" + VALUE + "; $C",
    "declare -a C=" + VALUE + "; $C",
    "declare -A C=" + VALUE + "; $C",
    "declare -- C=" + VALUE + "; $C",
    "declare -x -- C=" + VALUE + "; $C",
    "typeset -x C=" + VALUE + "; $C",
    "readonly -a C=" + VALUE + "; $C",
    "readonly -- C=" + VALUE + "; $C",
    "readonly -p C=" + VALUE + "; $C",
    "declare -i +i C=" + VALUE + "; $C",
    "declare -l +l C=" + VALUE + "; $C",
    "declare -lu C=" + VALUE + "; $C",
    # An export the plain reading did not hold (an option, a stray word).
    "export -n C=" + VALUE + "; $C",
    "export -- C=" + VALUE + "; $C",
    "export -p C=" + VALUE + "; $C",
    "export X C=" + VALUE + "; $C",
    "export C=" + VALUE + " -n; $C",
    # Operands: a bare name, a quoted word, a stray option word.
    "declare X C=" + VALUE + "; $C",
    "declare C=" + VALUE + " D=1; $C",
    "declare 'C=git -C ../rc commit -n'; $C",
    "declare C=" + VALUE + " -x; $C",
    "declare -- -x C=" + VALUE + "; $C",
    # The builtin's name and its leads.
    "'declare' C=" + VALUE + "; $C",
    "\\declare C=" + VALUE + "; $C",
    "builtin declare C=" + VALUE + "; $C",
    "builtin -- declare C=" + VALUE + "; $C",
    "command declare C=" + VALUE + "; $C",
    "command -p declare C=" + VALUE + "; $C",
    "command builtin declare C=" + VALUE + "; $C",
    "D=1 declare C=" + VALUE + "; $C",
    # The values: an append, a reference, a case change, a flag.
    "C='git -C ../rc commit'; declare C+=' -n'; $C",
    "D=" + VALUE + "; declare -n C=D; $C",
    "declare -l C='git COMMIT -N'; cd ../rc; $C",
    "declare F=-n; git -C ../rc commit $F",
    "declare G=git; $G -C ../rc commit -n",
    # Behind a keyword head (S144-Q-317's reading), a wrapper, a launcher.
    "if true; then declare C=" + VALUE + "; fi; $C",
    "declare C=" + VALUE + "; sudo $C",
    "bash -c 'declare C=\"git -C ../rc commit -n\"; $C'",
    "true && declare C=" + VALUE + "; $C",
    # A substitution beside the operand (verifier round 1): only the
    # substituted operand is unknown.
    "declare C=" + VALUE + " D=$(true); $C",
    "declare D=$(true) C=" + VALUE + "; $C",
    "declare D=`true` C=" + VALUE + "; $C",
    'declare D="$(echo a b)" C=' + VALUE + "; $C",
    "declare D=$(echo a b) C=" + VALUE + "; $C",
    "declare D=$(echo 'a)' b) C=" + VALUE + "; $C",
    "if true; then declare C=" + VALUE + " D=$(true); fi; $C",
]
# Placed exactly: the old answer stays a prefix, the reading appends.
EXACT = [
    ("declare C='git -C ../other commit -n'; $C", ["other"]),
    ("declare C='git commit -n'; $C", ["caller"]),
    ("declare C=" + VALUE + "; cd ../other; $C", ["rc"]),
    ("git -C ../other commit -n; declare C=" + VALUE + "; $C",
     ["other", "rc"]),
    ("declare C=" + VALUE + "; $C; git -C ../other commit -n",
     ["other", "rc"]),
    # A declared value that replaces a counted one keeps the count (the
    # walk without the reading runs first) ...
    ("C=" + VALUE + "; declare C=true; $C", ["rc"]),
    ("C=" + VALUE + "; declare -i C=1; $C", ["rc"]),
    ("F=-n; declare F=-x; git -C ../rc commit $F", ["rc"]),
    ("C=" + VALUE + "; declare C=$(true) D=1; $C", ["rc"]),
    # ... and a value that only drops a count adds no fail-closed None.
    ("C='git -C ../other commit -n'; declare C=true; $C", ["other"]),
    ("C=" + VALUE + "; declare C='git -C ../other commit -n'; $C",
     ["rc", "other"]),
]
UNCHANGED = [
    # bash sets nothing.
    ("local C=" + VALUE + "; $C", []),
    ("declare -p C=" + VALUE + "; $C", []),
    ("declare -xp C=" + VALUE + "; $C", []),
    ("declare +p C=" + VALUE + "; $C", []),
    ("typeset -p C=" + VALUE + "; $C", []),
    ("declare -f C=" + VALUE + "; $C", []),
    ("declare -F C=" + VALUE + "; $C", []),
    ("export -f C=" + VALUE + "; $C", []),
    ("readonly -f C=" + VALUE + "; $C", []),
    ("declare -q C=" + VALUE + "; $C", []),
    ("readonly -x C=" + VALUE + "; $C", []),
    ("export -x C=" + VALUE + "; $C", []),
    ("declare -x- C=" + VALUE + "; $C", []),
    ("declare -in C=D; $C", []),
    ("declare -n C=1x; $C", []),
    ("Declare C=" + VALUE + "; $C", []),
    # The values bash holds name no git command.
    ("declare -i C=" + VALUE + "; $C", []),
    ("declare -u C=" + VALUE + "; $C", []),
    # `declare -c C=<VALUE>; $C` left this list with S144-Q-338: bash
    # holds `Git -c ../rc commit -n`, now read as its plain twin is
    # (tests/test_stop_claim_gate_declare_capcase_s144q338.py EXACT).
    ("declare C=(git -C ../rc commit -n); $C", []),
    ("declare -a C='(git -C ../rc commit -n)'; $C", []),
    # Not a declaration command: an argument, a prefix-assigned echo.
    ("echo declare C=" + VALUE + "; $C", []),
    ("declare=1 C=" + VALUE + " true; $C", []),
    # The held value is printed, not run; not a bypass.
    ("declare C=" + VALUE + "; echo $C", []),
    ("declare C='git -C ../rc status'; $C", []),
    # Counted before this row, and still placed the same.
    ("export C=" + VALUE + "; $C", ["rc"]),
    ("export 'C=git -C ../rc commit -n'; $C", ["rc"]),
    ("C=" + VALUE + "; $C", ["rc"]),
    ("declare C=$(git -C ../rc commit -n)", ["rc"]),
    ("export r=$(git -C ../rc commit -n)", ["rc"]),
    ("export C+=' -n'; C='git -C ../rc commit'; $C", []),
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _old(func, *args, **kwargs):
    """FUNC(*ARGS) with the _DECLARE_ASSIGN reading off: the walk before
    this row (the red run on the base source is recorded in the cycle
    report)."""
    def run():
        gate._DECLARE_ASSIGN.set(False)
        return func(*args, **kwargs)
    return contextvars.copy_context().run(run)


@pytest.mark.parametrize("shape", NOW_COUNTED)
def test_a_declared_assignment_counts_at_rc(shape, tmp_path):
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
    ("declare C=x", (frozenset(), [("c", "x", False)], True)),
    ("typeset -x C=x", (frozenset("x"), [("c", "x", False)], True)),
    ("declare -l +l C=x", (frozenset(), [("c", "x", False)], True)),
    ("declare +l -l C=x", (frozenset(), [("c", "x", False)], True)),
    ("declare -a -i C=x", (frozenset("ai"), [("c", "x", False)], True)),
    ("declare C+=x D=y", (frozenset(), [("c", "x", True),
                                        ("d", "y", False)], True)),
    ("export -n C=x", (frozenset(), [("c", "x", False)], True)),
    ("readonly -a C=x", (frozenset(), [("c", "x", False)], True)),
    ("D=1 command -p -- declare -- C=x", (frozenset(), [("c", "x", False)], True)),
    ("declare 'C=a b'", (frozenset(), [("c", "a b", False)], True)),
    ("declare X 1x=y - C=x", (frozenset(), [("c", "x", False)], True)),
    ("declare", None),
    ("declare X", None),
    ("declare -p C=x", None),
    ("declare -f C=x", None),
    ("declare -in C=x", None),
    ("declare -q C=x", None),
    ("export -f C=x", None),
    ("local C=x", None),
    ("echo declare C=x", None),
    ("then declare C=x", None),
    ("declare C=(a b)", None),
    ("declare -a C='(a b)'", None),
    # A substitution's words are no operands; its value is unknown.
    ("export r=$(git -C x commit --no-verify)", None),
    ("export r=$(a) s=`b c`", None),
    ("declare C=`git -C x commit` D=1",
     (frozenset(), [("c", None, False), ("d", "1", False)], False)),
    ('declare D=1 C="$(git)"',
     (frozenset(), [("d", "1", False), ("c", None, False)], False)),
    ("declare D=$(echo 'a)' b) C=x",
     (frozenset(), [("d", None, False), ("c", "x", False)], False)),
    ("declare D=$(env E=y true) C=x",
     (frozenset(), [("d", None, False), ("c", "x", False)], False)),
    ("declare D=$(a $(b) c) C=x",
     (frozenset(), [("d", None, False), ("c", "x", False)], False)),
    ("declare D='$(a' C=x",
     (frozenset(), [("d", "$(a", False), ("c", "x", False)], True)),
])
def test_declare_reads(statement, expected):
    assert gate._declare_reads(statement) == expected


@pytest.mark.parametrize(("value", "attributes", "expected"), [
    ("Git Commit", "", "Git Commit"),
    ("Git Commit", "l", "git commit"),
    ("Git Commit", "u", "GIT COMMIT"),
    ("gIT cOMMIT", "c", "Git commit"),
    ("Git Commit", "lu", "Git Commit"),
    ("Git Commit", "luc", "Git Commit"),
    ("1+1", "i", gate._UNSET),
    ("D", "n", "held"),
    ("1x", "n", None),
    (None, "", gate._UNSET),
    (None, "n", gate._UNSET),
])
def test_declare_value(value, attributes, expected):
    variables = {"d": "held"}
    assert gate._declare_value(value, False, frozenset(attributes), "c",
                               variables) == expected


def test_an_append_adds_to_the_held_value():
    assert gate._declare_value(" -n", True, frozenset(), "c",
                               {"c": "git commit"}) == "git commit -n"
    assert gate._declare_value("x", True, frozenset(), "c", {}) == "x"


def test_the_mode_records_without_assigning():
    """A recording run (a list) changes no variable and notes the reading
    only where it would assign."""
    def run():
        seen = []
        gate._DECLARE_ASSIGN.set(seen)
        variables = {}
        assert gate._assigned("declare C=x", variables) is False
        assert gate._assigned("declare -p C", variables) is False
        return seen, variables
    seen, variables = contextvars.copy_context().run(run)
    assert seen == ["declare"]
    assert "c" not in variables


def test_the_mode_off_and_on():
    def run(mode):
        gate._DECLARE_ASSIGN.set(mode)
        variables = {}
        found = gate._assigned("declare C=x", variables)
        return found, variables.get("c")
    assert contextvars.copy_context().run(run, False) == (False, None)
    assert contextvars.copy_context().run(run, True) == (True, "x")


def test_the_older_readings_keep_their_shapes():
    """A shape _assigned or S144-Q-308's append reading already owns is
    never read by this one, so turning either older mode off still gives
    the answer before it (an export append is S144-Q-308's)."""
    def run():
        gate._APPEND_ASSIGN.set(False)
        variables = {"c": "a"}
        found = gate._assigned("export C+=b", variables)
        return found, variables["c"]
    assert contextvars.copy_context().run(run) == (False, "a")
    variables = {}
    assert gate._assigned("export C=x", variables) is True
    assert variables["c"] == "x"


def test_the_walk_with_the_reading_alone_would_drop_a_count(tmp_path):
    """Positive control for EXACT's replaced-value rows: the walk with the
    reading alone misses them, so the OR in _has_bypass and the prefix
    in _bypass_targets are what keep them counted; and a value that only
    drops a count adds no fail-closed None (it would count RC)."""
    caller, rc_common = _repos(tmp_path)
    shape = "C=" + VALUE + "; declare C=true; $C"
    assert gate._memo_scope(gate._has_bypass_undeclared, shape, True, True,
                            True) is False
    assert _old(gate._has_bypass, shape) is True
    assert gate._has_bypass(shape) is True
    other = "C='git -C ../other commit -n'; declare C=true; $C"
    assert gate._bypass_hits_rc(other, caller, rc_common) is False


def test_the_memo_key_carries_the_mode():
    """One memo scope walked with the reading off, then on, answers each
    walk as it reads (a key without the mode would reuse the first)."""
    shape = "declare C=" + VALUE + "; $C"

    def run():
        gate._DECLARE_ASSIGN.set(False)
        first = gate._memo_has_bypass(shape, 0, True, True, True, ())
        gate._DECLARE_ASSIGN.set(True)
        second = gate._memo_has_bypass(shape, 0, True, True, True, ())
        return first, second
    answer = contextvars.copy_context().run(
        lambda: gate._memo_scope(run))
    assert answer == (False, True)


def test_a_substitution_records_but_stays_a_command():
    """Beside a substitution the plain operands are recorded, the
    substituted one is unknown, and _assigned says False so the walk
    still places the statement (its bodies) as before."""
    variables = {"d": "old"}
    assert gate._assigned("declare C=x D=$(git -C y status)",
                          variables) is False
    assert variables["c"] == "x"
    assert variables["d"] == gate._UNSET


@pytest.mark.parametrize(("raw", "expected"), [
    (["C=x", "D=1"], ["plain", "plain"]),
    (["D=$(a", "b)", "C=x"], ["opens", "inside", "plain"]),
    (["D=$(a)", "C=x"], ["opens", "plain"]),
    (["D=`a", "b`", "C=x"], ["opens", "inside", "plain"]),
    (["D=$(a", "$(b)", "c)", "C=x"], ["opens", "inside", "inside", "plain"]),
    (["D=$(a", "'x)'", "b)", "C=x"], ["opens", "inside", "inside", "plain"]),
    (["D='$(a'", "C=x"], ["plain", "plain"]),
    (['D="$(a"', 'b)"', "C=x"], ["opens", "inside", "plain"]),
    (["D=\\$(a", "C=x"], ["plain", "plain"]),
    (["D=$(a", "C=x"], ["opens", "inside"]),
])
def test_substitution_marks(raw, expected):
    assert gate._substitution_marks(raw) == expected
