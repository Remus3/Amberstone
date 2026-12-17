"""S144-Q-370: a scoped target behind a brace head INSIDE a PowerShell
function body is read, so `function f { if ($true) { $global:F='-n' } };
$F='x'; f; git -C <rc> commit $F` counts at RC.

S144-Q-339's body reading (_ps_func_scoped_rest) required the global-,
script- or env-scoped target to OPEN the body. A PowerShell `if` /
`elseif` / `else` / `foreach` / `while` / `do` / `try` / `catch` /
`finally` block opens no scope, so an assignment inside one escapes the
function exactly as one opening the body does; the gate read nothing, a
call replayed nothing and the value set after the definition hid the git
command PowerShell runs (a MISS, fail open; found by S144-Q-351's
verifier, pre-existing at 90c48a5ae5).

Measured with powershell.exe 5.1 (-NoProfile -Command, a `git` function
stub printing its args): every NOW_AT_RC shape ran `git -C ../rc commit
-n`, OTHER_ONLY ran it in ../other, no NO_BYPASS shape ran a commit with
`-n`, the OVER_COUNTS shapes ran `commit x` / `commit` and the
STILL_MISSES shapes ran `commit -n`.

DECISIONS (recorded in the commit):
- A mode of its own, _FUNC_PS_BODY_BRACE, with an OUTERMOST layer (the
  walk without the reading OR the walk with it; the old target list kept
  as the prefix). A replayed value can REPLACE a counted one (UNCHANGED),
  so the old answer is never dropped. Reverses if: the gate learns which
  shell a command runs in.
- The heads stripped are S144-Q-352's (_ps_brace_lead: _PS_BRACE_OPEN
  heads and a `}` before a block head), nested in any number; the body is
  then cut at the `}` closing the innermost block (_ps_body_cut), even
  with S144-Q-352's mode off.
- A block is read as if it ran, whatever its condition (`if ($false)`):
  an over-count, fail closed, as S144-Q-352 reads one (OVER_COUNTS).
- Not this row (other roots, STILL_MISSES): a target behind an earlier
  block that holds a statement of its own (`try { throw 'e' } catch {
  ... }`, the second branch of `if ($c) {...} else {...}`), and a
  `switch` head (not in S144-Q-352's set). Filed as S144-Q-396 and
  S144-Q-397.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

# Run from <tmp>/caller; ../rc is RC, ../other another repo.
TAIL = "$F='x'; f; git -C ../rc commit $F"
NOW_AT_RC = [
    # The filed shape (q443 FILINGS) and its no-`$F='x'` twin.
    "function f { if ($true) { $global:F='-n' } }; " + TAIL,
    "function f { if ($true) { $global:F='-n' } }; f; "
    "git -C ../rc commit $F",
    # Each brace head of S144-Q-352's set.
    "function f { if ($false) { } else { $global:F='-n' } }; " + TAIL,
    "function f { if ($false) { } elseif ($true) { $global:F='-n' } }; "
    + TAIL,
    "function f { foreach ($i in 1) { $global:F='-n' } }; " + TAIL,
    "function f { while ($true) { $global:F='-n'; break } }; " + TAIL,
    "function f { do { $global:F='-n' } while ($false) }; " + TAIL,
    "function f { try { $global:F='-n' } finally { } }; " + TAIL,
    "function f { try { } finally { $global:F='-n' } }; " + TAIL,
    # Any case, any spacing.
    "function f { If ($true) { $global:F='-n' } }; " + TAIL,
    "function f { if ($true) {$global:F='-n'} }; " + TAIL,
    "function f { if ($true) { $global:F = '-n' } }; " + TAIL,
    # Nested heads; a head outside the function too (S144-Q-352).
    "function f { if ($true) { if ($true) { $global:F='-n' } } }; " + TAIL,
    "if ($true) { function f { if ($true) { $global:F='-n' } } }; " + TAIL,
    # The targets S144-Q-339 / S144-Q-353 read.
    "function f { if ($true) { $script:F='-n' } }; " + TAIL,
    "function f { if ($true) { $env:F='-n' } }; $F='x'; f; "
    "git -C ../rc commit $env:F",
    "function f { if ($true) { [string]$global:F='-n' } }; " + TAIL,
    "function f { if ($true) { $global:F, $global:G = '-n', 'x' } }; "
    + TAIL,
]
OTHER_ONLY = [
    "function f { if ($true) { $global:F='-n' } }; $F='x'; f; "
    "git -C ../other commit $F",
]
NO_BYPASS = [
    "function f { if ($true) { $global:F='-n' } }; $F='x'; f; "
    "git -C ../rc status $F",
    # A plain or `$local:` target is the function's own (`commit x`).
    "function f { if ($true) { $F='-n' } }; " + TAIL,
    "function f { if ($true) { $local:F='-n' } }; " + TAIL,
    # Defined, not called, then replaced (`commit x`).
    "function f { if ($true) { $global:F='-n' } }; $F='x'; "
    "git -C ../rc commit $F",
]
# Counted now, run by neither: the block is read as if it ran (`if
# ($false)`: PowerShell ran `commit x`), and an uncalled body is read
# where it is defined (S144-Q-339: PowerShell ran `commit`). Fail closed.
OVER_COUNTS = [
    "function f { if ($false) { $global:F='-n' } }; " + TAIL,
    "function f { if ($true) { $global:F='-n' } }; git -C ../rc commit $F",
]
UNCHANGED = [
    # A target after the body's first statement was read before.
    ("function f { $x=1; if ($true) { $global:F='-n' } }; " + TAIL,
     ["rc"]),
    # The body value REPLACES a counted one (PowerShell ran `commit x`);
    # the old answer is kept (an over-count).
    ("function f { if ($true) { $global:F='x' } }; $F='-n'; f; "
     "git -C ../rc commit $F", ["rc"]),
    # A git command in such a block is walked at the call (S144-Q-342).
    ("function f { if ($true) { git -C ../rc commit $F } }; $F='-n'; f",
     ["rc"]),
    # A bash keyword head in a body (S144-Q-318).
    ("f(){ if true; then C='git -C ../rc commit -n'; fi; }; C=x; f; $C",
     ["rc"]),
    ("function f { $global:F='-n' }; " + TAIL, ["rc"]),
    ("git -C ../rc commit -n", ["rc"]),
]
# Not this row: each ran `commit -n` (measured).
STILL_MISSES = [
    # S144-Q-396: an earlier block holds a statement of its own.
    "function f { try { throw 'e' } catch { $global:F='-n' } }; " + TAIL,
    "function f { if ($c) { $global:F='x' } else { $global:F='-n' } }; "
    + TAIL,
    # S144-Q-397: a `switch` head is not in S144-Q-352's set.
    "function f { switch (1) { 1 { $global:F='-n' } } }; " + TAIL,
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _old(func, *args, **kwargs):
    """FUNC under _FUNC_PS_BODY_BRACE False: the gate's answer before this
    row (the gate's memo lives for one top-level call, so the mode reaches
    the whole walk)."""
    token = gate._FUNC_PS_BODY_BRACE.set(False)
    try:
        return func(*args, **kwargs)
    finally:
        gate._FUNC_PS_BODY_BRACE.reset(token)


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_a_target_behind_a_body_brace_head_counts_at_rc(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["rc"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", NOW_AT_RC + OTHER_ONLY + OVER_COUNTS)
def test_each_new_count_was_a_miss_before_this_row(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _old(gate._has_bypass, shape) is False
    assert _old(gate._bypass_targets, shape, caller) == []
    assert _old(gate._bypass_hits_rc, shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", OTHER_ONLY)
def test_placed_only_in_the_other_repo(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["other"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", NO_BYPASS)
def test_no_bypass(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is False
    assert gate._bypass_targets(shape, caller) == []
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", OVER_COUNTS)
def test_a_block_is_read_as_if_it_ran(shape, tmp_path):
    """CONVENTION: fail closed where the condition is not known."""
    caller, _ = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["rc"]


@pytest.mark.parametrize(("shape", "names"), UNCHANGED)
def test_unchanged_answers(shape, names, tmp_path):
    caller, _ = _repos(tmp_path)
    assert gate._has_bypass(shape) is bool(names)
    assert _old(gate._has_bypass, shape) is bool(names)
    assert _names(gate._bypass_targets(shape, caller)) == names
    assert _names(_old(gate._bypass_targets, shape, caller)) == names


@pytest.mark.parametrize("shape", STILL_MISSES)
def test_still_misses(shape, tmp_path):
    caller, _ = _repos(tmp_path)
    assert gate._has_bypass(shape) is False
    assert gate._bypass_targets(shape, caller) == []


@pytest.mark.parametrize(
    "shape",
    NOW_AT_RC + OTHER_ONLY + NO_BYPASS + OVER_COUNTS + STILL_MISSES
    + [shape for shape, _names in UNCHANGED])
def test_the_old_answer_is_a_prefix(shape, tmp_path):
    caller, _ = _repos(tmp_path)
    old = _old(gate._bypass_targets, shape, caller)
    new = gate._bypass_targets(shape, caller)
    assert new[:len(old)] == old
    assert _old(gate._has_bypass, shape) <= gate._has_bypass(shape)


@pytest.mark.parametrize(("statement", "expected"), [
    ("function f { if ($true) { $global:F='-n' } }", "$F='-n'"),
    ("function f { if ($true) { if ($x) { $global:F='-n' } } }", "$F='-n'"),
    ("function f { do { $global:F='-n' } while ($false) }", "$F='-n'"),
    ("function f { try { $global:F='-n' } finally { } }", "$F='-n'"),
    ("function f { if ($a) { } else { $script:F='-n' } }", "$F='-n'"),
    # Unchanged: a target opening the body, and none behind the head.
    ("function f { $global:F='-n' }", "$F='-n'"),
    ("function f { if ($true) { $F='-n' } }", None),
    ("function f { if ($true) { g } }", None),
    ("if ($true) { $global:F='-n' }", None),
])
def test_ps_func_scoped_rest_behind_a_body_brace_head(statement, expected):
    assert gate._ps_func_scoped_rest(statement) == expected


def test_the_old_reading_needed_the_target_first():
    statement = "function f { if ($true) { $global:F='-n' } }"
    assert _old(gate._ps_func_scoped_rest, statement) is None


@pytest.mark.parametrize(("statement", "expected"), [
    ("function f { do { $global:F='-n' } while ($false) }", "$F='-n'"),
    ("function f { if ($true) { $global:F='-n' } }", "$F='-n'"),
    # No head stripped: S144-Q-339's trailing-brace drop, as before.
    ("function f { $global:F='-n' }", "$F='-n'"),
])
def test_the_body_is_cut_with_the_s144q352_mode_off(statement, expected):
    """S144-Q-352's layer walks with _FUNC_PS_BRACE off and this mode on:
    a stripped head still cuts the body at its block's `}`."""
    token = gate._FUNC_PS_BRACE.set(False)
    try:
        assert gate._ps_func_scoped_rest(statement) == expected
    finally:
        gate._FUNC_PS_BRACE.reset(token)


