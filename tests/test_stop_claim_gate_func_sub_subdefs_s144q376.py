"""S144-Q-376: a subshell-bodied function called inside a substitution is
read, so `g() ( $C ); C='git -C <rc> commit -n'; x=$(g)` counts at RC.

S144-Q-343 hands a substitution body's walk the functions defined before
it (_func_sub_vars), and S144-Q-357 (a) defines a `( ... )` body apart
("subdefs" of _func_call_state). The hand-off named and carried the `{`
bodies ("defs") only, so a substitution calling a subshell-bodied
function (or a `{` function calling one, or a subshell function calling
a `{` one) was walked with no such function, and the held command bash
runs was missed (a MISS, fail open; residue of S144-Q-357 (a) and
S144-Q-343, filed q451).

Measured with Git Bash 5.2.37 (a `touch RAN` twin of each shape, each from
a file in a fresh directory, s144 q469): bash runs the held command for
every NOW_AT_RC shape below (`$(...)`, backticks, `"$(...)"`, `<(...)`,
`>(...)`, a trailing operand, a statement before or after the call in the
body, a `{` caller, a subshell caller, each head spelling, newline breaks,
a lone head then `(`, a call behind `if`, a prefix on the call, the value
set only in that prefix, and a `{` body that runs the substitution at its
own call). It runs nothing for `$(env g)`, `$(command g)`, `$(bash -c g)`,
a call before the value is set, a body handing the value to `echo`, a
body redefined with `{` before the call, a single-quoted `'$(g)'` and
`$(echo g)`.

DECISIONS (recorded in the commit):
- The hand-off carries "subdefs" under its own key (_FUNC_SUB_SDEFS_KEY),
  loaded into the body walk's "subdefs" (_func_sub_load); a body is queued
  when it names a function of either kind. A name defined both ways keeps
  the `{` body at the call, as the walk outside the substitution does
  (S144-Q-357 (a)'s recorded over-count `g(){ $C; }; g() ( true ); C=<git>;
  g` stays, inside a substitution too). Reverses if: the walk orders the
  two kinds of definition and keeps only the last.
- The fix is a mode (_FUNC_SUB_SDEFS): True reads it, False never (the
  walk before this row). A loaded subshell body changes how the body walk
  reads a call it already walked (a word becomes a subshell call), so a
  top-level _has_bypass of a command _func_sub_sdefs_hint names is the walk
  without the reading OR the walk with it (the OUTERMOST layer), and
  _bypass_targets keeps the answer without it as its prefix and appends
  only the targets it does not name yet.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

_GIT = "'git -C ../rc commit -n'"
_SET = f"C={_GIT}; "
_G = "g() ( $C ); "

# Run from <tmp>/caller; ../rc is RC, ../other another repo.
NOW_AT_RC = [
    # The filed shape (q451 FILINGS).
    _G + _SET + "x=$(g)",
    # Each substitution opener, quoted, with a trailing operand.
    _G + _SET + "x=`g`",
    _G + _SET + 'echo "$(g)"',
    _G + _SET + "cat <(g)",
    _G + _SET + "echo >(g)",
    _G + _SET + "echo $(g) x",
    # A statement before or after the call in the body.
    _G + _SET + "x=$(true; g)",
    _G + _SET + "x=$(g; true)",
    # A `{` caller of the subshell function, and a subshell caller.
    _G + "h(){ g; }; " + _SET + "x=$(h)",
    _G + "h() ( g ); " + _SET + "x=$(h)",
    # A subshell caller of a `{` function (the caller is the subdef).
    "g(){ $C; }; h() ( g ); " + _SET + "x=$(h)",
    # Head spellings, newline breaks, a lone head then `(`.
    "function g ( $C ); " + _SET + "x=$(g)",
    "function g() ( $C ); " + _SET + "x=$(g)",
    f"g()\n( $C ); C={_GIT}; x=$(g)",
    f"g() ( $C )\nC={_GIT}\nx=$(g)",
    # Behind a keyword, a prefix on the call, the value in the prefix.
    _G + _SET + "if x=$(g); then true; fi",
    _G + _SET + "x=$(D=1 g)",
    _G + "x=$(C=" + _GIT + " g)",
    # A `{` body whose substitution runs at its own call.
    "f(){ x=$(g); }; " + _G + _SET + "f",
]
NO_BYPASS = [
    # A child shell sees no function; `env` / `command` look none up.
    _G + _SET + "x=$(env g)",
    _G + _SET + "x=$(command g)",
    _G + _SET + "x=$(bash -c g)",
    # Called before the value is set.
    _G + "x=$(g); " + _SET.rstrip("; "),
    # The held command is handed to another command.
    "g() ( echo $C ); " + _SET + "x=$(g)",
    # Redefined with `{` before the call.
    _G + "g(){ true; }; " + _SET + "x=$(g)",
    # Not a substitution, or not a call.
    _G + _SET + "x='$(g)'",
    _G + _SET + "x=$(echo g)",
    # A held value that is no bypass.
    _G + "C='git -C ../rc commit -m x'; x=$(g)",
]
OTHER_ONLY = [
    _G + "C='git -C ../other commit -n'; x=$(g)",
]
# Answers that must not move: the walk already read these.
UNCHANGED = [
    # S144-Q-343: a `{` body called in a substitution.
    ("g(){ $C; }; " + _SET + "x=$(g)", ["rc"]),
    ("g(){ $C; }; h(){ g; }; " + _SET + "x=$(h)", ["rc"]),
    # S144-Q-357 (a): a subshell body called outside a substitution.
    (_G + _SET + "g", ["rc"]),
    # A subshell body that runs the command itself.
    ("g() ( git -C ../rc commit -n ); x=$(g)", ["rc"]),
]
# Over-counts recorded as decisions (fail closed; see the docstring).
OVER_COUNTS = [
    "g(){ $C; }; g() ( true ); " + _SET + "x=$(g)",
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _old(func, *args, **kwargs):
    """FUNC(*ARGS) with the subshell hand-off off: the walk before this
    row."""
    token = gate._FUNC_SUB_SDEFS.set(False)
    try:
        return func(*args, **kwargs)
    finally:
        gate._FUNC_SUB_SDEFS.reset(token)


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_a_subshell_function_called_in_a_substitution_counts(shape,
                                                              tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["rc"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_each_new_count_was_a_miss_before_this_row(shape, tmp_path):
    """The reading is what counts them: with it off, none counts."""
    caller, rc_common = _repos(tmp_path)
    assert _old(gate._has_bypass, shape) is False
    assert _old(gate._bypass_targets, shape, caller) == []
    assert _old(gate._bypass_hits_rc, shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", NOW_AT_RC + OTHER_ONLY + OVER_COUNTS)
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


def _state(*statements):
    state = gate._func_call_state()
    for statement in statements:
        gate._func_calls(state, statement)
    return state


def test_the_hand_off_carries_subshell_bodies():
    state = _state("g() ( $C )")
    seeded = gate._func_sub_vars(state, "g", {"c": "x"})
    assert seeded is not None
    assert seeded["c"] == "x"
    # Each body as _func_calls keeps it (the statements, whole).
    assert dict(seeded[gate._FUNC_SUB_SDEFS_KEY]) == state["subdefs"]
    assert set(state["subdefs"]) == {"g"}
    # Off: no subshell body is named, so nothing is handed on.
    assert _old(gate._func_sub_vars, state, "g", {"c": "x"}) is None


def test_the_hand_off_keeps_both_kinds():
    state = _state("h(){ $C", "}", "g() ( h )")
    seeded = gate._func_sub_vars(state, "g", {})
    assert dict(seeded[gate._FUNC_SUB_KEY]) == state["defs"]
    assert dict(seeded[gate._FUNC_SUB_SDEFS_KEY]) == state["subdefs"]
    assert (set(state["defs"]), set(state["subdefs"])) == ({"h"}, {"g"})
    # Off: the `{` body alone, as before this row (h is not named).
    assert _old(gate._func_sub_vars, state, "g", {}) is None
    old = _old(gate._func_sub_vars, state, "h", {})
    assert gate._FUNC_SUB_SDEFS_KEY not in old


def test_the_names_read_subshell_bodies():
    state = _state("g() ( $C )")
    assert gate._func_sub_names(state, "x=$(g)") is True
    assert gate._func_sub_names(state, "x=$(h)") is False
    assert _old(gate._func_sub_names, state, "x=$(g)") is False


def test_the_load_defines_subshell_bodies_and_pops_the_key():
    variables = {"c": "x", gate._FUNC_SUB_SDEFS_KEY: (("g", ("$C",)),)}
    state = gate._func_sub_load(gate._func_call_state(), variables)
    assert state["subdefs"] == {"g": ("$C",)}
    assert variables == {"c": "x"}
    # The key is removed even with no state to load into.
    variables = {gate._FUNC_SUB_SDEFS_KEY: (("g", ("$C",)),)}
    assert gate._func_sub_load(None, variables) is None
    assert variables == {}


def test_the_scan_reads_subshell_bodies():
    seed = ((gate._FUNC_SUB_KEY, (("h", ("true",)),)),
            (gate._FUNC_SUB_SDEFS_KEY, (("g", ("$C",)),)))
    assert gate._func_sub_scan(seed).split("\n") == ["true", "$C"]
    assert gate._func_sub_scan(((gate._FUNC_SUB_SDEFS_KEY,
                                 (("g", ("$C",)),)),)) == "$C"
    assert gate._func_sub_scan((("c", "x"),)) == ""


@pytest.mark.parametrize(("command", "hinted"), [
    (_G + "x=$(g)", True),
    (_G + "x=`g`", True),
    (_G + "cat <(g)", True),
    ("function g ( $C ); x=$(g)", True),
    # No substitution opener, or no subshell body.
    (_G + "g", False),
    ("g(){ $C; }; x=$(g)", False),
    ("x=$(g)", False),
])
def test_the_hint(command, hinted):
    assert gate._func_sub_sdefs_hint(command) is hinted


def test_has_bypass_is_the_old_walk_or_the_new_one(monkeypatch):
    """Structure: the outermost layer ORs the walk off and on, and only
    walks again for a hinted command the walk off does not count."""
    walk = {"extra": True, "expand": True, "late": True}
    seen = []

    def spy(command, **kwargs):
        seen.append(gate._FUNC_SUB_SDEFS.get())
        return gate._FUNC_SUB_SDEFS.get() is True

    monkeypatch.setattr(gate, "_has_bypass_func_sub_sdefs_walk", spy)
    assert gate._has_bypass_func_sub_sdefs(_G + "x=$(g)", **walk) is True
    assert seen == [False, True]
    seen.clear()
    assert gate._has_bypass_func_sub_sdefs("x=$(g)", **walk) is False
    assert seen == [False]


def test_bypass_targets_runs_the_layer_off_then_on(monkeypatch, tmp_path):
    caller = (tmp_path / "caller").as_posix()
    calls = []
    real = gate._bypass_targets_sub_local

    def spy(command, cwd):
        calls.append(gate._FUNC_SUB_SDEFS.get())
        return real(command, cwd)

    monkeypatch.setattr(gate, "_bypass_targets_sub_local", spy)
    gate._bypass_targets(_G + _SET + "g", caller)
    assert calls == [False]
    calls.clear()
    gate._bypass_targets(_G + _SET + "x=$(g)", caller)
    assert calls == [False, True]

