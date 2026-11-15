"""S144-Q-286: a bash backtick substitution's body is also walked the way
bash runs it, with `\\$`, `\\`` and `\\\\` un-escaped, so an escaped backtick
nested in a backtick body (`echo `echo \\`git -C <rc> commit -n\\``` ) is
counted at RC.

Inside an old-style backtick substitution a backslash keeps its literal
meaning except before `$`, a backtick or a backslash, where bash drops it
before the body runs (measured with GNU bash: `echo `echo \\`printf R%sN
A\\``` prints RAN, `echo `echo \\$(printf R%sN A)`` too, `echo `echo
\\\\$(printf R%sN A)`` does not). The gate walked the raw body, where `\\``
is an escaped backtick (data), so the nested substitution was never read.

The fix (contextvar _TICK_UNESCAPE, _tick_unescape, _tick_bodies) walks the
un-escaped copy of each backtick body that differs from the raw one, AFTER
every body walked before (the raw body is still walked, so nothing it
placed is lost): as a statement body (_statement_bodies, _hit_bodies) and
as a split backtick body (_split_bodies). _bypass_targets computes the
answer without them first (_TICK_UNESCAPE recording) and keeps it whole as
the prefix, appending only targets it does not name yet, so
_bypass_hits_rc can only gain a count.
"""
from __future__ import annotations

import contextvars
from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

G = "git -C ../rc commit -n"

