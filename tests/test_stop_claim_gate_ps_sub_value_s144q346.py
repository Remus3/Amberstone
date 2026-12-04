"""S144-Q-346: a PowerShell variable assigned a subexpression holds an
unknown value, so `$R=$(true); bash $R -c 'git -C <rc> commit -n'` counts
at RC.

_assigned's PowerShell branch recorded the value of `$R=$(true)` as its
literal text `$(true)`, so `$R` expanded to that text, a word no reader
takes for the dropped argument S144-Q-320 reads. PowerShell passes no
argument for a `$null` variable, so the script runs: a MISS, fail open.
S144-Q-332 holds the bash twin (`R=$(true)`) unknown; it left this
branch alone.

Measured with Windows PowerShell 5.1 (powershell.exe, Git Bash's bash
and true on PATH, an `echo RAN` twin of each shape, quoted shapes sent
with -EncodedCommand): bash runs the script for `$R=$(true)`, `$R =
$(true)`, `$R= $(true)`, `$R =$(true)`, `$R=$()`, `$R=$($null)`,
`$R=$('')`, `$R=$( true )`, `$R=$(($null))`, `$R="$(true)"`,
`$R="$(true)$(true)"`, `$R=@()`, `$R=@(true)`, `$R+=$(true)` (R unset
before; `$R+= `, `$R += ` and `$R +=` too), `$env:R=$(true); bash $env:R
...`, a value that replaces an earlier one, `bash $R -c`, `bash -c $R`,
`env $R bash -c`, `& bash $R -c`, and `git $R --version` runs git. It
runs nothing for a single-quoted `'$(true)'`, an escaped
`` "`$(true)" ``, a substitution glued to text (`"x$(true)"`,
`$(true)x`, a parse error), a double-quoted `"@(true)"` (literal text),
`bash '$R'`, `echo $R bash -c ...`, or an append to a set value
(`$R='x'; $R+=$(true)`). PowerShell 7.6 (pwsh) agrees, except that it
passes an empty string: `$R="$(true)"` and `"$R"` run nothing there.

DECISIONS (recorded in the commit):
- The reading is the S144-Q-332 mode (_SUB_VALUE), widened to the
  PowerShell branch: one fact (a substitution's output is unknown), one
  kill switch, and the S144-Q-332 OR / prefix layers already keep it
  monotone. Alternative: a mode and layer of its own. Rejected: a second
  copy of the same two layers. Reverses if: the two readings need
  separate kill switches.
- A PowerShell value holding `$(` (anywhere outside single quotes, a
  backtick escape aside) or `@(` (outside quotes; inside double quotes it
  is text) is held with each span read as unknown (_UNSET), the rest as
  before. A backtick is PowerShell's escape, never a substitution, and
  `$((...))` is a subexpression too (not bash arithmetic).
- Unknown is read as EMPTY where S144-Q-320 reads _UNSET, so a
  subexpression whose output is a word over-counts: `$R=$(echo a)`,
  `$R=$((0))` and `$R=$(echo ")")` count (PowerShell passes `a`, `0`,
  `)`), and so do `$R=$(true)$(true)` (a parse error, nothing runs) and,
  under pwsh only, `$R="$(true)"`. Fail closed. Reverses if: the gate
  learns a subexpression's output or which PowerShell runs a command.
- Not read here (filed): PowerShell 5.1 also drops an EMPTY STRING
  argument (`$R=''; bash "$R" -c ...` runs the script), and a bareword
  value runs a command (`$R=x$(true)`: not found, `$R` stays `$null`;
  read since by S144-Q-364, tests/test_stop_claim_gate_ps_run_value_s144q364.py).
"""
from __future__ import annotations

from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

_GIT = "'git -C ../rc commit -n'"

