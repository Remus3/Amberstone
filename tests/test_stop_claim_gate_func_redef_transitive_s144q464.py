r"""S144-Q-464 (c) (d): a redefinition a called body runs, and a subshell's.

S144-Q-428 / S144-Q-445 / S144-Q-463 record the body a function's own
body defines ("redefs", "xredefs") and apply it after a call of that
function. Two shapes stayed a MISS (fail open), with the mode on and off:
(c) `f(){ g(){ f(){ git -C <rc> commit $1; }; }; g; }; f; f -n` - the
top-level call of f runs g, which redefines f, but f itself held no
redefinition, so nothing was applied; (d) `f(){ g() ( f(){ git -C <rc>
commit $1; }; f $2 ); g $1 $2; }; f a -n` - the inner f is defined inside
the subshell body g, which _func_redef_record never recorded (only `{`
bodies), so g's `f $2` read the outer f.

Measured with Git Bash 5.2.37: each NOW_AT_RC shape run from <tmp>/caller
behind a `git` function that prints its `-C` directory and whether `-n`
was given runs the commit in rc with `-n`; each NOW_AT_OTHER shape runs
it in other with `-n`. NOT_RUN shapes bash runs with no `-n`, or not at
all. STILL_MISSED shapes bash runs in rc with `-n`; the gate still says
False (filed residue, S144-Q-465).

DECISIONS (recorded in the commit):
- No new mode: the change runs under _FUNC_SELF_REDEF (S144-Q-428's
  OUTERMOST layer), so the mode-off answers are the old ones and stay the
  prefix of _bypass_targets.
- (c) A runner is transitive (_func_redef_runner): a name whose `{` body
  calls a runner (_func_redef_callees), to _FUNC_CALL_DEPTH, with the
  names whose bodies are being read skipped (recursion). Its run
  (_func_redef_effect) applies the name's own redefinitions first, then
  what each runner its body calls defines, in body order (own-first:
  the usual shape defines its nested functions, then calls them).
- A statement a subshell `(` opens, or one inside it, is no callee:
  bash runs that call in a child, so the parent keeps nothing.
- (d) A subshell body of another name may hold a body for a name an
  enclosing `{` body carries; it is handed to "subxredefs" when the
  subshell body closes, and read only inside that subshell body
  (_func_redef_view with sub), never applied to the caller.
- The sibling sweep: the seed carry (_func_sub_redefs, _func_sub_load)
  and the seeded walk's prechecks (_func_sub_scan) carry "subxredefs"
  as they carry "xredefs".
- The moved pins: S144-Q-463's runner test now reads g (B) and f (A) as
  runners, and the two STILL_MISSED shapes of S144-Q-445 / S144-Q-463
  moved here.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

ROW_C = "f(){ g(){ f(){ git -C ../rc commit $1; }; }; g; }; f; f -n"
ROW_D = ("f(){ g() ( f(){ git -C ../rc commit $1; }; f $2 ); g $1 $2; };"
         " f a -n")

# Run from <tmp>/caller; ../rc is RC. Git Bash runs the commit in rc.
NOW_AT_RC = [
    ROW_C,
    ROW_D,
    "function f { function g { function f { git -C ../rc commit $1; }; };"
    " g; }; f; f -n",
    # Three bodies deep: f runs g, which runs h, which redefines f.
    "f(){ g(){ h(){ f(){ git -C ../rc commit $1; }; }; h; }; g; }; f;"
    " f -n",
    # The two calls inside a called body.
    "f(){ g(){ f(){ git -C ../rc commit $1; }; }; g; };"
    " h(){ f; f -n; }; h",
    'f(){ g(){ f(){ git -C ../rc commit $1; }; }; g; }; f; f "-n"',
    'f(){ g() ( f(){ git -C ../rc commit $1; }; f "$2" ); g "$1" "$2"; };'
    " f a -n",
]
# Git Bash runs the commit in other: counted, not at rc.
NOW_AT_OTHER = [
    "f(){ g(){ f(){ git -C ../other commit $1; }; }; g; }; f; f -n",
    "f(){ g() ( f(){ git -C ../other commit $1; }; f $2 ); g $1 $2; };"
    " f a -n",
]
# Bash runs no `-n` (or no commit): not counted before this row, and
# still not.
NOT_RUN = [
    # The runner g runs in a subshell: the parent keeps the outer f.
    "f(){ g(){ f(){ git -C ../rc commit $1; }; }; ( g ); }; f; f -n",
    "f(){ g(){ f(){ git -C ../rc commit $1; }; }; ( g\n); }; f; f -n",
    # f defines g but never runs it.
    "f(){ g(){ f(){ git -C ../rc commit $1; }; }; }; f; f -n",
    # No first call: `f -n` runs the outer f.
    "f(){ g(){ f(){ git -C ../rc commit $1; }; }; g; }; f -n",
    # The first call runs in a subshell.
    "f(){ g(){ f(){ git -C ../rc commit $1; }; }; g; }; ( f ); f -n",
    # The inner f runs with no `-n`.
    "f(){ g(){ f(){ git -C ../rc commit $1; }; }; g; }; f; f x",
    "f(){ g() ( f(){ git -C ../rc commit $1; }; f $2 ); g $1 $2; }; f a x",
    "f(){ g() ( f(){ git -C ../rc commit $1; }; f x ); g $1 $2; };"
    " f a -n",
]
# Bash runs the commit in rc; the gate still says False (filed residue,
# S144-Q-465).
STILL_MISSED = [
    # A later top-level definition of the runner g drops its "xredefs"
    # (S144-Q-445's rule), though f's call defines g again first.
    "f(){ g(){ f(){ git -C ../rc commit $1; }; }; g; f $2; };"
    " g(){ :; }; f a -n",
    # h defines f at the top level (no enclosing body carries f), so its
    # definition is no recorded redefinition.
    "h(){ f(){ git -C ../rc commit $1; }; }; f(){ h; }; f; f -n",
]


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


C_STATEMENTS = ("f(){ g(){ f(){ git -C ../rc commit $1", " }", " }", " g",
                " }")
D_STATEMENTS = ("f(){ g() ( f(){ git -C ../rc commit $1", " }", " f $2 )",
                " g $1 $2", " }")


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


@pytest.mark.parametrize("shape", STILL_MISSED)
def test_the_filed_residue_is_still_missed(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is False
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", NOW_AT_RC + NOW_AT_OTHER)
def test_the_hint_names_each_new_count(shape):
    assert gate._func_self_redef_hint(shape) is True


def test_a_name_whose_body_calls_a_runner_is_a_runner():
    state = _state(*C_STATEMENTS)
    assert gate._func_redef_callees(state, "f") == ("g",)
    assert gate._func_redef_runner(state, "g") is True
    assert gate._func_redef_runner(state, "f") is True
    assert _before(gate._func_redef_runner, state, "f") is False
    # A name on the path being read is recursion: no runner through it.
    assert gate._func_redef_runner(state, "f", ("g",)) is False
    assert gate._func_redef_runner(state, "f", ("f",)) is False
    # g's own redefinition counts whatever the path.
    assert gate._func_redef_runner(state, "g", ("g",)) is True


def test_a_subshell_call_is_no_callee():
    state = _state("f(){ g(){ f(){ git -C ../rc commit $1", " }", " }",
                   " ( g )", " h", " ( g", " h )", " }", "h(){ :", " }")
    assert gate._func_redef_callees(state, "f") == ("h",)
    assert gate._func_redef_runner(state, "f") is False


def test_the_run_defines_what_the_called_runner_defines():
    state = _state(*C_STATEMENTS)
    outer = state["defs"]["f"]
    ran = gate._func_redef_ran(state, "f")
    assert ran["defs"]["f"] == state["xredefs"]["g"]["f"]
    # Pure: STATE keeps the outer f.
    assert state["defs"]["f"] is outer
    # A top-level call applies it for the next statement.
    applied = _state(*C_STATEMENTS)
    gate._func_redef_note(applied, "f")
    assert applied["redefnext"] == "f"
    gate._func_redef_apply(applied)
    assert applied["defs"]["f"] == state["xredefs"]["g"]["f"]
    assert "redefnext" not in applied
    # Mode off: nothing is noted.
    off = _state(*C_STATEMENTS)
    _before(gate._func_redef_note, off, "f")
    assert "redefnext" not in off
    # Inside a body being defined: nothing is noted.
    framed = _state("h(){ :")
    framed["defs"].update(state["defs"])
    framed["xredefs"] = dict(state["xredefs"])
    gate._func_redef_note(framed, "f")
    assert "redefnext" not in framed


def test_the_subshell_body_records_its_own_redefinition():
    state = _state(*D_STATEMENTS)
    inner = state["subxredefs"]["g"]["f"]
    assert "git -C ../rc commit $1" in "".join(inner)
    assert "g" not in state.get("xredefs", {})
    # Read only inside the subshell body, never as the caller's run.
    assert gate._func_redef_view(state, "g", sub=True)["defs"]["f"] == inner
    assert gate._func_redef_view(state, "g") is state
    assert gate._func_redef_runner(state, "g") is False
    # A later `{` body or a later subshell body of g holding none drops it.
    assert "g" not in _state(*D_STATEMENTS, "g(){ :", " }")["subxredefs"]
    assert "g" not in _state(*D_STATEMENTS, "g() ( :", " )")["subxredefs"]
    # Mode off: nothing is recorded.
    assert not _before(_state, *D_STATEMENTS).get("subxredefs")


def test_the_seed_carries_and_scans_the_subshell_redefinitions():
    state = _state(*D_STATEMENTS)
    seed = gate._seed(gate._func_sub_vars(state, "g $1 $2", {}))
    assert "git -C ../rc commit $1" in gate._func_sub_scan(seed)
    loaded = gate._func_sub_load(gate._func_call_state(), dict(seed))
    assert loaded["subxredefs"] == state["subxredefs"]
    off = gate._seed(_before(gate._func_sub_vars, state, "g $1 $2", {}))
    assert "git" not in gate._func_sub_scan(off)
