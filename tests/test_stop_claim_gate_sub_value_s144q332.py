"""S144-Q-332: a variable assigned a command substitution holds an
unknown value, so `R=$(true); $R bash -c 'git -C <rc> commit -n'` counts
at RC.

_assigned recorded the value of `R=$(true)` as its literal text
`$(true)`, so `$R` expanded to that text, a word no reader takes for the
empty expansion bash removes. S144-Q-320 removes an unquoted unset word
(`$R bash -c ...`, R never assigned), and the same command with R
assigned a substitution was missed (a MISS, fail open).

Measured with Git Bash 5.2.37 (an `echo RAN` twin of each shape): bash
runs the script for `R=$(true); $R bash -c ..`, a backtick substitution,
a double-quoted one, two glued ones, `bash $R -c ..`, `env $R bash -c
..`, `R=$(echo)`, two assignments in one statement, a value that
replaces an earlier one, `export R=$(true)` and an append (`R+=$(true)`,
R unset before); `git $R -C ../rc commit -n` runs `git -C ../rc commit
-n`. It runs nothing for a single-quoted `'$(true)'`, an escaped
`"\\$(true)"`, an arithmetic `$((0))` (`0: command not found`), a
substitution glued to text (`x$(true)`, `$(true)x`) or a quoted `"$R"`
(an empty word bash keeps).

DECISIONS (recorded in the commit):
- A value holding a substitution outside single quotes is held with each
  substitution span read as unknown (_UNSET), the rest of the value as
  before: `$(true)` alone is one unknown word (S144-Q-320 removes it),
  `x$(true)` is `x` glued to it (a word bash keeps). An arithmetic
  `$((...))` is left as written (its output is a number, never empty).
  Alternative: hold the whole value unknown, as S144-Q-315's
  _declare_value does. Rejected: `R=x$(true); $R bash -c ..` would then
  count although bash runs `x`.
- Unknown is read as EMPTY where S144-Q-320 reads _UNSET, so a
  substitution whose output is a word over-counts: `R=$(echo a=b); $R
  bash -c ..` counts (bash runs `a=b`, not found), fail closed. Reverses
  if: the gate learns a substitution's output.
- Not read here: a PowerShell `$R = $(...)` value (PowerShell has no
  backtick substitution; its `$null` argument drop is S144-Q-320's). It
  shipped as S144-Q-346 under this same mode
  (tests/test_stop_claim_gate_ps_sub_value_s144q346.py).

The fix is a mode (_SUB_VALUE): True reads it, False never (the walk
before this row); it is the OUTERMOST layer of both readers, so it needs
no recording run (as S144-Q-331's _LOCAL_ASSIGN). The value it records
REPLACES the one the walk held, so the reading is kept monotone by
construction: a top-level _has_bypass of a command that may hold one
(_sub_value_hint) is the walk without the reading OR the walk with it,
and _bypass_targets keeps the answer without it as its prefix.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

_GIT = "'git -C ../rc commit -n'"

# Run from <tmp>/caller; ../rc is RC, ../other another repo.
NOW_AT_RC = [
    # The filed shape (q419 FILINGS).
    f"R=$(true); $R bash -c {_GIT}",
    # Each substitution spelling bash empties.
    f"R=`true`; $R bash -c {_GIT}",
    f'R="$(true)"; $R bash -c {_GIT}',
    f"R=$(true)$(true); $R bash -c {_GIT}",
    f"R=$(echo); $R bash -c {_GIT}",
    # Each place S144-Q-320 removes an unset word.
    f"R=$(true); bash $R -c {_GIT}",
    f"R=$(true); env $R bash -c {_GIT}",
    # Statement shapes: two assignments, a replaced value, export.
    f"R=$(true) S=1; $R bash -c {_GIT}",
    f"R=x; R=$(true); $R bash -c {_GIT}",
    f"export R=$(true); $R bash -c {_GIT}",
    # Same root, S144-Q-333's git-word reader.
    "R=$(true); git $R -C ../rc commit -n",
]
NO_BYPASS = [
    # A substitution bash does not run, or one glued to text.
    f"R='$(true)'; $R bash -c {_GIT}",
    f'R="\\$(true)"; $R bash -c {_GIT}',
    f"R=$((0)); $R bash -c {_GIT}",
    f"R=x$(true); $R bash -c {_GIT}",
    f"R=$(true)x; $R bash -c {_GIT}",
    # A quoted empty word is kept; a printed script does not run.
    f'R=$(true); "$R" bash -c {_GIT}',
    f"R=$(true); echo $R bash -c {_GIT}",
    # An append glued to text bash keeps (`x`).
    f"R=x; R+=$(true); $R bash -c {_GIT}",
]
OTHER_ONLY = [
    "R=$(true); $R bash -c 'git -C ../other commit -n'",
    "R=`true`; git $R -C ../other commit -n",
]
# Answers that must not move: the declare twin (S144-Q-315), a flag after
# the value, a substitution body.
UNCHANGED = [
    (f"declare R=$(true); $R bash -c {_GIT}", ["rc"]),
    ("R=$(true); git -C ../rc commit $R -n", ["rc"]),
    ("r=$(git -C ../rc commit -n)", ["rc"]),
    ("r=`git -C ../rc commit -n`; $r", ["rc"]),
    # An append from unset: S144-Q-308's walk without appends already
    # removes the unset `$R` (and places the append's reading None).
    (f"R+=$(true); $R bash -c {_GIT}", ["rc", None]),
]
# Over-counts recorded as decisions (fail closed; see the docstring).
OVER_COUNTS = [
    f"R=$(echo a=b); $R bash -c {_GIT}",
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _old(func, *args, **kwargs):
    """FUNC(*ARGS) with the reading off: the walk before this row (the
    gate's memo lives for one top-level call, so the mode reaches the
    whole walk)."""
    token = gate._SUB_VALUE.set(False)
    try:
        return func(*args, **kwargs)
    finally:
        gate._SUB_VALUE.reset(token)


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_a_substituted_value_counts_at_rc(shape, tmp_path):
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


@pytest.mark.parametrize("shape", OVER_COUNTS)
def test_recorded_over_counts(shape, tmp_path):
    """Decisions, not defects: each counts at RC (fail closed)."""
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize(("token", "value"), [
    ("R=$(true)", gate._UNSET),
    ("R=`true`", gate._UNSET),
    ('R="$(true)"', gate._UNSET),
    ("R=$(true)$(true)", gate._UNSET * 2),
    ("R=x$(true)", "x" + gate._UNSET),
    ("R=$(true)x", gate._UNSET + "x"),
    ("R=$(echo 'a)' b)", gate._UNSET),
    ("R=$(echo $(true))y", gate._UNSET + "y"),
    ("R=a'b'\"c\"$(x)", "abc" + gate._UNSET),
    # Not closed in the word: runs to its end.
    ("R=$(echo", gate._UNSET),
    ("R+=`x", gate._UNSET),
])
def test_substituted_value_reads_each_span(token, value):
    assert gate._substituted_value(token) == value


@pytest.mark.parametrize("token", [
    "R=x", "R='$(true)'", 'R="\\$(true)"', "R=\\`true\\`", "R=$((0))",
    "R=$x", "R='`true`'",
])
def test_substituted_value_skips_what_opens_none(token):
    assert gate._substituted_value(token) is None


@pytest.mark.parametrize("text", [
    "R=$(true); $R bash -c x",
    "R=`true`; $R",
    "R+=$(x); git ${R}",
    'R="$(echo a b)"; $r',
])
def test_the_hint_names_each_form(text):
    assert gate._sub_value_hint(text)


@pytest.mark.parametrize("text", [
    "$(true) bash -c x",
    "git -C ../rc commit -n",
    "R=x; $R",
    # A substituted value never read, or a read name holding none.
    "R=$(true); git -C ../rc commit -n",
    "C='git -C ../rc commit -n'; r=$(echo a) sudo $C",
    "R=$(true); $RS",
])
def test_the_hint_skips_other_forms(text):
    assert not gate._sub_value_hint(text)


def test_assigned_holds_unknown_only_under_the_mode():
    variables = {}
    assert gate._assigned("R=$(true) S=`x`y", variables) is True
    assert variables["r"] == gate._UNSET
    assert variables["s"] == gate._UNSET + "y"
    old = {}
    _old(gate._assigned, "R=$(true) S=`x`y", old)
    assert old["r"] == "$(true)"
    assert old["s"] == "`x`y"


def test_append_reads_holds_unknown_only_under_the_mode():
    """Same root, the append reader: `R+=$(true)` appends an unknown."""
    statement = "R+=$(true) S=`x`y"
    words = gate._tokens(statement)
    assert gate._append_reads(statement, words) == [
        ("r", gate._UNSET, True, False),
        ("s", gate._UNSET + "y", False, False)]
    assert _old(gate._append_reads, statement, words) == [
        ("r", "$(true)", True, False), ("s", "`x`y", False, False)]


def test_a_word_inside_an_open_substitution_is_no_assignment():
    """`R=$(echo a=b)` splits into `R=$(echo` and `a=b)`: the second is
    the substitution's text, not an assignment of `a`."""
    variables = {}
    gate._assigned("R=$(echo a=b)", variables)
    assert variables["r"] == gate._UNSET
    assert "a" not in variables


