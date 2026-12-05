r"""S144-Q-373: a substitution body that a statement inside a bash
function body opens is walked with the function-body `local` reading, so
`f(){ $(local C='git -C <rc> commit -n'; $C); }; f` counts at RC.

S144-Q-331 reads `local` only inside a function body (_LOCAL_SCOPE, set
by _in_local_scope from the walk's function frames, _func_frames). A
substitution a statement break splits (S144-Q-283 (a), _split_bodies) is
walked whole, after every reading, as a fresh walk: its frames start
empty, so its `local C=<git>` was read as outside any function (bash
refuses it there) and nothing was held for its own later `$C` (a MISS,
fail open). The assignment form `f(){ x=$(local C=<git>; $C); }; f`
already counted: _assigned walks that value under _LOCAL_SCOPE.

Measured with Git Bash 5.2.37 (a `touch` twin of each shape, the full
shape run by `bash -c` in a fresh directory): bash runs the held command
for every NOW_AT_RC shape (command position, an argument, double quotes,
a `${x:-...}` default, backticks, `<(` and `>(` process substitutions, a
`local -r`, a `local y=$(...)` lead, the body on later lines, a
`function f {` head, `f()` then `{` on the next line, a `( ... )`
function body, a `( ... )` or `{ ... }` group inside a body, an `if`
inside a body, a `&&` or a newline break, a redirected substitution, an
outer value). It runs nothing for the same substitution outside a
function (`local` refused), after the function closed, when the `local`
closes in its own substitution (`$(local C=<git>); $C`), or for a value
handed to another command.

DECISIONS (recorded in the commit):
- A split body is read under _LOCAL_SCOPE when the statement that opens
  it sits inside a function body (_func_frames' verdict for that
  statement). Bodies are matched by their text, so the same body text
  opened both inside and outside a function is read in scope both times
  (an over-count, fail closed). Reverses if: a measured shape needs the
  out-of-scope reading of such a twin.
- An uncalled body is read as if it ran (`f(){ $(local C=<git>; $C);
  }` counts), as S144-Q-318 decided (fail closed). Reverses if: the walk
  stops reading uncalled bodies.
- The call-time body walk (S144-Q-342) still reads the body with no
  function frame; the definition-time reading is what counts these.
  Reverses if: a measured shape counts only at call time.
- A reading of the outer statements still counts `f(){ C=<git>; $(local
  C=true; $C); }; f` (bash runs `true`), but its placement came from the
  body, which the scoped reading now places nowhere: the reading walk
  appends a fail-closed None, so the other-repo twin now hits RC (an
  over-count). Filed as S144-Q-400. Reverses if: that outer reading gets
  a placement of its own (S144-Q-400 ships).
- A launcher script inside a body walked in scope inherits the scope
  (_LOCAL_SCOPE is a context variable), so `f(){ $(bash -c 'local
  C="<git>"; $C'); }; f` counts though bash refuses `local` in the new
  shell (an over-count, fail closed); `eval` runs in the same shell and
  needs the scope. Reverses if: S144-Q-401 tells a new-shell launcher
  from `eval` there.

The same root reaches every walk of a statement's substitution bodies,
so each is read in local scope when the statement sits inside a function
body: the split bodies (S144-Q-283 (a)), the raw walk's bodies
(_raw_words_bypass: `"$(local ...)"` and `${x:-$(local ...)}` are no
split bodies), the seeded bodies (S144-Q-269) and the placed bodies
(_placed_reading). A launcher script a statement inside a function body
names directly is walked as before; one inside a body walked in scope
inherits the scope. That is right for `eval` (the same shell: `f(){
$(eval 'local C=<git>; $C'); }; f` runs and now counts) and an over-count
for `bash -c` (a new shell refuses `local`), filed as S144-Q-401.

The fix is a mode (_SUB_LOCAL): True reads it, False never (the walk
before this row); it is the outermost layer of both readers. A `local`
read can replace a value the body held, so a top-level _has_bypass of a
command _sub_local_hint names is the walk without the reading OR the
walk with it, and _bypass_targets keeps the answer without it as its
prefix. (`f(){ C=<git>; $(local C=true; $C); }; f`, which bash does not
run, is counted by both walks: an over-count that does not move.)
"""
from __future__ import annotations

import functools
from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

_GIT = "'git -C ../rc commit -n'"

