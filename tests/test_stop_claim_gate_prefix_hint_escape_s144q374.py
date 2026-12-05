r"""S144-Q-374: the prefix-call hint reads a backslash escape and an
escaped double quote, so `g(){ $C; }; C=<git>\<newline> g` and
`g(){ $C; }; C="git -C <rc> commit -n \"" g` count at RC.

S144-Q-357 (b) reads a prefix assignment on a function call in the body
walked at the call. In _bypass_targets the OUTERMOST layer
(_bypass_targets_call_prefix) walks with that reading only for a command
_FUNC_CALL_PREFIX_HINT names. The hint read a value as quoted pieces,
substitutions and plain characters, and a blank had to follow at once:
a backslash-newline glued to the value (bash removes it, so the blank
after it still ends the word), a `\"` inside double quotes, and an
escaped quote or paren outside quotes ended the match. _has_bypass read
each shape (it needs no hint), but _bypass_targets placed nowhere, so
_bypass_hits_rc was False (a MISS, fail open).

Measured with Git Bash 5.2.37 (a `touch hit` twin of each shape, run
from a file in a fresh directory): bash runs the held command for every
NOW_AT_RC shape. A backslash-newline glued to the value AND to the name
(`C=<git>\<newline>g`) is one assignment word: bash runs nothing, and
the hint still skips it (NOT_A_CALL).

DECISIONS:
- The hint's value reads a double-quoted piece with its backslash
  escapes and an unquoted backslash escape of any character (a newline
  included); a plain character is no longer a backslash. No new mode: the
  hint only chooses whether the OUTERMOST layer walks again, and that
  layer keeps the answer without the reading as its prefix. Reverses if:
  the hint is dropped (every command walked twice) or replaced by a
  parse.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

_BS = chr(92)
_NL = chr(10)
_GIT = "'git -C ../rc commit -n'"
_DQ_GIT = '"git -C ../rc commit -n"'

# The hint before this row (S144-Q-357 (b)), kept to show each shape
# below was a miss with it.
_OLD_HINT = re.compile(
    r"(?<![$\w:.-])[A-Za-z_]\w*\+?="
    r"(?:'[^']*'|\"[^\"]*\"|\$\([^)]*\)|`[^`]*`|[^\s'\"`;&|()<>])*"
    r"[ \t]+(?![\s;&|)}])")

# Run from <tmp>/caller; ../rc is RC, ../other another repo.
NOW_AT_RC = [
    # A backslash-newline glued to the value, then a blank or a tab.
    "g(){ $C; }; C=" + _GIT + _BS + _NL + " g",
    "g(){ $C; }; C=" + _GIT + _BS + _NL + "\tg",
    "g(){ $C; }; C=" + _DQ_GIT + _BS + _NL + " g",
    "g(){ $C; }; C=" + _GIT + _BS + _NL + _BS + _NL + " g",
    # An escaped double quote inside double quotes (an odd count).
    'g(){ $C; }; C="git -C ../rc commit -n ' + _BS + '"" g',
    # An escaped quote or paren outside quotes, glued to the value.
    "g(){ $C; }; C=" + _DQ_GIT + _BS + '" g',
    "g(){ $C; }; C=" + _GIT + _BS + "' g",
    "g(){ $C; }; C='git -C ../rc commit -n '" + _BS + "( g",
]
OTHER_ONLY = [
    "g(){ $C; }; C='git -C ../other commit -n'" + _BS + _NL + " g",
    'g(){ $C; }; C="git -C ../other commit -n ' + _BS + '"" g',
]
# One assignment word, no call: bash runs nothing.
NOT_A_CALL = [
    "g(){ $C; }; C=" + _GIT + _BS + _NL + "g",
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _old(func, *args, **kwargs):
    """FUNC(*ARGS) with the prefix reading off (the base answer)."""
    token = gate._FUNC_CALL_PREFIX.set(False)
    try:
        return func(*args, **kwargs)
    finally:
        gate._FUNC_CALL_PREFIX.reset(token)


@pytest.mark.parametrize("shape", NOW_AT_RC)
def test_an_escaped_prefix_call_counts_at_rc(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["rc"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", NOW_AT_RC + OTHER_ONLY)
def test_the_hint_names_it(shape):
    assert gate._func_call_prefix_hint(shape) is True


@pytest.mark.parametrize("shape", NOW_AT_RC + OTHER_ONLY)
def test_the_old_hint_missed_it(shape):
    """Each shape was a miss before this row: the old hint skipped it."""
    assert _OLD_HINT.search(shape) is None


@pytest.mark.parametrize("shape", NOW_AT_RC + OTHER_ONLY)
def test_the_answer_needs_the_prefix_reading(shape, tmp_path):
    """Without the S144-Q-357 (b) reading nothing is placed."""
    caller, _ = _repos(tmp_path)
    assert _old(gate._bypass_targets, shape, caller) == []


@pytest.mark.parametrize("shape", NOW_AT_RC + OTHER_ONLY)
def test_the_old_answer_is_a_prefix(shape, tmp_path):
    caller, _ = _repos(tmp_path)
    old = _old(gate._bypass_targets, shape, caller)
    new = gate._bypass_targets(shape, caller)
    assert new[:len(old)] == old
    assert None not in new


@pytest.mark.parametrize("shape", OTHER_ONLY)
def test_placed_only_in_the_other_repo(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._has_bypass(shape) is True
    assert _names(gate._bypass_targets(shape, caller)) == ["other"]
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", NOT_A_CALL)
def test_a_glued_name_is_no_call(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert gate._func_call_prefix_hint(shape) is False
    assert gate._bypass_targets(shape, caller) == []
    assert gate._bypass_hits_rc(shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", [
    # PowerShell assignments stay unhinted (the lookbehind), escape or not.
    "function f { $global:F='-n' }; $F='x'" + _BS + _NL + " ; f; git -C"
    " ../rc commit $F",
    'function f { $global:F="a ' + _BS + '" b" }; f; git -C ../rc commit'
    " $F",
    # A lone trailing backslash, and an escaped separator before a blank.
    "g(){ $C; }; C=x" + _BS,
    "g(){ $C; }; C=x; " + _BS,
])
def test_the_hint_still_skips_a_command_with_no_prefixed_call(shape):
    assert gate._func_call_prefix_hint(shape) is False


def test_an_unclosed_quote_stays_cheap():
    """A long unclosed double quote is read in linear time."""
    shape = "g(){ $C; }; " + "C=\"" + (_BS + "x") * 20000 + " g"
    assert gate._func_call_prefix_hint(shape) is False
