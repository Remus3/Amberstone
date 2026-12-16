r"""S144-Q-463 (a) (b): a body runs a redefining call, then the new body.

S144-Q-428 / S144-Q-445 record the body a function's own body defines
("redefs", "xredefs"). A body text (_func_body_text) inlined a call's
own text, and a redefining body's own text is empty (its statements are
the nested definition), so a later statement of the SAME body never saw
the redefinition the call made: `f(){ f(){ git -C <rc> commit $1; }; };
g(){ f a; f -n; }; g` and `f(){ g(){ f(){ git -C <rc> commit $1; }; };
g; f $2; }; f a -n` read no commit. A MISS (fail open), with the mode on
and off.

Measured with Git Bash 5.2.37: each NOW_AT_RC shape run from <tmp>/caller
behind a `git` function that prints its `-C` directory when it is given
`-n` runs the commit in rc; each NOW_AT_OTHER shape runs it in other.
NOT_RUN shapes bash runs with no `-n` (or not at all: `f $2` with no
redefinition first recurses until bash gives up). STILL_MISSED shapes
bash runs in rc; the gate still says False (filed residue).

DECISIONS (recorded in the commit):
- No new mode: the change runs under _FUNC_SELF_REDEF (S144-Q-428's
  OUTERMOST layer), so the mode-off answers are the old ones and stay the
  prefix of _bypass_targets.
- A body text keeps a call of a `{` body that holds a redefinition
  (_func_redef_runner) as a statement, as S144-Q-426 keeps a call whose
  body reads a position, so the body's walk runs it in order: the walk
  notes it (_func_redef_note) and the next statement reads the inner
  body (_func_redef_apply). A later statement of the same body text
  resolves through the redefinition too (_func_redef_ran), so its own
  keep-or-inline choice reads the body bash runs.
- A redefinition of the name itself counts only while the name still
  reads its outer body: through _func_redef_view the name already is
  the inner body, which defines none (S144-Q-428's own self call stays
  as it was).
- The sibling sweep: a seeded walk's prechecks (_func_sub_scan) read the
  redefinition bodies handed on (_FUNC_SUB_REDEFS_KEY) too, so a walk
  whose text only calls (`f a\nf -n`) is walked when the inner body
  holds the git word. Without it the kept call was never walked.
- Filed, not fixed (STILL_MISSED): (c) a top-level call whose body runs
  the redefining function leaves nothing at the top level; (d) a
  subshell body that runs the inner definition is not recorded. Both
  counted since S144-Q-464 (moved to its file); a runner is transitive
  since then, so a name whose body calls a runner is one too.
"""
from __future__ import annotations

import functools
from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

ROW_A = "f(){ g(){ f(){ git -C ../rc commit $1; }; }; g; f $2; }; f a -n"
ROW_B = "f(){ f(){ git -C ../rc commit $1; }; }; g(){ f a; f -n; }; g"

# Run from <tmp>/caller; ../rc is RC. Git Bash runs the commit in rc.
NOW_AT_RC = [
    ROW_A,
    ROW_B,
    'f(){ g(){ f(){ git -C ../rc commit $1; }; }; g; f "$2"; }; f a -n',
    "function f { function f { git -C ../rc commit $1; }; };"
    " function g { f a; f -n; }; g",
    'f(){ f(){ git -C ../rc commit $1; }; }; g(){ f a; f "$1"; }; g -n',
    "f(){ f(){ git -C ../rc commit $1; }; }; g(){ f a\nf -n\n}; g",
]
# Git Bash runs the commit in other: counted, not at rc.
NOW_AT_OTHER = [
    "f(){ f(){ git -C ../other commit $1; }; }; g(){ f a; f -n; }; g",
    "f(){ g(){ f(){ git -C ../other commit $1; }; }; g; f $2; }; f a -n",
]
# Counted at rc before this row too (S144-Q-428's top-level call), and
# still: g's text keeping its calls changes nothing there.
UNCHANGED_AT_RC = [
    "f(){ f(){ git -C ../rc commit $1; }; }; g(){ f a; f -n; }; f; g",
]
# Bash runs no `-n`: not counted before this row, and still not.
NOT_RUN = [
    "f(){ g(){ f(){ git -C ../rc commit $1; }; }; g; f $2; }; f a x",
    # No redefinition first: `f $2` is the outer f again (recursion).
    "f(){ g(){ f(){ git -C ../rc commit $1; }; }; f $2; }; f a -n",
    # The redefinition runs in a subshell: the parent keeps the outer f.
    "f(){ f(){ git -C ../rc commit $1; }; }; g(){ ( f a ); f -n; }; g",
    "f(){ f(){ git -C ../rc commit $1; }; }; g(){ f a; f x; }; g",
    # The order: the `-n` call runs the outer f, which commits nothing.
    "f(){ f(){ git -C ../rc commit $1; }; }; g(){ f -n; f a; }; g",
]
# The filed residue, (c) a top-level call whose body runs the redefining
# g and (d) a subshell body as the one that runs the inner definition,
# counts since S144-Q-464:
# tests/test_stop_claim_gate_func_redef_transitive_s144q464.py.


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


