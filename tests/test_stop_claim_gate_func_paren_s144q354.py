r"""S144-Q-354: a plain `(` subshell opener behind a bash function head is
read, so `f(){ ( local C='git -C <rc> commit -n'; $C ); }; f` counts at
RC.

S144-Q-318 strips a function head (and S144-Q-340 a subshell body's
head) before it reads a head-glued assignment, and S144-Q-331 reads
`local` inside a function body, but neither stripped a plain `(` after
the head: `f(){ ( local C=<git>` was read as `( local C=<git>`, which is
no assignment, so the held command the subshell runs next was missed (a
MISS, fail open). A `(` that LEADS a statement inside a body was already
read (`f(){ D=1; ( local C=<git>; $C ); }; f` counted at the base):
_bare strips it there.

Measured with Git Bash 5.2.37 (a `touch` twin of each shape, the full
Git Bash path): bash runs the held command for every NOW_AT_RC shape
(each head spelling, nested parens, a `{` or `!` head between, a `time`
head before, `local` options and leads, a redirected or chained close,
the body on later lines). It runs nothing for `local` outside a
function, for `local -p`, for a subshell that closes in the statement
that assigns (`f(){ ( local C=<git> ); $C; }; f`), and for `f(){ (
C=<git> ); }; f; $C`.

DECISIONS (recorded in the commit):
- A `(` is stripped only once a function head has been (heads, keyword
  heads and `(` in any order after that), so `( local C=<git>; $C )`
  outside a function stays uncounted, as S144-Q-340 pinned. A plain
  assignment behind it is read as a `local` is (the subshell's later
  statements run with it), and both stay held after the subshell closes
  (`f(){ ( C=<git>\n); }; f; $C` over-counts, fail closed, as S144-Q-340
  decided for a subshell body). Alternative: read `local` only. Rejected:
  bash runs `f(){ ( C=<git>; $C ); }; f` too, and the gate models no
  subshell scope for either (S144-Q-355). Reverses if: S144-Q-355 gives
  the walk a subshell scope.
- A `(` that closes in the statement it opens (its raw text, before
  _bare drops the trailing `)`, leaves a `)` unmatched past the strip)
  is not read: no later statement sees its value. Reverses if: a
  measured shape runs a later statement inside such a subshell.
- A call replays nothing behind such a `(` (bash keeps nothing a
  subshell assigns, as S144-Q-340 decided): _func_replay passes no raw
  text, so the reading is off there.
- Not read (filed, a different reader): a plain `(` behind a bash KEYWORD
  head (`if true; then ( C=<git>; $C ); fi`, and inside a body `f(){ if
  true; then ( local C=<git>; $C ); fi; }; f`): _keyword_assign_rest
  leaves `(` out on purpose (S144-Q-317), and bash runs both (S144-Q-372,
  since closed by its _KEYWORD_PAREN reading: CLOSED_BY_Q372).

The fix is a mode (_FUNC_PAREN): True reads it, False never (the walk
before this row); it is the outermost layer of both readers, so it needs
no recording run. A recorded value can REPLACE the one the walk held
(`C=<git>; f(){ ( local C=true\n); }; f; $C`, which bash runs), so a
top-level _has_bypass of a command _func_paren_hint names is the walk
without the reading OR the walk with it, and _bypass_targets keeps the
answer without it as its prefix.
"""
from __future__ import annotations

import functools
from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

_GIT = "'git -C ../rc commit -n'"

# Run from <tmp>/caller; ../rc is RC, ../other another repo.
NOW_AT_RC = [
    # The two filed shapes (q435 FILINGS).
    f"f(){{ ( local C={_GIT}; $C ); }}; f",
    f"f() ( ( local C={_GIT}; $C ) ); f",
    # Every `{` head spelling, and no blank after the `(`.
    f"f() {{ ( local C={_GIT}; $C ); }}; f",
    f"function f {{ ( local C={_GIT}; $C ); }}; f",
    f"function f() {{ ( local C={_GIT}; $C ); }}; f",
    f"f(){{ (local C={_GIT}; $C); }}; f",
    # Nested parens, and heads between or before.
    f"f(){{ ( ( local C={_GIT}; $C ) ); }}; f",
    f"f(){{ {{ ( local C={_GIT}; $C ); }}; }}; f",
    f"f(){{ ( {{ local C={_GIT}; $C; }} ); }}; f",
    f"f(){{ ! ( local C={_GIT}; $C ); }}; f",
    f"time f(){{ ( local C={_GIT}; $C ); }}; f",
    # Options and leads.
    f"f(){{ ( local -x C={_GIT}; $C ); }}; f",
    f"f(){{ ( builtin local C={_GIT}; $C ); }}; f",
    # The body on later lines, a redirected or chained close.
    f"f(){{ ( local C={_GIT}\n$C\n); }}; f",
    f"f(){{ ( local C={_GIT}; $C ) >/dev/null; }}; f",
    f"f(){{ ( local C={_GIT}; $C ) && :; }}; f",
]
# S144-Q-436: S144-Q-383's called-body `local` reading holds a value a
# closed subshell assigned, so these two count (over-counts, fail closed).
# Strict xfails until S144-Q-437 fixes the gate; an XPASS means it landed:
# drop the mark. Reverses if: bash is measured running either one.
_Q437 = pytest.mark.xfail(
    strict=True, reason="S144-Q-437: S144-Q-383 reads a `local` a closed "
    "subshell assigned in a called body")
