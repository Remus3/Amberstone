r"""S144-Q-428: a body that defines the function it then calls is read.

_func_calls keeps a body's nested definition in the nested body only and
defines each closed body under its name in one map, so the outer body's
close REPLACED the inner definition of the same name: `f(){ f(){ git -C
<rc> commit $1; }; f $2; }; f a -n` read the outer body's `f $2` as a
call of the outer body again (no commit), and a later top-level `f -n`
after `f(){ f(){ ... }; }; f a` read the empty outer body. Both were a
MISS (fail open).

Measured with Git Bash 5.2.37: each NOW_AT_RC shape run from <tmp>/caller
behind a `git` function that prints its `-C` directory, or the current
one, when it is given `-n`, runs the commit in rc; each NOW_AT_OTHER shape
runs it in other. NOT_RUN shapes bash runs with no `-n`.

DECISIONS (recorded in the commit):
- Under a new mode (_FUNC_SELF_REDEF), a `{` body closed directly inside
  an open `{` body of the SAME name is recorded as that outer body's
  redefinition ("redefs"); a body text read for the outer name resolves a
  call of that name to the inner body, and the call-time body walk gets
  the inner body under that name. Position-insensitive: a self-call
  BEFORE the nested definition reads the inner body too (bash would
  recurse into the outer one); that only adds (fail closed).
- The sibling sweep: a top-level call of such a function leaves the inner
  body defined under the name for the statements after it (bash runs the
  nested definition), so `f(){ f(){ ... $1; }; }; f a; f -n` counts.
- The fix is a mode, as for S144-Q-426 / S144-Q-429: False is the reading
  before this row exactly; a top-level _has_bypass of a command
  _func_self_redef_hint names (a function head name twice) is the walk
  without it OR the walk with it, and _bypass_targets keeps the answer
  without it as its prefix. The memo key reads the mode.
"""
from __future__ import annotations

import functools
from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

