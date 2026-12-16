r"""S144-Q-445: a redefinition made two bodies deep is read.

S144-Q-428 records a `{` body closed directly inside an open `{` body of
the SAME name only ("redefs"). A body of a name an ENCLOSING, not the
innermost, `{` body carries was a plain nested definition that the outer
close then replaced: `f(){ g(){ f(){ git -C <rc> commit $1; }; f $2; };
g $1 $2; }; f a -n` read g's `f $2` as the outer f again (no commit). It
was a MISS (fail open) with S144-Q-428's mode on and off.

Measured with Git Bash 5.2.37: each NOW_AT_RC shape run from <tmp>/caller
behind a `git` function that prints its `-C` directory when it is given
`-n` runs the commit in rc; each NOW_AT_OTHER shape runs it in other.
NOT_RUN shapes bash runs with no `-n`. STILL_MISSED shapes bash runs in
rc; the gate still says False (filed, not fixed here).

DECISIONS (recorded in the commit):
- No new mode: the change runs under _FUNC_SELF_REDEF (S144-Q-428's
  OUTERMOST layer), so the mode-off answers are the old ones and stay the
  prefix of _bypass_targets.
- A `{` body of NAME closed inside an open `{` body whose innermost
  enclosing function body is a `{` body of ANOTHER name R, while some
  further enclosing `{` body carries NAME, is held for R; when R closes it
  is recorded as R's redefinition of NAME ("xredefs", R -> {NAME: body}).
  S144-Q-465 (b) dropped the carrier condition (a later top-level body of
  NAME replaces the flat one too); a call of R runs a redefinition only
  while the body differs from the one defined (_func_redef_runner).
- A body text read for R, and R's call-time body walk, resolve NAME to
  that body (_func_redef_view), position-insensitive as S144-Q-428 is
  (only adds: fail closed).
- The sibling sweep: a call of R outside every body being defined leaves
  NAME defined as that body for the statements after it (as S144-Q-428's
  "redefnext"); and the redefinitions ("redefs" and "xredefs") are handed
  into a called body's walk with the functions (_FUNC_SUB_REDEFS_KEY), so
  a call of R or of a self-redefining name inside a called body is read
  the same way there. That carry also reaches S144-Q-428's own record:
  `f(){ f(){ ... $1; }; f $2; }; g(){ f $1 $2; }; g a -n` now counts.
- Filed, not fixed (STILL_MISSED): a body text inlines a called body's
  text, so a body calling a redefining function and THEN the redefined
  name, with no position read in between, loses the order (S144-Q-463
  (a) and (b), since fixed: those two shapes moved to its file); a
  top-level call whose body runs the redefining function; and a
  subshell body that runs the inner definition is not recorded
  (S144-Q-464 (c) and (d), since fixed: those two shapes moved to its
  file).
"""
from __future__ import annotations

import functools
from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

ROW = "f(){ g(){ f(){ git -C ../rc commit $1; }; f $2; }; g $1 $2; }; f a -n"

# Run from <tmp>/caller; ../rc is RC. Git Bash runs the commit in rc.
NOW_AT_RC = [
    ROW,
    'f(){ g(){ f(){ git -C ../rc commit $1; }; f "$2"; }; g "$1" "$2"; };'
    " f a -n",
    "function f { function g { function f { git -C ../rc commit $1; };"
    " f $2; }; g $1 $2; }; f a -n",
    "f(){ g(){ h(){ f(){ git -C ../rc commit $1; }; f $2; }; h $1 $2; };"
    " g $1 $2; }; f a -n",
    "f(){ g(){ f(){ git -C ../rc commit $1; }; f $2; }; g $1 $2; };"
    " cd ../other; f a -n",
    "f(){\ng(){\nf(){ git -C ../rc commit $1; }\nf $2\n}\ng $1 $2\n}\n"
    "f a -n",
    # The sibling sweep: a top-level call of g leaves the inner f defined.
    "f(){ g(){ f(){ git -C ../rc commit $1; }; }; }; f; g; f -n",
    # The carry: f's body runs g inside a called body's walk.
    "f(){ g(){ f(){ git -C ../rc commit $1; }; f $2; }; g $1 $2; };"
    " h(){ f $1 $2; }; h a -n",
    # The carry reaches S144-Q-428's record inside a called body.
    "f(){ f(){ git -C ../rc commit $1; }; f $2; }; g(){ f $1 $2; };"
    " g a -n",
]
# Git Bash runs the commit in other: counted, not at rc.
NOW_AT_OTHER = [
    "f(){ g(){ f(){ git -C ../other commit $1; }; f $2; }; g $1 $2; };"
    " f a -n",
]
# Bash runs no `-n`: not counted before this row, and still not.
NOT_RUN = [
    "f(){ g(){ f(){ git -C ../rc commit $1; }; f $2; }; g $1 $2; }; f a x",
    "f(){ g(){ f(){ git -C ../rc commit $1; }; f x; }; g $1 $2; }; f a -n",
    "f(){ g(){ f(){ git -C ../rc commit $2; }; f $2; }; g $1 $2; }; f a -n",
    "f(){ g(){ f(){ git -C ../rc commit $1; }; }; }; f; g; f x",
    "f(){ g(){ f(){ git -C ../rc commit $1; }; }; }; f; f -n",
]
# The filed residue counts now: a body's call of a redefining function,
# then a later statement of that body calling the redefined name, since
# S144-Q-463 (tests/test_stop_claim_gate_func_redef_order_s144q463.py);
# a top-level call whose body runs the redefining g (transitive) and a
# subshell body that runs the inner definition, since S144-Q-464
# (tests/test_stop_claim_gate_func_redef_transitive_s144q464.py).


