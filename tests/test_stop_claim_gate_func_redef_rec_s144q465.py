r"""S144-Q-465 (a): a held body carries its own records.

S144-Q-428 / S144-Q-445 record what a function's body defines by NAME
("redefs", "xredefs"), so a later top-level body of a held name dropped
what the held body defines: in `f(){ g(){ f(){ git -C <rc> commit $1;
}; }; g; f $2; }; g(){ :; }; f a -n` the top-level `g(){ :; }` dropped
g's record, though f's call defines the nested g again before calling
it, and `f $2` read the outer f (no commit). It was a MISS (fail open)
with the mode on and off; so were the three-deep `k(){ h(){ f(){ ...;
}; }; }; h(){ :; }; f(){ :; }; k; h; f -n` and a self redefinition held
for another name (`k(){ g(){ g(){ ...; }; }; }; g(){ :; }; k; g; g -n`).

Measured with Git Bash 5.2.37: each NOW_AT_RC shape run from <tmp>/caller
behind a `git` function that prints its `-C` directory and whether `-n`
was given runs the commit in rc with `-n`; the NOW_AT_OTHER shape runs it
in other with `-n`. NOT_RUN shapes bash runs with no `-n`, or not at all.
NO_LONGER_OVER_COUNTED shapes bash runs with no commit, and the base
counted them (fail closed): the name keeps the records of the outer body
after its call defined an inner one.

DECISIONS (recorded in the commit):
- No new mode: the change runs under _FUNC_SELF_REDEF (S144-Q-428's
  OUTERMOST layer), so the mode-off answers are the old ones and stay the
  prefix of _bypass_targets.
- Records are carried WITH the held body, not keyed by its text: a body
  tuple omits its nested definitions (g's body above is ()), so two g
  bodies holding different nested f bodies would share a text key.
  _func_redef_record holds each closing body's record ("recopen", then
  "recs" under the enclosing name); _func_redef_install defines a held
  body with its record, in _func_redef_view, _func_redef_effect and so
  _func_redef_apply; the body walk (_func_call_read's view) and the seed
  carry (_func_sub_redefs, _func_sub_load, _func_sub_scan) carry them.
- _func_redef_runner: a held body also makes a runner while its record
  differs from the one held for that name (_func_redef_rec_now): the same
  body text may hold other nested bodies.
- Not in scope, filed S144-Q-469: a nested body read flat at the top
  level (`g(){ f(){ :; }; }` replaces f although g never ran), with the
  mode off too.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

ROW_A = ("f(){ g(){ f(){ git -C ../rc commit $1; }; }; g; f $2; };"
         " g(){ :; }; f a -n")

# Run from <tmp>/caller; ../rc is RC. Git Bash runs the commit in rc.
NOW_AT_RC = [
    ROW_A,
    "function f { function g { function f { git -C ../rc commit $1; }; };"
    " g; f $2; }; function g { :; }; f a -n",
    'f(){ g(){ f(){ git -C ../rc commit "$@"; }; }; g; f "$@"; };'
    " g(){ :; }; f -n",
    "x=1; f(){ g(){ f(){ git -C ../rc commit $1; }; }; g; f $2; };"
    " g(){ :; }; f a -n",
    # The two calls at the top level.
    "f(){ g(){ f(){ git -C ../rc commit $1; }; }; g; }; g(){ :; }; f;"
    " f -n",
    "f(){ g(){ f(){ git -C ../rc commit $1; }; }; }; g(){ :; }; f; g;"
    " f -n",
    # g's own call of f, inside g.
    "f(){ g(){ f(){ git -C ../rc commit $1; }; f $2; }; g $1 $2; };"
    " g(){ :; }; f a -n",
    # Inside a called body, a subshell, a pipeline, twice.
    "f(){ g(){ f(){ git -C ../rc commit $1; }; }; g; f $2; }; g(){ :; };"
    " m(){ f a -n; }; m",
    "f(){ g(){ f(){ git -C ../rc commit $1; }; }; g; f $2; }; g(){ :; };"
    " ( f a -n )",
    "f(){ g(){ f(){ git -C ../rc commit $1; }; }; g; f $2; }; g(){ :; };"
    " f a -n | cat",
    "f(){ g(){ f(){ git -C ../rc commit $1; }; }; g; f $2; }; g(){ :; };"
    " f a -n; f -n",
    # Three and four bodies deep (the verifier's q523 shape first).
    "k(){ h(){ f(){ git -C ../rc commit $1; }; }; }; h(){ :; }; f(){ :; };"
    " k; h; f -n",
    "k(){ h(){ f(){ git -C ../rc commit $1; }; }; }; h(){ :; }; f(){ :; };"
    " k; h; k; f -n",
    "m(){ k(){ h(){ f(){ git -C ../rc commit $1; }; }; }; }; k(){ :; };"
    " h(){ :; }; f(){ :; }; m; k; h; f -n",
    # A self redefinition held for another name, and inside a self one.
    "k(){ g(){ g(){ git -C ../rc commit $1; }; }; }; g(){ :; }; k; g;"
    " g -n",
    "f(){ f(){ f(){ git -C ../rc commit $1; }; }; }; f; f; f -n",
    "f(){ f(){ g(){ git -C ../rc commit $1; }; }; }; g(){ :; }; f; f;"
    " g -n",
    # The same body text (g's is ()) with another nested body.
    "k(){ g(){ f(){ git -C ../rc commit $1; }; }; }; g(){ f(){ :; }; };"
    " k; g; f -n",
    "k(){ g(){ f(){ git -C ../rc commit $1; }; }; }; g(){ f(){ :; }; };"
    " k; k; g; f -n",
]
# Git Bash runs the commit in other: counted, not at rc.
NOW_AT_OTHER = [
    "f(){ g(){ f(){ git -C ../other commit $1; }; }; g; f $2; };"
    " g(){ :; }; f a -n",
]
# Bash runs no `-n` (or no commit): not counted, before and after.
NOT_RUN = [
    "f(){ g(){ f(){ git -C ../rc commit $1; }; }; g; f $2; }; g(){ :; };"
    " f a x",
    # A later top-level body of g, or of f, after the call.
    "f(){ g(){ f(){ git -C ../rc commit $1; }; }; }; g(){ :; }; f;"
    " g(){ :; }; g; f -n",
    "f(){ g(){ f(){ git -C ../rc commit $1; }; }; }; g(){ :; }; f;"
    " g(){ f(){ :; }; }; g; f -n",
    "k(){ h(){ f(){ git -C ../rc commit $1; }; }; }; h(){ :; }; f(){ :; };"
    " k; h; f(){ :; }; f -n",
    "k(){ h(){ f(){ git -C ../rc commit $1; }; }; }; h(){ :; }; f(){ :; };"
    " k; h(){ :; }; h; f -n",
    # Nothing runs the body that defines the held one.
    "k(){ h(){ f(){ git -C ../rc commit $1; }; }; }; h(){ :; }; f(){ :; };"
    " h; f -n",
    "k(){ h(){ f(){ git -C ../rc commit $1; }; }; }; k(){ :; }; h(){ :; };"
    " f(){ :; }; k; h; f -n",
    "f(){ f(){ g(){ git -C ../rc commit $1; }; }; }; g(){ :; }; f; g -n",
    # The defining call runs in a subshell.
    "f(){ g(){ f(){ git -C ../rc commit $1; }; }; }; g(){ :; }; f; ( g );"
    " f -n",
    "f(){ g(){ f(){ git -C ../rc commit $1; }; }; }; g(){ :; }; ( f; g );"
    " f -n",
]
# Bash runs no commit; the base counted it (the outer body's records
# stayed with f after its call defined the inner f).
NO_LONGER_OVER_COUNTED = [
    "f(){ g(){ git -C ../rc commit $1; }; f(){ :; }; }; g(){ :; }; f;"
    " g(){ :; }; f; g -n",
]
# Counted before and after (bash: commit in rc with -n).
STILL_COUNTED = [
    "f(){ g(){ git -C ../rc commit $1; }; f(){ :; }; }; g(){ :; }; f;"
    " g -n",
]
# Filed S144-Q-469 (a nested body read flat at the top level), not this
# row: bash commits in rc with -n; the gate says False, mode on and off.
FLAT_MISSED = [
    "f(){ g(){ f(){ git -C ../rc commit $1; }; }; g; f $2; };"
    " g(){ f(){ :; }; }; f a -n",
]

A_STATEMENTS = ("f(){ g(){ f(){ git -C ../rc commit $1", " }", " }", " g",
                " f $2", " }")
INNER_F = ("f(){ g(){ f(){ git -C ../rc commit $1",)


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


@pytest.mark.parametrize("shape", NOW_AT_RC + NOW_AT_OTHER)
def test_the_hint_names_each_new_count(shape):
    assert gate._func_self_redef_hint(shape) is True


@pytest.mark.parametrize("shape", NOT_RUN + NO_LONGER_OVER_COUNTED)
def test_a_shape_bash_does_not_run_is_not_counted(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _before(gate._has_bypass, shape) is False
    assert gate._has_bypass(shape) is False
    assert gate._has_bypass_outer(shape) is False
    assert gate._bypass_targets(shape, caller) == []
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", STILL_COUNTED)
def test_the_one_call_shape_still_counts(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", FLAT_MISSED)
def test_the_filed_flat_residue_is_still_missed(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is False
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


def test_a_closing_body_holds_its_record_for_the_enclosing_name():
    state = _state(*A_STATEMENTS)
    empty = (None, (), ())
    assert state["recs"]["g"] == {"f": empty}
    assert state["recs"]["f"] == {
        "g": (None, (("f", INNER_F),), (("f", empty),))}
    assert not _before(_state, *A_STATEMENTS).get("recs")


def test_a_later_body_of_the_held_name_keeps_the_held_record():
    state = _state(*A_STATEMENTS, " g(){ :", " }")
    assert "g" not in state["xredefs"]
    assert "g" not in state["recs"]
    # f's record still holds g's.
    assert state["recs"]["f"]["g"][1] == (("f", INNER_F),)
    view = gate._func_redef_view(state, "f")
    assert view["xredefs"]["g"] == {"f": INNER_F}
    assert gate._func_redef_runner(view, "g") is True
    # STATE itself is not changed by the view.
    assert "g" not in state["xredefs"]
    assert gate._func_redef_runner(state, "g") is False


def test_the_call_applies_the_held_records():
    state = _state(*A_STATEMENTS, " g(){ :", " }")
    ran = gate._func_redef_ran(state, "f")
    assert ran["xredefs"]["g"] == {"f": INNER_F}
    assert ran["defs"]["f"] == INNER_F
    gate._func_redef_note(state, "f")
    gate._func_redef_apply(state)
    assert state["defs"]["f"] == INNER_F
    assert state["xredefs"]["g"] == {"f": INNER_F}


def test_install_replaces_and_drops_each_record():
    state = gate._func_redef_copy(
        {"defs": {"g": ("x",)}, "redefs": {"g": ("y",)},
         "xredefs": {"g": {"h": ("z",)}}, "recs": {"g": {"h": None}}})
    gate._func_redef_install(state, "g", (), (None, (), ()))
    assert state["defs"]["g"] == ()
    assert "g" not in state["redefs"]
    assert "g" not in state["xredefs"]
    assert "g" not in state["recs"]
    # An empty inner body is still a redefinition.
    gate._func_redef_install(state, "g", ("a",), ((), (), ()))
    assert state["redefs"]["g"] == ()
    # No record: the self redefinition is dropped, the others stay.
    other = gate._func_redef_copy(
        {"defs": {}, "redefs": {"g": ("y",)},
         "xredefs": {"g": {"h": ("z",)}}})
    gate._func_redef_install(other, "g", ("b",), None)
    assert "g" not in other["redefs"]
    assert other["xredefs"]["g"] == {"h": ("z",)}


def test_a_copy_does_not_change_the_state_it_copies():
    state = _state(*A_STATEMENTS)
    copy = gate._func_redef_copy(state)
    gate._func_redef_install(copy, "g", (), None)
    copy["recs"].pop("f")
    assert "f" in state["recs"]
    assert state["defs"]["g"] == ()


def test_an_equal_body_with_another_record_makes_a_runner():
    state = _state("k(){ g(){ f(){ git -C ../rc commit $1", " }", " }",
                   " }", " g(){ f(){ :", " }", " }")
    # The two g bodies read the same text.
    assert state["xredefs"]["k"]["g"] == state["defs"]["g"]
    assert gate._func_redef_runner(state, "k") is True
    gate._func_redef_note(state, "k")
    gate._func_redef_apply(state)
    # Once k ran, its record is the one held: k is no runner.
    assert gate._func_redef_runner(state, "k") is False


def test_the_seed_carries_the_records(tmp_path):
    state = _state(*A_STATEMENTS, " g(){ :", " }")
    seed = gate._func_sub_redefs(state)
    kinds = [kind for kind, _items in seed]
    assert "recs" in kinds
    loaded = gate._func_sub_load(gate._func_call_state(),
                                 {gate._FUNC_SUB_REDEFS_KEY: seed})
    assert loaded["recs"] == state["recs"]
    # The scan text holds the nested body a record carries.
    scan = gate._func_sub_scan(((gate._FUNC_SUB_REDEFS_KEY, seed),))
    assert "git -C ../rc commit" in scan
    assert _before(gate._func_sub_redefs, state) == ()


def test_rec_bodies_walks_nested_records():
    leaf = (("a",), (("x", ("b",)),), ())
    rec = (None, (("y", ("c",)),), (("y", leaf),))
    assert gate._func_rec_bodies(rec) == [("c",), ("a",), ("b",)]
    assert gate._func_rec_bodies((None, (), ())) == []


def test_the_records_swap_and_restore():
    state = {"defs": {}, "redefs": {"a": ("x",)}}
    view = {"defs": {}, "redefs": {}, "xredefs": {"g": {}}, "recs": {}}
    before = gate._func_records_swap(state, view)
    assert state["xredefs"] is view["xredefs"]
    assert before["redefs"] == {"a": ("x",)}
    assert before["xredefs"] is gate._FUNC_POS_NONE
    gate._func_records_swap(state, before)
    assert state == {"defs": {}, "redefs": {"a": ("x",)}}
    # No view (STATE itself), or an empty restore: nothing changes.
    assert gate._func_records_swap(state, state) == {}
    assert gate._func_records_swap(state, {}) == {}
    assert state == {"defs": {}, "redefs": {"a": ("x",)}}
