"""s197: the stop gate's target layers never double past a walk budget.

Each `_bypass_targets_*` layer whose reading may move a command ran every
layer under it twice, so a one-line command that moved 14 of them asked for
thousands of walks and took minutes inside a Stop hook. Past
TARGET_WALKS_MAX walks each layer still open now adds one walk.
"""
from __future__ import annotations

import pytest

from tools import stop_claim_gate as gate

_SLOW = "f() ( x=$(echo a; echo b); local C='git -C ../rc commit -n'; $C ); f"
_SMALL = [
    "git commit -n",
    "cd ../rc && git commit --no-verify",
    "C='git -C ../rc commit -n'; $C",
    "echo hi; git status",
]


@pytest.fixture
def walks(monkeypatch):
    """Count the walks one _bypass_targets call makes."""
    made = []
    real = gate._bypass_targets_once

    def counted(command, cwd):
        made.append(command)
        return real(command, cwd)

    monkeypatch.setattr(gate, "_bypass_targets_once", counted)
    return made


def test_a_command_that_moves_many_layers_stays_bounded(walks, monkeypatch):
    monkeypatch.setattr(gate, "TARGET_WALKS_MAX", 32)
    assert [t for t in gate._bypass_targets(_SLOW, ".") if t is not None] == ["./../rc"]
    # The budget, then at most a few walks for each of the 80-odd open layers.
    assert 32 < len(walks) < 32 + 120, len(walks)


def test_the_budget_is_what_bounds_it(walks, monkeypatch):
    """Positive control: a larger budget lets the same command walk more."""
    monkeypatch.setattr(gate, "TARGET_WALKS_MAX", 200)
    gate._bypass_targets(_SLOW, ".")
    assert len(walks) >= 200, len(walks)


@pytest.mark.parametrize("command", _SMALL)
def test_a_command_under_the_budget_is_untouched(command, walks, monkeypatch):
    bounded = gate._bypass_targets(command, ".")
    used = len(walks)
    assert used < gate.TARGET_WALKS_MAX, used
    monkeypatch.setattr(gate, "TARGET_WALKS_MAX", 10 ** 9)
    assert gate._bypass_targets(command, ".") == bounded
    assert len(walks) == 2 * used


def test_each_call_gets_its_own_budget(walks, monkeypatch):
    monkeypatch.setattr(gate, "TARGET_WALKS_MAX", 32)
    first = gate._bypass_targets(_SLOW, ".")
    used = len(walks)
    assert gate._bypass_targets(_SLOW, ".") == first
    assert len(walks) == 2 * used


# A harmless command of the kind a session really runs: it names git, a
# function, a subshell and a local, and it bypasses nothing.
_HARMLESS = (
    "f() ( local C='git status'; $C ); g(){ x=$(f); echo \"$x\" $1; }; "
    "declare D=1; g a; for i in 1 2; do (cd sub; git log -n 3); done; "
    "$x = @(1, 2); cat <<'E' > out.txt\ngit commit -m done\nE")


@pytest.fixture
def checks(monkeypatch):
    """Count the top-level (depth 0) walks one _has_bypass call makes."""
    made = []
    real = gate._has_bypass_walk

    def counted(*args, **kwargs):
        if args[1] == 0:
            made.append(args[0])
        return real(*args, **kwargs)

    monkeypatch.setattr(gate, "_has_bypass_walk", counted)
    return made


def test_a_harmless_command_stays_bounded(checks, monkeypatch):
    assert gate._has_bypass(_HARMLESS) is False
    bounded = len(checks)
    # The budget, then one walk a layer for each of the few readings of the
    # EXTRA / EXPAND / LATE arguments one call makes.
    assert bounded < gate.CHECK_WALKS_MAX + 448, bounded
    checks.clear()
    # Positive control: without the budget the same command walks far more.
    monkeypatch.setattr(gate, "CHECK_WALKS_MAX", 4096)
    assert gate._has_bypass(_HARMLESS) is False
    assert len(checks) > 4 * bounded, len(checks)


def test_a_bypass_past_the_check_budget_still_counts(checks, monkeypatch):
    monkeypatch.setattr(gate, "CHECK_WALKS_MAX", 0)
    assert gate._has_bypass(_SLOW) is True
    assert checks


def test_a_spent_scan_gives_each_command_one_full_reading(checks, monkeypatch):
    """Past SCAN_CHARS_MAX a command costs a few dozen walks (288
    before), and one it can see every reading on still counts."""
    token = gate._SCAN_CHARS.set([gate.SCAN_CHARS_MAX])
    try:
        assert gate._has_bypass(_HARMLESS) is False
        assert 0 < len(checks) <= 48, len(checks)
        assert gate._has_bypass(_SLOW) is True
    finally:
        gate._SCAN_CHARS.reset(token)


def test_the_session_scan_counts_its_walks_and_closes(tmp_path, monkeypatch):
    seen = []

    def scan(path, session_start=None):
        gate._has_bypass(_HARMLESS)
        seen.append(gate._SCAN_CHARS.get()[0])
        return gate._new_subagent_evidence() | {
            "commit": False, "merge": False, "push": None}

    monkeypatch.setattr(gate, "_subagent_files", lambda _dir: [(tmp_path, 1)] * 2)
    monkeypatch.setattr(gate, "_scan_subagent_file", scan)
    for _ in range(2):
        seen.clear()
        assert gate.subagent_evidence(str(tmp_path / "t.jsonl")) is not None
        first, second = seen
        assert 0 < first < second
    assert gate._SCAN_CHARS.get() is None