# Run from <tmp>/caller; ../rc is RC, ../other another repo.
NOW_AT_RC = [
    # The filed shape (q430 FILINGS).
    f"$R=$(true); bash $R -c {_GIT}",
    # Each operator spelling (S144-Q-316 reads the one-side-glued ones;
    # the walk without it already counts `$R= $(true)` and an unset
    # `$R =$(true)`: UNCHANGED).
    f"$R = $(true); bash $R -c {_GIT}",
    f"$R='x'; $R =$(true); bash $R -c {_GIT}",
    # Each subexpression spelling PowerShell empties.
    f"$R=$(); bash $R -c {_GIT}",
    f"$R=$($null); bash $R -c {_GIT}",
    f"$R=$(''); bash $R -c {_GIT}",
    f"$R=$( true ); bash $R -c {_GIT}",
    f"$R=$(($null)); bash $R -c {_GIT}",
    f'$R="$(true)"; bash $R -c {_GIT}',
    f'$R="$(true)$(true)"; bash $R -c {_GIT}',
    f"$R=@(); bash $R -c {_GIT}",
    f"$R=@(true); bash $R -c {_GIT}",
    f"$env:R=$(true); bash $env:R -c {_GIT}",
    # A value that replaces an earlier one; another statement between.
    f"$R='x'; $R=$(true); bash $R -c {_GIT}",
    f"$R='x'; $R = $(true); bash $R -c {_GIT}",
    f"$R=$(true); $C='x'; bash $R -c {_GIT}",
    # Each place S144-Q-320 drops the argument.
    f"$R=$(true); bash -c $R {_GIT}",
    f"$R=$(true); env $R bash -c {_GIT}",
    f"$R=$(true); & bash $R -c {_GIT}",
    f"$R=$(true); $S=$(true); bash $R $S -c {_GIT}",
    # Same root, S144-Q-333's git-word reader.
    "$R=$(true); git $R -C ../rc commit -n",
]
NO_BYPASS = [
    # A subexpression PowerShell does not run, or one glued to text.
    f"$R='$(true)'; bash $R -c {_GIT}",
    f'$R="`$(true)"; bash $R -c {_GIT}',
    f'$R="x$(true)"; bash $R -c {_GIT}',
    f"$R=$(true)x; bash $R -c {_GIT}",
    f'$R="@(true)"; bash $R -c {_GIT}',
    # A literal reference is a word; a printed script does not run.
    f"$R=$(true); bash '$R' -c {_GIT}",
    f"$R=$(true); echo $R bash -c {_GIT}",
    # An append to a set value keeps it (`x`).
    f"$R='x'; $R+=$(true); bash $R -c {_GIT}",
]
OTHER_ONLY = [
    "$R=$(true); bash $R -c 'git -C ../other commit -n'",
    "$R = @(); git $R -C ../other commit -n",
]
# Answers that must not move: a subexpression body, a flag after the
# value, an assigned `$null` (S144-Q-320), the scoped and braced twins
# (each already reads R unset).
UNCHANGED = [
    ("$R = $(git -C ../rc commit -n)", ["rc"]),
    ("$R=$(true); git -C ../rc commit $R -n", ["rc"]),
    (f"$R=$null; bash $R -c {_GIT}", ["rc"]),
    (f"$global:R=$(true); bash $R -c {_GIT}", ["rc"]),
    (f"${{R}}=$(true); bash $R -c {_GIT}", ["rc"]),
    # A one-side-glued spelling: the walk without S144-Q-316 already
    # reads R unset (`$R= $(true)`: test_a_spaced_value_places_as_its_null_twin).
    (f"$R =$(true); bash $R -c {_GIT}", ["rc"]),
    # An append to an unset name, each spelling: S144-Q-308's walk
    # without appends already removes the unset `$R` (and places the
    # append's reading None), as S144-Q-332 records for `R+=$(true)`.
    (f"$R+=$(true); bash $R -c {_GIT}", ["rc", None]),
    (f"$R+= $(true); bash $R -c {_GIT}", ["rc", None]),
    (f"$R += $(true); bash $R -c {_GIT}", ["rc", None]),
    (f"$R +=$(true); bash $R -c {_GIT}", ["rc", None]),
]
# Over-counts recorded as decisions (fail closed; see the docstring).
OVER_COUNTS = [
    f"$R=$(echo a); bash $R -c {_GIT}",
    f"$R=$((0)); bash $R -c {_GIT}",
    f'$R=$(echo ")"); bash $R -c {_GIT}',
    f"$R=$(true)$(true); bash $R -c {_GIT}",
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _old(func, *args, **kwargs):
    """FUNC(*ARGS) with the reading off: the walk before S144-Q-332 and
    this row (the gate's memo lives for one top-level call, so the mode
    reaches the whole walk)."""
    token = gate._SUB_VALUE.set(False)
    try:
        return func(*args, **kwargs)
    finally:
        gate._SUB_VALUE.reset(token)


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_a_subexpression_value_counts_at_rc(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["rc"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_each_new_count_was_a_miss_before_this_row(shape, tmp_path):
    """The reading is what counts them: with it off, none counts."""
    caller, rc_common = _repos(tmp_path)
    assert _old(gate._has_bypass, shape) is False
    assert _old(gate._bypass_targets, shape, caller) == []
    assert _old(gate._bypass_hits_rc, shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", NOW_AT_RC + OTHER_ONLY)
def test_the_old_answer_is_a_prefix(shape, tmp_path):
    caller, _ = _repos(tmp_path)
    old = _old(gate._bypass_targets, shape, caller)
    new = gate._bypass_targets(shape, caller)
    assert new[:len(old)] == old
    assert None not in new


@pytest.mark.parametrize("shape", NO_BYPASS)
def test_no_bypass(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is False
    assert gate._bypass_targets(shape, caller) == []
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", OTHER_ONLY)
def test_placed_only_in_the_other_repo(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["other"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize(("shape", "names"), UNCHANGED)
def test_unchanged_answers(shape, names, tmp_path):
    caller, _ = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert _old(gate._has_bypass, shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == names
    assert _names(_old(gate._bypass_targets, shape, caller)) == names


def test_a_spaced_value_places_as_its_null_twin(tmp_path):
    """`$R= $(true)`: the walk without S144-Q-316 reads R empty (old
    answer [rc], kept as the prefix), and the S144-Q-316 layer's walk with
    R unknown places its count nowhere (None, fail closed), exactly as it
    already does for the `$R= $null` twin on the base."""
    caller, rc_common = _repos(tmp_path)
    shape = f"$R= $(true); bash $R -c {_GIT}"
    twin = f"$R= $null; bash $R -c {_GIT}"
    assert _names(_old(gate._bypass_targets, shape, caller)) == ["rc"]
    assert _names(gate._bypass_targets(shape, caller)) == ["rc", None]
    assert _names(gate._bypass_targets(twin, caller)) == ["rc", None]
    assert gate._has_bypass(shape) is True
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", OVER_COUNTS)
def test_recorded_over_counts(shape, tmp_path):
    """Decisions, not defects: each counts at RC (fail closed)."""
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize(("text", "value"), [
    ("$(true)", gate._UNSET),
    ('"$(true)"', gate._UNSET),
    ('"$(true)$(true)"', gate._UNSET * 2),
    ('"x$(true)"', "x" + gate._UNSET),
    ("$(true)x", gate._UNSET + "x"),
    ("@()", gate._UNSET),
    ("@(echo a)", gate._UNSET),
    ("$((0))", gate._UNSET),
    ("$(echo ')' b)", gate._UNSET),
    ('$(echo ")" b)', gate._UNSET),
    ("$(echo `) b)", gate._UNSET),
    ("$(echo $(true))y", gate._UNSET + "y"),
    ("a'b'\"c\"$(x)", "abc" + gate._UNSET),
    # Not closed in the word: runs to its end.
    ("$(echo", gate._UNSET),
    ("$(", gate._UNSET),
])
def test_ps_substituted_value_reads_each_span(text, value):
    assert gate._ps_substituted_value(text) == value


@pytest.mark.parametrize("text", [
    "x", "'$(true)'", '"`$(true)"', "`$(true)", '"@(true)"', "'@()'",
    "$x", "$null", "(true)", "`true`",
])
def test_ps_substituted_value_skips_what_opens_none(text):
    assert gate._ps_substituted_value(text) is None


@pytest.mark.parametrize("text", [
    "$R=$(true); bash $R -c x",
    "$R = $(true); git $R",
    "$R= @(); git ${R}",
    '$R="$(true)"; git $R',
    "$env:R+=$(x); git $env:R",
    "$R +=$(x); git $r",
])
def test_the_hint_names_each_form(text):
    assert gate._sub_value_hint(text)


@pytest.mark.parametrize("text", [
    "$R=$(true); git -C ../rc commit -n",
    "$R='$(true)'; git $R",
    # A quoted value (a bareword runs a command: S144-Q-364).
    "$R='x'; $S=$(true); git $R",
    "$R=$(true); git $RS",
    "$(true) bash -c x",
])
def test_the_hint_skips_other_forms(text):
    assert not gate._sub_value_hint(text)


def test_assigned_holds_unknown_only_under_the_mode():
    for statement in ("$R=$(true)", "$R = $(true)", "$R= $(true)",
                      "$R =$(true)", '$R="$(true)"', "$R=@()",
                      "$R=$(echo a)"):
        variables = {}
        assert gate._assigned(statement, variables) is True, statement
        assert variables["r"] == gate._UNSET, statement
    old = {}
    _old(gate._assigned, "$R=$(true)", old)
    assert old["r"] == "$(true)"
    kept = {}
    gate._assigned("$R='$(true)'", kept)
    assert kept["r"] == "$(true)"
    # More than one value word stays one unknown, never re-read as its
    # first word (`x` glued to an unknown is a word PowerShell keeps).
    several = {}
    gate._assigned('$R = "x$(true)" y', several)
    assert several["r"] == gate._UNSET


def test_append_reads_holds_unknown_only_under_the_mode():
    """Same root, the append reader: `$R+=$(true)` appends an unknown."""
    for statement in ("$R+=$(true)", "$R += $(true)", "$R+= $(true)"):
        words = gate._tokens(statement)
        assert gate._append_reads(statement, words) == [
            ("r", gate._UNSET, True, True)], statement
        assert _old(gate._append_reads, statement, words) == [
            ("r", "$(true)", True, True)], statement
    statement = "$R +=$(true)"
    words = gate._tokens(statement)
    assert gate._append_reads(statement, words) == [
        ("r", gate._UNSET, True, True)]


def test_the_memo_key_carries_the_mode():
    """A run with the reading off must not reuse an entry a run with it on
    made (one top-level call walks both)."""
    shape = f"$R=$(true); bash $R -c {_GIT}"

    def both():
        on = gate._has_bypass(shape, depth=1)
        token = gate._SUB_VALUE.set(False)
        try:
            off = gate._has_bypass(shape, depth=1)
        finally:
            gate._SUB_VALUE.reset(token)
        return on, off

    assert gate._memo_scope(both) == (True, False)
