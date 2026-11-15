"""S144-Q-311: a statement opening with a bash named-fd redirection word
is no `{` group, so the held git command after it is read (`C='git -C
<rc> commit -n'; {fd}>o5 $C` counts at RC).

Bash reads `{` as a group opener only as a word of its own (`{ $C; }`),
and `{NAME}` glued to a redirection operator as the redirection's fd
variable, so `{fd}>o5 $C` opens o5 on a fresh fd, stores it in `fd` and
runs `$C` (Git Bash, measured from a script file: the held `echo RAN`
twin runs in every shape in NOW_AT_RC). _bypass_targets answered [] for
them (a MISS, fail open): _bare strips a statement's whole leading run of
`(` / `{`, so the walk saw `fd}>o5`, a command name, and the S144-Q-307
redirection reading never saw a redirection. The same root hid the
launcher behind it (`{fd}>o5 bash -c '...'`, the S144-Q-313 reading) and
the cd behind it (`{fd}>o5 cd ../rc; git commit -n`: bash moves, measured
`{fd}>o5 cd sub; pwd` printing `.../sub`, so the directory after it is
unknown, as for the S144-Q-307 `>x cd` sibling).

The fix (_lead_stripped, under _NAMED_FD) stops _bare's lead strip at a
`{` that opens a _REDIRECT_OPEN word with its `{NAME}`. _has_bypass reads
the command with it off first and only adds (_has_bypass_top);
_bypass_targets keeps the answer before this row as a prefix
(_bypass_targets_named_fd, a recording layer).

Decided, kept (fail closed, counted): `{{fd}>o5 $C; }` (bash: a syntax
error, nothing runs) counts, because the strip still eats the first `{`
of a glued run; `{fd}>&- $C` counts, although with `fd` unset bash
refuses it (`fd: ambiguous redirect`), because with `fd` set (`exec
{fd}>o6` earlier) it closes the fd and runs the command (measured RAN).
Reverses if: the gate stops counting a statement whose run depends on a
variable it cannot see, or a lead `{` glued to a word is read as the
command name bash reads it as.
"""
from __future__ import annotations

import contextvars
from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

