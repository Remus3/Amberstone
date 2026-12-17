r"""S144-Q-367: a PowerShell subexpression whose body is one plain
variable reference is read as that reference, so `$G='gi'; & "$($G)t"
-C <rc> commit -n` counts at RC.

The walk held a `$( ... )` inside a word unknown (S144-Q-346's reading),
so a git word or a bypass flag formed through `$($G)` was never seen: a
MISS, fail open. `"${G}t"`, the braced twin, already counted.

Measured with Windows PowerShell 5.1 (powershell.exe, -EncodedCommand,
a `git` stub function printing its arguments): each of these runs `git
-C ../rc commit -n` - `$G='gi'; & "$($G)t" ...`, `$G='git'; & "$($G)"
...`, `"$( $G )t"`, `"$($G )t"`, `"$(${G})t"`, `"$($global:G)t"`,
`"$($G)T"`, `$G='g'; $H='it'; & "$($G)$($H)" ...`, `$F='-n'; git -C
../rc commit "$($F)"` and `... commit $($F)`, `$D='../rc'; git -C
"$($D)" commit -n`; `"$($G;)t"`, `"$(($G))t"` and `"$($G.ToString())t"`
run it too (not read here). Nothing runs for `'$($G)t'` (a literal),
`` "`$($G)t" `` (an escaped `$`), `` "$(`$G)t" `` or `$G=@('g','i');
& "$($G)t"` (`g it`). `& "$($U)git"` with nothing assigned to `$U` runs
git as well (not read here, as its `"${U}git"` twin is not: S144-Q-389).

DECISIONS (recorded in the commit):
- A mode of its own, _PS_SUB_REF, with an OUTERMOST layer (the walk
  without the reading OR the walk with it; the old target list kept as
  the prefix). Alternative: S144-Q-332's _SUB_VALUE. Rejected: that mode
  reads assignment VALUES; this reading rewrites command words too.
  Reverses if: the two readings need one kill switch.
- Only a name a PowerShell statement assigned (_PS_HELD) or a
  PowerShell-only spelling (`$global:G`, `$env:G`) is read. In bash
  `$($G)` RUNS the command `$G` names (`G=gi; "$($G)t"` runs `gi`, not
  git), and a name nothing assigned reads as its `${U}` twin, which the
  walk holds unknown. Reverses if: the gate learns which shell runs a
  command.
- The body is one reference with blanks around it and nothing else. A
  member, an index, a `;`, a nested paren or a second word is read as
  before (unknown). Reverses if: a measured miss needs one of them.
- A literal directory keeps the old answer as its prefix: `$D='../rc';
  git -C "$($D)" commit -n` stays [None] (fail closed).
- Not read: a single-quoted span (PowerShell does not expand it) and a
  backtick-escaped `$(`.
- An assignment value is read too (`$C="$($G)t"; & $C ...`), through
  _assigned: the same reading of the same text.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

_GIT = "'git -C ../rc commit -n'"

# Run from <tmp>/caller; ../rc is RC, ../other another repo. Every shape
# here runs git at ../rc under powershell.exe 5.1 (measured).
NOW_AT_RC = [
    # The filed shape (q442 FILINGS).
    "$G='gi'; & \"$($G)t\" -C ../rc commit -n",
    # The whole git word; blanks around the reference; braced; scoped.
    "$G='git'; & \"$($G)\" -C ../rc commit -n",
    "$G='gi'; & \"$( $G )t\" -C ../rc commit -n",
    "$G='gi'; & \"$($G )t\" -C ../rc commit -n",
    "$G='gi'; & \"$(${G})t\" -C ../rc commit -n",
    "$G='gi'; & \"$($global:G)t\" -C ../rc commit -n",
    # Another case; two subexpressions joined.
    "$G='gi'; & \"$($G)T\" -C ../rc commit -n",
    "$G='g'; $H='it'; & \"$($G)$($H)\" -C ../rc commit -n",
    # The bypass flag, quoted and bare.
    "$F='-n'; git -C ../rc commit \"$($F)\"",
    "$F='-n'; git -C ../rc commit $($F)",
    "$F='--no-verify'; git -C ../rc commit \"$($F)\"",
    # A bare command word.
    "$C='git'; & $($C) -C ../rc commit -n",
    # An assignment value (read through _assigned).
    "$G='gi'; $C=\"$($G)t\"; & $C -C ../rc commit -n",
    "$F='-n'; $E=\"$($F)\"; git -C ../rc commit $E",
    # An empty reference PowerShell 5.1 drops (S144-Q-363's reading).
    f"$R=''; bash \"$($R)\" -c {_GIT}",
]
OTHER_ONLY = [
    "$G='gi'; & \"$($G)t\" -C ../other commit -n",
    "$F='-n'; git -C ../other commit \"$($F)\"",
]
NO_BYPASS = [
    # A literal and an escaped `$(` (measured: nothing runs).
    "$G='gi'; & '$($G)t' -C ../rc commit -n",
    "$G='gi'; & \"`$($G)t\" -C ../rc commit -n",
    # Another word formed; another flag.
    "$G='gi'; & \"$($G)x\" -C ../rc commit -n",
    "$F='-x'; git -C ../rc commit \"$($F)\"",
    "$F='-n'; git -C ../rc status \"$($F)\"",
    # A bash name: bash runs `gi`, not git.
    'G=gi; "$($G)t" -C ../rc commit -n',
]
# Each subexpression form reads as its braced twin (value, form, twin).
FORMS = [
    ("$($V)", "${V}"), ("$( $V )", "${V}"), ("$(${V})", "${V}"),
    ("$($V )", "${V}"), ("$($global:V)", "${global:V}"),
]
VALUES = ["gi", "git", "-n", "../rc", "../other", "x", ""]
TAILS = [
    '& "<R>t" -C ../rc commit -n',
    '& "<R>" -C ../rc commit -n',
    "& <R> -C ../rc commit -n",
    'git -C ../rc commit "<R>"',
    "git -C ../rc commit <R>",
    "git -C ../other commit <R>",
    'git -C "<R>" commit -n',
    "git <R> -C ../rc commit -n",
    f'bash "<R>" -c {_GIT}',
    'echo git -C ../rc commit "<R>"',
    '$C="<R>t"; & $C -C ../rc commit -n',
]
# Answers that must not move: (shape, answer, answer with the reading
# off). A literal directory keeps the old None.
UNCHANGED = [
    ("$D='../rc'; git -C \"$($D)\" commit -n", [None], [None]),
    ("$D='../other'; git -C \"$($D)\" commit -n", [None], [None]),
    ("$G='gi'; & \"${G}t\" -C ../rc commit -n", ["rc"], ["rc"]),
    ("$F='-n'; git -C ../rc commit \"$F\"", ["rc"], ["rc"]),
]
# Shapes this row leaves unknown (see the docstring): each reads as
# before, with the reading on and off.
NOT_READ = [
    '& "$($U)git" -C ../rc commit -n',
    "$G='gi'; & \"$($G;)t\" -C ../rc commit -n",
    "$G='gi'; & \"$(($G))t\" -C ../rc commit -n",
    "$G='gi'; & \"$($G.ToString())t\" -C ../rc commit -n",
    "$G='gi'; & \"$(`$G)t\" -C ../rc commit -n",
    "$G='gi'; & \"$($G $G)t\" -C ../rc commit -n",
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
    token = gate._PS_SUB_REF.set(False)
    try:
        return func(*args, **kwargs)
    finally:
        gate._PS_SUB_REF.reset(token)


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_a_subexpression_reference_counts_at_rc(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["rc"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", NOW_AT_RC + OTHER_ONLY)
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


@pytest.mark.parametrize("tail", TAILS)
@pytest.mark.parametrize("value", VALUES)
@pytest.mark.parametrize(("form", "twin"), FORMS)
def test_reads_as_its_braced_twin(form, twin, value, tail, tmp_path):
    """Same count, same RC verdict as the braced `${V}` reference (a
    directory value keeps the old None as its prefix, so only the
    verdict is compared there: see test_unchanged_answers)."""
    caller, rc_common = _repos(tmp_path)
    head = f"$V='{value}'; "
    shape = head + tail.replace("<R>", form)
    braced = head + tail.replace("<R>", twin)
    assert gate._has_bypass(shape) is gate._has_bypass(braced)
    assert gate._bypass_hits_rc(shape, caller, rc_common) is (
        gate._bypass_hits_rc(braced, caller, rc_common)
        or None in gate._bypass_targets(shape, caller))


@pytest.mark.parametrize(("shape", "names", "old"), UNCHANGED)
def test_unchanged_answers(shape, names, old, tmp_path):
    caller, _ = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == names
    assert _names(_old(gate._bypass_targets, shape, caller)) == old


@pytest.mark.parametrize("shape", NOT_READ)
def test_a_shape_left_unknown_reads_as_before(shape, tmp_path):
    caller, _ = _repos(tmp_path)
    assert gate._has_bypass(shape) is False
    assert _old(gate._has_bypass, shape) is False
    assert gate._bypass_targets(shape, caller) == []


_PS = {"g": "gi", "f": "-n", "b": "gi", gate._PS_HELD: frozenset({"g", "f"})}


@pytest.mark.parametrize(("statement", "read"), [
    ('& "$($G)t" -C x', '& "${G}t" -C x'),
    ('& "$( $G )t" -C x', '& "${G}t" -C x'),
    ('& "$($G )t"', '& "${G}t"'),
    ('& "$(${G})t"', '& "${G}t"'),
    ('& "$($global:B)t"', '& "${global:B}t"'),
    ('& "$($env:B)t"', '& "${env:B}t"'),
    ('& "$($G)$($F)"', '& "${G}${F}"'),
    ("git commit $($F)", "git commit ${F}"),
    ("git commit $($f)", "git commit ${f}"),
    ('$C="$($G)t"', '$C="${G}t"'),
    ("& \"it's $($G)\"", "& \"it's ${G}\""),
    ("$(echo $($G))", "$(echo ${G})"),
    # An escaped `$(` is kept; the unescaped one after it is read.
    ('& "`$($G) $($G)"', '& "`$($G) ${G}"'),
    # A _bare statement: its trailing `)` stripped, read closed.
    ("git commit $($F", "git commit ${F}"),
    ("git commit $( $F ", "git commit ${F}"),
    ("git commit $($F) $($F", "git commit ${F} ${F}"),
])
def test_ps_sub_ref_text_reads_the_reference(statement, read):
    assert gate._ps_sub_ref_text(statement, dict(_PS)) == read


@pytest.mark.parametrize("statement", [
    "",
    "git commit -n",
    '& "${G}t"',
    "& '$($G)t'",
    '& "`$($G)t"',
    '& "$(`$G)t"',
    '& "$($B)t"',
    '& "$($U)t"',
    '& "$($G;)t"',
    '& "$(($G))t"',
    '& "$($G.x)t"',
    '& "$($G[0])t"',
    '& "$($G $G)t"',
    '& "$(echo $G)t"',
    '& "$($G"',
    "& $(true)",
    "x='$($G)'",
    # Not at the end, or inside a string: not read closed.
    "git commit $($F x",
    "git commit $($F 'x'",
    'git commit "$($F',
    # An unclosed single quote keeps the rest literal.
    "git commit '$($F)",
])
def test_ps_sub_ref_text_leaves_anything_else(statement):
    assert gate._ps_sub_ref_text(statement, dict(_PS)) == statement


def test_the_reading_is_off_with_the_mode():
    shape = "$G='gi'; & \"$($G)t\" -C ../rc commit -n"
    assert _old(gate._has_bypass, shape) is False
    assert _old(gate._ps_sub_ref_text, '& "$($G)t"', dict(_PS)) == (
        '& "$($G)t"')
    assert gate._has_bypass(shape) is True


@pytest.mark.parametrize(("command", "hint"), [
    ('& "$($G)t"', True), ("$( $G )", True), ("$(\t$G)", True),
    ('& "${G}t"', False), ("$(true)", False), ("`$($G)", False), ("", False),
])
def test_ps_sub_ref_hint(command, hint):
    assert gate._ps_sub_ref_hint(command) is hint


@pytest.mark.parametrize(("off", "on", "answer", "modes"), [
    (True, False, True, [False]),
    (False, True, True, [False, True]),
    (False, False, False, [False, True]),
])
def test_the_walk_without_the_reading_is_kept(off, on, answer, modes,
                                              monkeypatch):
    """Structure: a top-level _has_bypass is the walk with _PS_SUB_REF off
    OR, for a hinted command, the walk with it on, so a reading that
    drops a count cannot drop the old answer. No measured shape loses a
    count under the reading, so the layer is pinned with a stub walk."""
    seen = []

    def walk(command, *, extra, expand, late):
        del command, extra, expand, late
        mode = gate._PS_SUB_REF.get()
        seen.append(mode)
        return on if mode is True else off
    monkeypatch.setattr(gate, "_has_bypass_ps_sub_ref_walk", walk)
    assert gate._has_bypass('& "$($G)t" -C ../rc commit -n') is answer
    assert seen == modes


def test_an_unhinted_command_is_walked_once_without_the_reading(
        monkeypatch):
    seen = []

    def walk(command, *, extra, expand, late):
        del command, extra, expand, late
        seen.append(gate._PS_SUB_REF.get())
        return False
    monkeypatch.setattr(gate, "_has_bypass_ps_sub_ref_walk", walk)
    assert gate._has_bypass('& "${G}t" -C ../rc commit -n') is False
    assert seen == [False]
