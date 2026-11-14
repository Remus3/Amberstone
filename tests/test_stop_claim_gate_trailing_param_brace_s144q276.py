"""S144-Q-276: a `${NAME}` reference that ENDS a statement keeps its
closing brace.

_has_bypass_walk and _placed_reading strip a statement's group openers
and closers with `.lstrip("({").rstrip(")}")`, so a statement ending in
`${F}` lost its `}`: _held_words saw `${F` and expanded nothing, and
`F=-n; git -C <rc> commit ${F}` (also `C='git -C <rc> commit -n'; ${C}`,
`... sudo ${C}`, `( ... ${F})` and `{ ... ${F}; }`) answered False / []
from outside RC, though bash runs `git -C <rc> commit -n`. A held flag
in a substitution body (`r=$(git -C <rc> commit ${F})`, `$F` too) is a
different miss, filed as S144-Q-277.

The fix (_bare, under _BRACE_KEEP) strips the same characters but stops
at a `}` that closes a `${` opened in the statement, so a real brace
group or PowerShell block close (`{ git ... }`) is still stripped.
_bypass_targets computes the answer without it first (_BRACE_KEEP
recording: the answer before this row exactly) and keeps it whole as the
prefix, appending only what the walk with it places beyond it.
"""
from __future__ import annotations

import contextvars
from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

