"""S144-Q-266: the S144-Q-262 cut walk runs only when a statement the base
walk reads has a cut body, so a command whose assignment substitutions
all close at the statement's end pays for one walk, not two.

_bypass_targets_walk computes the answer without the cut bodies first
(_CUT_BODIES False, the base) and then, whenever the raw text matched
_CUT_CANDIDATE (any `=$(`), walked the whole command a second time with
them. Most such commands have no cut body at all: `r=$(git -C <rc> commit
-n)` cuts to the body it already reads, so the second walk re-did the
first walk exactly, and on a 19000-char adversarial unit
(`F=-n; r=$(git -C ../other status $F); ` repeated) the layered walks
cost 1.35 s against 0.08 s on local main (measured this cycle).

The fix (contextvar _CUT_SEEN, _cut_body_pending): while the base walk
runs, each statement whose cut walk would read more than the base reads
(an _assignment_cut_commands body, or an S144-Q-270 later prefix body or
its recording) is recorded, and the cut walk runs only when one was. A
statement with no such body yields the same body list in both walks and
no other side effect, so the cut walk is the base walk again and its
answer adds nothing (_appended): every answer is unchanged. _has_bypass
memo hits replay the recording (a hit skips the walk that recorded).
"""
from __future__ import annotations

import contextvars
import importlib
from pathlib import Path

import pytest

from tools import stop_claim_gate as gate


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    caller = (tmp_path / "caller").as_posix()
    return caller, gate._git_common_dir((tmp_path / "rc").as_posix())


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


def _cut_walks(command, cwd, monkeypatch):
    """How many S144-Q-262 cut walks _bypass_targets(COMMAND) runs: a
    _bypass_targets_once call with the cut bodies on while
    _bypass_targets_walk still records the hit kinds (_HIT_BODIES a list),
    which is its second walk and no other."""
    calls = []
    real = gate._bypass_targets_once

    def once(command, cwd):
        calls.append(gate._CUT_BODIES.get() is True
                     and isinstance(gate._HIT_BODIES.get(), list))
        return real(command, cwd)

    with monkeypatch.context() as patch:
        patch.setattr(gate, "_bypass_targets_once", once)
        targets = gate._bypass_targets(command, cwd)
    return sum(calls), targets


# _CUT_CANDIDATE matches each, but no statement has a cut body.
NO_CUT_BODY = [
    ("r=$(git -C ../rc commit -n)", ["rc"]),
    ('x="$(git -C ../rc commit -n)"', ["rc"]),
    ("F=-n; r=$(git -C ../rc commit $F)", ["rc"]),
    # The answer before this row, kept (an over-count, not this row's).
    ("r=$(git -C ../other push --no-verify); git -C ../rc status",
     ["caller", "other"]),
    ("$r = (git -C ../rc commit -n)", ["rc"]),
    ("r=`git -C ../rc commit -n`", ["rc"]),
]
# A statement the base walk reads has a cut body (or a later prefix one):
# the cut walk runs. (`r=$(echo a) git -C <rc> commit -n` has one, but no
# walk reads that statement's bodies: it is placed from its own words, so
# the cut walk would repeat the base walk and is skipped.)
CUT_BODY = [
    ("r=$(git -C ../rc commit -n) true", ["rc"]),
    ("a=1 r=$(git -C ../rc commit -n) true", ["rc"]),
    ("bash -c 'r=$(git -C ../rc commit -n) true'", ["rc"]),
    ("$r = (git -C ../rc commit -n) + 1", ["rc"]),
]


@pytest.mark.parametrize(("shape", "names"), NO_CUT_BODY)
def test_no_cut_body_means_no_cut_walk(shape, names, tmp_path, monkeypatch):
    caller, _rc = _repos(tmp_path)
    assert gate._CUT_CANDIDATE.search(shape)
    walks, targets = _cut_walks(shape, caller, monkeypatch)
    assert walks == 0, shape
    assert _names(targets) == names