NO_BYPASS = [
    # The subshell closes in the statement that assigns.
    pytest.param(f"f(){{ ( local C={_GIT} ); $C; }}; f", marks=_Q437),
    f"f(){{ ( local C={_GIT} ) ; }}; f; $C",
    f"f(){{ ( C={_GIT} ); }}; f; $C",
    pytest.param(f"f() ( ( local C={_GIT} ); $C ); f", marks=_Q437),
    # Outside a function bash refuses `local`.
    f"( local C={_GIT}; $C )",
    f"f(){{ :; }}; ( local C={_GIT}; $C )",
    # Print mode, a value that is no bypass, or handed to another command.
    f"f(){{ ( local -p C={_GIT}; $C ); }}; f",
    "f(){ ( local C='git -C ../rc commit -m x'; $C ); }; f",
    f"f(){{ ( local C={_GIT}; echo $C ); }}; f",
    # An arithmetic `((` is no subshell.
    f"f(){{ (( 1 )); }}; local C={_GIT}; $C",
]
OTHER_ONLY = [
    "f(){ ( local C='git -C ../other commit -n'; $C ); }; f",
    "f(){ ( F=-n; git -C ../other commit $F ); }; f",
]
# Answers that must not move, and the OR's positive control: the walk
# with the reading replaces the outer value with `true` (bash runs the
# outer one once the subshell closes), and the old count is kept.
UNCHANGED = [
    (f"f(){{ D=1; ( local C={_GIT}; $C ); }}; f", ["rc"]),
    (f"f(){{ ( C={_GIT}; $C ); }}; f", ["rc"]),
    (f"f(){{ local C={_GIT}; $C; }}; f", ["rc"]),
    (f"C={_GIT}; f(){{ ( local C=true\n); }}; f; $C", ["rc"]),
    # Only this row's OR keeps it (test_only_this_rows_or_keeps_it).
    (f"f(){{ C={_GIT}; }}; f; g(){{ ( C=true\n); }}; g; $C", ["rc"]),
]
# Over-counts recorded as decisions (fail closed; see the docstring).
OVER_COUNTS = [
    f"f(){{ ( local C={_GIT}; $C ); }}",
    f"f(){{ ( C={_GIT}\n); }}; f; $C",
]
# Filed, not this reader: closed by S144-Q-372 (_KEYWORD_PAREN), so each
# counts with that mode on and is still a miss with it off.
CLOSED_BY_Q372 = [
    f"if true; then ( C={_GIT}; $C ); fi",
    f"f(){{ if true; then ( local C={_GIT}; $C ); fi; }}; f",
    f"f(){{ while true; do ( local C={_GIT}; $C ); break; done; }}; f",
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _old(func, *args, **kwargs):
    """FUNC(*ARGS) with the paren reading off: the walk before this row
    (the gate's memo lives for one top-level call, so the mode reaches
    the whole walk).

    S144-Q-436: S144-Q-383 (a later row) reads a called body's text in
    local scope, which reaches the `( local C=<git>; $C )` this row reads
    behind a function head, so a call of each NOW_AT_RC body counts by
    that route as well; the walk before this row had neither reading, so
    both are off here (as S144-Q-373's _old).
    """
    token = gate._FUNC_PAREN.set(False)
    later = gate._FUNC_CALL_LOCAL.set(False)
    try:
        return func(*args, **kwargs)
    finally:
        gate._FUNC_CALL_LOCAL.reset(later)
        gate._FUNC_PAREN.reset(token)


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_a_paren_behind_a_head_counts_at_rc(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert "rc" in _names(gate._bypass_targets(shape, caller))
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_each_new_count_was_a_miss_before_this_row(shape, tmp_path):
    """The reading is what counts them: with it off, none counts."""
    caller, rc_common = _repos(tmp_path)
    assert _old(gate._has_bypass, shape) is False
    assert _old(gate._bypass_targets, shape, caller) == []
    assert _old(gate._bypass_hits_rc, shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", NOW_AT_RC)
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


@pytest.mark.parametrize("shape", CLOSED_BY_Q372)
def test_filed_misses_closed_by_q372(shape):
    """S144-Q-372's reading counts them; without it, still a miss.

    S144-Q-436: S144-Q-383's later called-body `local` reading reaches
    the two bodies here by a second route, so it is off too (the walk
    S144-Q-372 changed had neither reading).
    """
    assert gate._has_bypass(shape) is True
    token = gate._KEYWORD_PAREN.set(False)
    later = gate._FUNC_CALL_LOCAL.set(False)
    try:
        assert gate._has_bypass(shape) is False
        assert _old(gate._has_bypass, shape) is False
    finally:
        gate._FUNC_CALL_LOCAL.reset(later)
        gate._KEYWORD_PAREN.reset(token)


def test_only_this_rows_or_keeps_it(tmp_path):
    """Every inner OR's mode-off run reads neither head-glued statement
    (C unset), the walk with them on reads both (C=true last: a call
    replays nothing behind the `(`): only the walk with this row's
    reading off keeps `f`'s value, which bash runs (measured). The
    UNCHANGED `local` control is kept by S144-Q-331's OR as well."""
    shape = f"f(){{ C={_GIT}; }}; f; g(){{ ( C=true\n); }}; g; $C"
    walk = functools.partial(gate._has_bypass_func_paren_walk, extra=True,
                             expand=True, late=True)
    assert gate._memo_scope(walk, shape) is False
    assert gate._has_bypass(shape) is True
    caller, _ = _repos(tmp_path)
    assert _names(gate._bypass_targets(shape, caller)) == ["rc"]


@pytest.mark.parametrize(("statement", "raw", "rest"), [
    ("f(){ ( local C=x", "f(){ ( local C=x", "local C=x"),
    ("f(){ (local C=x", " f(){ (local C=x", "local C=x"),
    ("f() ( ( C=x", "f() ( ( C=x", "C=x"),
    ("f(){ { ( ! ( C=x", "f(){ { ( ! ( C=x", "C=x"),
    ("time f(){ ( C=x", "time f(){ ( C=x", "C=x"),
    # The subshell closes in this statement.
    ("f(){ ( local C=x", "f(){ ( local C=x )", None),
    ("f(){ ( ( C=x", "f(){ ( ( C=x ) ", None),
    # A `)` inside quotes or a substitution closes nothing.
    ("f(){ ( C=')'", "f(){ ( C=')'", "C=')'"),
    ("f(){ ( C=$(a)", "f(){ ( C=$(a)", "C=$(a)"),
    # No `(` stripped, none before a head, an arithmetic `((`, a `$`
    # body, a reserved name, or no raw text (a call replay).
    ("f(){ local C=x", "f(){ local C=x", None),
    ("( f(){ C=x", "( f(){ C=x", None),
    ("f(){ ((C=1", "f(){ ((C=1", None),
    ("f(){ ( $C=x", "f(){ ( $C=x", None),
    ("if(){ ( C=x", "if(){ ( C=x", None),
    ("f(){ ( C=x", None, None),
])
def test_func_paren_rest(statement, raw, rest):
    assert gate._func_paren_rest(statement, raw) == rest
    token = gate._FUNC_PAREN.set(False)
    try:
        assert gate._func_paren_rest(statement, raw) is None
    finally:
        gate._FUNC_PAREN.reset(token)


@pytest.mark.parametrize("text", [
    "f(){ ( local C=x; $C ); }; f",
    "f() ( ( C=x ) )",
    "function f { (C=x); }",
    "f(){ ! ( C=x; ); }",
])
def test_the_hint_names_each_form(text):
    assert gate._func_paren_hint(text)


@pytest.mark.parametrize("text", [
    "f(){ local C=x; $C; }; f",
    "( C=x; $C )",
    "f(){ ( :; ); }; f",
    "f(){ ((C=1)); }",
])
def test_the_hint_skips_other_forms(text):
    assert not gate._func_paren_hint(text)


def test_the_memo_key_carries_the_mode():
    """A run with the reading off must not reuse an entry a run with it on
    made (one top-level call walks both).

    S144-Q-436: both runs read with S144-Q-383's called-body `local`
    reading off, which counts the shape by a second route; only this
    row's mode then differs between them.
    """
    shape = f"f(){{ ( local C={_GIT}; $C ); }}; f"

    def both():
        on = gate._has_bypass(shape, depth=1)
        token = gate._FUNC_PAREN.set(False)
        try:
            off = gate._has_bypass(shape, depth=1)
        finally:
            gate._FUNC_PAREN.reset(token)
        return on, off

    later = gate._FUNC_CALL_LOCAL.set(False)
    try:
        assert gate._memo_scope(both) == (True, False)
    finally:
        gate._FUNC_CALL_LOCAL.reset(later)
