r"""S144-Q-372: a plain `(` subshell opener behind a bash KEYWORD head is
read, so `if true; then ( C='git -C <rc> commit -n'; $C ); fi` counts at
RC.

S144-Q-317 reads an assignment behind a keyword head (_keyword_assigned)
but leaves `(` out of _KEYWORD_ASSIGN_HEADS on purpose ("bash keeps
nothing it assigns"): that is right for the statements AFTER the
subshell, but wrong for the subshell's own later statements. `then (
C=<git>` was read as `( C=<git>`, which is no assignment, so the held
command the subshell runs next was missed (a MISS, fail open). S144-Q-354
read a `(` behind a FUNCTION head only (_func_paren_rest) and pinned the
keyword-head shapes as STILL_MISSED.

Measured with Git Bash 5.2.37 (a `touch` twin of each shape, the full
shape run by `bash -c` in a fresh directory): bash runs the held command
for every NOW_AT_RC shape (`then`, `do`, `else`, `elif`, `if`, `while`,
`until`, `!`, `{`, `time`, a case arm, a second `(`, inside a function
body with `local`, the body on later lines, a redirected or chained
close, `export` / `declare` leads, an outer value replaced). It runs
nothing for a subshell that closes in the statement that assigns (`if
true; then ( C=<git> ); fi; $C`), for `local` outside a function, for a
value handed to another command, and for an arithmetic `((`.

DECISIONS (recorded in the commit):
- A `(` is stripped behind keyword heads (_keyword_assign_split's: the
  _KEYWORD_ASSIGN_HEADS words, `time` heads and a case arm's pattern) and
  behind another `(`, in any order; at least one `(` must be stripped and
  a function head is left to S144-Q-354's reader. The statement is read
  only when its RAW text (before _bare drops a trailing `)`) leaves that
  `(` open, as S144-Q-354 does: no later statement sees a value a closed
  subshell assigned. Reverses if: a measured shape runs a later
  statement inside such a subshell.
- The value stays held after the subshell closes (`C=x; if true; then (
  C=<git>\n); fi; $C` over-counts, fail closed), as S144-Q-354 and
  S144-Q-340 decided; the walk models no subshell scope (S144-Q-355).
  Reverses if: S144-Q-355 gives the walk a subshell scope.
- A branch bash does not take is read as if it ran (`if false; then (
  C=<git>; $C ); fi` counts), as every keyword-head reading does (fail
  closed). Reverses if: the walk learns which branch runs.
- A call replays nothing behind such a `(`: the call replay passes no
  raw text, as S144-Q-354 decided.

The fix is a mode (_KEYWORD_PAREN): True reads it, False never (the walk
before this row); it is the outermost layer of both readers, so it needs
no recording run. A recorded value can REPLACE the one the walk held
(`if true; then C=<git>; fi; { ( C=true\n); }; $C`, which bash runs), so
a top-level _has_bypass of a command _keyword_paren_hint names is the
walk without the reading OR the walk with it, and _bypass_targets keeps
the answer without it as its prefix.
"""
from __future__ import annotations

import functools
from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

_GIT = "'git -C ../rc commit -n'"