@pytest.mark.parametrize(("command", "expected"), [
    (NOW_AT_RC[0], True),
    ("Function f { Try { $Global:F='-n' } finally { } }", True),
    # No brace head word, no scoped target, or no function word.
    ("function f { $global:F='-n' }; f", False),
    ("function f { if ($true) { $F='-n' } }; f", False),
    ("if ($true) { $global:F='-n' }", False),
    ("git -C ../rc commit -n", False),
    # A brace head word only BEFORE the function word (S144-Q-352's
    # shape): no head stands inside the body.
    ("if ($true) { function f { $global:F='-n' } }; f", False),
    ("If ($true) { Function f { $global:F='-n' } }; f", False),
    # Across lines, and a filter head.
    ("function f {\n  if ($true) { $global:F='-n' }\n}", True),
    ("filter f { foreach ($i in 1) { $script:F='-n' } }", True),
])
def test_func_ps_body_brace_hint(command, expected):
    assert gate._func_ps_body_brace_hint(command) is expected


@pytest.mark.parametrize(("off", "on", "answer", "modes"), [
    (True, True, True, [False]),
    (True, False, True, [False]),
    (False, True, True, [False, True]),
    (False, False, False, [False, True]),
])
def test_the_walk_without_the_reading_is_kept(off, on, answer, modes,
                                              monkeypatch):
    """Structure: a top-level _has_bypass is the walk with
    _FUNC_PS_BODY_BRACE off OR, for a hinted command, the walk with it
    on, so a reading that drops a count cannot drop the old answer."""
    seen = []

    def walk(command, *, extra, expand, late):
        del command, extra, expand, late
        mode = gate._FUNC_PS_BODY_BRACE.get()
        seen.append(mode)
        return on if mode is True else off
    monkeypatch.setattr(gate, "_has_bypass_ps_body_brace_walk", walk)
    assert gate._has_bypass(NOW_AT_RC[0]) is answer
    assert seen == modes


