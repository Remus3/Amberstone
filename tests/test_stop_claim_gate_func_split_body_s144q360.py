r"""S144-Q-360: a function body keeps the substitution a statement break
splits, so `g(){ $C; }; C='git -C <rc> commit -n'; h(){ r=$(true; g);
}; h` counts at RC.

The walk cuts a command at its statement breaks, inside a substitution
too, so h's body was kept as two statements, `r=$(true` and ` g)`. At
the call, S144-Q-342's body text read them one per line and replaced
the second (a call to g, past the `)` _bare strips) by g's own text, so
the walked body was `r=$(true` and `$C` on two lines: an unclosed
substitution, walked as nothing (a MISS, fail open). Inside a split
body's own walk (_IN_SPLIT) the second piece was not kept at all
(_inside_split skips it), so `x=$(h(){ r=$(true; g); }; h)` missed too.
The filing named only that second cause; the first is the one the filed
shape takes (measured: `_func_body_text` gave 'r=$(true\n$C').

Measured with Git Bash 5.2.37 (a `touch RAN` twin of each shape, the full
Git Bash path, run from <tmp>/caller): bash runs the held command in rc
for every NOW_AT_RC, NOW_AT_RC_BY_CD and NOW_PLACED shape, in other for
OTHER_ONLY, where each UNCHANGED answer places it, and runs nothing for
any NO_BYPASS or OVER_COUNTS shape (REPLAY_UNCHANGED: see its comment).

DECISIONS (recorded in the commit):
- A piece that starts inside a substitution an earlier piece of the
  reading opened and a statement break split (REACH, S144-Q-283 (a)) is
  kept in the innermost open function body as a continuation entry:
  _FUNC_CONT_MARK, the separator text between it and the piece before,
  the mark again, the piece (_func_cont_entry). Only the body text reads
  the mark (_func_body_text glues each continuation onto the statement
  it continues, with its own separator, and never replaces such a line
  by a called body); every other reader of a body (the S144-Q-330 call
  replay, S144-Q-359's directory steps, the S144-Q-343 scan) reads the
  bare piece, exactly as before.
- A continuation is kept only behind a statement of the same body (a
  body's first entry is never one), so the glued line always starts at
  the statement that opened the substitution.
- The replay still reads a continuation piece as a caller statement
  (unchanged): `h(){ r=$(true; C=x); }; h; g` stays a miss and two
  shapes stay over-counts (REPLAY_UNCHANGED); filed S144-Q-381.
  S144-Q-381 closed the miss (CLOSED_BY_Q381: a split substitution's
  pieces keep their assignments in its subshell, _SPLIT_SUBSHELL); the
  two over-counts stay counted (fail closed, its layer keeps them).
- `$(false && g)` and `$(true || g)` in a body count, as the walk
  already counts them at the top level (no command is evaluated):
  recorded over-counts, fail closed. Reverses if: the walk evaluates
  `true` / `false`.

The fix is a mode (_FUNC_SPLIT_BODY): True reads it, False never (the
walk before this row). It moves _has_bypass (a new count), so the memo
key reads it; _bypass_targets keeps the answer without it as its prefix
(the OUTERMOST layer, _bypass_targets_func_split).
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
    # The filed shape.
    _G + _SET + "h(){ r=$(true; g); }; h",
    # An argument, a trailing word, a nested split, a process
    # substitution.
    _G + _SET + "h(){ echo $(true; g); }; h",
    _G + _SET + "h(){ echo $(true; g) x; }; h",
    _G + _SET + "h(){ r=$(true; x=$(true; g)); }; h",
    _G + _SET + "h(){ cat <(true; g); }; h",
    # Each separator.
    _G + _SET + "h(){ r=$(true && g); }; h",
    _G + _SET + "h(){ r=$(true | g); }; h",
    _G + _SET + "h(){ r=$(true & g); }; h",
    "g(){ $C; }\nC=" + _GIT + "\nh(){\n r=$(true\n g)\n}\nh",
    # Defined before g; statements around it; the `function` head; a
    # call through another function.
    "h(){ r=$(true; g); }; " + _G + _SET + "h",
    _G + _SET + "h(){ true; r=$(true; g); true; }; h",
    _G + _SET + "function h { r=$(true; g); }; h",
    _G + _SET + "h(){ r=$(true; g); }; k(){ h; }; k",
    # Inside a split body's own walk (_IN_SPLIT: the piece was skipped).
    _G + _SET + "x=$(h(){ r=$(true; g); }; h)",
    # Sibling readers of the same body text: a prefix assignment on the
    # call (S144-Q-357 (b)), a call in `( ... )` (S144-Q-357 (c)), in a
    # substitution (S144-Q-343), in the background; a keyword head in
    # the body; a `return` after it (S144-Q-344).
    _G + "h(){ r=$(true; g); }; C=" + _GIT + " h",
    _G + _SET + "h(){ r=$(true; g); }; (h)",
    _G + _SET + "h(){ r=$(true; g); }; x=$(h)",
    _G + _SET + "h(){ r=$(true; g); }; h &",
    _G + _SET + "h(){ for i in 1; do r=$(true; g); done; }; h",
    _G + _SET + "h(){ if true; then r=$(true; g); fi; }; h",
    _G + _SET + "h(){ r=$(true; g); return; }; h",
]
# Placed from the directory the substitution runs in (S144-Q-359's walk).
NOW_AT_RC_BY_CD = [
    "g(){ $C; }; C='git commit -n'; h(){ r=$(cd ../rc; g); }; h",
    "g(){ $C; }; C='git commit -n'; h(){ cd ../rc; r=$(true; g); }; h",
]
# Counted before (the walk flagged it) but placed nowhere: now placed.
NOW_PLACED = [
    _G + _SET + "h(){ r=`true; g`; }; h",
]
NO_BYPASS = [
    # Never called; the name is a word; quoted; redefined first.
    _G + _SET + "h(){ r=$(true; g); }",
    _G + _SET + "h(){ r=$(true; echo g); }; h",
    _G + _SET + "h(){ r='$(true; g)'; }; h",
    _G + _SET + "h(){ r=$(true; g(){ true; }; g); }; h",
    # A `return` before it (S144-Q-344).
    _G + _SET + "h(){ return; r=$(true; g); }; h",
]
OTHER_ONLY = [
    _G + "C='git -C ../other commit -n'; h(){ r=$(true; g); }; h",
]
# Answers that must not move: the walk already read these.
UNCHANGED = [
    (_G + _SET + "h(){ r=$(g; true); }; h", ["rc"]),
    ("h(){ r=$(true; git -C ../rc commit -n); }; h", ["rc"]),
    (_G + _SET + "h(){ r=$(g); }; h", ["rc"]),
    (_G + _SET + "x=$(true; g)", ["rc"]),
    # A subshell body (S144-Q-357 (a)) and a double-quoted substitution
    # were read already; a cd inside the substitution moves no caller.
    (_G + _SET + "h() ( r=$(true; g) ); h", ["rc"]),
    (_G + _SET + 'h(){ r="$(true; g)"; }; h', ["rc"]),
    ("h(){ r=$(cd ../rc; true); }; h; git commit -n", ["caller"]),
]
# S144-Q-381 (filed): the call replay reads a continuation piece as a
# statement of the caller; this row leaves that reading as it was.
REPLAY_UNCHANGED = [
    # bash runs nothing; the walk counts each (over-counts).
    (_G + "h(){ r=$(true; C=" + _GIT + "); }; C=x; h; g", ["rc"]),
    ("g(){ C=" + _GIT + "; }; C=x; h(){ r=$(true; g); }; h; $C", ["rc"]),
]
# S144-Q-381 closed it: bash runs it in rc; the walk read `C=x` as the
# caller's (with _SPLIT_SUBSHELL off, as before: a miss).
CLOSED_BY_Q381 = [
    _G + _SET + "h(){ r=$(true; C=x); }; h; g",
]
# Over-counts recorded as decisions (fail closed; see the docstring).
OVER_COUNTS = [
    _G + _SET + "h(){ r=$(false && g); }; h",
    _G + _SET + "h(){ r=$(true || g); }; h",
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _old(func, *args, **kwargs):
    """FUNC(*ARGS) with the continuation reading off: the walk before
    this row (the gate's memo lives for one top-level call, so the mode
    reaches the whole walk)."""
    token = gate._FUNC_SPLIT_BODY.set(False)
    try:
        return func(*args, **kwargs)
    finally:
        gate._FUNC_SPLIT_BODY.reset(token)


@pytest.mark.parametrize("shape", NOW_AT_RC + NOW_AT_RC_BY_CD + NOW_PLACED)
def test_a_split_substitution_in_a_body_counts_at_rc(shape, tmp_path):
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


@pytest.mark.parametrize("shape", NOW_PLACED)
def test_each_new_place_was_unplaced_before_this_row(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _old(gate._has_bypass, shape) is True
    assert _old(gate._bypass_targets, shape, caller) == []
    assert _old(gate._bypass_hits_rc, shape, caller, rc_common) is False


@pytest.mark.parametrize(
    "shape", NOW_AT_RC + NOW_AT_RC_BY_CD + NOW_PLACED + OTHER_ONLY
    + OVER_COUNTS + CLOSED_BY_Q381
    + [shape for shape, _names in UNCHANGED + REPLAY_UNCHANGED])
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


@pytest.mark.parametrize(("shape", "names"), UNCHANGED + REPLAY_UNCHANGED)
def test_unchanged_answers(shape, names, tmp_path):
    caller, _ = _repos(tmp_path)
    assert gate._has_bypass(shape) is bool(names)
    assert _old(gate._has_bypass, shape) is bool(names)
    assert _names(gate._bypass_targets(shape, caller)) == names
    assert _names(_old(gate._bypass_targets, shape, caller)) == names


def _no_q381(func, *args, **kwargs):
    """FUNC(*ARGS) with S144-Q-381's _SPLIT_SUBSHELL off."""
    token = gate._SPLIT_SUBSHELL.set(False)
    try:
        return func(*args, **kwargs)
    finally:
        gate._SPLIT_SUBSHELL.reset(token)