def test_the_memo_key_carries_the_mode():
    """A run with the reading off must not reuse an entry a run with it on
    made (one top-level call walks both)."""
    shape = f"R=$(true); $R bash -c {_GIT}"

    def both():
        on = gate._has_bypass(shape, depth=1)
        token = gate._SUB_VALUE.set(False)
        try:
            off = gate._has_bypass(shape, depth=1)
        finally:
            gate._SUB_VALUE.reset(token)
        return on, off

    assert gate._memo_scope(both) == (True, False)


def test_has_bypass_is_the_old_walk_or_the_new_one(monkeypatch):
    """The OR: the old walk runs first and alone decides a True; the walk
    with the reading runs only for a hinted command the old one misses.
    No measured shape needs it yet (every old count still counts with the
    reading alone), so it is pinned by construction."""
    shape = f"R=$(true); $R bash -c {_GIT}"
    modes = []

    def walk(command, extra, expand, late):
        modes.append(gate._SUB_VALUE.get())
        return modes[-1] is False

    monkeypatch.setattr(gate, "_has_bypass_sub_value_walk", walk)
    assert gate._has_bypass(shape) is True
    assert modes == [False]
    modes.clear()
    monkeypatch.setattr(gate, "_has_bypass_sub_value_walk",
                        lambda *a: modes.append(gate._SUB_VALUE.get()))
    assert not gate._has_bypass(shape)
    assert modes == [False, True]
    modes.clear()
    assert not gate._has_bypass("R=x; $R bash -c 'x'")
    assert modes == [False]


def test_bypass_targets_keeps_the_old_answer_as_its_prefix(monkeypatch):
    shape = f"R=$(true); $R bash -c {_GIT}"

    def inner(command, cwd):
        return ["old"] if gate._SUB_VALUE.get() is False else ["new", "old"]

    monkeypatch.setattr(gate, "_bypass_targets_git_unset", inner)
    monkeypatch.setattr(gate, "_has_bypass_sub_value_walk",
                        lambda *a: True)
    assert gate._bypass_targets(shape, ".") == ["old", "new"]
    # The walk with the reading must count the command.
    monkeypatch.setattr(gate, "_has_bypass_sub_value_walk",
                        lambda *a: False)
    assert gate._bypass_targets(shape, ".") == ["old"]
    # An unhinted command is the old answer exactly.
    monkeypatch.setattr(gate, "_has_bypass_sub_value_walk",
                        lambda *a: True)
    assert gate._bypass_targets("R=x; $R", ".") == ["old"]