# Run from <tmp>/caller; ../rc is RC, ../other another repo.
HELD = "C='git -C ../rc commit -n'; "
NOW_AT_RC = [
    "F=-n; git -C ../rc commit ${F}",
    "F=-n; git -C ../rc commit ${F}; git status",
    HELD + "${C}",
    HELD + "sudo ${C}",
    "F=-n; (git -C ../rc commit ${F})",
    "F=-n; { git -C ../rc commit ${F}; }",
    "F=-n; if true; then git -C ../rc commit ${F}; fi",
    "G=git; F=-n; ${G} -C ../rc commit ${F}",
    "export F=-n; git -C ../rc commit ${F}",
    "F=-n; cd ../rc; git commit ${F}",
]
NO_BYPASS = [
    # A held string handed to a command that does not run it.
    "m='git commit -n'; echo ${m}",
    HELD + "sudo echo ${C}",
    # A held value that is no bypass.
    "F=x; git -C ../rc commit -m ${F}",
    "F=-v; git -C ../rc commit ${F}",
    # Single-quoted, the reference is not expanded.
    HELD + "'${C}'",
    # An unset variable holds nothing.
    "git -C ../rc commit ${F}",
]
OTHER_ONLY = [
    "F=-n; git -C ../other commit ${F}",
    "C='git -C ../other commit -n'; sudo ${C}",
]
EXACT = [
    ("F=-n; git -C ../rc commit ${F}", ["rc"]),
    ("F=-n; git -C ../other commit ${F}", ["other"]),
    ("F=-n; cd ../rc; git commit ${F}", ["rc"]),
    # The answer before this row stays the prefix across statements.
    ("F=-n; git -C ../other commit -n; git -C ../rc commit ${F}",
     ["other", "rc"]),
]
# Answers that must not move: a brace group or block close is stripped.
UNCHANGED = [
    ("{ git -C ../rc commit -n }", ["rc"]),
    ("{ git -C ../rc commit -n; }", ["rc"]),
    ("(git -C ../rc commit -n)", ["rc"]),
    ("F=-n; { git -C ../rc commit ${F} }", ["rc"]),
    ("F=-n; if ($x) { git -C ../rc commit ${F} }", ["rc"]),
    ("F=-n; git -C ../rc commit $F", ["rc"]),
    ("G=git; ${G} -C ../rc commit -n", ["rc"]),
    ('F=-n; git -C ../rc commit "${F}"', ["rc"]),
    ("F=--no-verify; git -C ../rc push ${F}", [None]),
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _old(func, *args, **kwargs):
    """FUNC(*ARGS) with the kept parameter brace off: the walk before
    this row."""
    def run():
        gate._BRACE_KEEP.set(False)
        return func(*args, **kwargs)
    return contextvars.copy_context().run(run)


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_a_trailing_braced_reference_counts_at_rc(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert gate._has_bypass(shape, late=False) is True
    assert "rc" in _names(gate._bypass_targets(shape, caller))
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_the_old_answer_missed_it(shape, tmp_path):
    """The red half: the walk before this row did not place it at RC."""
    caller, rc_common = _repos(tmp_path)
    assert _old(gate._has_bypass, shape) is False
    assert _old(gate._bypass_targets, shape, caller) == []
    assert _old(gate._bypass_hits_rc, shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", NO_BYPASS)
def test_no_bypass_stays_uncounted(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is False
    assert gate._bypass_targets(shape, caller) == []
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", OTHER_ONLY)
def test_a_trailing_reference_off_rc_does_not_count(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["other"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize(("shape", "expected"), EXACT)
def test_each_statement_is_placed_where_it_runs(shape, expected, tmp_path):
    caller, _rc_common = _repos(tmp_path)
    assert _names(gate._bypass_targets(shape, caller)) == expected


@pytest.mark.parametrize(("shape", "expected"), UNCHANGED)
def test_answers_right_before_are_unchanged(shape, expected, tmp_path):
    caller, _rc_common = _repos(tmp_path)
    assert _names(gate._bypass_targets(shape, caller)) == expected
    assert _names(_old(gate._bypass_targets, shape, caller)) == expected


@pytest.mark.parametrize(
    "shape",
    NOW_AT_RC + NO_BYPASS + OTHER_ONLY
    + [shape for shape, _expected in EXACT + UNCHANGED]
    + [
        "git -C ../other commit -n; F=-n; git -C ../rc commit ${F}",
        "F=-n; git -C ../rc commit ${F}; sudo -u git git -C ../other "
        "commit -n",
        "F=-n; r=$(git -C ../other commit -n) git -C ../rc commit ${F}",
        "F=-n; cd $X; git -C ../rc commit ${F}",
        HELD + "sudo $C; sudo ${C}",
        # S144-Q-277 (filed): a held FLAG in a substitution body is not
        # read (`$F` too), so this row moves nothing here.
        "F=-n; r=$(git -C ../rc commit ${F})",
    ],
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


@pytest.mark.parametrize(("statement", "expected"), [
    ("git commit ${F}", "git commit ${F}"),
    ("  git commit ${F}  ", "git commit ${F}"),
    ("(git commit ${F})", "git commit ${F}"),
    ("{ git commit ${F}", "git commit ${F}"),
    ("{ git commit ${F}}", "git commit ${F}"),
    ("{ git commit ${F} }", "git commit ${F}"),
    ("git commit ${F:-${G}}", "git commit ${F:-${G}}"),
    ("{ git commit -n }", "git commit -n"),
    ("(git commit -n)", "git commit -n"),
    ("((git commit -n))", "git commit -n"),
    ("git commit ${F", "git commit ${F"),
    ("git commit }}", "git commit"),
    ("", ""),
])
def test_bare_keeps_only_a_parameter_close(statement, expected):
    assert gate._bare(statement) == expected


def test_bare_old_and_recording_modes():
    """False is the strip before this row; a list records "brace" only
    where the two strips differ and returns the old one."""
    old = "git commit ${F"

    def off():
        gate._BRACE_KEEP.set(False)
        return gate._bare("git commit ${F}")

    assert contextvars.copy_context().run(off) == old
    seen = []

    def recording():
        gate._BRACE_KEEP.set(seen)
        return (gate._bare("git commit ${F}"),
                gate._bare("{ git commit -n }"))

    assert contextvars.copy_context().run(recording) == (
        old, "git commit -n")
    assert seen == ["brace"]


def test_the_braced_walk_is_skipped_with_no_trailing_reference(
        tmp_path, monkeypatch):
    """A command with no statement ending in `${NAME}` is walked once at
    this layer (its answer is the answer before this row exactly)."""
    caller, _rc_common = _repos(tmp_path)
    calls = []
    real = gate._bypass_targets_wrapped

    def wrapped(command, cwd):
        mode = gate._BRACE_KEEP.get()
        calls.append(mode if isinstance(mode, bool) else "recording")
        return real(command, cwd)

    monkeypatch.setattr(gate, "_bypass_targets_wrapped", wrapped)
    assert _names(gate._bypass_targets(
        "F=-n; git -C ../rc commit $F", caller)) == ["rc"]
    assert calls == ["recording"]
    calls.clear()
    assert _names(gate._bypass_targets(
        "F=-n; git -C ../rc commit ${F}", caller)) == ["rc"]
    assert calls == ["recording", True]


def test_the_memo_keeps_the_modes_apart():
    """One memo scope answers the recording walk and the full walk apart."""
    shape = "F=-n; git -C ../rc commit ${F}"
    seen = []

    def run():
        gate._BRACE_KEEP.set(seen)
        recording = gate._has_bypass(shape)
        gate._BRACE_KEEP.set(True)
        return recording, gate._has_bypass(shape)

    def scoped():
        return gate._memo_scope(lambda: contextvars.copy_context().run(run))

    assert contextvars.copy_context().run(scoped) == (False, True)
    assert "brace" in seen