B_STATEMENTS = ("f(){ f(){ git -C ../rc commit $1", " }", " }",
                "g(){ f a", " f -n", " }")
A_STATEMENTS = ("f(){ g(){ f(){ git -C ../rc commit $1", " }", " }", " g",
                " f $2", " }")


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


@pytest.mark.parametrize("shape", UNCHANGED_AT_RC)
def test_an_already_counted_shape_still_counts(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["rc"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", NOT_RUN)
def test_a_shape_bash_does_not_run_is_not_counted(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _before(gate._has_bypass, shape) is False
    assert gate._has_bypass(shape) is False
    assert gate._bypass_targets(shape, caller) == []
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", NOW_AT_RC + NOW_AT_OTHER)
def test_the_hint_names_each_new_count(shape):
    assert gate._func_self_redef_hint(shape) is True


def test_a_runner_is_a_name_whose_outer_body_redefines():
    state = _state(*B_STATEMENTS)
    assert gate._func_redef_runner(state, "f") is True
    # S144-Q-464 (c): g's body calls the runner f, so g is one too.
    assert gate._func_redef_runner(state, "g") is True
    assert _before(gate._func_redef_runner, state, "f") is False
    # Read through the view, f is the inner body: no runner.
    assert gate._func_redef_runner(
        gate._func_redef_view(state, "f"), "f") is False
    xstate = _state(*A_STATEMENTS)
    assert gate._func_redef_runner(xstate, "g") is True
    # S144-Q-464 (c): f's body calls the runner g, so f is one too.
    assert gate._func_redef_runner(xstate, "f") is True


def test_a_ran_copy_reads_the_inner_body_and_leaves_state_alone():
    state = _state(*B_STATEMENTS)
    outer = state["defs"]["f"]
    ran = gate._func_redef_ran(state, "f")
    assert ran["defs"]["f"] == state["redefs"]["f"]
    assert "f" not in ran["redefs"]
    assert state["defs"]["f"] is outer
    assert "f" in state["redefs"]
    # S144-Q-464 (c): g runs the runner f, so g's run defines the inner f.
    gran = gate._func_redef_ran(state, "g")
    assert gran["defs"]["f"] == state["redefs"]["f"]
    assert state["defs"]["f"] is outer
    # A name that calls no runner runs none.
    assert gate._func_redef_ran(state, "git") is state
    xstate = _state(*A_STATEMENTS)
    xran = gate._func_redef_ran(xstate, "g")
    assert xran["defs"]["f"] == xstate["xredefs"]["g"]["f"]
    assert xstate["defs"]["f"] == (" g", " f $2")


def test_a_body_text_keeps_the_redefining_call_in_order():
    assert gate._func_body_text(_state(*B_STATEMENTS), "g") == "f a\nf -n"
    assert gate._func_body_text(_state(*A_STATEMENTS), "f") == "g\nf $2"
    # Mode off: the old inlined (empty) reading.
    assert _before(gate._func_body_text, _state(*B_STATEMENTS), "g") == ""


def test_the_seed_scan_reads_the_redefinition_bodies():
    state = _state(*B_STATEMENTS)
    seed = gate._seed(gate._func_sub_vars(state, "f a\nf -n", {}))
    assert "git -C ../rc commit $1" in gate._func_sub_scan(seed)
    xstate = _state(*A_STATEMENTS)
    xseed = gate._seed(gate._func_sub_vars(xstate, "g\nf $2", {}))
    assert "git -C ../rc commit $1" in gate._func_sub_scan(xseed)
    # Mode off: no redefinitions are handed on, so none is scanned.
    off = gate._seed(_before(gate._func_sub_vars, state, "f a\nf -n", {}))
    assert "git" not in gate._func_sub_scan(off)


def test_the_seeded_walk_of_the_kept_text_reaches_the_inner_body():
    # g's kept text, walked as a called body is: the seed hands on the
    # functions and the redefinitions, then each kept call is read.
    state = _state(*B_STATEMENTS)
    text = gate._func_body_text(state, "g")
    walk = gate._func_sub_load(gate._func_call_state(),
                               dict(gate._func_sub_vars(state, text, {})))
    texts = []
    on_call = functools.partial(
        lambda found, text, **_kw: found.append(text), texts)
    for statement in text.split("\n"):
        gate._func_call_read(walk, statement, on_call)
    assert texts == ["git -C ../rc commit $1"]
