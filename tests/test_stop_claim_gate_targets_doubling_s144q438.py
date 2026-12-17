"""S144-Q-438 (guard half): one _bypass_targets call on a command many
hints name runs a bounded number of statement walks.

Each S144 row added a layer to _bypass_targets that runs the layers
inside it twice: its reading off (the answer before the row exactly),
then, when its hint names the command, its reading on. A command a dozen
hints name pays 2 ** 12 full walks or more. Measured on lane/queue at
8dd5e0c34c (s144q492):
- `f() ( x=$(echo a); C=<git>; $C ); f` ran 4096 full walks
  (_bypass_targets_walk): 3584 answered ['rc'], 512 ['rc', 'rc'].
- `f() ( x=$(echo a; echo b); local C=<git>; $C ); f` (the filed shape)
  did not return within 20 s, and
  tests/test_stop_claim_gate_func_subshell_s144q340.py hangs on it.

These are STRICT xfails until the row's fix lands: an XPASS means a call
now stays under the bound, so drop the mark. Each counts statement walks
(_bypass_targets_once) and raises past the bound, so the failing case
costs about a second instead of hanging.

A walk budget with an entry-state substitute was built and measured in
s144q492 and REFUTED, not shipped: of 5359 git-bearing strings in the
test modules that call _bypass_targets, 207 run over 128 full walks and
23 over 1100 with exact pinned answers, and at 128 the substitute changed
18 answers (16 gained a None, 2 lost one: fail open). The split row in
that cycle's report names the exact fix this guard waits for.

That fix (S144-Q-439: skip a layer's second run when the first never
read its mode, through a read-counting mode proxy whose reads a memo hit
replays) was built and measured in s144q497 and REFUTED, not shipped.
Its premise does not hold. The sibling shape matches 12 layer hints, and
the filed shape about 16. Nearly all are function, subshell or local
readings that the walk really consults. The walks also read almost
every mode on every statement: the 45 layer modes have 191 read sites
outside the memo key, and one call read _PS_SCOPED_ASSIGN 147728 times
in _var_ref while it was off. The sibling fell from 4096 to
3072 walks, but the filed shape still ran past 5000. Each walk also cost
about 20 percent more (1.12 ms -> 1.35 ms). A read-set skip does not help
enough here, because each hinted mode is read by the walk it gates.
Reverses if: a fix keeps every pinned answer and these shapes stay under
the bound (then drop the marks), or the layers are rebuilt so a call no
longer doubles per layer.

s197: a call now stops doubling at stop_claim_gate.TARGET_WALKS_MAX (16384)
walks, the most any pinned shape that answered needs, so the filed shape
answers in about 45 s instead of running for minutes. That is a stop, not this row's fix: both
shapes still pass WALK_BOUND, so the marks stay
(tests/test_stop_claim_gate_walk_budget_s197.py).
"""
from __future__ import annotations

from pathlib import Path

import pytest

from tools import stop_claim_gate as gate

_GIT = "'git -C ../rc commit -n'"

# Statement walks one call may run. A full walk runs one to four.
WALK_BOUND = 1024

_Q438 = pytest.mark.xfail(
    strict=True, raises=AssertionError,
    reason="S144-Q-438: each _bypass_targets layer runs its inner layers "
    "twice, so a command many hints name pays 2 ** N walks")

SLOW = [
    pytest.param(f"f() ( x=$(echo a; echo b); local C={_GIT}; $C ); f",
                 marks=_Q438, id="filed"),
    pytest.param(f"f() ( x=$(echo a); C={_GIT}; $C ); f",
                 marks=_Q438, id="sibling"),
]


def _repos(tmp_path):
    for name in ("rc", "other", "caller"):
        (tmp_path / name / ".git").mkdir(parents=True, exist_ok=True)
    return (tmp_path / "caller").as_posix()


def _names(targets):
    return [None if t is None else Path(t).name for t in targets]


class _Bounded(Exception):
    pass


@pytest.mark.parametrize("shape", SLOW)
def test_a_call_runs_a_bounded_number_of_walks(shape, tmp_path,
                                               monkeypatch):
    caller = _repos(tmp_path)
    calls = []
    walk = gate._bypass_targets_once

    def counted(command, cwd):
        calls.append(command)
        if len(calls) > WALK_BOUND:
            raise _Bounded(len(calls))
        return walk(command, cwd)

    monkeypatch.setattr(gate, "_bypass_targets_once", counted)
    try:
        targets = gate._bypass_targets(shape, caller)
    except _Bounded as over:
        raise AssertionError(f"over {WALK_BOUND} statement walks") from over
    assert "rc" in _names(targets)
    assert None not in targets


def test_a_small_command_stays_far_under_the_bound(tmp_path, monkeypatch):
    """The counter itself works: a one-statement command runs a handful."""
    caller = _repos(tmp_path)
    calls = []
    walk = gate._bypass_targets_once

    def counted(command, cwd):
        calls.append(command)
        return walk(command, cwd)

    monkeypatch.setattr(gate, "_bypass_targets_once", counted)
    assert _names(gate._bypass_targets("git -C ../rc commit -n",
                                       caller)) == ["rc"]
    assert 0 < len(calls) <= 8