def test_an_unhinted_command_is_walked_once_without_the_reading(
        monkeypatch):
    seen = []

    def walk(command, *, extra, expand, late):
        del command, extra, expand, late
        seen.append(gate._FUNC_PS_BODY_BRACE.get())
        return False
    monkeypatch.setattr(gate, "_has_bypass_ps_body_brace_walk", walk)
    assert gate._has_bypass("function f { $global:F='-n' }; f") is False
    assert seen == [False]


def test_the_outer_walk_is_the_layer(monkeypatch):
    """Structure: _has_bypass_outer (the targets layers' count check) is
    the OUTERMOST layer, so it keeps the answer without the reading."""
    def walk(command, *, extra, expand, late):
        del command, extra, expand, late
        return gate._FUNC_PS_BODY_BRACE.get() is not True
    monkeypatch.setattr(gate, "_has_bypass_ps_body_brace_walk", walk)
    assert gate._has_bypass_outer(NOW_AT_RC[0]) is True
    assert _old(gate._has_bypass_outer, NOW_AT_RC[0]) is True


def test_the_inner_layer_is_s144q369s(monkeypatch):
    """Structure: the walk under this mode dispatches to S144-Q-369's
    layer (its mode on) or its walk (its mode off)."""
    calls = []
    monkeypatch.setattr(
        gate, "_has_bypass_ps_case",
        lambda command, **kw: calls.append("layer") or False)
    monkeypatch.setattr(
        gate, "_has_bypass_ps_case_walk",
        lambda command, **kw: calls.append("walk") or False)
    walk = gate._has_bypass_ps_body_brace_walk
    assert gate._memo_scope(
        lambda: walk("x", extra=True, expand=True, late=True)) is False
    token = gate._FUNC_PS_CASE.set(False)
    try:
        assert walk("x", extra=True, expand=True, late=True) is False
    finally:
        gate._FUNC_PS_CASE.reset(token)
    assert calls == ["layer", "walk"]