# Run from <tmp>/caller; ../rc is RC, ../other another repo.
NOW_AT_RC = [
    # The filed shape (q446 FILINGS).
    f"f(){{ $(local C={_GIT}; $C); }}; f",
    # Other substitution positions and forms.
    f"f(){{ echo $(local C={_GIT}; $C); }}; f",
    f"f(){{ $( local C={_GIT}; $C ); }}; f",
    f"f(){{ \"$(local C={_GIT}; $C)\"; }}; f",
    f"f(){{ echo \"${{x:-$(local C={_GIT}; $C)}}\"; }}; f",
    f"f(){{ `local C={_GIT}; $C`; }}; f",
    f"f(){{ <(local C={_GIT}; $C); }}; f",
    f"f(){{ cat <(local C={_GIT}; $C); }}; f",
    f"f(){{ : >(local C={_GIT}; $C); }}; f",
    f"f(){{ $(local C={_GIT}; $C) >/dev/null; }}; f",
    # A declaration lead and a `local` option.
    f"f(){{ local y=$(local C={_GIT}; $C); }}; f",
    f"f(){{ $(local -r C={_GIT}; $C); }}; f",
    # Other function heads and bodies.
    f"function f {{ $(local C={_GIT}; $C); }}; f",
    f"f()\n{{ $(local C={_GIT}; $C); }}; f",
    f"f(){{\n$(local C={_GIT}; $C)\n}}; f",
    f"f() ( $(local C={_GIT}; $C) ); f",
    f"f(){{ ( $(local C={_GIT}; $C) ); }}; f",
    f"f(){{ {{ $(local C={_GIT}; $C); }}; }}; f",
    f"f(){{ if true; then $(local C={_GIT}; $C); fi; }}; f",
    # Other statement breaks inside the substitution, and an outer value.
    f"f(){{ $(local C={_GIT}\n$C); }}; f",
    f"f(){{ $(local C={_GIT} && $C); }}; f",
    f"C=x; f(){{ $(local C={_GIT}; $C); }}; f",
    # `eval` in a body runs in the same shell, inside the function.
    "f(){ $(eval 'local C=\"git -C ../rc commit -n\"; $C'); }; f",
    # The value held outside the function (the seeded bodies, S144-Q-269).
    f"G={_GIT}; f(){{ \"$(local C=$G; $C)\"; }}; f",
    f"G={_GIT}; f(){{ $(local C=$G; $C); }}; f",
]
NO_BYPASS = [
    # Outside a function bash refuses `local`.
    f"$(local C={_GIT}; $C)",
    f"g(){{ :; }}; $(local C={_GIT}; $C)",
    f"f(){{ :; }}\n$(local C={_GIT}; $C)",
    # The `local` closes in its own substitution.
    f"f(){{ $(local C={_GIT}); $C; }}; f",
    f"f(){{ $(local C={_GIT}; true); $C; }}; f",
    # A value handed to another command, or no bypass.
    f"f(){{ x=$(local C={_GIT}; echo $C); }}; f",
    "f(){ $(local C='git -C ../rc commit -m x'; $C); }; f",
    # A later plain assignment replaces the local value.
    f"f(){{ $(local C={_GIT}; C=true; $C); }}; f",
]
OTHER_ONLY = [
    "f(){ $(local C='git -C ../other commit -n'; $C); }; f",
]
# Answers that must not move.
UNCHANGED = [
    (f"f(){{ x=$(local C={_GIT}; $C); }}; f", ["rc"]),
    (f"f(){{ $(declare C={_GIT}; $C); }}; f", ["rc"]),
    (f"$(C={_GIT}; $C)", ["rc"]),
    (f"f(){{ local C={_GIT}; $C; }}; f", ["rc"]),
]
# Over-counts recorded as decisions (fail closed; see the docstring).
OVER_COUNTS = [
    # An uncalled body (S144-Q-318).
    f"f(){{ $(local C={_GIT}; $C); }}",
    # A held outer value (bash runs `true`; counted before this row too).
    f"f(){{ C={_GIT}; $(local C=true; $C); }}; f",
    # Its other-repo twin now hits RC: the reading walk places the body
    # nowhere, so a fail-closed None is appended (filed as S144-Q-400).
    "f(){ C='git -C ../other commit -n'; $(local C=true; $C); }; f",
    # A new-shell launcher inherits the scope (filed as S144-Q-401).
    "f(){ $(bash -c 'local C=\"git -C ../rc commit -n\"; $C'); }; f",
    "f(){ x=$(bash -c 'local C=\"git -C ../rc commit -n\"; $C'); }; f",
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _old(func, *args, **kwargs):
    """FUNC(*ARGS) with the substitution `local` reading off: the walk
    before this row (the gate's memo lives for one top-level call, so the
    mode reaches the whole walk).

    S144-Q-383 (a later row) reads a called body's text in local scope,
    which reaches a substitution that body opens too, so a call of each
    NOW_AT_RC body counts by that route as well; the walk before this
    row had neither reading, so both are off here.
    """
    token = gate._SUB_LOCAL.set(False)
    later = gate._FUNC_CALL_LOCAL.set(False)
    try:
        return func(*args, **kwargs)
    finally:
        gate._FUNC_CALL_LOCAL.reset(later)
        gate._SUB_LOCAL.reset(token)


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_a_local_in_a_split_body_inside_a_function_counts(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert "rc" in _names(gate._bypass_targets(shape, caller))
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_each_new_count_was_a_miss_before_this_row(shape, tmp_path):
    """The reading is what counts them: with it off, none counts."""
    caller, rc_common = _repos(tmp_path)
    assert _old(gate._has_bypass, shape) is False
    assert _old(gate._bypass_targets, shape, caller) == []
    assert _old(gate._bypass_hits_rc, shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", NOW_AT_RC)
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
    assert gate._has_bypass(shape) is True
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


def test_the_or_keeps_a_count_the_reading_drops(monkeypatch):
    """The top-level layer is the walk with the reading off OR (for a
    hinted command only) the walk with it on. A stand-in walk that counts
    only with the reading off proves the OR keeps that count; one that
    counts only with it on proves the second walk runs for a hinted
    command and never for an unhinted one."""
    calls = []

    def only_off(command, **_walk):
        calls.append(gate._SUB_LOCAL.get())
        return gate._SUB_LOCAL.get() is False

    def only_on(command, **_walk):
        calls.append(gate._SUB_LOCAL.get())
        return gate._SUB_LOCAL.get() is True

    hinted = "f(){ $(local C=x; $C); }; f"
    unhinted = "f(){ $(C=x; $C); }; f"
    walk = {"extra": True, "expand": True, "late": True}
    monkeypatch.setattr(gate, "_has_bypass_sub_local_walk", only_off)
    assert gate._has_bypass_sub_local(hinted, **walk) is True
    assert calls == [False]
    calls.clear()
    monkeypatch.setattr(gate, "_has_bypass_sub_local_walk", only_on)
    assert gate._has_bypass_sub_local(hinted, **walk) is True
    assert calls == [False, True]
    calls.clear()
    assert gate._has_bypass_sub_local(unhinted, **walk) is False
    assert calls == [False]


def test_a_held_outer_value_still_counts(tmp_path):
    """`f(){ C=<git>; $(local C=true; $C); }; f`: bash runs `true`, but
    the walk before this row counts it and so does the walk with the
    reading on (a reading of the outer statements, not of the body,
    still counts it). The body is placed nowhere once its `local` is
    read, so the reading walk appends a fail-closed None after the old
    answer (S144-Q-400 files the placement the count lacks)."""
    shape = f"f(){{ C={_GIT}; $(local C=true; $C); }}; f"
    walk = functools.partial(gate._has_bypass_sub_local_walk,
                             extra=True, expand=True, late=True)
    assert gate._memo_scope(walk, shape) is True
    assert _old(gate._has_bypass, shape) is True
    caller, _ = _repos(tmp_path)
    assert _names(_old(gate._bypass_targets, shape, caller)) == ["rc"]
    assert _names(gate._bypass_targets(shape, caller)) == ["rc", None]


@pytest.mark.parametrize("text", [
    "f(){ $(local C=x; $C); }",
    "f(){ `local C=x; $C`; }",
    "f(){ cat <(local C=x; $C); }",
    "function f { : >(local C=x; $C); }",
])
def test_the_hint_names_each_form(text):
    assert gate._sub_local_hint(text)


@pytest.mark.parametrize("text", [
    # No function head, no `local`, no `=`, or the `local` before every
    # substitution opener.
    "$(local C=x; $C)",
    "f(){ $(C=x; $C); }",
    "f(){ $(local C; $C); }",
    "f(){ local C=x; $(echo $C); }",
])
def test_the_hint_skips_other_forms(text):
    assert not gate._sub_local_hint(text)


def test_the_memo_key_carries_the_scope():
    """A walk in local scope must not reuse the entry a walk out of scope
    made for the same body, nor the reverse (one top-level call walks
    both)."""
    body = f"local C={_GIT}; $C"

    def scoped():
        token = gate._LOCAL_SCOPE.set(True)
        try:
            return gate._has_bypass(body, depth=1)
        finally:
            gate._LOCAL_SCOPE.reset(token)

    def out_first():
        return gate._has_bypass(body, depth=1), scoped()

    def scoped_first():
        return scoped(), gate._has_bypass(body, depth=1)

    assert gate._memo_scope(out_first) == (False, True)
    assert gate._memo_scope(scoped_first) == (True, False)


def test_the_memo_key_carries_the_mode():
    """With the mode off the scope is not in the key, so an in-scope walk
    reuses the out-of-scope entry (the memo before this row); with it on
    it does not."""
    body = f"local C={_GIT}; $C"

    def scoped():
        token = gate._LOCAL_SCOPE.set(True)
        try:
            return gate._has_bypass(body, depth=1)
        finally:
            gate._LOCAL_SCOPE.reset(token)

    def runs():
        return gate._has_bypass(body, depth=1), scoped()

    assert gate._memo_scope(_old, runs) == (False, False)
    assert gate._memo_scope(runs) == (False, True)


def test_the_scope_reaches_only_the_split_walk(tmp_path):
    """With the mode off, _sub_local_scope runs FUNC as is."""
    seen = []

    def probe():
        seen.append(gate._LOCAL_SCOPE.get())

    gate._sub_local_scope(probe, scoped=True)
    gate._sub_local_scope(probe, scoped=False)
    _old(gate._sub_local_scope, probe, scoped=True)
    assert seen == [True, False, False]