# Run from <tmp>/caller; ../rc is RC. Git Bash runs the commit in rc.
NOW_AT_RC = [
    "f(){ f(){ git -C ../rc commit $1; }; f $2; }; f a -n",
    'f(){ f(){ git -C ../rc commit $1; }; f "$2"; }; f a -n',
    "function f { function f { git -C ../rc commit $1; }; f $2; }; f a -n",
    'f(){ f(){ git -C ../rc commit "$@"; }; f "$@"; }; f -n',
    "f(){ echo hi; f(){ git -C ../rc commit $1; }; f $2; }; f a -n",
    "f(){ f(){ git -C ../rc commit $1; }; f $2; }; X=-n; f a $X",
    "f(){ f(){ $1; }; f \"$2\"; }; f a 'git -C ../rc commit -n'",
    "f(){ f(){ git -C ../rc commit $1; }; f $2; }; cd ../other; f a -n",
    "f(){ f(){ git -C ../rc commit $1; }; if true; then f $2; fi; }; f a -n",
    "f(){ f(){ git -C ../rc commit $1; }; f $2; }; f a -n x",
    "f(){\nf(){ git -C ../rc commit $1; }\nf $2\n}\nf a -n",
    # The sibling sweep: a later top-level call runs the inner body.
    "f(){ f(){ git -C ../rc commit $1; }; }; f a -n; f -n",
    "f(){ f(){ git -C ../rc commit $1; }; f $2; }; f a -n; f -n",
]
# Git Bash runs the commit in other: counted, not at rc.
NOW_AT_OTHER = [
    "f(){ f(){ git -C ../other commit $1; }; f $2; }; f a -n",
]
# Bash runs no `-n`: not counted before this row, and still not.
NOT_RUN = [
    "f(){ f(){ git -C ../rc commit $1; }; f $2; }; f a x",
    "f(){ f(){ git -C ../rc commit $1; }; }; f -n",
    "f(){ f(){ git -C ../rc commit $2; }; f x; }; f a -n",
    "f(){ f(){ git -C ../rc commit $1; }; f x; }; f -n",
]
# Counted at rc before this row and still (bash runs each in rc).
UNCHANGED_AT_RC = [
    "f(){ g(){ git -C ../rc commit $1; }; g $2; }; f a -n",
    "f(){ git -C ../rc commit $1; }; f -n",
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
def test_each_new_count_was_a_miss_before_this_row(shape, tmp_path):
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


@pytest.mark.parametrize("shape", UNCHANGED_AT_RC)
def test_an_unchanged_shape_counted_before(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _before(gate._has_bypass, shape) is True
    assert _names(_before(gate._bypass_targets, shape, caller)) == ["rc"]
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["rc"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


def test_the_inner_body_is_recorded_as_a_redefinition():
    state = _state("f(){ f(){ git -C ../rc commit $1", " }", " f $2", " }")
    assert gate._func_statements(state, "f") == (" f $2",)
    assert gate._func_statements(state, "f", marks=False) == (" f $2",)
    assert state["redefs"]["f"] == ("f(){ f(){ git -C ../rc commit $1",)
    assert "redefs" not in _before(
        _state, "f(){ f(){ git -C ../rc commit $1", " }", " f $2", " }")


def test_a_body_text_reads_the_self_call_as_the_inner_body():
    state = _state("f(){ f(){ git -C ../rc commit $1", " }", " f $2", " }")
    # S144-Q-426 keeps the call (the inner body reads a position).
    assert gate._func_body_text(state, "f") == "f $2"
    token = gate._FUNC_CALL_NESTED.set(False)
    try:
        assert gate._func_body_text(state, "f") == "git -C ../rc commit $1"
        assert _before(gate._func_body_text, state, "f") == ""
    finally:
        gate._FUNC_CALL_NESTED.reset(token)


def test_a_different_inner_name_is_no_redefinition():
    state = _state("f(){ g(){ git -C ../rc commit $1", " }", " g $2", " }")
    assert state.get("redefs", {}) == {}


def test_a_later_outer_definition_drops_the_redefinition():
    state = _state("f(){ f(){ git -C ../rc commit $1", " }", " f $2", " }",
                   "f(){ echo hi", " }")
    assert "f" not in state["redefs"]


def _read(*statements):
    state = gate._func_call_state()
    texts = []
    for statement in statements:
        gate._func_call_read(state, statement, functools.partial(
            lambda found, text, **_kw: found.append(text), texts))
    return state, texts


def test_a_top_level_call_leaves_the_inner_body_defined():
    state, texts = _read("f(){ f(){ git -C ../rc commit $1", " }", " }",
                         "f a")
    assert gate._func_statements(state, "f") == ()
    assert state["redefnext"] == "f"
    gate._func_call_read(state, "f -n", functools.partial(
        lambda found, text, **_kw: found.append(text), texts))
    assert gate._func_statements(state, "f") == (
        "f(){ f(){ git -C ../rc commit $1",)
    assert "f" not in state["redefs"]
    assert texts == ["git -C ../rc commit $1"]


def test_with_the_mode_off_a_call_redefines_nothing():
    state, texts = _before(_read, "f(){ f(){ git -C ../rc commit $1",
                           " }", " }", "f a", "f -n")
    assert gate._func_statements(state, "f") == ()
    assert "redefnext" not in state
    assert texts == []


def test_a_call_inside_a_body_being_defined_redefines_nothing():
    state, _texts = _read("f(){ f(){ git -C ../rc commit $1", " }", " }",
                          "g(){ f a", " }", "echo next")
    assert gate._func_statements(state, "f") == ()
    assert "f" in state["redefs"]


@pytest.mark.parametrize("shape", NOW_AT_RC + NOW_AT_OTHER)
def test_the_hint_names_each_new_count(shape):
    assert gate._func_self_redef_hint(shape) is True
    assert _before(gate._func_self_redef_hint, shape) is False


def test_the_hint_names_no_single_head():
    assert gate._func_self_redef_hint(
        "f(){ g(){ git -C ../rc commit $1; }; g $2; }; f a -n") is False
