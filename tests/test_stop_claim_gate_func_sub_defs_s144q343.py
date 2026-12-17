"""S144-Q-343: a substitution body sees the bash functions defined before
it, so `g(){ $C; }; C='git -C <rc> commit -n'; x=$(g)` counts at RC.

A command substitution runs in a subshell that inherits the shell's
functions and variables. The walk read a substitution body as its own
command seeded with the walk's variables (S144-Q-269, S144-Q-283 (a))
but with no function defined, so a call in it replayed nothing
(S144-Q-330) and walked no body (S144-Q-342): the git command the called
function runs was missed (a MISS, fail open).

Measured with Git Bash 5.2.37 (a `touch RAN` twin of each shape, the full
Git Bash path: a bare `bash` from Windows Python is System32's): bash
runs the held command for every NOW_AT_RC shape below, and runs nothing
for any NO_BYPASS or OVER_COUNTS shape.

DECISIONS (recorded in the commit):
- The body is walked once more with the walk's variables plus
  _FUNC_SUB_KEY, which holds every function defined so far
  (_func_sub_vars); the body's walk moves them into its own
  _func_call_state (_func_sub_load), so only its call machinery
  (S144-Q-330, S144-Q-342) reads them and no definition is read again
  where it stands (that re-read counted `x=$(echo g)` with the value set
  after the definition). The walk runs only for a body naming a defined
  function, a name being a word cut at blanks, operators, quotes, `$` and
  backslashes (_FUNC_SUB_WORD_CUT).
- A body in a function being defined is not read there
  (_func_sub_defining: bash runs it only at a call, and S144-Q-342's
  call-time walk of the body now gets the functions too), so `h(){
  x=$(g); }` uncalled stays clear.
- `unset -f g` and `local` inside a called body are not read (as
  S144-Q-342 records: over-counts, fail closed; S144-Q-358). Reverses
  if: the walk reads them. A body `return` was not read either until
  S144-Q-344 (NO_BYPASS since:
  tests/test_stop_claim_gate_func_return_s144q344.py).
- Filed, not this root: a function body loses the pieces of a
  substitution a statement break splits (`h(){ r=$(true; g); }; h`,
  S144-Q-360; read since by its own mode, _FUNC_SPLIT_BODY:
  tests/test_stop_claim_gate_func_split_body_s144q360.py).

The fix is a mode (_FUNC_SUB_DEFS): True reads it, False never (the walk
before this row). In _has_bypass it only adds walks to the walk's own OR
(queued with the split bodies), so it needs no OR layer. In
_bypass_targets a newly flagged body is placed where it stands, so the
OUTERMOST layer keeps the answer without the reading as its prefix and
appends only the targets it does not name yet.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

_GIT = "'git -C ../rc commit -n'"
_SET = f"C={_GIT}; "
_G = "g(){ $C; }; "

# Run from <tmp>/caller; ../rc is RC, ../other another repo.
NOW_AT_RC = [
    # The filed shape (q428 FILINGS) and q342's STILL_MISSED `x=$(g)`.
    f"f(){{ {_SET}}}; C=x; r=$(f; $C)",
    _G + _SET + "x=$(g)",
    # An argument substitution, backticks, a trailing word, a process
    # substitution, a test, a double-quoted word.
    _G + _SET + "echo $(g)",
    _G + _SET + "x=`g`",
    _G + _SET + "x=$(g) y",
    _G + _SET + "echo a $(g) b",
    _G + _SET + "cat <(g)",
    _G + _SET + '[ "$(g)" ]',
    _G + _SET + 'echo "a$(g)b"',
    # A statement before or after the call, `&&`, `&`, a pipeline, a
    # nested substitution, a group, a loop.
    _G + _SET + "x=$(true; g)",
    _G + _SET + "x=$(g; true)",
    _G + _SET + "x=$(true && g)",
    _G + _SET + "x=$(g &)",
    _G + _SET + "x=$(g | cat)",
    _G + _SET + "x=$(echo $(g))",
    _G + _SET + "y=$(x=$(g))",
    _G + _SET + "{ x=$(g); }",
    _G + _SET + "for i in 1; do x=$(g); done",
    # A nested call to a function defined after the caller; a value one
    # function sets and another runs.
    "g(){ h; }; h(){ $C; }; " + _SET + "x=$(g)",
    f"f(){{ {_SET}}}; C=x; f2(){{ $C; }}; r=$(f; f2)",
    # The value set inside the body.
    _G + "x=$(" + _SET + "g)",
    # A quoted or escaped name, a prefix assignment, a double-quoted
    # substitution, the `function` head.
    _G + _SET + "x=$('g')",
    _G + _SET + "x=$(\\g)",
    _G + _SET + "x=$(G=1 g)",
    _G + _SET + 'x="$(g)"',
    "function g { $C; }; " + _SET + "x=$(g)",
    # Newline breaks.
    f"g(){{ $C; }}\nC={_GIT}\nx=$(g)",
    # A substitution in a called body (S144-Q-342's walk), either order.
    _G + "h(){ x=$(g); }; " + _SET + "h",
    "h(){ x=$(g); }; " + _G + _SET + "h",
]
# Placed from the directory the body runs in.
NOW_AT_RC_BY_CD = [
    "g(){ cd ../rc; $C; }; C='git commit -n'; x=$(g)",
    "g(){ $C; }; C='git commit -n'; x=$(cd ../rc; g)",
]
NO_BYPASS = [
    # The name is a word, not a call; the value is set after.
    _G + _SET + "x=$(echo g)",
    _G + _SET + "x=$(echo $C g)",
    _G + "x=$(g); " + _SET.rstrip("; "),
    "x=$(g); " + _G + _SET.rstrip("; "),
    # A child shell sees no function; `command` looks none up.
    _G + _SET + "x=$(bash -c g)",
    _G + _SET + "x=$(command g)",
    # Single quotes: no substitution.
    _G + _SET + "x='$(g)'",
    # A held value that is no bypass.
    _G + "C='git -C ../rc commit -m x'; x=$(g)",
    # The body redefines the function; the function sets the value first.
    _G + _SET + "x=$(g(){ true; }; g)",
    "g(){ C=true; $C; }; " + _SET + "x=$(g)",
    # The held command is handed to another command.
    "g(){ echo $C; }; " + _SET + "x=$(g)",
    _G + "h(){ echo g; }; " + _SET + "h",
    # A substitution in a function never called runs nothing.
    _G + _SET + "h(){ x=$(g); }",
    # A return before the use (S144-Q-344; an over-count before).
    "g(){ return; $C; }; " + _SET + "x=$(g)",
]
OTHER_ONLY = [
    _G + "C='git -C ../other commit -n'; x=$(g)",
]
# Answers that must not move: the walk already read these.
UNCHANGED = [
    ("g(){ git -C ../rc commit -n; }; x=$(g)", ["rc"]),
    (f"f(){{ {_SET}}}; x=$(f; $C)", ["rc"]),
    (_G + _SET + "x=$(if true; then g; fi)", ["rc"]),
    (_G + _SET + "x=$({ g; })", ["rc"]),
    (_SET + "x=$(g(){ $C; }; g)", ["rc"]),
    (_G + _SET + "g", ["rc"]),
]
# Over-counts recorded as decisions (fail closed; see the docstring).
OVER_COUNTS = [
    _G + _SET + "x=$(unset -f g; g)",
    "g(){ local C=true; $C; }; " + _SET + "x=$(g)",
]
# Filed, not this root (S144-Q-360: a body lost the pieces of a
# substitution a statement break splits); closed since by S144-Q-360's own
# mode (_FUNC_SPLIT_BODY); its pins live in
# tests/test_stop_claim_gate_func_split_body_s144q360.py.
CLOSED_BY_Q360 = [
    _G + _SET + "h(){ r=$(true; g); }; h",
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _old(func, *args, **kwargs):
    """FUNC(*ARGS) with the substitution reading off: the walk before
    this row (the gate's memo lives for one top-level call, so the mode
    reaches the whole walk)."""
    token = gate._FUNC_SUB_DEFS.set(False)
    try:
        return func(*args, **kwargs)
    finally:
        gate._FUNC_SUB_DEFS.reset(token)


@pytest.mark.parametrize("shape", NOW_AT_RC + NOW_AT_RC_BY_CD)
def test_a_substitution_call_counts_at_rc(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["rc"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", NOW_AT_RC + NOW_AT_RC_BY_CD)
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
    assert _old(gate._has_bypass, shape) is False
    assert gate._has_bypass(shape) is True
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", CLOSED_BY_Q360)
def test_closed_by_q360_counts_only_with_its_mode(shape):
    """S144-Q-360 counts it; with that mode off it is a miss."""
    assert gate._has_bypass(shape) is True
    token = gate._FUNC_SPLIT_BODY.set(False)
    try:
        assert gate._has_bypass(shape) is False
    finally:
        gate._FUNC_SPLIT_BODY.reset(token)


def _state(statements):
    state = gate._func_call_state()
    for statement in statements:
        gate._func_calls(state, statement)
    return state


_DEFS_G = ["g(){ $C", "}"]


@pytest.mark.parametrize(("statements", "text", "named"), [
    (_DEFS_G, "g", True),
    (_DEFS_G, "x; 'g' y", True),
    (_DEFS_G, "echo $(\\g)", True),
    (_DEFS_G, "x=$(g)", True),
    # A longer or shorter word is another name; nothing defined.
    (_DEFS_G, "gg; xg; g-x", False),
    ([], "g", False),
])
def test_func_sub_names(statements, text, named):
    assert gate._func_sub_names(_state(statements), text) is named


def test_func_sub_names_needs_the_mode_and_a_state():
    state = _state(_DEFS_G)
    assert gate._func_sub_names(None, "g") is False
    token = gate._FUNC_SUB_DEFS.set(False)
    try:
        assert gate._func_sub_names(state, "g") is False
        assert gate._func_sub_vars(state, "g", {}) is None
    finally:
        gate._FUNC_SUB_DEFS.reset(token)
    assert gate._func_sub_names(state, "g") is True


def test_func_sub_vars_hands_on_every_definition():
    """Every function, not only the named one: a called body may call
    another (h is called by g)."""
    state = _state(["g(){ h", "}", "h(){ $C", "}"])
    seeded = gate._func_sub_vars(state, "g", {"c": "x"})
    assert seeded == {"c": "x", gate._FUNC_SUB_KEY: (
        ("g", ("g(){ h",)), ("h", ("h(){ $C",)))}
    assert gate._func_sub_vars(state, "true", {"c": "x"}) is None


def test_func_sub_load_moves_the_key_into_the_state():
    state = _state(["g(){ $C", "}"])
    variables = gate._func_sub_vars(state, "g", {"c": "x"})
    fresh = gate._func_call_state()
    assert gate._func_sub_load(fresh, variables) is fresh
    assert variables == {"c": "x"}
    assert fresh["defs"] == {"g": ("g(){ $C",)}
    # With no state (the replay off) the key is still removed.
    variables = gate._func_sub_vars(state, "g", {})
    assert gate._func_sub_load(None, variables) is None
    assert variables == {}


def test_func_sub_scan():
    state = _state(["g(){ D=1", "$C x", "}"])
    seed = gate._seed(gate._func_sub_vars(state, "g", {"c": "x"}))
    assert gate._func_sub_scan(seed) == "g(){ D=1\n$C x"
    assert gate._func_sub_scan((("c", "x"),)) == ""


@pytest.mark.parametrize(("statements", "statement", "defining"), [
    ([], "x=$(g)", False),
    ([], "{ x=$(g)", False),
    ([], "h(){ x=$(g)", True),
    ([], "function h { x=$(g)", True),
    (["h(){ true"], "x=$(g)", True),
    (["h()"], "{ x=$(g)", True),
    (["h(){ true", "}"], "x=$(g)", False),
])
def test_func_sub_defining(statements, statement, defining):
    assert gate._func_sub_defining(_state(statements), statement) is defining


def test_func_sub_bodies_reads_each_body_of_a_statement():
    state = _state(_DEFS_G)
    assert gate._func_sub_bodies(state, "x=$(g)") == ["g"]
    assert gate._func_sub_bodies(state, "x=$(true)") == []
    # The statement must name a defined function at all, and stand in no
    # function being defined.
    assert gate._func_sub_bodies(state, "x=$(h)") == []
    assert gate._func_sub_bodies(_state([]), "x=$(g)") == []
    assert gate._func_sub_bodies(state, "h(){ x=$(g)") == []


def test_func_sub_queue_one_queues_once():
    state = _state(_DEFS_G)
    split = []
    for _ in range(2):
        gate._func_sub_queue_one(split, state, "g", {"c": "x"}, "x=$(g)")
    assert split == [("g", gate._seed(gate._func_sub_vars(state, "g",
                                                           {"c": "x"})))]
    gate._func_sub_queue_one(split, state, "true", {}, "x=$(true)")
    gate._func_sub_queue_one(split, state, "g", {}, "h(){ x=$(g)")
    assert len(split) == 1


def test_split_queue_queues_the_plain_body_then_the_seeded_one():
    state = _state(_DEFS_G)
    split = []
    gate._split_queue(split, state, "g; $C", {"c": "x"}, "r=$(g")
    assert split == [
        ("g; $C", (("c", "x"),)),
        ("g; $C", gate._seed(gate._func_sub_vars(state, "g; $C",
                                                  {"c": "x"}))),
    ]
    split = []
    gate._split_queue(split, state, "true", {}, "r=$(true")
    assert split == [("true", ())]


def test_func_sub_queue_reads_only_with_extra():
    state = _state(_DEFS_G)
    split = []
    gate._func_sub_queue(split, {}, state, "x=$(g)", extra=False)
    assert split == []
    gate._func_sub_queue(split, {}, state, "x=$(g)", extra=True)
    assert [body for body, _seed in split] == ["g"]


def test_func_sub_placed_reads_only_with_extra(tmp_path):
    caller, _ = _repos(tmp_path)
    state = _state(_DEFS_G)
    variables = {"c": "git -C ../rc commit -n"}
    targets = []
    gate._func_sub_placed(targets, variables, (caller, 0, False, True, False),
                          state, "x=$(g)")
    assert targets == []
    gate._func_sub_placed(targets, variables, (caller, 0, True, True, False),
                          state, "x=$(g)")
    assert _names(targets) == ["rc"]


def test_split_placed_places_the_seeded_body_too(tmp_path):
    caller, _ = _repos(tmp_path)
    state = _state(_DEFS_G)
    variables = {"c": "git -C ../rc commit -n"}
    walk = {"extra": True, "expand": True, "late": False}
    assert _names(gate._split_placed(state, ("true; g", "r=$(true"), caller,
                                     variables, 1, **walk)) == ["rc"]
    # Not in a function being defined, nor with the mode off.
    assert gate._split_placed(state, ("true; g", "h(){ r=$(true"), caller,
                              variables, 1, **walk) == []
    token = gate._FUNC_SUB_DEFS.set(False)
    try:
        assert gate._split_placed(state, ("true; g", "r=$(true"), caller,
                                  variables, 1, **walk) == []
    finally:
        gate._FUNC_SUB_DEFS.reset(token)


def test_func_call_read_hands_the_statement_on_first():
    """ON_SUBS sees the functions defined BEFORE the statement."""
    state = _state(["g(){ $C", "}"])
    seen = []

    def on_subs(got_state, statement):
        seen.append((statement, sorted(got_state["defs"])))

    assert gate._func_call_read(state, "h(){ true", list, on_subs) is None
    assert seen == [("h(){ true", ["g"])]


def test_the_hint():
    assert gate._func_sub_defs_hint("g(){ $C; }; x=$(g)") is True
    assert gate._func_sub_defs_hint("g(){ $C; }; x=`g`") is True
    assert gate._func_sub_defs_hint("g(){ $C; }; cat <(g)") is True
    assert gate._func_sub_defs_hint("g(){ $C; }; tee >(g)") is True
    assert gate._func_sub_defs_hint("function g { $C; }; x=$(g)") is True
    assert gate._func_sub_defs_hint("g(){ $C; }; g") is False
    assert gate._func_sub_defs_hint("x=$(g)") is False


def test_the_memo_key_carries_the_mode():
    """A run with the reading off must not reuse an entry a run with it on
    made (one top-level call walks both)."""
    shape = _G + _SET + "x=$(g)"

    def both():
        on = gate._has_bypass(shape, depth=1)
        token = gate._FUNC_SUB_DEFS.set(False)
        try:
            off = gate._has_bypass(shape, depth=1)
        finally:
            gate._FUNC_SUB_DEFS.reset(token)
        return on, off

    assert gate._memo_scope(both) == (True, False)


def test_the_layer_appends_past_the_old_answer(tmp_path):
    """A newly flagged body that stands before a counted statement is
    placed past the old answer, not before it: the placed walk with the
    reading on places it first, so the layer, not the walk, keeps the
    prefix."""
    caller, _ = _repos(tmp_path)
    shape = (_G + "C='git -C ../other commit -n'; x=$(g); "
             "D='git -C ../rc commit -n'; $D")
    assert _names(_old(gate._bypass_targets, shape, caller)) == ["rc"]
    assert _names(gate._bypass_targets(shape, caller)) == ["rc", "other"]
    walk = gate._memo_scope(gate._placed, shape, caller, {}, 0)
    assert _names(walk) == ["other", "rc"]
    token = gate._FUNC_SUB_DEFS.set(False)
    try:
        assert _names(gate._memo_scope(gate._placed, shape, caller, {},
                                       0)) == ["rc"]
    finally:
        gate._FUNC_SUB_DEFS.reset(token)
