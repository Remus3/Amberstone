r"""S144-Q-465 (b): a nested definition no enclosing body carries is read.

S144-Q-445 records a `{` body of NAME closed inside a `{` body of another
name R ("xredefs", R -> {NAME: body}) only while a further enclosing `{`
body carries NAME. With no carrier the nested body was left as the flat
definition of NAME, which a later top-level body of NAME replaces:
`h(){ f(){ git -C <rc> commit $1; }; }; f(){ h; }; f; f -n` read `f -n`
as the later f (no commit). It was a MISS (fail open) with the mode on
and off.

Measured with Git Bash 5.2.37: each NOW_AT_RC shape run from <tmp>/caller
behind a `git` function that prints its `-C` directory and whether `-n`
was given runs the commit in rc with `-n`; each NOW_AT_OTHER shape runs
it in other with `-n`. NOT_RUN shapes bash runs with no `-n`, or not at
all. OVER_COUNT shapes bash runs with no `-n`, but the gate counts
(fail closed). Each is a class the base already has: its carried-name
twin in BASE_OVER_COUNT is counted at the base, and bash runs no `-n`
for it either. The classes: a conditional call read as run (`false &&
h`); a child call inside a body (`f(){ h | cat; }`, S144-Q-466); a call
inside a subshell body (`g() ( f )`, S144-Q-468); and `unset -f` (not
read: a recorded fail-closed decision).

DECISIONS (recorded in the commit):
- No new mode: the change runs under _FUNC_SELF_REDEF (S144-Q-428's
  OUTERMOST layer), so the mode-off answers are the old ones and stay the
  prefix of _bypass_targets.
- _func_redef_record holds a body of NAME for the innermost enclosing
  function body of another name whether or not a further body carries
  NAME (a subshell body too, as S144-Q-464 (d) reads it).
- _func_redef_runner: a body of another name counts only while it
  differs from the body defined for that name, so a call that defines
  the same body again is no runner and the old reads stay (a body text
  inlines that call as before).
- The moved pins: S144-Q-445's "no enclosing body carries" test now
  reads the record, and S144-Q-464's second STILL_MISSED shape moved
  here. S144-Q-465 (a) (a later top-level body of the runner g drops its
  record) stays STILL_MISSED there.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

ROW_B = "h(){ f(){ git -C ../rc commit $1; }; }; f(){ h; }; f; f -n"

# Run from <tmp>/caller; ../rc is RC. Git Bash runs the commit in rc.
NOW_AT_RC = [
    ROW_B,
    "function h { function f { git -C ../rc commit $1; }; };"
    " function f { h; }; f; f -n",
    'h(){ f(){ git -C ../rc commit $1; }; }; f(){ h; }; f; f "-n"',
    # The top-level call of h itself.
    "h(){ f(){ git -C ../rc commit $1; }; }; f(){ :; }; h; f -n",
    "h(){ f(){ git -C ../rc commit $1; }; }; f(){ :; }; h && f -n",
    "h(){ f(){ git -C ../rc commit $1; }; }; f(){ :; }; if true; then h;"
    " fi; f -n",
    'h() { f() { git -C ../rc commit "$@"; }; }; f() { :; }; h; f -n',
    # Beside another nested body, before or after it.
    "h(){ f(){ git -C ../rc commit $1; }; g(){ :; }; }; f(){ :; }; h;"
    " f -n",
    "h(){ g(){ :; }; f(){ git -C ../rc commit $1; }; }; f(){ :; }; h;"
    " f -n",
    # Through another runner.
    "k(){ h; }; h(){ f(){ git -C ../rc commit $1; }; }; f(){ k; }; f;"
    " f -n",
    "h(){ k(){ f(){ git -C ../rc commit $1; }; }; k; }; f(){ :; }; h;"
    " f -n",
    "h(){ k(){ f(){ git -C ../rc commit $1; }; }; }; f(){ :; }; h; k;"
    " f -n",
    # The two calls inside a called body.
    "h(){ f(){ git -C ../rc commit $1; }; }; f(){ :; }; m(){ h; f -n; };"
    " m",
    # A subshell body defines f inside itself (S144-Q-464 (d)'s record).
    "g() ( f(){ git -C ../rc commit $1; }; f $2 ); f(){ :; }; g a -n",
]
# Git Bash runs the commit in other: counted, not at rc.
NOW_AT_OTHER = [
    "h(){ f(){ git -C ../other commit $1; }; }; f(){ h; }; f; f -n",
]
# Bash runs no `-n` (or no commit): not counted.
NOT_RUN = [
    # No first call: `f -n` runs the outer f, which only defines f.
    "h(){ f(){ git -C ../rc commit $1; }; }; f(){ h; }; f -n",
    "h(){ f(){ git -C ../rc commit $1; }; }; f(){ :; }; f -n",
    # The first call runs in a subshell.
    "h(){ f(){ git -C ../rc commit $1; }; }; f(){ h; }; ( f ); f -n",
    "h(){ f(){ git -C ../rc commit $1; }; }; f(){ ( h ); }; f; f -n",
    "h(){ f(){ git -C ../rc commit $1; }; }; f(){ :; }; m(){ ( h ); f -n;"
    " }; m",
    # A pipeline element before the last, or a background job (q467 (a)).
    "h(){ f(){ git -C ../rc commit $1; }; }; f(){ h; }; f | cat; f -n",
    "h(){ f(){ git -C ../rc commit $1; }; }; f(){ :; }; h & wait; f -n",
    # The inner f runs with no `-n`.
    "h(){ f(){ git -C ../rc commit $1; }; }; f(){ h; }; f; f x",
    "g() ( f(){ git -C ../rc commit $1; }; f $2 ); f(){ :; }; g a x",
    # A later body of f, or of h, replaces the one h defines.
    "h(){ f(){ git -C ../rc commit $1; }; }; f(){ :; }; h; f(){ :; };"
    " f -n",
    "h(){ f(){ git -C ../rc commit $1; }; }; h(){ :; }; f(){ :; }; h;"
    " f -n",
    "h(){ f(){ git -C ../rc commit $1; }; }; f(){ :; }; h;"
    " h(){ f(){ :; }; }; h; f -n",
    # h defines k, which would define f, but nothing runs k.
    "h(){ k(){ f(){ git -C ../rc commit $1; }; }; }; f(){ :; }; h; f -n",
]
# Bash runs no `-n`; the gate counts (fail closed, the pre-existing
# conditional-call class, as at the base for a self redefinition).
OVER_COUNT = [
    "h(){ f(){ git -C ../rc commit $1; }; }; f(){ :; }; false && h; f -n",
    "h(){ f(){ git -C ../rc commit $1; }; }; f(){ h | cat; }; f; f -n",
    "h(){ f(){ git -C ../rc commit $1; }; }; f(){ h; }; g() ( f ); g;"
    " f -n",
    "h(){ f(){ git -C ../rc commit $1; }; }; f(){ h; }; i() ( f $1 );"
    " i a; i -n",
    "h(){ f(){ git -C ../rc commit $1; }; }; f(){ h; }; f; unset -f f;"
    " f -n",
]
# The carried-name twins, in OVER_COUNT's order: counted at the base.
BASE_OVER_COUNT = [
    "f(){ f(){ git -C ../rc commit $1; }; }; false && f; f -n",
    "f(){ g(){ f(){ git -C ../rc commit $1; }; }; g | cat; }; f; f -n",
    "f(){ g(){ f(){ git -C ../rc commit $1; }; }; g; }; k() ( f ); k;"
    " f -n",
    "f(){ g(){ f(){ git -C ../rc commit $1; }; }; g; }; i() ( f $1 );"
    " i a; i -n",
    "f(){ g(){ f(){ git -C ../rc commit $1; }; }; g; }; f; unset -f f;"
    " f -n",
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


B_STATEMENTS = ("h(){ f(){ git -C ../rc commit $1", " }", " }", " f(){ h",
                " }")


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
    assert gate._has_bypass_outer(shape) is False
    assert gate._bypass_targets(shape, caller) == []
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", OVER_COUNT + BASE_OVER_COUNT)
def test_an_over_count_is_a_class_the_base_has(shape):
    # Fail closed, as the base reads each twin (BASE_OVER_COUNT).
    assert gate._has_bypass(shape) is True


@pytest.mark.parametrize("twin", BASE_OVER_COUNT)
def test_each_twin_is_counted_with_the_mode_off_or_on(twin, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._bypass_hits_rc(twin, caller, rc_common) is True


@pytest.mark.parametrize("shape", NOW_AT_RC + NOW_AT_OTHER)
def test_the_hint_names_each_new_count(shape):
    assert gate._func_self_redef_hint(shape) is True


def test_the_nested_body_is_recorded_for_the_body_that_defines_it():
    state = _state(*B_STATEMENTS)
    assert state["xredefs"] == {
        "h": {"f": ("h(){ f(){ git -C ../rc commit $1",)}}
    # The later top-level f replaces the flat body.
    assert gate._func_statements(state, "f") == (" f(){ h",)
    assert not _before(_state, *B_STATEMENTS).get("xredefs")


def test_a_subshell_body_records_its_nested_body():
    state = _state("g() ( f(){ git -C ../rc commit $1", " }", " f $2 )",
                   "f(){ :", " }")
    assert state["subxredefs"] == {
        "g": {"f": ("g() ( f(){ git -C ../rc commit $1",)}}


def test_a_body_that_differs_makes_a_runner():
    state = _state(*B_STATEMENTS)
    assert gate._func_redef_runner(state, "h") is True
    # f runs no redefinition of its own; it calls the runner h.
    assert gate._func_redef_callees(state, "f") == ("h",)
    assert gate._func_redef_runner(state, "f") is True
    ran = gate._func_redef_ran(state, "f")
    assert ran["defs"]["f"] == state["xredefs"]["h"]["f"]
    assert _before(gate._func_redef_runner, state, "h") is False


def test_a_body_already_defined_makes_no_runner():
    # No later body of f: h defines the body f already has.
    state = _state("h(){ f(){ git -C ../rc commit $1", " }", " }")
    assert state["xredefs"]["h"]["f"] == state["defs"]["f"]
    assert gate._func_redef_runner(state, "h") is False
    # Once f is replaced, a call of h defines it again.
    gate._func_calls(state, "f(){ :")
    gate._func_calls(state, " }")
    assert gate._func_redef_runner(state, "h") is True


def test_a_later_body_of_the_runner_drops_its_record():
    state = _state(*B_STATEMENTS, "h(){ :", " }")
    assert "h" not in state["xredefs"]
    assert gate._func_redef_runner(state, "h") is False
