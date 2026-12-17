r"""S144-Q-377: a call inside `( ... )` in a case arm is read, so `g(){ $C;
}; C='git -C <rc> commit -n'; case x in x) (g);; esac` counts at RC.

S144-Q-357 (c) reads a function called inside `( ... )` by dropping the
keyword heads in front of the `(` (_paren_heads_past), but a case arm's
pattern (`case x in x)`, or `x)` opening a later arm) is not one of them,
and _past_heads reads the `(g)` behind it as a SECOND arm pattern, so it
strips nothing at all: no `(` opened the statement, the arm's `)` was read
as the first unmatched close, and the body walk never ran (a MISS, fail
open).

Measured with Git Bash 5.2.37 (a `touch RAN` twin of each shape, each from
a file in a fresh directory): bash runs the held command for every
NOW_AT_RC shape below (the filed shape, `x )`, the optional `(x)` paren, a
later arm, `!` / `time` / `{` behind the arm, `x|y)`, a blank before `;;`,
a newline instead of `;;`, an arm on its own line, `&` after the `)`, a
case inside an `if`, a subshell-bodied callee). It runs nothing for a case
PATTERN `(g)` (`case x in (g) true;; esac`, `case g in (g) true;;
esac`). `case x in y) (g);; esac` (the pattern does not match) and `(echo)
(g)` (a syntax error) run nothing and are counted (OVER_COUNTS).
`case x in x)(g);; esac` RAN and is still missed (STILL_MISSED, filed as
S144-Q-403: a glued arm close is no head anywhere in the gate, so even
`case x in x)git -C <rc> commit -n;; esac` is missed).

DECISIONS (recorded in the commit):
- A new mode, _PAREN_CASE_ARM (True reads it; False never: the walk
  before this row). Under it _paren_heads_past also drops a case arm's
  pattern (_case_arm_end, read only where _case_arm_is_syntax says the
  close is bash's, as _keyword_assign_split reads one), in any order with
  the keyword heads, when a word opening with `(` follows: `x) (g)`, `x)
  ! (g)`, `x) { (g)`. A pattern `(g)` with no `(` word behind it is left
  as it was.
- The arm's `)` is then no longer tracked as a close (_paren_track reads
  the text past it), as bash reads it.
- The OUTERMOST layer of both readers: a top-level _has_bypass of a
  command _paren_case_arm_hint names is the walk without the reading OR
  the walk with it, and _bypass_targets keeps the answer without it as
  its prefix.
- A case arm is conditional and its pattern is not matched here, so a
  call in an arm that does not match counts (fail closed), as `case x in
  y) $C;; esac` already does; a `P) (g)` statement outside a case (a
  bash syntax error) counts too.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

_GIT = "'git -C ../rc commit -n'"
_SET = f"C={_GIT}; "
_G = "g(){ $C; }; " + _SET

# Run from <tmp>/caller; ../rc is RC, ../other another repo.
NOW_AT_RC = [
    # The filed shape (q452 FILINGS, q357 (c) STILL_MISSED).
    _G + "case x in x) (g);; esac",
    # A lone `)`, the optional `(` of the pattern, a later arm.
    _G + "case x in x ) (g);; esac",
    _G + "case x in (x) (g);; esac",
    _G + "case x in y) true;; x) (g);; esac",
    # A keyword head or a group behind the arm.
    _G + "case x in x) ! (g);; esac",
    _G + "case x in x) time (g);; esac",
    _G + "case x in x) { (g); };; esac",
    # A pattern list, a blank before `;;`, `&` after the `)`.
    _G + "case x in x|y) (g);; esac",
    _G + "case x in x) (g) ;; esac",
    _G + "case x in x) (g)& wait;; esac",
    # Newline breaks.
    _G + "case x in x) (g)\nesac",
    _G + "case x in\nx) (g);;\nesac",
    # Inside an `if`; a subshell-bodied callee.
    _G + "if true; then case x in x) (g);; esac; fi",
    "g() ( $C ); " + _SET + "case x in x) (g);; esac",
]
NO_BYPASS = [
    # A case pattern calls nothing.
    _G + "case x in (g) true;; esac",
    _G + "case g in (g) true;; esac",
    # The call before the value is set.
    "g(){ $C; }; case x in x) (g);; esac; " + _SET,
]
OTHER_ONLY = [
    "g(){ $C; }; C='git -C ../other commit -n'; case x in x) (g);; esac",
]
# Counted before this row; the answer is kept.
UNCHANGED = [
    (_G + "case x in x) ( (g) );; esac", ["rc"]),
    (_G + "case x in x) (true; g);; esac", ["rc"]),
    (_G + "case x in x) if true; then (g); fi;; esac", ["rc"]),
]
# Over-counts recorded as decisions (fail closed; see the docstring).
OVER_COUNTS = [
    # The pattern does not match (bash runs nothing).
    _G + "case x in y) (g);; esac",
    # A bash syntax error (bash runs nothing).
    _G + "(echo) (g)",
]
# A glued arm close is read as no head anywhere (filed: S144-Q-403).
STILL_MISSED = [
    _G + "case x in x)(g);; esac",
    "case x in x)git -C ../rc commit -n;; esac",
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _old(func, *args, **kwargs):
    """FUNC(*ARGS) with the case-arm reading off: the walk before."""
    token = gate._PAREN_CASE_ARM.set(False)
    try:
        return func(*args, **kwargs)
    finally:
        gate._PAREN_CASE_ARM.reset(token)


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_a_call_in_parens_in_a_case_arm_counts_at_rc(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["rc"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", NOW_AT_RC + OTHER_ONLY)
def test_each_new_count_was_a_miss_before_this_row(shape, tmp_path):
    """The reading is what counts them: with it off, none counts."""
    caller, rc_common = _repos(tmp_path)
    assert _old(gate._has_bypass, shape) is False
    assert _old(gate._bypass_targets, shape, caller) == []
    assert _old(gate._bypass_hits_rc, shape, caller, rc_common) is False


@pytest.mark.parametrize(
    "shape", NOW_AT_RC + OTHER_ONLY + OVER_COUNTS + NO_BYPASS
    + [shape for shape, _ in UNCHANGED])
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


@pytest.mark.parametrize("shape", STILL_MISSED)
def test_filed_misses_stay_open(shape):
    """Pinned so the filed row notices when it is closed."""
    assert gate._has_bypass(shape) is False


@pytest.mark.parametrize(("text", "rest"), [
    ("case x in x) (g)", "(g)"),
    ("case x in x ) (g)", "(g)"),
    ("case x in (x) (g)", "(g)"),
    ("x) (g)", "(g)"),
    ("x) ! (g)", "(g)"),
    ("then x) time (g)", "(g)"),
    ("x) { (g)", "(g)"),
    # A pattern `(g)`, nothing behind the arm, a word behind it, a
    # quoted close, a substitution close.
    ("case x in (g) true", "case x in (g) true"),
    ("case x in x)", "case x in x)"),
    ("case x in x) g", "case x in x) g"),
    ("case x in 'x)' (g)", "case x in 'x)' (g)"),
    ("$(x) (g)", "$(x) (g)"),
    # The keyword heads alone, as before.
    ("! (g)", "(g)"),
    ("echo (g)", "echo (g)"),
])
def test_paren_heads_past_drops_a_case_arm(text, rest):
    assert gate._paren_heads_past(text) == rest


@pytest.mark.parametrize("text", [
    "case x in x) (g)", "x) (g)", "x) ! (g)", "case x in (x) (g)"])
def test_paren_heads_past_keeps_the_arm_with_the_mode_off(text):
    assert _old(gate._paren_heads_past, text) == text


@pytest.mark.parametrize(("command", "hinted"), [
    (_G + "case x in x) (g);; esac", True),
    (_G + "case x in x ) (g);; esac", True),
    (_G + "case x in\nx) (g);;\nesac", True),
    # No paren call, or no arm close before one.
    (_G + "case x in x) g;; esac", False),
    (_G + "(g)", False),
    ("case x in x) (g);; esac", False),
])
def test_the_hint(command, hinted):
    assert gate._paren_case_arm_hint(command) is hinted


@pytest.mark.parametrize("shape", NOW_AT_RC + OTHER_ONLY + OVER_COUNTS)
def test_the_hint_names_every_new_count(shape):
    assert gate._paren_case_arm_hint(shape) is True


def test_the_memo_key_carries_the_mode():
    """A run with the reading off must not reuse an entry a run with it on
    made (one top-level call walks both)."""
    shape = _G + "case x in x) (g);; esac"

    def both():
        on = gate._has_bypass(shape, depth=1)
        off = _old(gate._has_bypass, shape, depth=1)
        return on, off

    assert gate._memo_scope(both) == (True, False)


def test_has_bypass_is_the_old_walk_or_the_new_one(monkeypatch):
    """Structure: the outermost layer ORs the walk off and on, and only
    walks again for a hinted command the walk off does not count."""
    walk = {"extra": True, "expand": True, "late": True}
    seen = []

    def spy(command, **kwargs):
        seen.append(gate._PAREN_CASE_ARM.get())
        return gate._PAREN_CASE_ARM.get() is True

    monkeypatch.setattr(gate, "_has_bypass_paren_case_arm_walk", spy)
    shape = _G + "case x in x) (g);; esac"
    assert gate._has_bypass_paren_case_arm(shape, **walk) is True
    assert seen == [False, True]
    seen.clear()
    assert gate._has_bypass_paren_case_arm(_G + "g", **walk) is False
    assert seen == [False]


def test_bypass_targets_runs_the_layer_off_then_on(monkeypatch, tmp_path):
    caller = (tmp_path / "caller").as_posix()
    calls = []
    real = gate._bypass_targets_func_sub_sdefs

    def spy(command, cwd):
        calls.append(gate._PAREN_CASE_ARM.get())
        return real(command, cwd)

    monkeypatch.setattr(gate, "_bypass_targets_func_sub_sdefs", spy)
    gate._bypass_targets(_G + "g", caller)
    assert calls == [False]
    calls.clear()
    gate._bypass_targets(_G + "case x in x) (g);; esac", caller)
    assert calls == [False, True]