@pytest.mark.parametrize("shape", CLOSED_BY_Q381)
def test_closed_by_q381(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["rc"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True
    assert _no_q381(gate._has_bypass, shape) is False
    assert _no_q381(gate._bypass_targets, shape, caller) == []
    assert _no_q381(_old, gate._has_bypass, shape) is False


@pytest.mark.parametrize("shape", OVER_COUNTS)
def test_recorded_over_counts(shape, tmp_path):
    """Decisions, not defects: each counts at RC (fail closed), as the
    same substitution does at the top level."""
    caller, rc_common = _repos(tmp_path)
    assert _old(gate._has_bypass, shape) is False
    assert gate._has_bypass(shape) is True
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True
    top = _G + _SET + "x=" + shape.split("r=", 1)[1].split("; }", 1)[0]
    assert gate._has_bypass(top) is True


def _state(statements):
    """A _func_call_state fed STATEMENTS, as the walk feeds it: each with
    the separator before it, and whether it continues a split substitution
    (link set) or not (None)."""
    state = gate._func_call_state()
    for statement, link in statements:
        state["link"] = link
        gate._func_calls(state, statement)
    return state


_SPLIT_H = [("h(){ r=$(true", None), (" g)", ";"), (" }", None)]


def test_the_body_keeps_a_continuation_entry():
    state = _state(_SPLIT_H)
    body = state["defs"]["h"]
    assert body[0] == "h(){ r=$(true"
    assert body[1] == gate._FUNC_CONT_MARK + ";" + gate._FUNC_CONT_MARK + " g)"
    assert gate._func_entry(body[1]) == " g)"
    assert gate._func_entry(body[0]) == body[0]


def test_every_other_reader_sees_the_bare_piece():
    state = _state(_SPLIT_H)
    assert gate._func_statements(state, "h") == ("h(){ r=$(true", " g)")
    assert gate._func_statements(state, "h", marks=True) == state["defs"]["h"]
    seed = (("x", "y"), (gate._FUNC_SUB_KEY, tuple(state["defs"].items())))
    assert gate._func_sub_scan(seed) == "h(){ r=$(true\n g)"


def test_the_body_text_glues_a_continuation():
    defs = [("g(){ $C", None), (" }", None)]
    state = _state(defs + _SPLIT_H)
    assert gate._func_body_text(state, "h") == "r=$(true; g)"
    # Off: the line-per-statement text, g's call replaced by its body.
    token = gate._FUNC_SPLIT_BODY.set(False)
    try:
        old = _state(defs + [(text, None) for text, _link in _SPLIT_H])
    finally:
        gate._FUNC_SPLIT_BODY.reset(token)
    assert gate._func_body_text(old, "h") == "r=$(true\n$C"


def test_a_first_entry_is_never_a_continuation():
    state = _state([(" h(){ g", ";"), (" }", None)])
    assert state["defs"]["h"] == (" h(){ g",)


def test_no_continuation_with_the_mode_off():
    token = gate._FUNC_SPLIT_BODY.set(False)
    try:
        state = _state(_SPLIT_H)
    finally:
        gate._FUNC_SPLIT_BODY.reset(token)
    assert state["defs"]["h"] == ("h(){ r=$(true", " g)")


@pytest.mark.parametrize(("raw", "links"), [
    ("h(){ r=$(true; g); }; h", [None, ";", None, None]),
    ("h(){ r=$(true && g | k & m); }",
     [None, "&&", "|", "&", None]),
    ("h(){\n r=$(true\n g)\n}", [None, None, "\n", None]),
    # A split closed inside its piece opens none.
    ("h(){ r=$(true); g; }", [None, None, None]),
])
def test_the_walk_records_each_link(raw, links):
    """_inside_split records, for each piece, the separator before it
    when it starts inside a split substitution (None otherwise)."""
    state = gate._func_call_state()
    reach = [0, False]
    seen = []
    for begin, stop in gate._statement_spans(raw):
        gate._inside_split(begin, reach, state, raw, stop)
        seen.append(state["link"])
        list(gate._split_bodies(raw, begin, stop, reach))
    assert seen == links


def test_a_skipped_piece_in_a_split_walk_is_kept():
    """Under _IN_SPLIT an inside piece is skipped by the walk; it is kept
    in the open body all the same."""
    raw = "h(){ r=$(true; g); }"
    state = gate._func_call_state()
    reach = [0, False]
    token = gate._IN_SPLIT.set(True)
    try:
        for begin, stop in gate._statement_spans(raw):
            if gate._inside_split(begin, reach, state, raw, stop):
                continue
            list(gate._split_bodies(raw, begin, stop, reach))
            gate._func_calls(state, raw[begin:stop])
    finally:
        gate._IN_SPLIT.reset(token)
    assert tuple(map(gate._func_entry, state["defs"]["h"])) == (
        "h(){ r=$(true", " g)")


def test_the_hint_names_only_a_head_and_an_opener():
    assert gate._func_split_hint("h(){ r=$(true; g); }; h") is True
    assert gate._func_split_hint("h(){ r=`true; g`; }; h") is True
    assert gate._func_split_hint("x=$(true; g)") is False
    assert gate._func_split_hint("h(){ g; }; h") is False


def test_the_layer_base_is_the_walk_with_the_mode_off(tmp_path,
                                                      monkeypatch):
    """The OUTERMOST layer reads the inner layers with the mode off first.

    S144-Q-381's layer, outside this one, walks it twice for a command it
    names, so it is off here: this layer is then the outermost.
    """
    caller, _ = _repos(tmp_path)
    modes = []
    inner = gate._bypass_targets_func_cd

    def spy(command, cwd):
        modes.append(gate._FUNC_SPLIT_BODY.get())
        return inner(command, cwd)

    monkeypatch.setattr(gate, "_bypass_targets_func_cd", spy)
    assert _names(_no_q381(gate._bypass_targets, NOW_AT_RC[0],
                           caller)) == ["rc"]
    assert modes == [False, True]