@pytest.mark.parametrize(("shape", "names"), CUT_BODY)
def test_a_cut_body_still_runs_the_cut_walk(shape, names, tmp_path,
                                            monkeypatch):
    caller, _rc = _repos(tmp_path)
    walks, targets = _cut_walks(shape, caller, monkeypatch)
    assert walks >= 1, shape
    assert _names(targets) == names


def test_the_adversarial_unit_walks_once(tmp_path, monkeypatch):
    """The 19000-char unit the row was measured on: no cut walk at all."""
    caller, _rc = _repos(tmp_path)
    unit = "F=-n; r=$(git -C ../other status $F); "
    command = (unit * (19000 // len(unit) + 1))[:19000]
    assert len(command) <= gate.COMMAND_PARSE_MAX
    walks, _targets = _cut_walks(command, caller, monkeypatch)
    assert walks == 0


def test_a_memo_hit_replays_the_recording(tmp_path):
    """A _has_bypass walk answered from the memo still records a cut body
    the walk it skips would have recorded."""
    command = "r=$(git -C ../rc commit -n) true"

    def run():
        seen = []
        token = gate._CUT_SEEN.set(seen)
        cut = gate._CUT_BODIES.set(False)
        try:
            return gate._memo_scope(_twice, command, seen)
        finally:
            gate._CUT_BODIES.reset(cut)
            gate._CUT_SEEN.reset(token)

    def _twice(command, seen):
        gate._has_bypass(command)
        first = list(seen)
        seen.clear()
        gate._has_bypass(command)  # a memo hit
        return first, list(seen)

    first, second = contextvars.copy_context().run(run)
    assert first and second


def test_cut_body_pending():
    pending = gate._cut_body_pending
    assert pending("r=$(git commit -n) true") is True
    assert pending("a=1 r=$(git commit -n) true") is True
    assert pending("r=$(git commit -n)") is False
    assert pending("git commit -n") is False
    assert pending('x="$(git commit -n)"') is False


# Differential corpus: the shapes of the rows whose walks sit on either
# side of the cut walk, plus the adversarial units.
_MODULES = [
    "tests.test_stop_claim_gate_assignment_prefix_body_cut_s144q262",
    "tests.test_stop_claim_gate_flagged_assignment_body_s144q265",
    "tests.test_stop_claim_gate_hit_body_before_git_word_s144q268",
    "tests.test_stop_claim_gate_later_prefix_assignment_s144q270",
    "tests.test_stop_claim_gate_held_git_word_body_s144q269",
    "tests.test_stop_claim_gate_held_flag_body_s144q277",
    "tests.test_stop_claim_gate_uncut_body_kept_s144q278",
    "tests.test_stop_claim_gate_arg_substitution_s144q274",
]


def _strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _strings(item)


def _corpus():
    shapes = []
    for name in _MODULES:
        module = importlib.import_module(name)
        for attr, value in vars(module).items():
            if attr.isupper() and isinstance(value, (list, tuple)):
                shapes.extend(s for s in _strings(value)
                              if "git" in s and s not in shapes)
    shapes.extend(s for s, _n in NO_CUT_BODY + CUT_BODY)
    return shapes


def test_answers_are_unchanged(tmp_path, monkeypatch):
    """Differential: with _cut_body_pending forced True (the cut walk on
    every candidate, the walk before this row) every answer is the same."""
    caller, rc_common = _repos(tmp_path)
    shapes = _corpus()
    assert len(shapes) > 150
    for shape in shapes:
        new = (gate._bypass_targets(shape, caller), gate._has_bypass(shape),
               gate._bypass_hits_rc(shape, caller, rc_common))
        with monkeypatch.context() as patch:
            patch.setattr(gate, "_cut_body_pending", lambda statement: True,
                          raising=False)
            old = (gate._bypass_targets(shape, caller),
                   gate._has_bypass(shape),
                   gate._bypass_hits_rc(shape, caller, rc_common))
        assert new == old, shape
