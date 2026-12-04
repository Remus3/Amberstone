"""S144-Q-365: a PowerShell variable assigned a subexpression whose only
output is one quoted string holds that string, so `$F=$('-n'); git -C
<rc> commit $F` counts at RC.

S144-Q-346 holds a `$(...)` / `@(...)` value unknown (_UNSET) and
S144-Q-364 holds a `(...)` value unknown (it runs a pipeline); unknown is
read as EMPTY, so `$F=$('-n')` held no `-n`: a MISS, fail open. The same
reading over-counted the twin `$R=$('x'); bash $R -c '...'` (PowerShell
passes `x`, bash takes it for a script path and runs nothing).

Measured with Windows PowerShell 5.1 (powershell.exe, Git Bash's bash on
PATH, sent with -EncodedCommand, the argv printed by `bash -c 'for a; do
printf "[%s]" "$a"; done' _ $F`): `$F=$('-n')`, `@('-n')`, `('-n')`,
`$("-n")`, `$( '-n' )`, `@( '-n' )`, `( '-n' )`, `"$('-n')"`, `$('-n' )`
and `$(('-n'))` all pass `-n`; `$('x')`, `@('x')`, `('x')` pass `x`;
`$('')`, `@('')`, `('')` pass nothing; and every `$('LIT')` / `@('LIT')`
/ `('LIT')` passes exactly what its quoted twin `'LIT'` passes (`'a b'`,
`''`, `'$x'`, `'it''s'` measured side by side). `$('-n')x`, `x$('-n')`,
`$('-n')$('x')`, `$(-n)` are parse errors (nothing runs); `$('a','-n')`,
`$('-n'; 'x')` pass two words; `$("-$x")` expands.

DECISIONS (recorded in the commit):
- The reading lives in _ps_sub_value under the S144-Q-332 mode
  (_SUB_VALUE): one kill switch, and its OR / prefix layers keep the
  walk without it. Alternative: a mode of its own. Rejected: S144-Q-346
  and S144-Q-364 made the same call for the same value words. Reverses
  if: the readings need separate kill switches.
- A value whose WHOLE raw text (from the value word to the end of the
  statement, so `$F = $( '-n' )` is read too) is one `$(...)`, `@(...)`
  or `(...)` (or a double-quoted `"$(...)"`) whose body is one quoted
  string holding no `$`, backtick or other quote character
  (_ps_literal_value) is read as that string, as its quoted twin is.
  Anything else is read as before (unknown): a list, two statements, a
  nested pipeline, a glued word, an expandable or escaped string.
  Reverses if: a measured `$('LIT')` passes something its `'LIT'` twin
  does not.
- The over-counts this reading removes (`$R=$('x')`, `@('x')`, `('x')`
  before `bash $R -c ...`; the last one recorded as a decision by
  S144-Q-364) now read as their `$R='x'` twin: no bypass, as measured.
  The answer with the reading off is unchanged and still OR'd in.
- A literal directory keeps the old answer as its prefix: `$D=$('../rc');
  git -C $D commit -n` stays [None] (the walk without the reading
  places it nowhere; the S144-Q-332 layer returns a base holding None as
  it is). Fail closed. Reverses if: that layer reads past a None base.
- Not read here: a literal glued inside a double-quoted string
  (`"a$('-n')"`), a list (`$('a','-n')`), `$('-n';)` (a statement break
  inside the subexpression), and an escaped or expandable body
  (`$("`-n")`, `$("-$x")`): each stays unknown, as before.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

_GIT = "'git -C ../rc commit -n'"

# Run from <tmp>/caller; ../rc is RC, ../other another repo.
NOW_AT_RC = [
    # The filed shapes (q440 FILINGS).
    "$F=$('-n'); git -C ../rc commit $F",
    "$F=@('-n'); git -C ../rc commit $F",
    # The parenthesized pipeline (S144-Q-364 held it unknown).
    "$F=('-n'); git -C ../rc commit $F",
    # A double-quoted body, a double-quoted value, the long option.
    '$F=$("-n"); git -C ../rc commit $F',
    "$F=\"$('-n')\"; git -C ../rc commit $F",
    "$F=$('--no-verify'); git -C ../rc commit $F",
    # Blanks inside the parentheses (more than one _TOKEN word).
    "$F=$( '-n' ); git -C ../rc commit $F",
    "$F=@( '-n' ); git -C ../rc commit $F",
    "$F=( '-n' ); git -C ../rc commit $F",
    "$F=$('-n' ); git -C ../rc commit $F",
    # Each operator spelling.
    "$F = $('-n'); git -C ../rc commit $F",
    "$F = $( '-n' ); git -C ../rc commit $F",
    "$F= $('-n'); git -C ../rc commit $F",
    "$F =$('-n'); git -C ../rc commit $F",
    "$F+=$('-n'); git -C ../rc commit $F",
    "$F += @('-n'); git -C ../rc commit $F",
    # The environment drive; a value that replaces an earlier one.
    "$env:F=$('-n'); git -C ../rc commit $env:F",
    "$F='x'; $F=$('-n'); git -C ../rc commit $F",
    "$F=$('-n'); $C='x'; git -C ../rc commit $F",
    # Same root: a literal command word.
    "$C=$('git'); & $C -C ../rc commit -n",
    "$C=('git'); & $C -C ../rc commit -n",
]
OTHER_ONLY = [
    "$F=$('-n'); git -C ../other commit $F",
    "$F=('-n'); git -C ../other commit $F",
]
# A literal PowerShell passes as written: no bypass (the first three
# counted before this row: an over-count, read as unknown = empty).
NO_BYPASS = [
    f"$R=$('x'); bash $R -c {_GIT}",
    f"$R=@('x'); bash $R -c {_GIT}",
    f"$R=('x'); bash $R -c {_GIT}",
    f"$R='x'; bash $R -c {_GIT}",
    "$F=$('-x'); git -C ../rc commit $F",
    "$F=$('-n'); git -C ../rc status $F",
]
# Each literal form reads as its quoted twin `'LIT'` (PowerShell passes
# the same words, measured): (value, LIT) over every TWIN_TAIL.
TWINS = [
    ("$('-n')", "'-n'"), ("@('-n')", "'-n'"), ("('-n')", "'-n'"),
    ('$("-n")', "'-n'"), ("\"$('-n')\"", "'-n'"), ("$( '-n' )", "'-n'"),
    ("$('x')", "'x'"), ("('x')", "'x'"), ("$('')", "''"), ("@('')", "''"),
    ("$('../rc')", "'../rc'"), ("$('../other')", "'../other'"),
    ("$('git')", "'git'"), ("$('commit')", "'commit'"),
]
TWIN_TAILS = [
    "git -C ../rc commit $F",
    "git -C ../other commit $F",
    "echo git -C ../rc commit $F",
    f"bash $F -c {_GIT}",
    "& $F -C ../rc commit -n",
    "git $F -C ../rc commit -n",
]
# Answers that must not move: (shape, answer, answer with the reading
# off). An empty literal reads as its `''` twin, which counts (S144-Q-320
# drops the empty argument); a literal directory keeps the old None.
UNCHANGED = [
    (f"$R=$(''); bash $R -c {_GIT}", ["rc"], []),
    (f"$R=@(''); bash $R -c {_GIT}", ["rc"], []),
    (f"$R=(''); bash $R -c {_GIT}", ["rc"], []),
    (f"$R=''; bash $R -c {_GIT}", ["rc"], ["rc"]),
    (f"$R=$(true); bash $R -c {_GIT}", ["rc"], []),
    (f"$R=$('-n'); bash $R -c {_GIT}", ["rc"], []),
    ("$F='-n'; git -C ../rc commit $F", ["rc"], ["rc"]),
    ("$D=$('../rc'); git -C $D commit -n", [None], [None]),
    ("$D=$('../other'); git -C $D commit -n", [None], [None]),
]
# Shapes this row leaves unknown (see the docstring): each still reads
# as before, with the reading on and off.
NOT_READ = [
    "$F=\"a$('-n')\"; git -C ../rc commit $F",
    "$F=$('a','-n'); git -C ../rc commit $F",
    '$F=$("`-n"); git -C ../rc commit $F',
    "$F=$(('-n')); git -C ../rc commit $F",
    "$F=$(,'-n'); git -C ../rc commit $F",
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
def test_a_literal_value_counts_at_rc(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["rc"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_each_new_count_was_a_miss_without_the_reading(shape, tmp_path):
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


@pytest.mark.parametrize("shape", OTHER_ONLY)
def test_placed_only_in_the_other_repo(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["other"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", NO_BYPASS)
def test_no_bypass(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is False
    assert gate._bypass_targets(shape, caller) == []
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize("tail", TWIN_TAILS)
@pytest.mark.parametrize(("value", "twin"), TWINS)
def test_reads_as_its_quoted_twin(value, twin, tail, tmp_path):
    """Same count, same RC verdict as `$F='LIT'` (a directory value
    keeps the old None as its prefix, so only the verdict is compared
    there: see test_unchanged_answers)."""
    caller, rc_common = _repos(tmp_path)
    shape = f"$F={value}; {tail}"
    quoted = f"$F={twin}; {tail}"
    assert gate._has_bypass(shape) is gate._has_bypass(quoted)
    assert gate._bypass_hits_rc(shape, caller, rc_common) is (
        gate._bypass_hits_rc(quoted, caller, rc_common)
        or None in gate._bypass_targets(shape, caller))


@pytest.mark.parametrize(("shape", "names", "old"), UNCHANGED)
def test_unchanged_answers(shape, names, old, tmp_path):
    caller, _ = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == names
    assert _names(_old(gate._bypass_targets, shape, caller)) == old


@pytest.mark.parametrize("shape", NOT_READ)
def test_a_shape_left_unknown_reads_as_before(shape, tmp_path):
    """Each reads as unknown (empty), so `-n` is not held: no count."""
    caller, _ = _repos(tmp_path)
    assert gate._has_bypass(shape) is False
    assert _old(gate._has_bypass, shape) is False
    assert gate._bypass_targets(shape, caller) == []


@pytest.mark.parametrize(("text", "literal"), [
    ("$('-n')", "-n"),
    ("@('-n')", "-n"),
    ("('-n')", "-n"),
    ('$("-n")', "-n"),
    ("\"$('-n')\"", "-n"),
    ("$( '-n' )", "-n"),
    ("@( '-n' )", "-n"),
    ("( '-n' )", "-n"),
    ("$('-n' )", "-n"),
    ("$('')", ""),
    ("@('')", ""),
    ("('')", ""),
    ("$('x')", "x"),
    ("$('a b')", "a b"),
    ("$('../rc')", "../rc"),
])
def test_ps_literal_value_reads_one_quoted_string(text, literal):
    assert gate._ps_literal_value(text) == literal


@pytest.mark.parametrize("text", [
    "", "'-n'", '"-n"', "-n", "$(-n)", "$(true)", "@(true)", "(true)",
    "$('-n')x", "x$('-n')", "$('-n')$('x')", "\"a$('-n')\"",
    "$('a','-n')", "@('a','-n')", "$('-n'; 'x')", "$('-n';)",
    "$(('-n'))", "$(,'-n')", "$('-n'|)", "$('-n'", "('-n'))",
    "$('$x')", '$("-$x")', '$("`-n")', "$('it''s')", "$('a\"b')",
    "\"@('-n')\"", "\"('-n')\"", "$('-n') ", "$(5)", "@()", "$()",
    "$('-n')+'x'", "$('-n'x", "('-n'1", "@('-n'')", "$('-n')')",
])
def test_ps_literal_value_skips_anything_else(text):
    assert gate._ps_literal_value(text) is None


def test_the_reading_is_off_with_the_mode():
    """_SUB_VALUE False reads none of this row (the walk before
    S144-Q-332): the filed shape stays a miss there."""
    shape = "$F=$('-n'); git -C ../rc commit $F"
    assert _old(gate._has_bypass, shape) is False
    assert gate._has_bypass(shape) is True


@pytest.mark.parametrize(("statement", "token", "literal"), [
    # The walk's _bare statement: its closing `)` stripped, put back.
    ("$F=$('-n'", "$('-n'", "-n"),
    ("$F=('-n'", "('-n'", "-n"),
    ("$F=$('-n')", "$('-n')", "-n"),
    ("$F = $( '-n'", "$(", "-n"),
    # An empty glued value is S144-Q-316's; a list stays unknown.
    ("$F= $('-n')", "", None),
    ("$F=$('a','-n'", "$('a','-n'", None),
    ("$F=$(('-n'", "$(('-n'", None),
])
def test_ps_literal_rest(statement, token, literal):
    first = statement.split()[0] if token != "$(" else "$("
    end = statement.index(first) + len(first)
    assert gate._ps_literal_rest(statement, end, token) == literal


def test_a_value_with_no_close_is_read_closed(tmp_path):
    """Decision, not defect: `$F=$('-n'` with no `)` in the source is a
    PowerShell parse error (nothing runs), but the walk cannot tell it
    from a _bare statement whose `)` it stripped, so it counts: an
    over-count, fail closed."""
    caller, rc_common = _repos(tmp_path)
    shape = "$F=$('-n'; git -C ../rc commit $F"
    assert gate._has_bypass(shape) is True
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True