# Run from <tmp>/caller; ../rc is RC, ../other another repo.
HELD = "C='git -C ../rc commit -n'; "
NOW_AT_RC = [
    # The filed shape.
    HELD + "{fd}>o5 $C",
    # In a subshell, behind keyword-free fd forms and prefix words.
    HELD + "({fd}>o5 $C)",
    HELD + "{fd}<i $C",
    HELD + "{fd}>>log $C",
    HELD + "{fd}>&- $C",
    HELD + "{fd}>o5 a=1 $C",
    HELD + "{fd}>o5 2>&1 $C",
    HELD + "{fd}>o5 nohup $C",
    HELD + "{fd}>o5 $C | cat",
    # A later statement, a second named fd.
    HELD + "true; {fd}>o5 $C",
    HELD + "{a}>x {b}>y $C",
    # Decided, kept (see the module docstring).
    HELD + "{{fd}>o5 $C; }",
]
NO_BYPASS = [
    # The held command is only printed.
    HELD + "{fd}>o5 echo $C",
    # A quoted operator word is a command name (bash: `{fd}>o5: command
    # not found`).
    HELD + "'{fd}>o5' $C",
    # Not a variable name: bash runs `{1x}` as a command name (measured
    # `{1x}: command not found`).
    HELD + "{1x}>o $C",
    # A process substitution is a word, never a redirection.
    HELD + "{fd}>(cat) $C",
    # A held git command with no bypass.
    "C='git -C ../rc commit -m x'; {fd}>o5 $C",
]
OTHER_ONLY = [
    "C='git -C ../other commit -n'; {fd}>o5 $C",
]
EXACT = [
    (HELD + "{fd}>o5 $C", ["rc"]),
    # The answer before this row stays the prefix: the new target is
    # appended after it.
    (HELD + "{fd}>o5 $C; git -C ../other commit -n", ["other", "rc"]),
    # The launcher sibling (the S144-Q-313 reading behind a redirection).
    ("{fd}>o5 bash -c 'git -C ../rc commit -n'", ["rc"]),
    # The cd sibling: bash moves, so the directory after it is unknown,
    # appended after the old answer.
    ("{fd}>o5 cd ../rc; git commit -n", ["caller", None]),
    # The recording layer is load-bearing: the walk with the reading on
    # alone answers [caller, None] here (the cd it now reads leaves the
    # launcher's directory unknown), which drops the old answer's rc.
    ("{fd}<i cd ../rc; >x bash -c 'git -C ../rc commit -n'; git commit -n",
     ["caller", "rc", None]),
    ("{fd}>o5 cd ../rc; >x bash -c 'git -C ../rc commit -n'; git commit -n",
     ["caller", "rc", None]),
]
# Answers that must not move.
UNCHANGED = [
    ("{fd}>o5 git -C ../rc commit -n", ["rc"]),
    ("({fd}>o5 git -C ../rc commit -n)", ["rc"]),
    (HELD + "{ {fd}>o5 $C; }", ["rc"]),
    (HELD + "a=1 {fd}>o5 $C", ["rc"]),
    (HELD + "! {fd}>o5 $C", ["rc"]),
    (HELD + "if true; then {fd}>o5 $C; fi", ["rc"]),
    (HELD + "{ $C; }", ["rc"]),
    (HELD + "($C)", ["rc"]),
    ("{ git -C ../rc commit -n; }", ["rc"]),
]
LAUNCHER_AND_CD = [shape for shape, _expected in EXACT[2:4]]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _old(func, *args, **kwargs):
    """FUNC(*ARGS) with the named-fd reading off: the walk before this
    row."""
    def run():
        gate._NAMED_FD.set(False)
        return func(*args, **kwargs)
    return contextvars.copy_context().run(run)


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_a_held_head_behind_a_lead_named_fd_counts_at_rc(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert "rc" in _names(gate._bypass_targets(shape, caller))
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_the_old_answer_missed_it(shape, tmp_path):
    """The red half: the walk before this row did not place it at RC."""
    caller, rc_common = _repos(tmp_path)
    assert _old(gate._has_bypass, shape) is False
    assert _old(gate._bypass_targets, shape, caller) == []
    assert _old(gate._bypass_hits_rc, shape, caller, rc_common) is False


def test_the_old_answer_missed_the_launcher_and_placed_the_cd_here(tmp_path):
    caller, _rc_common = _repos(tmp_path)
    launcher, cd = LAUNCHER_AND_CD
    assert _names(_old(gate._bypass_targets, launcher, caller)) == []
    assert _names(_old(gate._bypass_targets, cd, caller)) == ["caller"]


@pytest.mark.parametrize("shape", NO_BYPASS)
def test_no_bypass_stays_uncounted(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is False
    assert gate._bypass_targets(shape, caller) == []
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", OTHER_ONLY)
def test_a_command_off_rc_does_not_count(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["other"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize(("shape", "expected"), EXACT + UNCHANGED)
def test_each_statement_is_placed_where_it_runs(shape, expected, tmp_path):
    caller, _rc_common = _repos(tmp_path)
    assert _names(gate._bypass_targets(shape, caller)) == expected


@pytest.mark.parametrize(("shape", "expected"), UNCHANGED)
def test_the_old_answer_already_held_these(shape, expected, tmp_path):
    caller, _rc_common = _repos(tmp_path)
    assert _names(_old(gate._bypass_targets, shape, caller)) == expected


@pytest.mark.parametrize(
    "shape",
    NOW_AT_RC + NO_BYPASS + OTHER_ONLY
    + [shape for shape, _expected in EXACT + UNCHANGED],
)
def test_the_old_answer_is_a_prefix(shape, tmp_path):
    """_bypass_hits_rc can only gain a count: the answer before this row
    is a prefix of the new one."""
    caller, rc_common = _repos(tmp_path)
    old = _old(gate._bypass_targets, shape, caller)
    new = gate._bypass_targets(shape, caller)
    assert new[:len(old)] == old
    if _old(gate._has_bypass, shape):
        assert gate._has_bypass(shape) is True
    if _old(gate._bypass_hits_rc, shape, caller, rc_common):
        assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize(("statement", "named", "expected"), [
    # The lead run stops at a `{` that opens a named-fd word.
    ("{fd}>o5 $C", True, "{fd}>o5 $C"),
    ("  ({fd}>o5 $C", True, "{fd}>o5 $C"),
    ("{{fd}>o5 $C", True, "{fd}>o5 $C"),
    # Off, or no named-fd word: the whole run goes, as before.
    ("{fd}>o5 $C", False, "fd}>o5 $C"),
    ("({ $C", True, " $C"),
    ("{1x}>o $C", True, "1x}>o $C"),
    ("{fd}>(cat) $C", True, "fd}>(cat) $C"),
    ("{fd} $C", True, "fd} $C"),
])
def test_lead_stripped(statement, named, expected):
    assert gate._lead_stripped(statement, named) == expected


def test_bare_records_a_difference_and_keeps_the_old_strip():
    """In recording mode _bare returns the strip before this row and
    notes that the two differ; with no named-fd word it records none."""
    def run(statement):
        seen = []
        gate._NAMED_FD.set(seen)
        return gate._bare(statement), seen

    ctx = contextvars.copy_context
    assert ctx().run(run, "{fd}>o5 $C") == ("fd}>o5 $C", ["named_fd"])
    assert ctx().run(run, "{ $C") == ("$C", [])
    assert gate._bare("{fd}>o5 $C") == "{fd}>o5 $C"


def test_the_mode_is_in_the_memo_key():
    """An answer memoised with the reading on is not reused with it off."""
    shape = HELD + "{fd}>o5 $C"

    def both():
        on = gate._memo_has_bypass(shape, 0, True, True, True, ())
        gate._NAMED_FD.set(False)
        return on, gate._memo_has_bypass(shape, 0, True, True, True, ())

    assert gate._memo_scope(
        lambda: contextvars.copy_context().run(both)) == (True, False)


def test_has_bypass_reads_the_old_walk_first(monkeypatch):
    """A top-level _has_bypass walks the command with the reading off
    first and stops there when that counts it (it only adds)."""
    modes = []
    real = gate._has_bypass_unnamed

    def spy(command, extra, expand, late):
        modes.append(gate._NAMED_FD.get())
        return real(command, extra, expand, late)

    monkeypatch.setattr(gate, "_has_bypass_unnamed", spy)
    assert gate._has_bypass("{fd}>o5 git -C ../rc commit -n") is True
    assert modes == [False]
    modes.clear()
    assert gate._has_bypass(HELD + "{fd}>o5 $C") is True
    assert modes == [False, True]
    modes.clear()
    # No named-fd word: one walk, with the mode as it stands.
    assert gate._has_bypass(HELD + "$C") is True
    assert modes == [True]