# Run from <tmp>/caller; ../rc is RC, ../other another repo. Bash runs the
# commit in each (measured with `printf R%sN A` in place of the git call).
# Never counted before (_has_bypass False); now counted at RC.
COUNTED_NOW = [
    r"echo `echo \`" + G + r"\``",
    r"echo `echo \`" + G + r"\`` x",
    r"r=`echo \`" + G + r"\``",
    r"echo `echo \$(" + G + ")`",
    r'echo "`echo \`' + G + r'\``"',
    # Two levels: each body is un-escaped once, as bash does.
    r"echo `echo \`echo \\\`" + G + r"\\\`\``",
    # A split backtick body (S144-Q-282) un-escaped: the cd reaches the
    # nested commit, and a nested body split at its own `;`.
    r"echo `cd ../rc; echo \`git commit -n\`` x",
    r"echo `echo \`cd ../rc; git commit -n\``",
    # The walk's variables reach the un-escaped body.
    r"F=-n; echo `echo \`git -C ../rc commit $F\``",
    # Inside double quotes bash drops the backslash of a `\"` too
    # (`echo "`printf \"R%sN\" A`"` prints RAN).
    r'echo "`echo \`git -C ../rc \"commit\" -n\``"',
]
EXACT = [
    (r"echo `echo \`git -C ../other commit -n\``", ["other"]),
    (r"cd ../other; echo `echo \`git -C ../rc commit -n\``", ["rc"]),
]
# A flagged statement (its raw text holds a flag and a git word) was
# counted, but placed from its own words outside RC; its bodies
# (_hit_bodies) now include the un-escaped one, which places it at RC.
HIT_PLACED_NOW = [
    (r"cd ../other; echo `echo \`git -C ../rc push --no-verify\``",
     ["other"], ["other", "rc"]),
    (r"cd ../other; echo `echo \`git -C ../rc commit -n\`` --no-verify",
     ["other"], ["other", "rc"]),
]
# Data in bash (and in PowerShell), not counted before or after.
NO_BYPASS = [
    # `\\` un-escapes to one backslash, which then escapes the backtick.
    r"echo `echo \\\`" + G + r"\\\``",
    # Single quotes keep the un-escaped backticks literal.
    r"echo '`echo \`" + G + r"\``'",
    r"echo `echo '\`" + G + r"\`'`",
    r"echo `echo \`git -C ../rc status\``",
    # Outside double quotes a `\"` stays: git is handed `"commit"`.
    r'echo `git -C ../rc \"commit\" -n`',
    # A PowerShell assignment reads a backtick as its escape: no span.
    r'$r = "a`\`$(' + G + ')`"',
]
# The raw body is still walked, so its decided over-count stays: bash
# un-escapes `\\$` to `\$` (data), the raw reading sees `\\` then `$(`.
STILL_COUNTED = [
    r"echo `echo \\$(" + G + ")`",
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _old(func, *args, **kwargs):
    """FUNC(*ARGS) with the un-escaped bodies off: the walk before this row
    (on the base, where _TICK_UNESCAPE does not exist, the walk as is)."""
    def run():
        mode = getattr(gate, "_TICK_UNESCAPE", None)
        if mode is not None:
            mode.set(False)
        return func(*args, **kwargs)
    return contextvars.copy_context().run(run)


@pytest.mark.parametrize("shape", COUNTED_NOW)
def test_an_escaped_nested_backtick_counts_at_rc(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _old(gate._bypass_hits_rc, shape, caller, rc_common) is False
    assert _old(gate._has_bypass, shape) is False
    assert gate._has_bypass(shape) is True
    assert "rc" in _names(gate._bypass_targets(shape, caller))
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize(("shape", "names"), EXACT)
def test_exact_answers(shape, names, tmp_path):
    caller, _rc = _repos(tmp_path)
    assert _names(gate._bypass_targets(shape, caller)) == names


@pytest.mark.parametrize(("shape", "before", "after"), HIT_PLACED_NOW)
def test_a_flagged_statement_is_placed_at_rc(shape, before, after,
                                             tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _names(_old(gate._bypass_targets, shape, caller)) == before
    assert _old(gate._bypass_hits_rc, shape, caller, rc_common) is False
    assert _names(gate._bypass_targets(shape, caller)) == after
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", NO_BYPASS)
def test_data_stays_uncounted(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is False
    assert gate._bypass_targets(shape, caller) == []
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", STILL_COUNTED)
def test_the_raw_body_reading_is_kept(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _old(gate._bypass_hits_rc, shape, caller, rc_common) is True
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", COUNTED_NOW + [s for s, _ in EXACT]
                         + [s for s, _b, _a in HIT_PLACED_NOW]
                         + NO_BYPASS + STILL_COUNTED)
def test_the_old_answer_is_a_prefix(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    old = _old(gate._bypass_targets, shape, caller)
    new = gate._bypass_targets(shape, caller)
    assert new[:len(old)] == old
    if _old(gate._bypass_hits_rc, shape, caller, rc_common):
        assert gate._bypass_hits_rc(shape, caller, rc_common)
    if _old(gate._has_bypass, shape):
        assert gate._has_bypass(shape)


def test_tick_unescape_drops_only_bash_backtick_escapes():
    assert gate._tick_unescape(r"a\`b\$c\\d\e\"f") == r'a`b$c\d\e\"f'
    # Left to right: `\\` is one backslash, the backtick after it is bare.
    assert gate._tick_unescape("\\\\\\`") == "\\`"
    assert gate._tick_unescape("plain") == "plain"
    assert gate._tick_unescape(r"a\"b\`c", quoted=True) == 'a"b`c'


def test_tick_bodies_are_the_changed_backtick_bodies_only():
    assert gate._tick_bodies(r"echo `echo \`x\`` $(echo \`y\`)") == [
        "echo `x`"]
    assert gate._tick_bodies("echo `echo x`") == []
    assert gate._tick_bodies(r"echo '`echo \`x\``'") == []


def test_recording_mode_reads_none_and_records_once():
    statement = r"echo `echo \`x\`` `echo \`y\``"
    seen = []

    def run():
        gate._TICK_UNESCAPE.set(seen)
        return gate._tick_bodies(statement), gate._tick_bodies(statement)

    assert contextvars.copy_context().run(run) == ([], [])
    assert seen == ["unescape"]


def test_off_mode_reads_none():
    def run():
        gate._TICK_UNESCAPE.set(False)
        return gate._tick_bodies(r"echo `echo \`x\``")

    assert contextvars.copy_context().run(run) == []


def test_the_answer_before_this_row_is_computed_recording(monkeypatch,
                                                          tmp_path):
    """_bypass_targets runs every inner layer with _TICK_UNESCAPE recording
    first (the answer before S144-Q-286 exactly), then once more with it on
    only when an un-escaped body was seen."""
    caller, _rc = _repos(tmp_path)
    modes = []
    inner = gate._bypass_targets_ticks

    def spy(command, cwd):
        mode = gate._TICK_UNESCAPE.get()
        modes.append(mode if isinstance(mode, bool) else "recording")
        return inner(command, cwd)

    monkeypatch.setattr(gate, "_bypass_targets_ticks", spy)
    shape = r"echo `echo \`" + G + r"\``"
    assert _names(gate._bypass_targets(shape, caller)) == ["rc"]
    assert modes == ["recording", True]
    modes.clear()
    assert _names(gate._bypass_targets("git -C ../rc commit -n", caller)) == [
        "rc"]
    assert modes == ["recording"]