def _repos(tmp_path):
    for name in ("caller", "rc", "other"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [Path(t).name for t in targets]


def _before(func, *args, **kwargs):
    token = gate._FUNC_SELF_REDEF.set(False)
    try:
        return func(*args, **kwargs)
    finally:
        gate._FUNC_SELF_REDEF.reset(token)


def _state(*statements):
    state = gate._func_call_state()
    for statement in statements:
        gate._func_calls(state, statement)
    return state


ROW_STATEMENTS = ("f(){ g(){ f(){ git -C ../rc commit $1", " }", " f $2",
                  " }", " g $1 $2", " }")


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_counts_at_rc(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert gate._has_bypass_outer(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["rc"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", NOW_AT_OTHER)
def test_counts_at_other_not_rc(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["other"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", NOW_AT_RC + NOW_AT_OTHER)
def test_the_mode_off_answer_is_still_the_miss(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _before(gate._has_bypass, shape) is False
    assert _before(gate._has_bypass_outer, shape) is False
    assert _before(gate._bypass_targets, shape, caller) == []
    assert _before(gate._bypass_hits_rc, shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", NOT_RUN)
def test_a_shape_bash_does_not_run_is_not_counted(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _before(gate._has_bypass, shape) is False
    assert gate._has_bypass(shape) is False
    assert gate._bypass_targets(shape, caller) == []
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


def test_the_inner_body_is_recorded_for_the_body_that_runs_it():
    state = _state(*ROW_STATEMENTS)
    # S144-Q-465 (b): f's body defines g, so f's record holds g too.
    assert set(state["xredefs"]) == {"f", "g"}
    assert state["xredefs"]["f"] == {"g": (" f $2",)}
    assert set(state["xredefs"]["g"]) == {"f"}
    inner = state["xredefs"]["g"]["f"]
    assert inner[0].endswith("git -C ../rc commit $1")
    # The outer close still defines the outer body under f.
    assert gate._func_statements(state, "f") == (" g $1 $2",)
    assert state.get("redefs", {}) == {}
    assert not _before(_state, *ROW_STATEMENTS).get("xredefs")


def test_a_name_no_enclosing_body_carries_is_recorded_s144q465():
    # S144-Q-465 (b) reversed this pin: a body of a name no enclosing body
    # carries is recorded for the body that defines it as well.
    state = _state("f(){ g(){ h(){ git -C ../rc commit $1", " }",
                   " h $2", " }", " g $1 $2", " }")
    assert state["xredefs"] == {
        "g": {"h": ("f(){ g(){ h(){ git -C ../rc commit $1",)},
        "f": {"g": (" h $2",)}}
    # Each defines the body already defined: no call of g or f runs a
    # redefinition, so the reads are the old ones.
    assert gate._func_redef_runner(state, "g") is False
    assert gate._func_redef_runner(state, "f") is False


def test_a_later_definition_of_the_runner_drops_its_redefinitions():
    state = _state(*ROW_STATEMENTS, "g(){ echo hi", " }")
    assert "g" not in state["xredefs"]


def test_a_body_text_read_for_the_runner_resolves_the_name():
    state = _state(*ROW_STATEMENTS)
    token = gate._FUNC_CALL_NESTED.set(False)
    try:
        assert gate._func_body_text(state, "g") == "git -C ../rc commit $1"
        # Read for f, the outer body still calls g whose text reads f.
        assert _before(gate._func_body_text, state, "g") == ""
    finally:
        gate._FUNC_CALL_NESTED.reset(token)


def _read(*statements):
    state = gate._func_call_state()
    texts = []
    for statement in statements:
        gate._func_call_read(state, statement, functools.partial(
            lambda found, text, **_kw: found.append(text), texts))
    return state, texts


def test_a_top_level_call_of_the_runner_leaves_the_name_redefined():
    state, texts = _read("f(){ g(){ f(){ git -C ../rc commit $1", " }",
                         " }", " }", "f", "g")
    assert state["redefnext"] == "g"
    gate._func_call_read(state, "f -n", functools.partial(
        lambda found, text, **_kw: found.append(text), texts))
    assert gate._func_statements(state, "f") == (
        "f(){ g(){ f(){ git -C ../rc commit $1",)
    # g still redefines f each time it runs.
    assert "f" in state["xredefs"]["g"]
    assert texts[-1] == "git -C ../rc commit $1"


def test_with_the_mode_off_a_runner_call_redefines_nothing():
    state, _texts = _before(_read, "f(){ g(){ f(){ git -C ../rc commit $1",
                            " }", " }", " }", "f", "g", "f -n")
    assert "redefnext" not in state
    assert gate._func_statements(state, "f") == ()


def test_the_redefinitions_are_handed_into_a_called_body_walk():
    state = _state(*ROW_STATEMENTS)
    seeded = gate._func_sub_vars(state, "g $1 $2", {})
    assert gate._FUNC_SUB_REDEFS_KEY in seeded
    loaded = gate._func_sub_load(gate._func_call_state(), dict(seeded))
    assert loaded["xredefs"] == state["xredefs"]
    unseeded = _before(gate._func_sub_vars, state, "g $1 $2", {})
    assert gate._FUNC_SUB_REDEFS_KEY not in unseeded


def test_a_seed_without_redefinitions_carries_no_key():
    state = _state("f(){ git -C ../rc commit $1", " }")
    seeded = gate._func_sub_vars(state, "f -n", {})
    assert gate._FUNC_SUB_REDEFS_KEY not in seeded


@pytest.mark.parametrize("shape", NOW_AT_RC + NOW_AT_OTHER)
def test_the_hint_names_each_new_count(shape):
    assert gate._func_self_redef_hint(shape) is True