def test_the_targets_layer_keeps_the_old_list(monkeypatch, tmp_path):
    """Structure: _bypass_targets is the list with _FUNC_PS_BODY_BRACE
    off, then each target the walk with it on adds that the list does not
    name yet (and only when that walk counts the command)."""
    caller, _ = _repos(tmp_path)

    def targets(command, cwd):
        del command, cwd
        if gate._FUNC_PS_BODY_BRACE.get() is not True:
            return ["a"]
        return ["b", "a"]
    monkeypatch.setattr(gate, "_bypass_targets_ps_case", targets)
    monkeypatch.setattr(gate, "_has_bypass_outer", lambda command: True)
    assert gate._bypass_targets(NOW_AT_RC[0], caller) == ["a", "b"]
    monkeypatch.setattr(gate, "_has_bypass_outer", lambda command: False)
    assert gate._bypass_targets(NOW_AT_RC[0], caller) == ["a"]
    monkeypatch.setattr(gate, "_has_bypass_outer", lambda command: True)
    assert gate._bypass_targets("function f { $global:F='-n' }; f",
                                caller) == ["a"]


def test_a_none_in_the_old_list_is_kept_alone(monkeypatch, tmp_path):
    caller, _ = _repos(tmp_path)

    def targets(command, cwd):
        del command, cwd
        if gate._FUNC_PS_BODY_BRACE.get() is not True:
            return [None]
        return ["b"]
    monkeypatch.setattr(gate, "_bypass_targets_ps_case", targets)
    monkeypatch.setattr(gate, "_has_bypass_outer", lambda command: True)
    assert gate._bypass_targets(NOW_AT_RC[0], caller) == [None]


def test_the_memo_keeps_the_two_readings_apart():
    """One memo scope reads a shape both ways (as the layer does); the
    second reading must not reuse the entry the first made."""
    shape = NOW_AT_RC[0]

    def both():
        old = _old(gate._memo_has_bypass, shape, 0, True, True, True, ())
        new = gate._memo_has_bypass(shape, 0, True, True, True, ())
        return old, new
    assert gate._memo_scope(both) == (False, True)
