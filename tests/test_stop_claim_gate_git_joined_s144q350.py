r"""S144-Q-350: a git word joined only from held values is read, so
`G=g; G+=it; $G -C <rc> commit -n` counts at RC.

The walk (_has_bypass_walk) is entered only for a text that names a git
word (_git_word_in, any case since S144-Q-328) or a variable that holds
one whole (_seed_names_git). A git word formed only at run time, by an
append, by joining two values or by gluing a value to literal text, is
written nowhere, so the walk was never entered: False / [] (a MISS,
fail open), though the walk reads each shape once it is entered.

Measured with Git Bash 5.2.37 (`bash -c '<shape>'` with a stub `git` on
PATH that echoes its arguments): each NOW_AT_RC bash shape runs git
with `-C ../rc commit -n` (or the listed flag); `G=g; declare -c
G+=IT` leaves G `Git` (`declare -p`), which runs git (the file system
finds git.exe in any case, as S144-Q-328 measured); `G=G; ${G}IT` runs
it too. `echo ${G}it ...` only prints. `G=gx; ${G}it` and `${G}itx` are
no git word (command not found). Measured with PowerShell 5.1 (a `git`
stub function, a .ps1 file): `& "${G}it"`, `$G+='it'; & $G` and `&
"$G$H"` run it.

The fix (mode _GIT_JOINED): the entry precheck also admits a text, with
EXTRA and EXPAND, that holds a variable use and a standalone piece of
`git` (_GIT_PIECE: `g`, `gi`, `i`, `it` or `t` in any case, no letter,
digit or `_` touching it, and not a variable name after `$` or `${`) in the text or in a value the walk's SEED
holds (_git_joined_hint); and _seeded_bodies_bypass walks a body with
the held values when no value holds a git word but the statement may
join one (`G=g; r=$(${G}it -C <rc> commit -n)`). The walk itself is
unchanged and a skipped walk answers False, so _has_bypass only adds;
_bypass_targets keeps the answer without the mode as its prefix
(_bypass_targets_git_joined, the outermost layer).

Kept as decided (each with its Reverses-if):
- The hint is a piece of `git`, not any text: a held value spelling no
  such standalone piece (`X=agi; ${X:1}t`, a substring expansion, or an
  escape `$'\x67'it`) is still not admitted. Reverses if: such a shape
  is measured hiding a real bypass (it is not this root: the walk does
  not evaluate either expansion).
- `& "$($G)t"` (a PowerShell subexpression inside a string) was still
  missed: it is admitted, but the walk held a subexpression unknown
  (S144-Q-346's reading). Filed as S144-Q-367, which reads it (its own
  mode, _PS_SUB_REF); with that mode off it is still missed here
  (test_a_subexpression_is_read_by_s144q367_only).
"""
from __future__ import annotations

import contextvars
from pathlib import Path

import pytest

from tests._timing_budget import best_pair, fleet_test_guard, scaling_ratio
from tools import stop_claim_gate as gate

