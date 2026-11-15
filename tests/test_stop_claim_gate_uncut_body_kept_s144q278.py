"""S144-Q-278: the UNCUT assignment body is kept, on measurement.

_statement_bodies reads, for `r=$(echo $F) git status`, both the uncut
body `echo $F) git status` (S144-Q-135, _assignment_commands: it spans the
close paren, so it is not one command) and the body cut at the matching
close `echo $F` (S144-Q-262). The row asked whether the uncut one is still
needed now that the cut exists.

Measured (2026-11-14, 2227 command strings from tests/test_stop_claim_
gate*.py): replacing the uncut body by the cut everywhere moves 25
answers; 22 change only a multiplicity or an order, 1 adds a target, and
2 lose their fail-closed [None] answer (_bypass_hits_rc True -> False, a
miss). So it stays: it keeps those answers fail closed. Its cost was an
over-count, filed as S144-Q-279: the outer statement's words are glued
onto the body's last command. S144-Q-279 removed it for a plain glued
body (_glue_split, tests/test_stop_claim_gate_glued_outer_words_
s144q279.py) without dropping the uncut body: the answer before it is
kept whenever it holds None, so both FAIL_CLOSED answers below stand.

Reverses if: test_dropping_the_uncut_body_loses_a_fail_closed_answer
fails (the cut walk alone keeps the answer fail closed); then the uncut
body may be dropped and the S144-Q-279 pins re-measured.
"""
from __future__ import annotations

import contextvars
from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

# Run from <tmp>/caller; ../rc is RC, ../other another repo.
FAIL_CLOSED = [
    "r=$(git -C ../other commit -n) x; r=$(echo a ; sudo -u git git -C"
    " ../rc commit -n) y; sudo -u git git -C ../other commit -n",
    "$r = (git -C ../other commit -n) + 1; $r = (echo a; sudo -u git git"
    " -C ../rc commit -n) + 1; sudo -u git git -C ../other commit -n",
]
# bash runs the commit WITHOUT -n here: the -n is an argument of the outer
# command (`true -n`, or a command named `-n`), which runs after it.
# Counted at RC before S144-Q-279; the first two not since, the `$F` one
# still (an outer variable is not split: S144-Q-299).
GLUED_OVER_COUNT = [
    "r=$(git -C ../rc commit -m x) -n",
    "r=$(git -C ../rc commit -m x) true -n",
    "F=-n; r=$(git -C ../rc commit -m x) $F",
]
# The uncut body is read first, the cut one after it.
BODIES = [
    ("r=$(echo $F) git status", ["echo $F) git status", "echo $F"]),
    ("r=$(git -C ../rc commit -m x) -n",
     ["git -C ../rc commit -m x) -n", "git -C ../rc commit -m x"]),
    # A substitution closing at the end has one body, and an unclosed one
    # has only the uncut body (it runs the rest of the statement).
    ("r=$(git -C ../rc commit -n)", ["git -C ../rc commit -n"]),
    ("r=$(git -C ../rc commit -n", ["git -C ../rc commit -n"]),
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _cut_only(statement, original=gate._assignment_commands):
    """_assignment_commands with each uncut body replaced by its cut, when
    the substitution closes before the body ends."""
    replaced = {}
    for braces in (False, True):
        found = gate._assignment_value(statement, braces)
        if found is None:
            continue
        cut = gate._cut_substitution(*found)
        uncut = gate._assignment_command(statement, braces)
        if cut and uncut and uncut != cut:
            replaced[uncut] = cut
    bodies = []
    for body in original(statement):
        kept = replaced.get(body, body)
        if kept not in bodies:
            bodies.append(kept)
    return bodies


def _fresh(func, *args):
    return contextvars.copy_context().run(func, *args)


@pytest.mark.parametrize(("statement", "expected"), BODIES)
def test_the_uncut_body_is_still_read_first(statement, expected):
    assert _fresh(gate._statement_bodies, statement) == expected


@pytest.mark.parametrize("shape", FAIL_CLOSED)
def test_the_uncut_body_keeps_the_answer_fail_closed(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _names(_fresh(gate._bypass_targets, shape, caller)) == [None]
    assert _fresh(gate._bypass_hits_rc, shape, caller, rc_common) is True


@pytest.mark.parametrize("shape", FAIL_CLOSED)
def test_dropping_the_uncut_body_loses_a_fail_closed_answer(
        shape, tmp_path, monkeypatch):
    """Why it is kept: with only the cut body the answer is placed off RC,
    so _bypass_hits_rc misses the `-C <rc> commit -n`. Measured on the
    walk this decision was taken on: S144-Q-283 (a)'s split bodies (off here)
    now place the bash shape's commit at RC from the whole substitution."""
    caller, rc_common = _repos(tmp_path)
    monkeypatch.setattr(gate, "_assignment_commands", _cut_only)
    monkeypatch.setattr(gate, "_SPLIT_SUBS",
                        contextvars.ContextVar("split_off", default=False))
    assert None not in _fresh(gate._bypass_targets, shape, caller)
    assert _fresh(gate._bypass_hits_rc, shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", GLUED_OVER_COUNT)
def test_the_glued_over_count_is_the_uncut_body(shape, tmp_path,
                                                 monkeypatch):
    """The over-count came from the uncut body alone: in the walk before
    S144-Q-279 (its glue layer off) the commit is counted, and with only
    the cut body it is not."""
    caller, rc_common = _repos(tmp_path)
    monkeypatch.setattr(gate, "_bypass_targets_glue",
                        gate._bypass_targets_escapes)
    assert _fresh(gate._bypass_hits_rc, shape, caller, rc_common) is True
    monkeypatch.setattr(gate, "_assignment_commands", _cut_only)
    assert _fresh(gate._bypass_hits_rc, shape, caller, rc_common) is False


@pytest.mark.parametrize("shape", GLUED_OVER_COUNT[:2])
def test_outer_words_are_not_read_as_the_body_command(shape, tmp_path):
    """S144-Q-279 (was a strict xfail): the outer words are no longer
    glued onto the body's last command."""
    caller, rc_common = _repos(tmp_path)
    assert _fresh(gate._bypass_hits_rc, shape, caller, rc_common) is False


@pytest.mark.xfail(strict=True, reason="S144-Q-299: an outer `$F` is not "
                   "split (its value is not known from the text), so the "
                   "glued reading still counts it")
@pytest.mark.parametrize("shape", GLUED_OVER_COUNT[2:])
def test_an_outer_variable_is_not_read_as_the_body_command(shape, tmp_path):
    caller, rc_common = _repos(tmp_path)
    assert _fresh(gate._bypass_hits_rc, shape, caller, rc_common) is False
