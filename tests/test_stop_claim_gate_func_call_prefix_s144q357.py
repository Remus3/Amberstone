"""S144-Q-357 (b): a prefix assignment on a bash function call is read in
the body walked at the call, so `g(){ $C; }; C='git -C <rc> commit -n' g`
counts at RC.

S144-Q-342 walks a called function's body with the walk's values at the
call, but a prefix assignment on the call itself (`C=<git> g`) is no
assignment of the walk: it was dropped, so the body was walked without
it and the held command bash runs was missed (a MISS, fail open).

Measured with Git Bash 5.2.37 (a `touch hit` twin of each shape, the full
Git Bash path): bash runs the held command for every NOW_AT_RC shape
below (a trailing operand, a nested call, a value replaced by the prefix,
a body reading the value through another variable, a caller whose body
calls with a prefix, a redirection word, two prefix words, `+=`, a value
from another variable, a call behind `if ... then`, `&&`, a pipeline, a
`{ ... }` group, a quoted name, a `cd` before the call). It runs nothing
for an `echo`, a later use of the value after the call (the prefix does
not persist past a function call in bash mode), `command g`, `bash -c g`,
a body that sets the value before its use, a prefix on another command,
and a function redefined before the call.

DECISIONS (recorded in the commit):
- The prefix words (raw, quotes kept) are prepended, one per line, to
  the body text S144-Q-342 walks (_func_call_read), and to a nested
  call's callee text (_func_body_text), under a new mode,
  _FUNC_CALL_PREFIX. The body text without them is still walked too, so
  in _has_bypass the reading only adds and needs no OR layer; the
  over-count `C=<git>; C=true g` (the prefix REPLACES the counted value;
  bash runs true) stays counted, fail closed. Reverses if: the body walk
  without the prefix is dropped once the prefix one is trusted.
- A body's `local` is still not read at the call (S144-Q-358), so `g(){
  local C=true; $C; }; C=<git> g` over-counts, fail closed.
- (c) a call inside `( ... )` is read since
  (tests/test_stop_claim_gate_func_call_paren_s144q357c.py), pinned in
  CLOSED_BY_Q357C; (a) a subshell-bodied function is read since
  (tests/test_stop_claim_gate_func_call_sub_s144q357a.py).

In _bypass_targets the OUTERMOST layer keeps the answer without the
reading as its prefix and appends only the targets it does not name yet.
"""
from __future__ import annotations

import functools
from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

_GIT = "'git -C ../rc commit -n'"