# Run from <tmp>/caller; ../rc is RC, ../other another repo.
NOW_AT_RC = [
    # The filed shapes (S144-Q-350 body).
    "G=g; G+=it; $G -C ../rc commit -n",
    "G=gi; H=t; $G$H -C ../rc commit -n",
    "G=g; ${G}it -C ../rc commit -n",
    "G=g; declare -c G+=IT; $G -C ../rc commit -n",
    # Other joins of the same root.
    'G=gi; "$G"t -C ../rc commit -n',
    "G=g; I=i; T=t; $G$I$T -C ../rc commit -n",
    "A=gi; B=${A}t; $B -C ../rc commit -n",
    "G=G; ${G}IT -C ../rc commit -n",
    'G=g; C="${G}it -C ../rc commit -n"; $C',
    "G=g; F=-n; ${G}it -C ../rc commit $F",
    "G=g; ${G}it -C ../rc commit --no-verify",
    "G=g; ${G}it -C ../rc push --no-verify",
    "G=g; ${G}it -C ../rc -c core.hooksPath=/dev/null commit",
    "G=g; cd ../rc; ${G}it commit -n",
    "G=g\n${G}it -C ../rc commit -n",
    # Behind a wrapper, a keyword head, a prefix, a launcher, a function.
    "G=g; sudo ${G}it -C ../rc commit -n",
    "G=g; if true; then ${G}it -C ../rc commit -n; fi",
    "G=g; X=1 ${G}it -C ../rc commit -n",
    'G=g; bash -c "${G}it -C ../rc commit -n"',
    "G=g; f(){ ${G}it -C ../rc commit -n; }; f",
    # In a substitution (the seeded body walk).
    "G=g; r=$(${G}it -C ../rc commit -n)",
    "G=gi; F=-n; r=$(${G}t -C ../rc commit $F)",
    "G=gi; H=t; r=$($G$H -C ../rc commit -n)",
    "G=g; r=`${G}it -C ../rc commit -n`",
    "G=g; echo $(${G}it -C ../rc commit -n)",
    # PowerShell.
    "$G='g'; & \"${G}it\" -C ../rc commit -n",
    "$G='g'; $G+='it'; & $G -C ../rc commit -n",
    "$G='gi'; $H='t'; & \"$G$H\" -C ../rc commit -n",
]
# Placed exactly.
EXACT = [
    ("G=g; ${G}it -C ../other commit -n", ["other"]),
    ("G=g; ${G}it commit -n", ["caller"]),
    ("G=g; ${G}it -C ../other commit -n; cd ../rc; ${G}it commit -n",
     ["other", "rc"]),
    # A git word written elsewhere: counted before this row, placed the
    # same.
    ("git -C ../other commit -n; G=g; ${G}it -C ../rc commit -n",
     ["other", "rc"]),
]
UNCHANGED = [
    # Nothing runs a bypass.
    ("G=g; echo ${G}it -C ../rc commit -n", []),
    ("G=g; ${G}it -C ../rc commit", []),
    ("G=g; ${G}it -C ../rc status -n", []),
    ("G=gx; ${G}it -C ../rc commit -n", []),
    ("G=g; ${G}itx -C ../rc commit -n", []),
    ("G=g; ${G}o -C ../rc commit -n", []),
    ("G=g; H=it; echo $G$H -C ../rc commit -n", []),
    ("ls -t $HOME; rm -n", []),
    # Counted before this row, and still placed the same.
    ("G=git; $G -C ../rc commit -n", ["rc"]),
    ("G=git; r=$($G -C ../rc commit -n)", ["rc"]),
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _old(func, *args, **kwargs):
    """FUNC(*ARGS) with the _GIT_JOINED reading off (the walk before this
    row)."""
    def run():
        gate._GIT_JOINED.set(False)
        return func(*args, **kwargs)
    return contextvars.copy_context().run(run)


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_a_joined_git_word_counts_at_rc(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert "rc" in _names(gate._bypass_targets(shape, caller))
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_the_old_answer_missed_it(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _old(gate._bypass_hits_rc, shape, caller, rc_common) is False
    assert _old(gate._has_bypass, shape) is False
    assert _old(gate._bypass_targets, shape, caller) == []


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
    "shape", NOW_AT_RC + [shape for shape, _expected in EXACT + UNCHANGED])
def test_the_old_answer_is_a_prefix(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    old = _old(gate._bypass_targets, shape, caller)
    new = gate._bypass_targets(shape, caller)
    assert new[:len(old)] == old
    if _old(gate._has_bypass, shape):
        assert gate._has_bypass(shape) is True
    if _old(gate._bypass_hits_rc, shape, caller, rc_common):
        assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize(("text", "seed", "expected"), [
    ("G=g; $G", (), True),
    ("${G}it", (), True),
    ("${G}IT", (), True),
    ('"$G"t', (), True),
    ("$G$H", (("g", "gi"), ("h", "t")), True),
    ("$G$H", (("g", "/usr/bin/g"),), True),
    # No variable use.
    ("G=g; H=it", (), False),
    ("G=g", (("g", "g"),), False),
    # No standalone piece: letters, digits or `_` touch it.
    ("$G$H", (), False),
    ("$G$H", (("g", "gx"), ("h", "ti")), False),
    ("${G}itx", (), False),
    ("x=git2; $x", (), False),
    ("a_g=1; $a_g", (), False),
    # A non-string value is no piece (a reference table's names are
    # none either).
    ("$G", (("g", gate._UNSET),), False),
    ("$X", ((gate._NAMEREF, (("g", "x"),)),), False),
])
def test_git_joined_hint(text, seed, expected):
    assert gate._git_joined_hint(text, seed) is expected


@pytest.mark.parametrize(("text", "found"), [
    ("g", "g"), ("GI", "GI"), ("i", "i"), ("iT", "iT"), ("t", "t"),
    ("-t", "t"), ("}it", "it"), ("=gi;", "gi"),
    ("git", None), ("go", None), ("tx", None), ("_t", None), ("2t", None),
    # A variable name is no piece.
    ("$t", None), ("${G}", None), ("$G$I", None),
])
def test_git_piece(text, found):
    match = gate._GIT_PIECE.search(text)
    assert (match.group(0) if match else None) == found


def test_the_walk_is_not_entered_without_a_hint(monkeypatch):
    """A command with a variable use but no piece of `git` is skipped
    before the walk reads it, with the mode on as before it."""
    calls = []
    real = gate._readings

    def readings(command, *args, **kwargs):
        calls.append(command)
        return real(command, *args, **kwargs)

    monkeypatch.setattr(gate, "_readings", readings)
    assert gate._has_bypass("X=abc; $X -C ../rc commit -n") is False
    assert calls == []
    assert gate._has_bypass("G=g; ${G}it -C ../rc commit -n") is True
    assert calls


@pytest.mark.parametrize("kwargs", [{"expand": False}, {"extra": False}])
def test_the_mode_needs_extra_and_expand(kwargs, monkeypatch):
    """The raw walk (EXPAND False, as _bypass_targets' own probe reads)
    and the RM-698 walk (EXTRA False) are not entered for a joined word:
    only the held reading joins one."""
    calls = []
    real = gate._readings

    def readings(command, *args, **kw):
        calls.append(command)
        return real(command, *args, **kw)

    monkeypatch.setattr(gate, "_readings", readings)
    # `--no-verify`: a flag the raw-text hint (EV_BYPASS) names, so only
    # the git-word precheck keeps the walk out.
    shape = "G=g; ${G}it -C ../rc commit --no-verify"
    assert gate.EV_BYPASS.search(shape)
    assert gate._has_bypass(shape, **kwargs) is False
    assert calls == []
    assert gate._has_bypass(shape) is True


def test_the_memo_key_reads_the_mode():
    """One memo scope answers both modes apart (_memo_has_bypass key)."""
    shape = "G=g; ${G}it -C ../rc commit -n"

    def run():
        token = gate._BYPASS_MEMO.set({})
        try:
            gate._GIT_JOINED.set(False)
            off = gate._has_bypass(shape, depth=1)
            gate._GIT_JOINED.set(True)
            on = gate._has_bypass(shape, depth=1)
        finally:
            gate._BYPASS_MEMO.reset(token)
        return off, on
    assert contextvars.copy_context().run(run) == (False, True)


@pytest.mark.parametrize("unit", [
    "x=$y -t; ", "G=g; ${G}it -C a commit -n; ", "r=$(echo $x -t -n); ",
    "f(){ $G${I}t; }; f -n; ", "if [ -t 1 ]; then echo $x -n; fi; ",
])
def test_long_admitted_commands_stay_cheap(unit, tmp_path):
    """A long command the hint admits is walked once per reader, so the
    cost is linear in its length. Read as the 19000/4750 character time
    ratio (s199 measured 3.6-4.5 over the five units; linear about 4,
    quadratic about 16), bound 8, not a seconds bar: the old fixed 2.0 s
    bar sat at the measured time (2.0 s for the `f(){` unit alone) and
    failed on a busy box with no slowdown in the gate. A uniform slowdown
    the ratio cannot see is held by an absolute ceiling well under the
    Stop hook's 30 s timeout (ops/claude_settings.example.json)."""
    caller, rc_common = _repos(tmp_path)

    def run(size):
        command = (unit * (size // len(unit)))[:size]
        assert len(command) <= gate.COMMAND_PARSE_MAX
        assert gate._git_joined_hint(command)
        return lambda: (gate._bypass_targets(command, caller),
                        gate._bypass_hits_rc(command, caller, rc_common))

    t_small, t_big = best_pair(run(4750), run(19000))
    assert t_big < min(fleet_test_guard.budget(15.0), 25.0), (t_small, t_big)
    assert scaling_ratio(t_small, t_big) < 8.0, (t_small, t_big)


def test_the_seeded_body_walk_reads_the_mode(monkeypatch):
    """With the mode off, a statement whose held values hold no git word
    walks no seeded body (the answer before this row); with it on, the
    body that may join one is walked with the held values."""
    calls = []
    real = gate._has_bypass

    def has_bypass(command, *args, **kwargs):
        if args:
            calls.append(command)
        return real(command, *args, **kwargs)

    monkeypatch.setattr(gate, "_has_bypass", has_bypass)
    statement = "r=$(${G}it -C ../rc commit -n)"

    def run(mode):
        gate._GIT_JOINED.set(mode)
        return gate._seeded_bodies_bypass(statement, {"g": "g"}, 0, True,
                                          True)
    assert contextvars.copy_context().run(run, False) is False
    assert calls == []
    assert contextvars.copy_context().run(run, True) is True
    assert calls


def test_a_subexpression_is_read_by_s144q367_only(tmp_path):
    """`& "$($G)t"` was a miss of this row's reading (the walk held the
    subexpression unknown); S144-Q-367's _PS_SUB_REF reads it. With that
    mode off the answer is this row's, [] (with or without _GIT_JOINED);
    with it on it counts at RC."""
    caller, rc_common = _repos(tmp_path)
    shape = "$G='gi'; & \"$($G)t\" -C ../rc commit -n"

    def run(func, *args):
        gate._PS_SUB_REF.set(False)
        return func(*args)
    for func, args, answer in (
            (gate._has_bypass, (shape,), False),
            (gate._bypass_targets, (shape, caller), [])):
        assert contextvars.copy_context().run(run, func, *args) == answer
        assert contextvars.copy_context().run(
            run, _old, func, *args) == answer
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["rc"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True
