r"""S144-Q-381: what a split substitution runs keeps its assignments in
that substitution's subshell, so `g(){ $C; }; C='git -C <rc> commit -n';
h(){ r=$(true; C=x); }; h; g` counts at RC.

The walk cuts a command at its statement breaks, inside a substitution
too (S144-Q-283 (a)), and walks each piece as a statement of the reading,
recording its assignments into the reading's variables. So `C=x)` (the
piece past the break) overwrote the caller's C twice: at the body's
definition, and at the call, where the S144-Q-330 replay read every body
entry (S144-Q-360 keeps such a piece as a continuation entry,
_FUNC_CONT_MARK) as a statement of the CALLER. Bash runs it in the
substitution's subshell (a MISS, fail open). The filing named only the
replay; measured, the walk's own reading is the other half: the
top-level `C='git -C <rc> commit -n'; r=$(true; C=x); $C` read
_has_bypass False too (its targets were already [<rc>]).

Measured with Git Bash 5.2.37 (a `touch RAN` twin of each shape, the full
Git Bash path, run from <tmp>/caller): bash runs the held command in rc
for every NOW_AT_RC and NOW_COUNTED shape, where each UNCHANGED answer
places it, and runs nothing for any OVER_COUNTS shape.

DECISIONS (recorded in the commit):
- Under _SPLIT_SUBSHELL both walks (_has_bypass's and _placed_reading's)
  read a piece inside a split body's reach with their own copy of the
  variables, taken at the first such piece and dropped at the first piece
  past it (_split_scope): the piece still sees the caller's values, as a
  subshell does. The directory is not scoped (a cd there still moves the
  walk, as before: `r=$(true; cd <rc>); git commit -n` keeps [<rc>,
  caller]).
- And the call replay reads a body through

  _func_replay_view: a continuation piece is skipped up to the `)` or
  backtick that closes the substitution its chain opened (_func_split_scan,
  quotes read as _paren_marks reads them), and only the text past that
  close is replayed (`r=$(true; true) && C=...` keeps its `C=`). A
  continuation the scan finds nothing open for is replayed whole, as
  before, so the view drops only text the scan reads as inside.
- The piece that opens the substitution is replayed as before: measured,
  its reading already stops at its `$(` (`h(){ r=$(C=x; true); }; h; g`
  counts, `h(){ $(cd <rc>; true); }; h; git commit -n` stays in caller).
- The filed over-counts stay counted (fail closed): the mode-on walk no
  longer counts them, but the layer pattern the filing names keeps the
  answer without the mode as its prefix, and _has_bypass ORs the two
  walks (the S144-Q-371 pattern), so no count is ever dropped. Reverses
  if: the gate drops the prefix promise for a reading measured exact.
- The targets layer walks again only when the mode-on walk counts
  COMMAND by itself (not _has_bypass_outer's OR), so an over-count gains
  no [None] (the S144-Q-390 class): `C=x; r=$(true; C=<git>); $C` stays
  [<rc>].
- The other body readers (the S144-Q-359 cd steps' flatness, the
  S144-Q-361 position binding, the S144-Q-343 scan) still read every
  bare piece.

The fix is a mode (_SPLIT_SUBSHELL): True reads it, False never (the
walk before this row). It moves _has_bypass, so the memo key reads it
and _has_bypass ORs the walk without it (OUTERMOST); _bypass_targets
keeps the answer without it as its prefix (the OUTERMOST layer,
_bypass_targets_split_subshell).
"""
from __future__ import annotations

from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

_GIT = "'git -C ../rc commit -n'"
_SET = f"C={_GIT}; "
_G = "g(){ $C; }; "