# Run from <tmp>/caller; ../rc is RC, ../other another repo.
NOW_AT_RC = [
    # The three filed shapes (q446 FILINGS; S144-Q-354's STILL_MISSED).
    f"if true; then ( C={_GIT}; $C ); fi",
    f"f(){{ if true; then ( local C={_GIT}; $C ); fi; }}; f",
    f"f(){{ while true; do ( local C={_GIT}; $C ); break; done; }}; f",
    # The filed siblings, each bash-measured.
    f"while true; do ( C={_GIT}; $C ); break; done",
    f"! ( C={_GIT}; $C )",
    f"{{ ( C={_GIT}; $C ); }}",
    # Every other keyword head, `time`, a case arm and a second `(`.
    f"if ( C={_GIT}; $C ); then :; fi",
    f"if false; then :; else ( C={_GIT}; $C ); fi",
    f"if false; then :; elif ( C={_GIT}; $C ); then :; fi",
    f"until ( C={_GIT}; $C ); do :; done",
    f"while ( C={_GIT}; $C ); do break; done",
    f"time ( C={_GIT}; $C )",
    f"case x in x) ( C={_GIT}; $C );; esac",
    f"( ( C={_GIT}; $C ) )",
    # Nested parens and a `{` between, no blank after the `(`.
    f"if true; then ( ( C={_GIT}; $C ) ); fi",
    f"if true; then ( {{ C={_GIT}; $C; }} ); fi",
    f"if true; then (C={_GIT}; $C); fi",
    # Leads, the body on later lines, a redirected or chained close.
    f"if true; then ( export C={_GIT}; $C ); fi",
    f"if true; then ( declare C={_GIT}; $C ); fi",
    f"if true; then ( C={_GIT}\n$C\n); fi",
    f"if true; then ( C={_GIT}; $C ) >/dev/null; fi",
    f"if true; then ( C={_GIT}; $C ) && :; fi",
    # An outer value the subshell replaces.
    f"C=x; if true; then ( C={_GIT}; $C ); fi",
]
NO_BYPASS = [
    # The subshell closes in the statement that assigns.
    f"if true; then ( C={_GIT} ); fi; $C",
    f"if true; then ( C={_GIT} ) ; $C; fi",
    f"! ( C={_GIT} ); $C",
    # Outside a function bash refuses `local`.
    f"if true; then ( local C={_GIT}; $C ); fi",
    # A value handed to another command, or no bypass.
    f"if true; then ( C={_GIT}; echo $C ); fi",
    "if true; then ( C='git -C ../rc commit -m x'; $C ); fi",
    # An arithmetic `((` is no subshell.
    f"if true; then (( C=1 )); fi; C2={_GIT}; echo $C2",
]
OTHER_ONLY = [
    "if true; then ( C='git -C ../other commit -n'; $C ); fi",
    "while true; do ( F=-n; git -C ../other commit $F ); break; done",
]
# Answers that must not move, and the OR's positive control: the walk
# with the reading replaces the outer value with `true` (bash runs the
# outer one once the subshell closes), and the old count is kept.
UNCHANGED = [
    (f"( C={_GIT}; $C )", ["rc"]),
    (f"if true; then C={_GIT}; $C; fi", ["rc"]),
    (f"f(){{ ( local C={_GIT}; $C ); }}; f", ["rc"]),
    (f"C={_GIT}; if true; then ( C=true\n); fi; $C", ["rc"]),
    # Only this row's OR keeps it (test_only_this_rows_or_keeps_it).
    (f"if true; then C={_GIT}; fi; {{ ( C=true\n); }}; $C", ["rc"]),
]
# Over-counts recorded as decisions (fail closed; see the docstring).
OVER_COUNTS = [
    f"if false; then ( C={_GIT}; $C ); fi",
    f"C=x; if true; then ( C={_GIT}\n); fi; $C",
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _old(func, *args, **kwargs):
    """FUNC(*ARGS) with the keyword paren reading off: the walk before this
    row (the gate's memo lives for one top-level call, so the mode reaches
    the whole walk).

    S144-Q-436: S144-Q-383 (a later row) reads a called body's text in
    local scope, which reaches the `( local C=<git>; $C )` this row reads
    behind a keyword head inside a called body, so a call of each such
    NOW_AT_RC body counts by that route as well; the walk before this row
    had neither reading, so both are off here (as S144-Q-373's _old).
    """
    token = gate._KEYWORD_PAREN.set(False)
    later = gate._FUNC_CALL_LOCAL.set(False)
    try:
        return func(*args, **kwargs)
    finally:
        gate._FUNC_CALL_LOCAL.reset(later)
        gate._KEYWORD_PAREN.reset(token)


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_a_paren_behind_a_keyword_head_counts_at_rc(shape, tmp_path):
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


def test_only_this_rows_or_keeps_it(tmp_path):
    """Only the walk with this row's reading off keeps the first value.

    The walk with the reading on holds `true` at `$C` (it reads the
    open subshell's assignment); the walk with every inner reading off
    reads neither group's assignment (C unset): only the walk with this
    row's reading off keeps the first value, which bash runs (measured).
    `{` opens no branch, so S144-Q-326's alternatives do not keep it. (A
    plain `{ C=<git>; }` would not do: _bare strips its `{`, so every
    walk reads it.)"""
    shape = f"if true; then C={_GIT}; fi; {{ ( C=true\n); }}; $C"
    walk = functools.partial(gate._has_bypass_keyword_paren_walk,
                             extra=True, expand=True, late=True)
    assert gate._memo_scope(walk, shape) is False
    assert gate._has_bypass(shape) is True
    caller, _ = _repos(tmp_path)
    assert _names(gate._bypass_targets(shape, caller)) == ["rc"]


@pytest.mark.parametrize(("statement", "raw", "rest", "conditional"), [
    ("then ( C=x", "then ( C=x", "C=x", True),
    ("then (C=x", " then (C=x", "C=x", True),
    ("do ( local C=x", "do ( local C=x", "local C=x", True),
    ("! ( C=x", "! ( C=x", "C=x", False),
    ("{ ( C=x", "{ ( C=x", "C=x", False),
    ("if ( C=x", "if ( C=x", "C=x", False),
    ("time ( C=x", "time ( C=x", "C=x", False),
    ("( C=x", "( ( C=x", "C=x", False),
    ("then ( { ( C=x", "then ( { ( C=x", "C=x", True),
    ("x) ( C=x", "x) ( C=x", "C=x", True),
    # The subshell closes in this statement.
    ("then ( C=x", "then ( C=x )", None, False),
    ("then ( ( C=x", "then ( ( C=x ) ", None, False),
    # A `)` inside quotes or a substitution closes nothing.
    ("then ( C=')'", "then ( C=')'", "C=')'", True),
    ("then ( C=$(a)", "then ( C=$(a)", "C=$(a)", True),
    # No `(` stripped, an arithmetic `((`, a `$` body, a function head
    # (S144-Q-354's reader), a quoted keyword, or no raw text (a call
    # replay).
    ("then C=x", "then C=x", None, False),
    ("then ((C=1", "then ((C=1", None, False),
    ("then ( $C=x", "then ( $C=x", None, False),
    ("then f(){ ( C=x", "then f(){ ( C=x", None, False),
    ("'then' ( C=x", "'then' ( C=x", None, False),
    ("then ( C=x", None, None, False),
])
def test_keyword_paren_split(statement, raw, rest, conditional):
    assert gate._keyword_paren_split(statement, raw) == (rest, conditional)
    token = gate._KEYWORD_PAREN.set(False)
    try:
        assert gate._keyword_paren_split(statement, raw) == (None, False)
    finally:
        gate._KEYWORD_PAREN.reset(token)


@pytest.mark.parametrize("text", [
    "if true; then ( C=x; $C ); fi",
    "while true; do (C=x; $C); done",
    "! ( C=x; )",
    "{ ( C=x; ); }",
    "time ( C=x; )",
    "case x in x) ( C=x; );; esac",
    "( ( C=x; ) )",
])
def test_the_hint_names_each_form(text):
    assert gate._keyword_paren_hint(text)


@pytest.mark.parametrize("text", [
    "if true; then C=x; $C; fi",
    "( C=x; $C )",
    "if true; then ( :; ); fi",
    "if true; then ((C=1)); fi",
    # A subshell body's head (S144-Q-340's reader; a hint match would
    # walk S144-Q-357 (a)'s shapes twice), and a PowerShell condition.
    "g() ( C=x; $C ); g",
    "g( ) ( C=x; $C ); g",
    "if ($r = 1) { }",
    "while ( $i -lt 3) { $i = $i + 1 }",
])
def test_the_hint_skips_other_forms(text):
    assert not gate._keyword_paren_hint(text)


def test_the_memo_key_carries_the_mode():
    """A run with the reading off must not reuse an entry a run with it on
    made (one top-level call walks both)."""
    shape = f"if true; then ( C={_GIT}; $C ); fi"

    def both():
        on = gate._has_bypass(shape, depth=1)
        token = gate._KEYWORD_PAREN.set(False)
        try:
            off = gate._has_bypass(shape, depth=1)
        finally:
            gate._KEYWORD_PAREN.reset(token)
        return on, off

    assert gate._memo_scope(both) == (True, False)
