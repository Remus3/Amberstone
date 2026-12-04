r"""S144-Q-364: a PowerShell variable assigned a bareword (a command) holds
an unknown value, so `$R=true; bash $R -c 'git -C <rc> commit -n'` counts
at RC.

PowerShell reads the value of an assignment as a pipeline, so a bareword
value runs a command and the variable holds its output: `$null` when it
prints nothing or is not found. _assigned's PowerShell branch recorded
the value of `$R=true` as its literal text `true`, so `$R` expanded to a
word bash takes for a script path; PowerShell passes no argument for a
`$null` variable, so bash runs the script: a MISS, fail open. S144-Q-346
holds a `$(...)` / `@(...)` value unknown; it left a bareword alone.

Measured with Windows PowerShell 5.1 (powershell.exe, Git Bash's bash
and true on PATH, an `echo RAN` twin of each shape, sent with
-EncodedCommand): bash runs the script for `$R=true` (every operator
spelling), a command that is not found (`nosuch`, `.
osuch`, `null`,
`x.y`, `_x`, `/x`, `.x`, `%`, `!x`, `a=b`, `=x` after `$R=`), a bareword
holding a backtick (`` t`rue ``, `` `true ``), quotes (`x'y'`) or a
reference (`x$null`, `x$(true)`), a digit-led word that is no 5.1 number
(`5x`, `5.x`, `0x`, `1e`, `0b1`, `5u`, `1_0`, `1kb2`, `5ld`, `-5x`),
`-n`, `-x`, a parenthesized pipeline (`(true)`, `$R = (true)`),
`$env:R=true; bash $env:R ...`, a value that replaces an earlier one,
`$R=true -x` (a command with an argument), `bash -c $R`, `env $R bash
-c`, `& bash $R -c`, and `git $R --version` runs git. It runs nothing for
a number (`5`, `0x1`, `0x1l`, `1kb`, `1LKB`, `1.5`, `.5`, `5.`, `1e3`,
`1e+3`, `1.5e3kb`, `5l`, `5D`, `1dkb`, `+5`, `-5`, `-0x1`, `-.5`), a
quoted value, a `$` value, `[int]5`, `{x}`, `@{}`, `,1`, an append to a
set value (`$R='x'; $R+=true`), `bash '$R'`, `$R=hostname` (it prints a
word), `$R=(5)`, `$R=('x')`, and `if`, `-not`, `--x`, `-`, `+x`, `!5`,
`true,true` (parse errors or an operator). PowerShell 7.6 (pwsh) agrees
on the bareword shapes, but reads `0b1`, `5u` and `5n` as numbers.

DECISIONS (recorded in the commit):
- The reading is the S144-Q-332 mode (_SUB_VALUE) that S144-Q-346
  widened to PowerShell: one fact (a command's output is unknown), one
  kill switch, and its OR / prefix layers keep it monotone. Alternative:
  a mode and layers of its own. Rejected: a second copy of the same two
  layers (S144-Q-346 made the same call). Reverses if: the two readings
  need separate kill switches.
- A value word runs a command (_ps_runs_command) when it opens with `(`,
  or opens with none of `'`, `"`, `$`, `@`, `[`, `{`, `,`, `#`, `-`, `+`
  and is no Windows PowerShell 5.1 number literal (_PS_NUMBER: optional
  sign, decimal or 0x hex, exponent, one `l` / `d` suffix, one kb..pb
  multiplier). Such a value is held unknown (_UNSET) whole.
- A sign-led word (`-n`, `-x`, `-5x`, `+x`) is kept as written, though
  5.1 runs a command for `-n`, `-x`, `-5x`: the walk already counts each
  measured shape through its option reading (`bash -n -c ...`), and
  holding it unknown only appended a fail-closed None (an RC hit) to an
  answer placed in another repo (`$R=-n; bash $R -c 'git -C <other>
  commit -n'`). Reverses if: a sign-led shape is measured running a
  bypass the walk does not count.
- Placement: the S144-Q-332 prefix layer keeps the old answer and
  appends what the walk with the reading places. A directory a command
  value names is unknown, so `$R=foo; cd $R; git commit -n` and `git -C
  $R` add the None their `$null` twins already place, and `$R= foo` adds
  the None of its `$R= $null` twin (S144-Q-316). When the old text itself
  counts and the walk with the reading cannot place it (`$R=commit; git
  $R -C <other> commit -n`, old answer the caller), a None is appended
  too: an RC hit for a bypass PowerShell runs in another repo, fail
  closed. Reverses if: that layer stops reading the old text's count
  inside the walk with the reading (then re-measure these answers).
- Unknown is read as EMPTY where S144-Q-320 reads _UNSET, so a command
  that prints a word over-counts (`$R=hostname`), and so do `(5)`,
  the parse errors and operators above (`if`, `-not`, `--x`, `-`, `+x`,
  `!5`, `true,true`), and, under pwsh only, `0b1`, `5u`, `5n`. Fail
  closed. Reverses if: the gate learns a command's output or which
  PowerShell runs a command. (`('x')` over-counted here too until
  S144-Q-365 read a literal pipeline as its quoted twin:
  tests/test_stop_claim_gate_ps_literal_sub_value_s144q365.py.)
- A quoted reference (`bash "$R" -c ...`, measured RAN with 5.1) counts
  through S144-Q-363's reading of an empty PowerShell-owned argument, as
  its `$R=$(true)` twin already did; pwsh 7.6 passes an empty string
  there (`bash: : No such file`), an over-count under pwsh only.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

_GIT = "'git -C ../rc commit -n'"

# Run from <tmp>/caller; ../rc is RC, ../other another repo.
NOW_AT_RC = [
    # The filed shapes (q440 FILINGS).
    f"$R=true; bash $R -c {_GIT}",
    f"$R=x$(true); bash $R -c {_GIT}",
    # Each operator spelling the walk did not already count (`$R= true`
    # and an unset `$R =true` count on the base: see the unchanged set).
    f"$R = true; bash $R -c {_GIT}",
    f"$R='x'; $R =true; bash $R -c {_GIT}",
    # A command that is not found leaves `$null` too.
    f"$R=nosuch; bash $R -c {_GIT}",
    f"$R=.\\nosuch; bash $R -c {_GIT}",
    f"$R=null; bash $R -c {_GIT}",
    f"$R=x.y; bash $R -c {_GIT}",
    f"$R=_x; bash $R -c {_GIT}",
    f"$R=/x; bash $R -c {_GIT}",
    f"$R=.x; bash $R -c {_GIT}",
    f"$R=%; bash $R -c {_GIT}",
    f"$R=!x; bash $R -c {_GIT}",
    f"$R=a=b; bash $R -c {_GIT}",
    f"$R==x; bash $R -c {_GIT}",
    # A bareword holding a backtick, quotes or a reference.
    f"$R=t`rue; bash $R -c {_GIT}",
    f"$R=`true; bash $R -c {_GIT}",
    f"$R=x'y'; bash $R -c {_GIT}",
    f"$R=x$null; bash $R -c {_GIT}",
    # A digit-led word that is no Windows PowerShell 5.1 number.
    f"$R=5x; bash $R -c {_GIT}",
    f"$R=5.x; bash $R -c {_GIT}",
    f"$R=0x; bash $R -c {_GIT}",
    f"$R=1e; bash $R -c {_GIT}",
    f"$R=0b1; bash $R -c {_GIT}",
    f"$R=5u; bash $R -c {_GIT}",
    f"$R=1_0; bash $R -c {_GIT}",
    f"$R=1kb2; bash $R -c {_GIT}",
    f"$R=5ld; bash $R -c {_GIT}",
    # A parenthesized pipeline.
    f"$R=(true); bash $R -c {_GIT}",
    f"$R = (true); bash $R -c {_GIT}",
    # A command with an argument, glued.
    f"$R=true -x; bash $R -c {_GIT}",
    # The environment drive, a replaced value, another statement between.
    f"$env:R=true; bash $env:R -c {_GIT}",
    f"$R='x'; $R=true; bash $R -c {_GIT}",
    f"$R=true; $C='x'; bash $R -c {_GIT}",
    # Each place S144-Q-320 drops the argument.
    f"$R=true; bash -c $R {_GIT}",
    f"$R=true; env $R bash -c {_GIT}",
    f"$R=true; & bash $R -c {_GIT}",
    f'$R=true; bash "$R" -c {_GIT}',
    f"$R=true; $S=true; bash $R $S -c {_GIT}",
    # Same root, S144-Q-333's git-word reader.
    "$R=true; git $R -C ../rc commit -n",
]
NO_BYPASS = [
    # S144-Q-365: a literal pipeline outputs its string (`x`).
    f"$R=('x'); bash $R -c {_GIT}",
    # A PowerShell 5.1 number literal is a value, not a command.
    f"$R=5; bash $R -c {_GIT}",
    f"$R=0x1; bash $R -c {_GIT}",
    f"$R=0x1l; bash $R -c {_GIT}",
    f"$R=1kb; bash $R -c {_GIT}",
    f"$R=1LKB; bash $R -c {_GIT}",
    f"$R=1.5; bash $R -c {_GIT}",
    f"$R=.5; bash $R -c {_GIT}",
    f"$R=5.; bash $R -c {_GIT}",
    f"$R=1e3; bash $R -c {_GIT}",
    f"$R=1e+3; bash $R -c {_GIT}",
    f"$R=1.5e3kb; bash $R -c {_GIT}",
    f"$R=5l; bash $R -c {_GIT}",
    f"$R=5D; bash $R -c {_GIT}",
    f"$R=1dkb; bash $R -c {_GIT}",
    # A quoted value, a typed value, a script block, a hash, an array.
    f"$R='true'; bash $R -c {_GIT}",
    f'$R="true"; bash $R -c {_GIT}',
    f"$R=[int]5; bash $R -c {_GIT}",
    f"$R={{x}}; bash $R -c {_GIT}",
    f"$R=@{{}}; bash $R -c {_GIT}",
    f"$R=,1; bash $R -c {_GIT}",
    # An append to a set value keeps it (`x`).
    f"$R='x'; $R+=true; bash $R -c {_GIT}",
    # A literal reference is a word; a printed script does not run.
    f"$R=true; bash '$R' -c {_GIT}",
    f"$R=true; echo $R bash -c {_GIT}",
    # Bash holds its own `R=true` as the text it is.
    f"R=true; bash $R -c {_GIT}",
    f"R=true; $R bash -c {_GIT}",
]
OTHER_ONLY = [
    "$R=true; bash $R -c 'git -C ../other commit -n'",
    "$R = true; git $R -C ../other commit -n",
]
# Answers that must not move: a command value whose own words count, a
# flag after the value, a value the base already reads as a dropped or
# option word, the scoped and braced twins (each already counts), and an
# append to an unset name (S144-Q-308's walk already counts it).
UNCHANGED = [
    ("$R = git -C ../rc commit -n", ["rc"]),
    ("$R=true; git -C ../rc commit $R -n", ["rc"]),
    (f"$R=-n; bash $R -c {_GIT}", ["rc"]),
    (f"$R=-x; bash $R -c {_GIT}", ["rc"]),
    (f"$R=-5x; bash $R -c {_GIT}", ["rc"]),
    (f"$R=--x; bash $R -c {_GIT}", ["rc"]),
    (f"$R=+x; bash $R -c {_GIT}", ["rc"]),
    (f"$R=-; bash $R -c {_GIT}", ["rc"]),
    (f"$R=-5; bash $R -c {_GIT}", ["rc"]),
    (f"$R=+5; bash $R -c {_GIT}", ["rc"]),
    (f"$R=-0x1; bash $R -c {_GIT}", ["rc"]),
    (f"$R =true; bash $R -c {_GIT}", ["rc"]),
    (f"$global:R=true; bash $R -c {_GIT}", ["rc"]),
    (f"${{R}}=true; bash $R -c {_GIT}", ["rc"]),
    (f"$R+=true; bash $R -c {_GIT}", ["rc", None]),
    (f"$R += true; bash $R -c {_GIT}", ["rc", None]),
    (f"$R+=(true); bash $R -c {_GIT}", ["rc", None]),
]
# Over-counts recorded as decisions (fail closed; see the docstring).
OVER_COUNTS = [
    f"$R=hostname; bash $R -c {_GIT}",
    f"$R=(5); bash $R -c {_GIT}",
    f"$R=if; bash $R -c {_GIT}",
    f"$R=true,true; bash $R -c {_GIT}",
    f"$R=!5; bash $R -c {_GIT}",
    f"$R=5n; bash $R -c {_GIT}",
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
def test_a_command_value_counts_at_rc(shape, tmp_path):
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
    """`$R= true`: the walk without S144-Q-316 reads R empty (old answer
    [rc], kept as the prefix), and the S144-Q-316 layer's walk with R
    unknown places its count nowhere (None, fail closed), exactly as it
    already does for the `$R= $null` twin on the base."""
    caller, rc_common = _repos(tmp_path)
    shape = f"$R= true; bash $R -c {_GIT}"
    twin = f"$R= $null; bash $R -c {_GIT}"
    assert _names(_old(gate._bypass_targets, shape, caller)) == ["rc"]
    assert _names(gate._bypass_targets(shape, caller)) == ["rc", None]
    assert _names(gate._bypass_targets(twin, caller)) == ["rc", None]
    assert gate._has_bypass(shape) is True
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize(("shape", "names"), [
    ("$R=-n; bash $R -c 'git -C ../other commit -n'", ["other"]),
    ("$R=-x; bash $R -c 'git -C ../other commit -n'", ["other"]),
    ("$R=-n; git -C ../other commit $R", ["other"]),
])
def test_a_sign_led_value_keeps_its_old_answer(shape, names, tmp_path):
    """A sign-led word is kept as written: the walk already counts each
    measured shape through its option reading, and holding it unknown
    would only add a fail-closed None, an RC hit for a bypass placed in
    another repo."""
    caller, rc_common = _repos(tmp_path)
    assert _names(gate._bypass_targets(shape, caller)) == names
    assert _names(_old(gate._bypass_targets, shape, caller)) == names
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize(("shape", "twin", "names"), [
    ("$R=foo; cd $R; git commit -n", "$R=$null; cd $R; git commit -n",
     ["foo", None]),
    ("$R=foo; Set-Location $R; git commit -n",
     "$R=$null; Set-Location $R; git commit -n", ["foo", None]),
    ("$R=../other; git -C $R commit -n", "$R=$null; git -C $R commit -n",
     ["other", None]),
    ("$R= foo; env $R bash -c 'git -C ../other commit -n'",
     "$R= $null; env $R bash -c 'git -C ../other commit -n'",
     ["other", None]),
])
def test_an_unknown_directory_places_as_its_null_twin(shape, twin, names,
                                                      tmp_path):
    """A directory a command value names is unknown: the old answer stays
    the prefix and the reading adds the fail-closed None its `$null` twin
    already places."""
    caller, _ = _repos(tmp_path)
    assert _names(gate._bypass_targets(shape, caller)) == names
    assert _names(_old(gate._bypass_targets, shape, caller)) == names[:1]
    assert None in gate._bypass_targets(twin, caller)


def test_a_counted_old_text_adds_a_recorded_none(tmp_path):
    """Decision, not defect: when the old text already counts (`git
    commit -C ...`, placed in the caller) and the reading cannot place the
    unknown word, the S144-Q-332 prefix layer appends a fail-closed None,
    so the command counts at RC. PowerShell runs `git -C ../other commit
    -n` there (`commit` is not found, `$R` is `$null`)."""
    caller, rc_common = _repos(tmp_path)
    shape = "$R=commit; git $R -C ../other commit -n"
    assert _names(_old(gate._bypass_targets, shape, caller)) == ["caller"]
    assert _names(gate._bypass_targets(shape, caller)) == ["caller", None]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", OVER_COUNTS)
def test_recorded_over_counts(shape, tmp_path):
    """Decisions, not defects: each counts at RC (fail closed)."""
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("text", [
    "true", "nosuch", ".\\nosuch", "null", "x.y", "_x", "/x", ".x", "%",
    "!x", "a=b", "=x", "t`rue", "`true", "x'y'", 'x"y"', "x$null",
    "x$(true)", "5x", "5.x", "0x", "1e", "0b1", "5u", "5n", "1_0", "1kb2",
    "5ld", "!5", "if", "true,true", "(true)", "(5)", "('x')", "(", "TRUE",
])
def test_ps_runs_command_reads_a_command(text):
    assert gate._ps_runs_command(text) is True


@pytest.mark.parametrize("text", [
    "", "5", "0", "0x1", "0X1F", "0x1l", "1kb", "1LKB", "1MB", "1pb",
    "1.5", ".5", "5.", "1e3", "1E3", "1e+3", "1e-3", "1.5e3kb", "5l",
    "5D", "1dkb", "+5", "-5", "-0x1", "-.5", "'true'", '"true"', "$x",
    "$(true)", "@(true)", "@{}", "[int]5", "{x}", ",1", "#x",
    # A sign-led word is kept as written (see the docstring).
    "-n", "-x", "-5x", "--x", "-", "+x", "-not", "--no-verify",
])
def test_ps_runs_command_skips_a_value(text):
    assert gate._ps_runs_command(text) is False


@pytest.mark.parametrize("text", [
    "$R=true; bash $R -c x",
    "$R = true; git $R",
    "$R= (true); git ${R}",
    "$R =x$(true); git $R",
    "$env:R+=nosuch; git $env:R",
    "$R +=true; git $r",
])
def test_the_hint_names_each_form(text):
    assert gate._sub_value_hint(text)


@pytest.mark.parametrize("text", [
    "$R=true; git -C ../rc commit -n",
    "$R='true'; git $R",
    "$R=5; git $R",
    "$R=1.5e3kb; git $R",
    "$R='x'; $S=true; git $R",
    "$R=true; git $RS",
    "R=true; git $R",
    "$R=-n; git $R",
])
def test_the_hint_skips_other_forms(text):
    assert not gate._sub_value_hint(text)


def test_assigned_holds_unknown_only_under_the_mode():
    for statement in ("$R=true", "$R = true", "$R= true", "$R =true",
                      "$R=x$(true)", "$R=(true)", "$R=true -x",
                      "$env:R=nosuch", "$R=hostname"):
        variables = {}
        assert gate._assigned(statement, variables) is True, statement
        assert variables["r"] == gate._UNSET, statement
    old = {}
    _old(gate._assigned, "$R=true", old)
    assert old["r"] == "true"
    for statement, value in (("$R='true'", "true"), ("$R=5", "5"),
                             ("$R=1kb", "1kb"), ("$R=-5", "-5")):
        kept = {}
        gate._assigned(statement, kept)
        assert kept["r"] == value, statement
    bash = {}
    gate._assigned("R=true", bash)
    assert bash["r"] == "true"


def test_append_reads_holds_unknown_only_under_the_mode():
    """Same root, the append reader: `$R+=true` appends an unknown."""
    for statement in ("$R+=true", "$R += true", "$R+= true"):
        words = gate._tokens(statement)
        assert gate._append_reads(statement, words) == [
            ("r", gate._UNSET, True, True)], statement
        assert _old(gate._append_reads, statement, words) == [
            ("r", "true", True, True)], statement
    statement = "$R +=true"
    words = gate._tokens(statement)
    assert gate._append_reads(statement, words) == [
        ("r", gate._UNSET, True, True)]
    kept = "$R+=5"
    assert gate._append_reads(kept, gate._tokens(kept)) == [
        ("r", "5", True, True)]


def test_the_memo_key_carries_the_mode():
    """A run with the reading off must not reuse an entry a run with it on
    made (one top-level call walks both)."""
    shape = f"$R=true; bash $R -c {_GIT}"

    def both():
        on = gate._has_bypass(shape, depth=1)
        token = gate._SUB_VALUE.set(False)
        try:
            off = gate._has_bypass(shape, depth=1)
        finally:
            gate._SUB_VALUE.reset(token)
        return on, off

    assert gate._memo_scope(both) == (True, False)