# Run from <tmp>/caller; ../rc is RC, ../other another repo.
NOW_AT_RC = [
    # The filed shape (q437 FILINGS, q342 STILL_MISSED).
    "g(){ $C; }; C=" + _GIT + " g",
    "g(){ $C x; }; C=" + _GIT + " g",
    "g(){ $C; }; C=" + _GIT + " g x",
    "function g { $C; }; C=" + _GIT + " g",
    # A nested call, and a caller whose own body calls with a prefix.
    "g(){ h; }; h(){ $C; }; C=" + _GIT + " g",
    "h(){ C=" + _GIT + " g; }; g(){ $C; }; h",
    # The prefix replaces a value; the body reads it through another.
    "g(){ $C; }; C=true g; C=" + _GIT + " g",
    "g(){ D=$C; $D; }; C=" + _GIT + " g",
    # A redirection word, two prefix words, `+=`, a value from another.
    "g(){ $C; }; C=" + _GIT + " >/dev/null g",
    "g(){ $C; }; X=1 C=" + _GIT + " g",
    "g(){ $C; }; C='git'; C+=' -C ../rc commit -n' g",
    "g(){ $C; }; D=" + _GIT + "; C=$D g",
    # The call behind a keyword, `&&`, in a pipeline, a group, quoted.
    "g(){ $C; }; if true; then C=" + _GIT + " g; fi",
    "g(){ $C; }; true && C=" + _GIT + " g",
    "g(){ $C; }; C=" + _GIT + " g | cat",
    "g(){ $C; }; { C=" + _GIT + " g; }",
    "g(){ $C; }; C=" + _GIT + " 'g'",
    # Placed from the directory at the call.
    "g(){ $C; }; cd ../rc; C='git commit -n' g",
]
NO_BYPASS = [
    "g(){ echo $C; }; C=" + _GIT + " g",
    # The prefix does not persist past the call.
    "g(){ :; }; C=" + _GIT + " g; $C",
    # No function lookup, or none in a child.
    "g(){ $C; }; C=" + _GIT + " command g",
    "g(){ $C; }; C=" + _GIT + " bash -c g",
    # The body sets the value before its use.
    "g(){ C=true; $C; }; C=" + _GIT + " g",
    # A prefix on another command; a function redefined before the call.
    "g(){ $C; }; C=" + _GIT + " true; g",
    "g(){ $C; }; g(){ :; }; C=" + _GIT + " g",
]
OTHER_ONLY = [
    "g(){ $C; }; C='git -C ../other commit -n' g",
]
# Decisions, not defects: each counts at RC (fail closed).
OVER_COUNTS = [
    # The prefix replaces the counted value (bash runs true).
    "g(){ $C; }; C=" + _GIT + "; C=true g",
    # The body's `local` is not read at the call (S144-Q-358).
    "g(){ local C=true; $C; }; C=" + _GIT + " g",
]
# S144-Q-357 (c): read since by its own mode (_FUNC_PAREN_CALL); ((a),
# `g() ( $C ); C=<git>; g`, is read since by its own mode: _FUNC_CALL_SUB).
CLOSED_BY_Q357C = [
    "g(){ $C; }; C=" + _GIT + "; (g)",
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _old(func, *args, **kwargs):
    """FUNC(*ARGS) with the prefix reading off: the walk before this row."""
    token = gate._FUNC_CALL_PREFIX.set(False)
    try:
        return func(*args, **kwargs)
    finally:
        gate._FUNC_CALL_PREFIX.reset(token)


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_a_prefixed_call_counts_at_rc(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["rc"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", NOW_AT_RC)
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


@pytest.mark.parametrize("shape", OVER_COUNTS)
def test_recorded_over_counts(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", CLOSED_BY_Q357C)
def test_closed_by_q357c_counts_only_with_its_mode(shape):
    """S144-Q-357 (c) counts it; with that mode off it is a miss."""
    assert gate._has_bypass(shape) is True
    token = gate._FUNC_PAREN_CALL.set(False)
    try:
        assert gate._has_bypass(shape) is False
    finally:
        gate._FUNC_PAREN_CALL.reset(token)


@pytest.mark.parametrize(("text", "lead", "name"), [
    ("g", (), "g"),
    ("C='x y' g", ("C='x y'",), "g"),
    ("X=1 C+=z >o g a", ("X=1", "C+=z"), "g"),
    ("2>o C=x 'g'", ("C=x",), "g"),
    ("C=x", ("C=x",), None),
    ("(g)", (), None),
])
def test_call_parts(text, lead, name):
    assert gate._call_parts(text) == (lead, name)
    assert gate._call_name(text) == name


def _state(*statements):
    state = gate._func_call_state()
    for statement in statements:
        gate._func_calls(state, statement)
    return state


def test_the_call_read_hands_on_both_texts():
    """The body without the prefix, then with it; the mode off hands on
    the first only, and a call with no prefix hands on one text."""
    state = _state("g(){ $C", "}")
    seen = []
    on_call = functools.partial(list.append, seen)
    assert gate._func_call_read(state, "C=x g", on_call) == "g"
    assert seen == ["$C", "C=x\n$C"]
    seen.clear()
    assert _old(gate._func_call_read, state, "C=x g", on_call) == "g"
    assert seen == ["$C"]
    seen.clear()
    assert gate._func_call_read(state, "g", on_call) == "g"
    assert seen == ["$C"]
    seen.clear()
    assert gate._func_call_read(state, "C=x h", on_call) is None
    assert seen == []


def test_an_empty_body_hands_on_no_prefix_alone():
    """A body whose text is empty walks nothing, prefix or not."""
    state = _state("g(){ g", "}")
    seen = []
    on_call = functools.partial(list.append, seen)
    assert gate._func_call_read(state, "C=x g", on_call) == "g"
    assert seen == []


@pytest.mark.parametrize(("prefix", "text"), [
    (False, "$C"),
    (True, "C=x\n$C"),
])
def test_a_nested_call_keeps_its_prefix(prefix, text):
    state = _state("h(){ C=x g", "}", "g(){ $C", "}")
    assert gate._func_body_text(state, "h", prefix=prefix) == text


def test_the_memo_key_carries_the_mode():
    """A run with the reading off must not reuse an entry a run with it on
    made (one top-level call walks both)."""
    shape = "g(){ $C; }; C=" + _GIT + " g"

    def both():
        on = gate._has_bypass(shape, depth=1)
        off = _old(gate._has_bypass, shape, depth=1)
        return on, off

    assert gate._memo_scope(both) == (True, False)


def test_an_unhinted_command_skips_the_second_walk(monkeypatch, tmp_path):
    """The OUTERMOST layer walks again only a command the hint names."""
    caller = (tmp_path / "caller").as_posix()
    calls = []
    real = gate._bypass_targets_func_paren

    def spy(command, cwd):
        calls.append(gate._FUNC_CALL_PREFIX.get())
        return real(command, cwd)

    monkeypatch.setattr(gate, "_bypass_targets_func_paren", spy)
    gate._bypass_targets("git -C ../rc commit -n", caller)
    assert calls == [False]
    calls.clear()
    gate._bypass_targets("g(){ $C; }; C=" + _GIT + " g", caller)
    assert calls == [False, True]


@pytest.mark.parametrize("shape", NOW_AT_RC + OTHER_ONLY + OVER_COUNTS)
def test_the_hint_names_every_prefixed_call(shape):
    assert gate._func_call_prefix_hint(shape) is True


@pytest.mark.parametrize("shape", [
    # No prefix word: an assignment before a separator, a substitution.
    "g(){ $C; }; C=" + _GIT + "; g",
    "g(){ $C; }; C=" + _GIT + "; x=$(g)",
    "g(){ $C; }; C=" + _GIT + " ; g",
    # PowerShell assignments (S144-Q-339 / S144-Q-352 / S144-Q-353 shapes).
    "function f { $global:F='-n' }; $F='x'; f; git -C ../rc commit $F",
    "if ($true) { function f { $script:F='-n' } }; f; git -C ../rc commit $F",
    "function f { $a=1 }; $F='y'; f; git -C ../rc commit $F",
    # A PowerShell value followed by a blank and a word (the lookbehind).
    "function f { $global:F='-n' }; $N=1 + 1; f; git -C ../rc commit $F",
    "function f { $global:F=1 + 1 }; f; git -C ../rc commit $F",
    # No function head.
    "C=" + _GIT + " g",
])
def test_the_hint_skips_a_command_with_no_prefixed_call(shape):
    assert gate._func_call_prefix_hint(shape) is False


def test_a_powershell_function_shape_skips_the_second_walk(monkeypatch, tmp_path):
    """A PowerShell function shape walks the OUTERMOST layer once."""
    caller = (tmp_path / "caller").as_posix()
    calls = []
    real = gate._bypass_targets_func_paren

    def spy(command, cwd):
        calls.append(gate._FUNC_CALL_PREFIX.get())
        return real(command, cwd)

    monkeypatch.setattr(gate, "_bypass_targets_func_paren", spy)
    gate._bypass_targets(
        "function f { $global:F='-n' }; $F='x'; f; git -C ../rc commit $F",
        caller)
    assert calls == [False]


@pytest.mark.parametrize("shape", [
    "g(){ $C; }; C=$(echo git) g",
    "g(){ $C; }; C=`echo git` g",
    "g(){ $C; }; C=\"a ; b\"'c d' g",
])
def test_the_hint_reads_a_substituted_or_quoted_value(shape):
    assert gate._func_call_prefix_hint(shape) is True
