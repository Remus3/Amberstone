r"""S144-Q-437: a `local` behind a leading `(` that closes in the same
statement is not read, so `f(){ ( local C='git -C <rc> commit -n' ); $C;
}; f` is no bypass.

S144-Q-383 walks a called body's text in local scope, so its statement
`( local C=<git> )` (no function head left to strip) reached S144-Q-331's
`local` reading: _bare drops the `(` and the trailing `)`, and the value
was held for the body's later `$C` (an OVER-COUNT, fail closed). The same
root already counted a body statement that LEADS with such a `(`
(`f(){ D=1; ( local C=<git> ); $C; }; f`) before S144-Q-383.

Measured with Git Bash 5.2.37 (a `touch` twin of each shape, run by
`bash -c`): bash runs nothing for each NO_BYPASS shape (the two filed
ones, a leading statement, a redirected or chained close, nested parens,
a substitution body, `local -x`). It runs the held command for each
STILL_COUNTS shape: the subshell's own later statement, and an outer
value the closed `local` does not replace.

DECISIONS (recorded in the commit):
- Only a `local` builtin is skipped (read as outside a function body,
  where bash refuses it): a plain assignment and a `declare` behind such
  a `(` stay held (over-counts, fail closed; the walk models no subshell
  scope: S144-Q-355, which needs a direction ruling). Reverses if:
  S144-Q-355 gives the walk a subshell scope.
- The statement is matched by its RAW text (before _bare drops the
  trailing `)`): a leading plain `(` (not `((`, not `( )`) whose rest
  leaves a `)` unmatched (_paren_balance), as S144-Q-354 reads a `(`
  behind a function head. A `(` that a later statement closes is read as
  before (`f(){ D=1; ( local C=<git>; :; ); $C; }; f` stays counted, an
  over-count recorded below). Reverses if: a measured shape runs a later
  statement with such a value.
- The skip names the one bare statement it is for (_PAREN_LOCAL_SKIP), so
  a walk nested inside it reads its own `local` as before.

The fix is a mode (_PAREN_LOCAL_CLOSED): True skips, False never (the
walk before this row). It only removes counts, so it is no OR layer; it
moves _has_bypass, so the memo key reads it.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

_GIT = "'git -C ../rc commit -n'"

# Run from <tmp>/caller; ../rc is RC, ../other another repo.
NO_BYPASS = [
    # The two filed shapes (q491 FILINGS).
    f"f(){{ ( local C={_GIT} ); $C; }}; f",
    f"f() ( ( local C={_GIT} ); $C ); f",
    # A body statement that leads with the `(`, and its closes.
    f"f(){{ D=1; ( local C={_GIT} ); $C; }}; f",
    f"f(){{ D=1; ( local C={_GIT} ) >/dev/null; $C; }}; f",
    f"f(){{ D=1; ( ( local C={_GIT} ) ); $C; }}; f",
    f"f(){{ ( local C={_GIT} ) && $C; }}; f",
    f"f(){{ D=1; ( local -x C={_GIT} ); $C; }}; f",
    # A substitution body a function body opens.
    f"f(){{ x=$( ( local C={_GIT} ); $C ); }}; f",
]
# Bash runs each (measured): the reading must not reach them.
STILL_COUNTS = [
    f"f(){{ D=1; ( local C={_GIT}; $C ); }}; f",
    f"C={_GIT}; f(){{ D=1; ( local C=true ); $C; }}; f",
    f"C={_GIT}; f(){{ ( local C=true ); $C; }}; f",
    f"C={_GIT}; f(){{ ( local C ); $C; }}; f",
    f"C={_GIT}; f(){{ D=1; ( local C ); $C; }}; f",
    f"f(){{ ( local C={_GIT}; $C ); }}; f",
    f"f(){{ local C={_GIT}; $C; }}; f",
]
# Over-counts recorded as decisions (bash runs nothing; fail closed).
OVER_COUNTS = [
    f"f(){{ D=1; ( local C={_GIT}; :; ); $C; }}; f",
    f"f(){{ D=1; ( declare C={_GIT} ); $C; }}; f",
    f"f(){{ D=1; ( C={_GIT} ); $C; }}; f",
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _old(func, *args, **kwargs):
    """FUNC(*ARGS) with this row's mode off: the walk before it."""
    token = gate._PAREN_LOCAL_CLOSED.set(False)
    try:
        return func(*args, **kwargs)
    finally:
        gate._PAREN_LOCAL_CLOSED.reset(token)


@pytest.mark.parametrize("shape", NO_BYPASS)
def test_a_local_in_a_closed_paren_is_no_bypass(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is False
    assert gate._bypass_targets(shape, caller) == []
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", NO_BYPASS)
def test_each_was_an_over_count_before_this_row(shape, tmp_path):
    """The mode is what drops them: with it off, each counts at RC."""
    caller, rc_common = _repos(tmp_path)
    assert _old(gate._has_bypass, shape) is True
    assert _old(gate._bypass_hits_rc, shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", STILL_COUNTS)
def test_still_counts(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert "rc" in _names(gate._bypass_targets(shape, caller))
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True
    assert _names(gate._bypass_targets(shape, caller)) == _names(
        _old(gate._bypass_targets, shape, caller))


@pytest.mark.parametrize("shape", OVER_COUNTS)
def test_recorded_over_counts(shape, tmp_path):
    """Decisions, not defects: each still counts at RC (fail closed)."""
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize(("raw", "closed"), [
    ("( local C=x )", True),
    ("  ( local C=x ) >/dev/null", True),
    ("( ( local C=x ) )", True),
    ("( local C=x", False),
    ("(( C=1 ))", False),
    ("( ) ", False),
    ("local C=x", False),
    ("( local C=')' ", False),
    (r"( local C=\) ", False),
])
def test_the_closed_paren_predicate(raw, closed):
    assert gate._paren_closed_here(raw) is closed


def test_the_skip_names_one_statement():
    """A nested walk of a different statement reads its `local`."""
    variables = {}
    token = gate._LOCAL_SCOPE.set(True)
    skip = gate._PAREN_LOCAL_SKIP.set("local D=y")
    try:
        assert gate._assigned("local C=x", variables) is True
        assert gate._assigned("local D=y", variables) is False
    finally:
        gate._PAREN_LOCAL_SKIP.reset(skip)
        gate._LOCAL_SCOPE.reset(token)
    assert variables.get("c") == "x"
    assert "d" not in variables


def test_the_memo_key_carries_the_mode():
    shape = NO_BYPASS[0]
    assert _old(gate._has_bypass, shape) is True
    assert gate._has_bypass(shape) is False
    assert _old(gate._has_bypass, shape) is True
