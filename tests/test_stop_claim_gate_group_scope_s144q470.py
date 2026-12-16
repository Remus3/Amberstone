r"""S144-Q-470: a subshell group is read in order, and keeps what it defines.

A redefining call inside `( ... )` was not read in order inside that
group: in `f(){ g(){ f(){ git -C <rc> commit $1; }; }; g; f $2; }; g(){
:; }; (f a; f -n)` the call `(f a` (recorded as "parencall", S144-Q-357
(c)) noted no redefinition, so `f -n)` read the outer f; and the words of
a statement that closes a group kept the `)` (`f a -n)` passed `-n)`), so
`(g(){ :; }; f a -n)` and the plain `f(){ git -C <rc> commit $1; }; (true;
f -n)` were misses too (fail open), with the mode on and off.

Measured with Git Bash 5.2.37: each NOW_AT_RC shape run from <tmp>/caller
behind a `git` function that prints its `-C` directory and whether `-n`
was given runs the commit in rc with `-n`; the NOW_AT_OTHER shape runs it
in other with `-n`. NOT_RUN shapes bash runs with no `-n`, or not at all.
STILL_COUNTED shapes bash runs in rc with `-n`; the base counted them too.

DECISIONS (recorded in the commit):
- No new mode: the change rides _FUNC_CALL_WORDS (S144-Q-384, a call's
  words read as bash reads them), whose top-level layer is the walk
  without it OR the walk with it, so the mode-off answers are the old
  ones and stay the prefix of _bypass_targets. The `)` cut, the group
  scope and the heads behind a group's `(` move together: the cut alone
  turned `f(){ git -C <rc> commit $1; }; (f(){ :; }; f -n)` (bash: no
  commit), which `-n)` kept uncounted by accident, into an over-count.
- _call_close_at / _call_close_words: a call's words end at the first
  `)` they leave unmatched, read in _call_word_piece's pieces (a quote,
  `$'...'`, an escape, a `$( )` span is one piece), and only when the
  name and the words in front of it are the same before and after.
- _func_group_heads: a function head behind a group's `(` (`(f(){ :`)
  opens its frame, with no body open and no head in front only.
- _func_group_snap / _func_group_scope: a statement holding a `(` keeps
  a copy of the records ("defs", "subdefs", "redefs", "xredefs",
  "recs"); when a later statement closes that subshell `(`
  (_paren_track's "parenshut"), the records are put back and no
  redefinition stays pending. A call inside the group's `(` ("parencall"
  to a `{` body) is noted as a top-level call is (_func_redef_note, so
  under _FUNC_SELF_REDEF too).
- _func_call_words_hint also names a command with a function head and a
  `(` that may open a subshell (_FUNC_PAREN_CD_HINT).
- STILL_OVER stays counted (fail closed): the walk without the mode
  counts it and the layer only adds.
- _func_closed_line: a `{` body's line keeps the raw text past its
  heads when it opens a subshell `(` or leaves a `)` unmatched (_bare
  dropped them), so a called body's group closes where bash closes it.
- TWIN_OVER is counted now, as its top-level twin always was: a call in
  a body being defined (`h(){ f -n; }`) is read as run (fail closed),
  filed as S144-Q-472.
- Not in scope, filed S144-Q-471: a body's own group (`f(){ (g(){ :;
  }); g -n; }`) is recorded flat as the body's redefinition
  (BODY_MISSED), the S144-Q-469 class.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

F = "f(){ g(){ f(){ git -C ../rc commit $1; }; }; g; f $2; }; g(){ :; };"
ROW_A = F + " (f a; f -n)"
ROW_B = F + " (g(){ :; }; f a -n)"

# Run from <tmp>/caller; ../rc is RC. Git Bash runs the commit in rc.
NOW_AT_RC = [
    ROW_A,
    ROW_B,
    F + " ( f a; f -n )",
    F + " (true; f a; f -n)",
    F + " (f a && f -n)",
    F + " (f a; g; f -n)",
    F + " ( (f a; f -n) )",
    F + " (f a; (f -n))",
    F + " (f a; f -n) | cat",
    "if true; then " + F + " (f a; f -n); fi",
    F + " if true; then (f a; f -n); fi",
    F + " (f a; m(){ f -n; }; m)",
    F + " (g(){ :; }; f a; f -n)",
    "f(){ f(){ git -C ../rc commit $1; }; }; (f; f -n)",
    "k(){ g(){ git -C ../rc commit $1; }; }; g(){ :; }; (k; g -n)",
    "k(){ g(){ git -C ../rc commit $1; }; }; g(){ :; }; (k; (g -n))",
    # A head behind the group's `(`.
    "(f(){ git -C ../rc commit $1; }; f -n)",
    # The `)` ends the last word.
    "g() ( git -C ../rc commit $1 ); (true; g -n)",
    "f(){ git -C ../rc commit $1; }; (true; f -n)",
    "f(){ git -C ../rc commit $1; }; (true; f -n) | cat",
    "f(){ git -C ../rc commit $1; }; (true; f -n) 2>&1",
    'f(){ git -C ../rc commit "$@"; }; (true; f -n)',
    "f(){ git -C ../rc commit $2; }; (true; f a -n)",
    "f(){ git -C ../rc commit $2; }; (true; f 'a)' -n)",
    "f(){ git -C ../rc commit $2; }; (true; f a\\) -n)",
    "f(){ git -C ../rc commit $2; }; (true; f $'a\\')' -n)",
    # A group inside a called `{` body.
    "f(){ f(){ git -C ../rc commit $1; }; }; g(){ ( f a; f -n ); }; g",
]
# Git Bash runs the commit in other: counted, not at rc.
NOW_AT_OTHER = [
    "f(){ g(){ f(){ git -C ../other commit $1; }; }; g; f $2; };"
    " g(){ :; }; (f a; f -n)",
]
# Bash runs no `-n` (or no commit): not counted, before and after.
NOT_RUN = [
    # The parent after the group keeps its own definitions.
    F + " (f a; true); f -n",
    F + " (f a; true); (f -n)",
    F + " (f a) && f -n",
    F + " (f a); f -n",
    F + " (f a;); f -n",
    F + " (f a; f x)",
    "f(){ f(){ git -C ../rc commit $1; }; }; (f; true); f -n",
    "f(){ f(){ git -C ../rc commit $1; }; }; (f); f -n",
    "k(){ g(){ git -C ../rc commit $1; }; }; g(){ :; }; (k; true); g -n",
    "k(){ g(){ git -C ../rc commit $1; }; }; g(){ :; }; (k); g -n",
    "k(){ g(){ git -C ../rc commit $1; }; }; g(){ :; }; ((k); g -n)",
    "k(){ g(){ git -C ../rc commit $1; }; }; g(){ :; }; ( (k); g -n)",
    "k(){ g(){ git -C ../rc commit $1; }; }; g(){ :; }; (k) | cat; g -n",
    # A definition inside the group.
    F + " (f(){ :; }; f a; f -n)",
    F + " (g(){ :; }; f a x)",
    F + " (f(){ :; }; f a -n)",
    "f(){ git -C ../rc commit $1; }; (f(){ :; }; f -n)",
    "(f(){ git -C ../rc commit $1; }; true); f -n",
    "(f(){ git -C ../rc commit $1; }); f(){ :; }; f -n",
    # A group inside a called `{` body keeps its call (the body text
    # keeps the group's parens, _func_closed_line).
    "f(){ f(){ git -C ../rc commit $1; }; }; g(){ ( f a ); f -n; }; g",
    "f(){ f(){ git -C ../rc commit $1; }; }; g(){ (f a; true); f -n; }; g",
    # A quoted `)` is no operator.
    "f(){ git -C ../rc commit $1; }; (true; f 'a)' -n)",
]
# Bash runs the commit in rc with -n; counted before and after.
STILL_COUNTED = [
    "f(){ git -C ../rc commit $1; }; (f(){ :; }); f -n",
    "f(){ git -C ../rc commit $1; }; (f(){ :; }; true); f -n",
    F + " (f(){ :; }); f a -n",
    F + " f a; (true); f -n",
    F + " (f a; f -n); f -n",
    "f(){ git -C ../rc commit $1; }; (true; f -n )",
]
# Bash runs no commit with -n; counted before and after (fail closed):
# the walk without _FUNC_CALL_WORDS counts each, and the layer only adds.
STILL_OVER = [
    F + " (f a; f x); f -n",
    "f(){ git -C ../rc commit $1; }; ( f(){ :; }; f -n )",
    "f(){ f(){ git -C ../rc commit -n; }; }; (f); f",
]
# Bash runs no commit; counted now, as the top-level twin (the group's
# parens dropped) is counted before and after: a call in a body being
# defined (h's `f -n`) is read as run (filed, fail closed).
TWIN_OVER = {
    "f(){ f(){ git -C ../rc commit $1; }; }; (f; h(){ f -n; })":
        "f(){ f(){ git -C ../rc commit $1; }; }; f; h(){ f -n; }",
    "f(){ f(){ git -C ../rc commit $1; }; }; (f; ( h(){ f -n; }; true ))":
        "f(){ f(){ git -C ../rc commit $1; }; }; f; h(){ f -n; }",
}
# Filed (a body's own group, recorded flat as its redefinition): bash
# commits in rc with -n; the gate says False, before and after.
BODY_MISSED = [
    "f(){ (g(){ :; }; true); g -n; }; g(){ git -C ../rc commit $1; }; f",
    "f(){ (g(){ :; }); g -n; }; g(){ git -C ../rc commit $1; }; f",
]


def _repos(tmp_path):
    for name in ("caller", "rc", "other"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [Path(t).name for t in targets]


def _before(func, *args, **kwargs):
    token = gate._FUNC_CALL_WORDS.set(False)
    try:
        return func(*args, **kwargs)
    finally:
        gate._FUNC_CALL_WORDS.reset(token)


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
    assert gate._func_call_words_hint(shape) is True


@pytest.mark.parametrize("shape", NOT_RUN)
def test_a_shape_bash_does_not_run_is_not_counted(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _before(gate._has_bypass, shape) is False
    assert gate._has_bypass(shape) is False
    assert gate._has_bypass_outer(shape) is False
    assert gate._bypass_targets(shape, caller) == []
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", STILL_COUNTED + STILL_OVER)
def test_counted_before_and_after(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _before(gate._has_bypass, shape) is True
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["rc"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize(("shape", "twin"), TWIN_OVER.items())
def test_a_group_reads_as_its_top_level_twin(shape, twin, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _before(gate._bypass_hits_rc, shape, caller, rc_common) is False
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True
    assert _before(gate._bypass_hits_rc, twin, caller, rc_common) is True
    assert gate._bypass_hits_rc(twin, caller, rc_common) is True


@pytest.mark.parametrize("shape", BODY_MISSED)
def test_the_filed_body_residue_is_still_missed(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is False
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


def test_close_at_finds_the_first_unmatched_paren():
    assert gate._call_close_at("f a -n)") == 6
    assert gate._call_close_at("f -n )") == 5
    assert gate._call_close_at("f -n) )") == 4
    assert gate._call_close_at("f $(a) <(b) @(c) -n)") == 19
    # Quoted, escaped or matched: no `)` ends the call.
    assert gate._call_close_at("f 'a)' -n") is None
    assert gate._call_close_at('f "a)" -n') is None
    assert gate._call_close_at("f a\\) -n") is None
    assert gate._call_close_at("f $'a\\')' -n") is None
    assert gate._call_close_at("f (a) -n") is None
    # A piece that does not close: no reading.
    assert gate._call_close_at("f 'a -n)") is None


def test_close_words_cut_after_the_name_only():
    text = "f a -n)"
    raw = gate._call_start(text)[0]
    assert gate._call_close_words(text, raw, 0) == ("f a -n", ["f", "a",
                                                              "-n"])
    # The name glued to the `)`: the words in front differ, no cut.
    raw = gate._call_start("f)")[0]
    assert gate._call_close_words("f)", raw, 0) == ("f)", raw)
    # No `)`: unchanged.
    raw = gate._call_start("f -n")[0]
    assert gate._call_close_words("f -n", raw, 0) == ("f -n", raw)
    assert _before(gate._call_close_words, text, ["f", "a", "-n)"], 0) == (
        text, ["f", "a", "-n)"])


def test_call_args_stop_at_the_paren():
    assert gate._call_args("f a -n)") == ("a", "-n")
    assert gate._call_args("f -n )") == ("-n",)
    assert gate._call_args("f 'a)' -n") == ("'a)'", "-n")
    assert _before(gate._call_args, "f a -n)") == ("a", "-n)")


def test_group_heads_open_the_head_behind_the_paren():
    heads = gate._func_group_heads
    assert heads([], "(f(){ :", " (f(){ :") == (
        ":", [("func", "f")], "(", "f(){ :")
    assert heads([], "( ( f(){ :", "( ( f(){ :") == (
        ":", [("func", "f")], "( ( ", "f(){ :")
    # A head at the start: _past_heads' answer, nothing cut.
    assert heads([], "f(){ :", "f(){ :") == (":", [("func", "f")], "",
                                             "f(){ :")
    # No head behind it, a head in front, or a body open: nothing cut.
    assert heads([], "(f a", "(f a") == ("(f a", [], "", "(f a")
    assert heads([], "h(){ (f(){ :", "h(){ (f(){ :") == (
        "(f(){ :", [("func", "h")], "", "h(){ (f(){ :")
    frames = [("func", "h", [])]
    assert heads(frames, "(f(){ :", "(f(){ :") == ("(f(){ :", [], "",
                                                     "(f(){ :")
    assert _before(heads, [], "(f(){ :", "(f(){ :") == ("(f(){ :", [], "",
                                                         "(f(){ :")


def test_a_body_line_keeps_its_group_parens():
    line = gate._func_closed_line
    assert line(" ( f a )", "( f a") == "( f a )"
    assert line(" (f a", "f a") == "(f a"
    assert line(" true)", "true") == "true)"
    # No paren of a group: the line past its heads, as before.
    assert line(" x=$(a)", "x=$(a)") == "x=$(a)"
    assert line(" f a", "f a") == "f a"
    # A subshell body, or the mode off: as before.
    assert line(" true)", "true", sub=True) == "true"
    assert _before(line, " true)", "true") == "true"


def test_paren_track_records_the_low_mark_and_a_close():
    state = gate._func_call_state()
    gate._paren_track(state, "(f a")
    assert (state["parens"], state["parenlow"], state["parenshut"]) == (
        [True], 0, False)
    gate._paren_track(state, "x=$(g")
    assert state["parens"] == [True, False]
    gate._paren_track(state, "g)")
    assert (state["parenlow"], state["parenshut"]) == (1, False)
    gate._paren_track(state, "f -n)")
    assert (state["parens"], state["parenlow"], state["parenshut"]) == (
        [], 0, True)


def _read(state, statement):
    gate._func_call_read(state, statement, lambda *_a, **_k: None)


def test_the_group_scope_puts_the_records_back():
    state = gate._func_call_state()
    for statement in ("f(){ :", " }", "(f(){ git -C ../rc commit -n",
                      " }"):
        _read(state, statement)
    assert state["defs"]["f"] == ("f(){ git -C ../rc commit -n",)
    assert state["groupsnaps"][0]["defs"]["f"] == ("f(){ :",)
    _read(state, " true)")
    assert state["defs"]["f"] == ("f(){ :",)
    assert state["groupsnaps"] == {}


def test_a_call_in_the_group_is_noted_and_dropped_at_its_end():
    state = gate._func_call_state()
    for statement in ("f(){ f(){ git -C ../rc commit $1", " }", " }"):
        _read(state, statement)
    outer = state["defs"]["f"]
    _read(state, "(f")
    assert state["redefnext"] == "f"
    _read(state, " f -n)")
    assert "redefnext" not in state
    assert state["defs"]["f"] == outer
    # One statement opening and closing the group: nothing stays.
    _read(state, "(f)")
    assert "redefnext" not in state
    assert state["defs"]["f"] == outer


def test_the_snapshot_is_taken_only_for_a_paren_at_the_top():
    state = gate._func_call_state()
    assert gate._func_group_snap(state, "f a") is None
    assert gate._func_group_snap(state, "(f a") is not None
    state["frames"].append(("func", "h", []))
    assert gate._func_group_snap(state, "(f a") is None
    assert _before(gate._func_group_snap, gate._func_call_state(),
                   "(f a") is None
