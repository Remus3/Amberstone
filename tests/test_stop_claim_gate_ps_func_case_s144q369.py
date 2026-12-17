r"""S144-Q-369: a call is looked up case-insensitively among the functions
a PowerShell `function` / `filter` keyword head defines, so `function f
{ $global:F='-n' }; $F='x'; F; git -C <rc> commit $F` counts at RC.

S144-Q-330's call machinery (_func_calls, _func_replay, and S144-Q-342's
body walk) looked a call up by its exact spelling. PowerShell function
names are case-insensitive, so a call spelled in another case (`F`,
`fOO`) ran the body PowerShell defined, but the gate replayed nothing and
walked no body: a value set after the definition then hid the git command
PowerShell runs (a MISS, fail open; found by S144-Q-351).

Measured with powershell.exe 5.1 (-NoProfile -Command, a `git` function
stub printing its args): every NOW_AT_RC shape ran `git -C ../rc commit
-n`, OTHER_ONLY ran it in ../other, and no NO_BYPASS shape ran a commit
with `-n`. PowerShell keeps ONE function per case-folded name: a later
definition in another case replaces the earlier one (`function f {x};
function F {-n}; f` ran `-n`). Measured with Git Bash 5.2.37 (a `git`
function stub): bash names are case-sensitive (`f(){ ...; }; F` and
`function f { ...; }; F` each ran `F: command not found`).

DECISIONS (recorded in the commit):
- A mode of its own, _FUNC_PS_CASE, with an OUTERMOST layer (the walk
  without the reading OR the walk with it; the old target list kept as
  the prefix). A replayed value can REPLACE a counted one, so the old
  answer is never dropped. Reverses if: the gate learns which shell a
  command runs in.
- Only a function a `function` / `filter` keyword head (any case) named
  is looked up so: a bash `f()` head stays exact (bash runs nothing for
  `f(){ ...; }; F`, measured). The keyword head is shared by bash
  (`function f { ...; }`), so a bash text the walk reads that way can
  over-count (OVER_COUNTS, fail closed).
- Among case variants, the one whose head came LAST is called (a later
  definition replaces an earlier one, measured); a call spelled exactly
  as a bash `f()` body that no keyword head named stays that body.
- Not this row (two other roots: the lower-case call misses too, so the
  case lookup cannot reach them): a dot-sourced call (`. F`) and a call
  inside a PowerShell `$( ... )` (STILL_MISSES).
"""
from __future__ import annotations

from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