# Each a MISS before this row (bash runs the commit in rc).
NOW_AT_RC = [
    _G + _SET + "h(){ r=$(true; C=x); }; h; g",
    _G + _SET + "h(){ r=$(true;C=x); }; h; g",
    _G + _SET + "h(){ r=$(true; C=x) ; }; h; g",
    _G + _SET + "h(){ r=$(true\nC=x); }; h; g",
    _G + _SET + "h(){ r=$(true && C=x); }; h; g",
    _G + _SET + "h(){ r=$(true & C=x); }; h; g",
    _G + _SET + "h(){ r=$(true | C=x); }; h; g",
    _G + _SET + "h(){ r=$(true; C=x; true); }; h; g",
    _G + _SET + "h(){ r=$(true; s=$(true; C=x); true); }; h; g",
    _G + _SET + "h(){ r=`true; C=x`; }; h; g",
    _G + _SET + "h(){ r=$(true; C=x)$(true; C=y); }; h; g",
    _G + _SET + "h(){ r=$(true; echo ')'; C=x); }; h; g",
]
# Each read _has_bypass False before this row; their targets were already
# [rc] (the placement walk read them right), so only the count was missed.
NOW_COUNTED = [
    _SET + "r=$(true; C=x); $C",
    _SET + "echo $(true; C=x); $C",
    _SET + "r=`true; C=x`; $C",
    _SET + "r=$(true; C=x; true); $C",
    _SET + "r=$(true; s=$(true; C=x); true); $C",
    _SET + "r=$(true\nC=x); $C",
    _SET + "x=$(true; C=x)$(true; C=y); $C",
    _SET + "r=$(true; C=x) && $C",
    "F=-n; r=$(true; F=x); git -C ../rc commit $F",
    "C='git commit -n'; r=$(true; C=x); cd ../rc; $C",
]
# Unchanged answers: text past the close runs in the caller, the opener
# was read right already, and the cd shapes keep their places.
UNCHANGED = [
    ("g(){ $C; }; C=x; h(){ r=$(true; true) && C=" + _GIT + "; }; h; g",
     ["rc"]),
    ("g(){ $C; }; C=x; h(){ r=$(true; true); C=" + _GIT + "; }; h; g",
     ["rc"]),
    ("g(){ $C; }; C=x; h(){ r=$(true; true)$(true; true); C=" + _GIT
     + "; }; h; g", ["rc"]),
    ("g(){ $C; }; C=x; h(){ r=$(true; true); }; " + _SET + "h; g",
     ["rc"]),
    (_G + _SET + "h(){ r=$(C=x; true); }; h; g", ["rc"]),
    (_G + _SET + "h(){ $(C=x; true); }; h; g", ["rc"]),
    (_G + _SET + "h(){ true && $(C=x; true); }; h; g", ["rc"]),
    (_G + _SET + 'h(){ r="$(true; C=x)"; }; h; g', ["rc"]),
    ("g(){ C=" + _GIT + "; }; C=x; h(){ r=$(g; true); }; h; $C", []),
    ("g(){ C=" + _GIT + "; }; C=x; h(){ echo $(g; true); }; h; $C", []),
    ("h(){ $(cd ../rc; true); }; h; git commit -n", ["caller"]),
    ("h(){ echo $(cd ../rc; true); }; h; git commit -n", ["caller"]),
    ("h(){ r=$(true; cd ../rc); }; h; git commit -n",
     ["rc", "caller", None]),
    ("h(){ r=$(true; cd ../rc) && cd ../rc; }; h; git commit -n",
     ["rc", "rc", None]),
    ("r=$(true; cd ../rc); git commit -n", ["rc", "caller"]),
    ("C=x; r=$(true; true); " + _SET + "$C", ["rc"]),
    ("C=x; r=$(true; " + _SET + "$C)", ["rc"]),
    (_SET + 'r="$(true; C=x)"; $C', ["rc"]),
    ("C=x; r=$(true; true) && " + _SET + "$C", ["rc"]),
    ("g(){ C=" + _GIT + "; }; C=x; r=$(true; g); $C", []),
    # Not a substitution: a subshell paren keeps no continuation entry
    # (filed S144-Q-408), so the replay still reads `C=x)` (a miss).
    (_G + _SET + "h(){ (true; C=x); }; h; g", []),
]
# The filed over-counts (bash runs nothing): the mode-on walk no longer
# counts them; the layers keep the count (fail closed, see DECISIONS).
OVER_COUNTS = [
    _G + "h(){ r=$(true; C=" + _GIT + "); }; C=x; h; g",
    "g(){ C=" + _GIT + "; }; C=x; h(){ r=$(true; g); }; h; $C",
    _G + "h(){ r=$(true; true; C=" + _GIT + "); }; C=x; h; g",
    "C=x; r=$(true; C=" + _GIT + "); $C",
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _old(func, *args, **kwargs):
    """FUNC(*ARGS) with the replay view off: the walk before this row."""
    token = gate._SPLIT_SUBSHELL.set(False)
    try:
        return func(*args, **kwargs)
    finally:
        gate._SPLIT_SUBSHELL.reset(token)


def _walk_only(command):
    """The top-level walk with the reading, no OR with the walk without."""
    return gate._memo_scope(gate.functools.partial(
        gate._has_bypass_split_subshell_walk, extra=True, expand=True,
        late=True), gate._comment_free(command))


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_a_body_split_substitution_runs_in_its_subshell(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["rc"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_each_new_count_was_a_miss_before_this_row(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _old(gate._has_bypass, shape) is False
    assert _old(gate._bypass_targets, shape, caller) == []
    assert _old(gate._bypass_hits_rc, shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", NOW_COUNTED)
def test_a_top_level_split_substitution_keeps_its_assignments(shape,
                                                              tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert _old(gate._has_bypass, shape) is False
    assert _names(gate._bypass_targets(shape, caller)) == ["rc"]
    assert _names(_old(gate._bypass_targets, shape, caller)) == ["rc"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize(("shape", "names"), UNCHANGED)
def test_unchanged_answers(shape, names, tmp_path):
    caller, _ = _repos(tmp_path)
    assert gate._has_bypass(shape) is bool(names)
    assert _old(gate._has_bypass, shape) is bool(names)
    assert _names(gate._bypass_targets(shape, caller)) == names
    assert _names(_old(gate._bypass_targets, shape, caller)) == names


@pytest.mark.parametrize("shape", OVER_COUNTS)
def test_over_counts_leave_the_walk_and_stay_counted(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _walk_only(shape) is False
    assert _old(_walk_only, shape) is True
    assert gate._has_bypass(shape) is True
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True
    # No [None] appended: the layer reads the mode-on walk alone.
    assert _names(gate._bypass_targets(shape, caller)) == ["rc"]


@pytest.mark.parametrize(
    "shape",
    NOW_AT_RC + NOW_COUNTED + OVER_COUNTS + [s for s, _n in UNCHANGED])
def test_the_old_answer_is_a_prefix(shape, tmp_path):
    caller, _ = _repos(tmp_path)
    old = _old(gate._bypass_targets, shape, caller)
    new = gate._bypass_targets(shape, caller)
    assert new[:len(old)] == old


def test_the_layer_base_is_the_walk_with_the_mode_off(tmp_path,
                                                       monkeypatch):
    caller, _ = _repos(tmp_path)
    seen = []
    inner = gate._bypass_targets_func_paren_cd

    def spy(command, cwd):
        seen.append(gate._SPLIT_SUBSHELL.get())
        return inner(command, cwd)

    monkeypatch.setattr(gate, "_bypass_targets_func_paren_cd", spy)
    gate._bypass_targets(NOW_AT_RC[0], caller)
    assert seen[:1] == [False]
    assert True in seen


def test_a_command_with_no_hint_is_walked_once(tmp_path, monkeypatch):
    caller, _ = _repos(tmp_path)
    seen = []
    inner = gate._bypass_targets_func_paren_cd

    def spy(command, cwd):
        seen.append(gate._SPLIT_SUBSHELL.get())
        return inner(command, cwd)

    monkeypatch.setattr(gate, "_bypass_targets_func_paren_cd", spy)
    gate._bypass_targets("git -C ../rc commit -n", caller)
    assert seen == [False]


@pytest.mark.parametrize(("command", "hinted"), [
    ("r=$(true; C=x); $C", True),
    ("r=`true; C=x`; $C", True),
    ("g(){ C=x; }; echo $(true; g)", True),
    ("g(){ C=x; }; echo $(true; echo ')'; g)", True),
    ("r=$(true; s=$(true; C=x); true)", True),
    ("g(){ true; }; echo $(true; g)", False),
    ("echo $(true; true)", False),
    ("r=$(git rev-parse HEAD)", False),
    ("g(){ C=x; }; r=$(g)", False),
    ("r=$(true; echo ')'; C=x)", False),
    ("echo $(cat <<E\n(\nE\n); git -C ../rc commit -n", False),
    ("C=x; $C", False),
    ("g(){ C=x; }; g", False),
])
def test_the_hint(command, hinted):
    assert gate._split_subshell_hint(command) is hinted


def _reach(end, variables):
    reach = gate._split_reach(variables)
    reach[0] = end
    return reach


def test_the_reach_keeps_the_split_bodies_slots_first():
    variables = {"C": "git"}
    reach = gate._split_reach(variables)
    assert reach[:2] == [0, False] and reach[2:5] == [None] * 3
    assert reach[5] is variables and reach[6] is None


def test_the_scope_puts_the_values_back_past_the_reach():
    variables = {"C": "git"}
    reach = _reach(10, variables)
    gate._split_scope(5, reach)
    assert reach[6] == {"C": "git"} and reach[6] is not variables
    variables["C"] = "x"  # a piece inside assigns, in the walk's dict
    variables["D"] = "y"
    gate._split_scope(8, reach)
    assert reach[6] == {"C": "git"}
    gate._split_scope(10, reach)
    assert variables == {"C": "git"} and reach[6] is None
    assert reach[5] is variables


def test_the_scope_outside_any_split_moves_nothing():
    variables = {"C": "git"}
    reach = _reach(2, variables)
    gate._split_scope(3, reach)
    variables["C"] = "x"
    gate._split_scope(4, reach)
    assert variables == {"C": "x"} and reach[6] is None


def test_the_scope_with_the_mode_off_moves_nothing():
    variables = {"C": "git"}
    reach = _reach(10, variables)
    _old(gate._split_scope, 5, reach)
    variables["C"] = "x"
    _old(gate._split_scope, 12, reach)
    assert variables == {"C": "x"} and reach[6] is None


def test_the_scope_reads_no_reach_it_did_not_make():
    reach = [10, False, None, None, None]
    gate._split_scope(5, reach)
    assert reach == [10, False, None, None, None]


def test_has_bypass_outer_reads_the_new_layer():
    shape = NOW_AT_RC[0]
    assert gate._has_bypass_outer(shape) is True
    assert _old(gate._has_bypass_outer, shape) is False


def test_the_memo_key_reads_the_mode():
    shape = NOW_AT_RC[0]

    def both():
        return (gate._has_bypass(shape, depth=1),
                _old(gate._has_bypass, shape, depth=1))

    assert gate._memo_scope(both) == (True, False)


# The scan: (index past the first close of an open STACK, stack at end).
@pytest.mark.parametrize(("text", "stack", "answer"), [
    (" C=x)", ("(",), (5, ())),
    (" C=x", ("(",), (None, ("(",))),
    (" true) ", ("(",), (6, ())),
    (" s=$(true", ("(",), (None, ("(", "("))),
    (" C=x)", ("(", "("), (None, ("(",))),
    (" C=x`", ("`",), (5, ())),
    (" echo ')'", ("(",), (None, ("(",))),
    (' echo ")"', ("(",), (None, ("(",))),
    (" echo \\)", ("(",), (None, ("(",))),
    (" C=x)$(true", ("(",), (5, ("(",))),
    ("r=$(true", (), (None, ("(",))),
    ("r=`true", (), (None, ("`",))),
    ("r=$(true)", (), (None, ())),
    (" x)", (), (None, ())),
    (" `a` C=x)", ("(",), (9, ())),
])
def test_the_scan(text, stack, answer):
    assert gate._func_split_scan(text, stack) == answer


def _entry(link, piece):
    return f"{gate._FUNC_CONT_MARK}{link}{gate._FUNC_CONT_MARK}{piece}"


@pytest.mark.parametrize(("entries", "view"), [
    (["r=$(true", _entry(";", " C=x)")], ("r=$(true",)),
    (["r=$(true", _entry(";", " C=x"), _entry(";", " true)")],
     ("r=$(true",)),
    (["r=$(true", _entry(";", " true) "), " C=y"],
     ("r=$(true", " C=y")),
    (["r=$(true", _entry(";", " true)$(true"), _entry(";", " C=x)")],
     ("r=$(true", "$(true")),
    (["r=$(true", _entry(";", " true) && C=y")],
     ("r=$(true", " && C=y")),
    # Nothing open by the scan: the continuation is replayed whole.
    (["r=x", _entry(";", " C=x)")], ("r=x", " C=x)")),
    (["r=`true", _entry(";", " C=x`")], ("r=`true",)),
])
def test_the_view(entries, view):
    assert gate._func_replay_view(tuple(entries)) == view


def test_the_view_with_the_mode_off_is_the_bare_pieces():
    entries = ("r=$(true", _entry(";", " C=x)"))
    assert _old(gate._func_replay_view, entries) == ("r=$(true", " C=x)")


def test_the_flatness_and_binding_read_every_bare_piece(monkeypatch):
    """Only the replay loop reads the view (see DECISIONS)."""
    state = gate._func_call_state()
    state["defs"]["h"] = ["h(){ r=$(true", _entry(";", " C=x)")]
    seen = []
    monkeypatch.setattr(
        gate, "_func_replay_bind",
        lambda variables, statements, args: seen.append(statements) or {})
    looped = []
    inner = gate._func_replay_body

    def spy(state, statements, variables, depth, where):
        looped.append(statements)
        return inner(state, statements, variables, depth, where)

    monkeypatch.setattr(gate, "_func_replay_body", spy)
    variables = {"C": "keep"}
    gate._func_replay(state, "h", variables)
    assert seen == [("h(){ r=$(true", " C=x)")]
    assert looped == [("h(){ r=$(true",)]
    assert variables["C"] == "keep"