# Run from <tmp>/caller; ../rc is RC, ../other another repo.
NOW_AT_RC = [
    # The filed shape (q443 FILINGS).
    "function f { $global:F='-n' }; $F='x'; F; git -C ../rc commit $F",
    # The heads PowerShell takes, any case.
    "Function f { $global:F='-n' }; $F='x'; F; git -C ../rc commit $F",
    "FUNCTION f { $global:F='-n' }; $F='x'; F; git -C ../rc commit $F",
    "filter f { $global:F='-n' }; $F='x'; F; git -C ../rc commit $F",
    "function f() { $global:F='-n' }; $F='x'; F; git -C ../rc commit $F",
    "function f($k) { $global:F='-n' }; $F='x'; F 1; "
    "git -C ../rc commit $F",
    "function Foo { $global:F='-n' }; $F='x'; fOO; git -C ../rc commit $F",
    "function f { $global:F='-n' }; $F='x'; & F; git -C ../rc commit $F",
    "function f { $global:F='-n' }; $F='x'; F | Out-Null; "
    "git -C ../rc commit $F",
    # The same root through S144-Q-342: the body walked at the call.
    "function f { git -C ../rc commit $F }; $F='-n'; F",
    # A call inside a called body.
    "function p { $global:F='-n' }; function q { P }; $F='x'; q; "
    "git -C ../rc commit $F",
    "function p { $global:F='-n' }; function Q { P }; $F='x'; q; "
    "git -C ../rc commit $F",
    # A later definition in another case replaces the earlier one.
    "function f { $global:F='x' }; function F { $global:F='-n' }; $F='x'; "
    "f; git -C ../rc commit $F",
    # Siblings (the same exact-spelling lookup): a body walked for a call
    # inside `( ... )` (S144-Q-357 (c)) or a substitution (S144-Q-343),
    # whose lower-case twins counted before this row.
    "function f { git -C ../rc commit $F }; $F='-n'; (F)",
    "function f { git -C ../rc commit $F }; $F='-n'; $y=$(F)",
    "function p { git -C ../rc commit $F }; function q { P }; $F='-n'; "
    "$y=$(Q)",
    "function p { git -C ../rc commit $F }; function q { P }; $F='-n'; "
    "$y=$(q)",
]
OTHER_ONLY = [
    "function f { $global:F='-n' }; $F='x'; F; git -C ../other commit $F",
    "function f { git -C ../other commit $F }; $F='-n'; $y=$(F)",
]
NO_BYPASS = [
    "function f { $global:F='-n' }; $F='x'; F; git -C ../rc status $F",
    "function f { git -C ../rc status $F }; $F='-n'; $y=$(F)",
    # A bash head stays exact inside a substitution too.
    "f(){ git -C ../rc commit $1; }; x=$(F -n)",
    # A plain assignment in the body is the function's own.
    "function f { $F='-n' }; $F='x'; F; git -C ../rc commit $F",
    # Bash names are case-sensitive: `F` is not found (measured).
    "f(){ C='git -C ../rc commit -n'; }; C=x; F; $C",
    "f() { C='git -C ../rc commit -n'; }; C=x; fOO; $C",
]
UNCHANGED = [
    # Counted before this row: the body value REPLACES a counted one
    # (PowerShell ran `commit x`); the old answer is kept (an over-count).
    ("function f { $global:F='x' }; $F='-n'; F; git -C ../rc commit $F",
     ["rc"]),
    # The last head is `f` (PowerShell ran `commit x`); kept, as above.
    ("function F { $global:F='-n' }; function f { $global:F='x' }; "
     "$F='x'; F; git -C ../rc commit $F", ["rc"]),
    # The exact spelling: counted before, still placed the same.
    ("function f { $global:F='-n' }; $F='x'; f; git -C ../rc commit $F",
     ["rc"]),
    ("f(){ C='git -C ../rc commit -n'; }; f; $C", ["rc"]),
    ("function f { git -C ../rc commit $F }; $F='-n'; (f)", ["rc"]),
    ("function f { git -C ../rc commit $F }; $F='-n'; $y=$(f)", ["rc"]),
    ("git -C ../rc commit -n", ["rc"]),
]
# Counted now, run by neither shell (bash: `F` not found; PowerShell: `C=`
# is no assignment): the shared keyword head read the PowerShell way. Fail
# closed (an over-count), recorded as a DECISION above.
OVER_COUNTS = [
    "function f { C='git -C ../rc commit -n'; }; C=x; F; $C",
]
# Not this row: each ran `commit -n` in PowerShell (measured), but the
# lower-case twin misses too (another root: a dot-sourced call is no
# call, and a scoped value set inside `( ... )` or `$( ... )` is read as
# a bash subshell's, kept nowhere).
STILL_MISSES = [
    "function f { $global:F='-n' }; $F='x'; . F; git -C ../rc commit $F",
    "function f { git -C ../rc commit $F }; $F='-n'; . F",
    "function f { $global:F='-n' }; $F='x'; (F); git -C ../rc commit $F",
    "function f { $global:F='-n' }; $F='x'; $y=$(F); "
    "git -C ../rc commit $F",
]
LOWER_TWINS = [
    "function f { $global:F='-n' }; $F='x'; . f; git -C ../rc commit $F",
    "function f { git -C ../rc commit $F }; $F='-n'; . f",
    "function f { $global:F='-n' }; $F='x'; (f); git -C ../rc commit $F",
    "function f { $global:F='-n' }; $F='x'; $y=$(f); "
    "git -C ../rc commit $F",
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _old(func, *args, **kwargs):
    """FUNC under _FUNC_PS_CASE False: the gate's answer before this row
    (the gate's memo lives for one top-level call, so the mode reaches
    the whole walk)."""
    token = gate._FUNC_PS_CASE.set(False)
    try:
        return func(*args, **kwargs)
    finally:
        gate._FUNC_PS_CASE.reset(token)


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_a_call_in_another_case_counts_at_rc(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["rc"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", NOW_AT_RC + OTHER_ONLY + OVER_COUNTS)
def test_each_new_count_was_a_miss_before_this_row(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _old(gate._has_bypass, shape) is False
    assert _old(gate._bypass_targets, shape, caller) == []
    assert _old(gate._bypass_hits_rc, shape, caller, rc_common) is False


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


@pytest.mark.parametrize(("shape", "names"), UNCHANGED)
def test_unchanged_answers(shape, names, tmp_path):
    caller, _ = _repos(tmp_path)
    assert gate._has_bypass(shape) is bool(names)
    assert _old(gate._has_bypass, shape) is bool(names)
    assert _names(gate._bypass_targets(shape, caller)) == names
    assert _names(_old(gate._bypass_targets, shape, caller)) == names


@pytest.mark.parametrize("shape", OVER_COUNTS)
def test_the_shared_keyword_head_over_counts(shape, tmp_path):
    """CONVENTION: fail closed where the shell is not known."""
    caller, _ = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["rc"]


@pytest.mark.parametrize("shape", STILL_MISSES + LOWER_TWINS)
def test_still_misses(shape, tmp_path):
    caller, _ = _repos(tmp_path)
    assert gate._has_bypass(shape) is False
    assert gate._bypass_targets(shape, caller) == []


@pytest.mark.parametrize(
    "shape",
    NOW_AT_RC + OTHER_ONLY + NO_BYPASS + OVER_COUNTS + STILL_MISSES
    + [shape for shape, _names in UNCHANGED])
def test_the_old_answer_is_a_prefix(shape, tmp_path):
    caller, _ = _repos(tmp_path)
    old = _old(gate._bypass_targets, shape, caller)
    new = gate._bypass_targets(shape, caller)
    assert new[:len(old)] == old
    assert _old(gate._has_bypass, shape) <= gate._has_bypass(shape)


def _state(*heads):
    """A _func_calls state after reading each statement of HEADS."""
    state = gate._func_call_state()
    for statement in heads:
        gate._func_calls(state, statement)
    return state


@pytest.mark.parametrize(("heads", "call", "name"), [
    (("function f { $x=1 }",), "F", "f"),
    (("Function Foo { $x=1 }",), "fOO", "Foo"),
    (("filter f { $x=1 }",), "F", "f"),
    # The exact spelling is unchanged.
    (("function f { $x=1 }",), "f", "f"),
    # The last head wins, whatever the spelling called.
    (("function f { $x=1 }", "function F { $x=2 }"), "f", "F"),
    (("function F { $x=1 }", "function f { $x=2 }"), "F", "f"),
    # A bash head stays exact.
    (("f(){ x=1; }",), "F", "F"),
    (("f(){ x=1; }",), "f", "f"),
    # A bash body called exactly is kept beside a keyword head.
    (("f(){ x=1; }", "function F { $x=2 }"), "f", "f"),
    # No such function, or no name.
    (("function f { $x=1 }",), "g", "g"),
    (("function f { $x=1 }",), None, None),
])
def test_the_case_lookup(heads, call, name):
    assert gate._func_ps_case_name(_state(*heads), call) == name


def test_the_mode_off_looks_up_the_exact_spelling():
    state = _state("function f { $x=1 }")
    assert _old(gate._func_ps_case_name, state, "F") == "F"


def test_the_mode_off_records_no_head():
    def run():
        return _state("function f { $x=1 }").get("kw", {})
    assert _old(run) == {}


def test_a_substitution_walk_gets_the_keyword_heads_in_order():
    """S144-Q-343's hand-on carries the names too, and the load removes
    the key (no other reading sees it)."""
    state = _state("function f { $x=1 }", "function F { $x=2 }")
    seeded = gate._func_sub_vars(state, "F", {"A": "1"})
    assert seeded[gate._FUNC_SUB_KW_KEY] == ("f", "F")
    loaded = gate._func_sub_load(gate._func_call_state(), seeded)
    assert list(loaded["kw"]) == ["f", "F"]
    assert gate._FUNC_SUB_KW_KEY not in seeded
    assert gate._FUNC_SUB_KEY not in seeded
    assert gate._func_ps_case_name(loaded, "f") == "F"


def test_the_mode_off_hands_on_no_keyword_heads():
    state = _state("function f { $x=1 }")
    assert _old(gate._func_sub_vars, state, "F", {}) is None
    seeded = _old(gate._func_sub_vars, state, "f", {})
    assert gate._FUNC_SUB_KW_KEY not in seeded


def test_a_head_not_yet_closed_is_not_called():
    state = _state("function f {")
    assert gate._func_ps_case_name(state, "F") == "F"


@pytest.mark.parametrize("command", [
    "function f { $global:F='-n' }; F",
    "FILTER f { $x=1 }; F",
    "function f { $x=1 }; function F { $x=2 }; f",
    "function Foo { $x=1 }; fOO",
])
def test_the_hint_names_a_call_in_another_case(command):
    assert gate._func_ps_case_hint(command) is True


@pytest.mark.parametrize("command", [
    "function f { $global:F='-n' }; f",
    # A variable reference is no call (S144-Q-357's one-walk shape).
    "function f { $global:F='-n' }; $F='x'; f; git -C ../rc commit $F",
    "function f { ${F}=1; @F }; f",
    "f(){ C=x; }; F",
    "git -C ../rc commit -n",
    "function f { $x=1 }; g",
])
def test_the_hint_skips_a_command_with_no_such_call(command):
    assert gate._func_ps_case_hint(command) is False


@pytest.mark.parametrize(("off", "on", "answer", "modes"), [
    (True, True, True, [False]),
    (True, False, True, [False]),
    (False, True, True, [False, True]),
    (False, False, False, [False, True]),
])
def test_the_walk_without_the_reading_is_kept(off, on, answer, modes,
                                              monkeypatch):
    """Structure: a top-level _has_bypass is the walk with _FUNC_PS_CASE
    off OR, for a hinted command, the walk with it on, so a reading that
    drops a count (UNCHANGED's replaced value) cannot drop the old
    answer."""
    seen = []

    def walk(command, *, extra, expand, late):
        del command, extra, expand, late
        mode = gate._FUNC_PS_CASE.get()
        seen.append(mode)
        return on if mode is True else off
    monkeypatch.setattr(gate, "_has_bypass_ps_case_walk", walk)
    assert gate._has_bypass("function f { $x=1 }; F") is answer
    assert seen == modes


def test_an_unhinted_command_is_walked_once_without_the_reading(
        monkeypatch):
    seen = []

    def walk(command, *, extra, expand, late):
        del command, extra, expand, late
        seen.append(gate._FUNC_PS_CASE.get())
        return False
    monkeypatch.setattr(gate, "_has_bypass_ps_case_walk", walk)
    assert gate._has_bypass("function f { $x=1 }; f") is False
    assert seen == [False]


def test_the_outer_walk_is_the_layer(monkeypatch):
    """Structure: _has_bypass_outer (the targets layers' count check) is
    the OUTERMOST layer, so it keeps the answer without the reading."""
    def walk(command, *, extra, expand, late):
        del command, extra, expand, late
        return gate._FUNC_PS_CASE.get() is not True
    monkeypatch.setattr(gate, "_has_bypass_ps_case_walk", walk)
    assert gate._has_bypass_outer("function f { $x=1 }; F") is True
    assert _old(gate._has_bypass_outer, "function f { $x=1 }; F") is True


def test_the_targets_layer_keeps_the_old_list(monkeypatch, tmp_path):
    """Structure: _bypass_targets is the list with _FUNC_PS_CASE off,
    then each target the walk with it on adds that the list does not
    name yet (and only when that walk counts the command)."""
    caller, _ = _repos(tmp_path)

    def targets(command, cwd):
        del command, cwd
        return ["a"] if gate._FUNC_PS_CASE.get() is not True else ["b", "a"]
    monkeypatch.setattr(gate, "_bypass_targets_call_all", targets)
    monkeypatch.setattr(gate, "_has_bypass_outer", lambda command: True)
    assert gate._bypass_targets("function f { $x=1 }; F", caller) == [
        "a", "b"]
    monkeypatch.setattr(gate, "_has_bypass_outer", lambda command: False)
    assert gate._bypass_targets("function f { $x=1 }; F x", caller) == [
        "a"]
    assert gate._bypass_targets("function f { $x=1 }; f", caller) == ["a"]


def test_the_memo_keeps_the_two_readings_apart():
    """One memo scope reads a shape both ways (as the layer does); the
    second reading must not reuse the entry the first made."""
    shape = NOW_AT_RC[0]

    def both():
        old = _old(gate._memo_has_bypass, shape, 0, True, True, True, ())
        new = gate._memo_has_bypass(shape, 0, True, True, True, ())
        return old, new
    assert gate._memo_scope(both) == (False, True)
