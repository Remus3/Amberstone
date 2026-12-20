"""S144-P-1347: a shared gate walk gives the answer a fresh walk gives."""
from __future__ import annotations

import pytest

from tests import _stop_claim_walks as walks
from tools import stop_claim_gate as gate

# Counts at rc only while _DEFAULT_EXPAND is on.
SHAPE = "f(){ git -C ../rc commit ${1:--n}; }; f"


@pytest.fixture(autouse=True)
def _shared(monkeypatch):
    walks.share(monkeypatch)


@pytest.fixture(scope="module")
def repos(tmp_path_factory):
    return walks.repos(tmp_path_factory)


@pytest.fixture
def fresh(monkeypatch):
    """The commands the real walk is called with, the cache empty."""
    seen = []
    real = walks.WALK

    def spy(command, cwd):
        seen.append(command)
        return real(command, cwd)

    walks._walk_once.cache_clear()
    monkeypatch.setattr(walks, "WALK", spy)
    return seen


def test_the_second_ask_and_the_rc_rule_share_one_walk(repos, fresh):
    caller, rc_common = repos
    expected = walks.WALK(SHAPE, caller)
    fresh.clear()
    assert len(expected) == 1
    assert gate._bypass_targets(SHAPE, caller) == expected
    assert gate._bypass_targets(SHAPE, caller) == expected
    assert gate._bypass_hits_rc(SHAPE, caller, rc_common) is True
    assert fresh == [SHAPE]
    assert walks.walks() == 1


def test_a_caller_may_change_its_answer(repos):
    caller, _ = repos
    answer = gate._bypass_targets(SHAPE, caller)
    answer.append("changed")
    assert "changed" not in gate._bypass_targets(SHAPE, caller)


def test_a_moved_mode_is_its_own_question(repos, fresh):
    caller, rc_common = repos
    assert gate._bypass_hits_rc(SHAPE, caller, rc_common) is True
    token = gate._DEFAULT_EXPAND.set(False)
    try:
        assert gate._bypass_targets(SHAPE, caller) == []
        assert gate._bypass_hits_rc(SHAPE, caller, rc_common) is False
    finally:
        gate._DEFAULT_EXPAND.reset(token)
    assert gate._bypass_hits_rc(SHAPE, caller, rc_common) is True
    assert fresh == [SHAPE, SHAPE]


def test_every_mode_of_the_gate_is_in_the_key(repos, fresh):
    caller, _ = repos
    names = [name for name, value in vars(gate).items()
             if type(value).__name__ == "ContextVar"]
    assert len(names) > 90
    gate._bypass_targets("git commit", caller)
    for name in names:
        mode = getattr(gate, name)
        token = mode.set(f"moved {name}")
        try:
            # The real walk may refuse a made-up value; only the ask counts.
            with pytest.MonkeyPatch.context() as patch:
                patch.setattr(walks, "WALK",
                              lambda command, _cwd: fresh.append(command) or [])
                gate._bypass_targets("git commit", caller)
        finally:
            mode.reset(token)
    assert len(fresh) == 1 + len(names)


def test_another_directory_is_its_own_question(repos, fresh, tmp_path):
    caller, _ = repos
    here = gate._bypass_targets(SHAPE, caller)
    there = gate._bypass_targets(SHAPE, tmp_path.as_posix())
    assert here != there
    assert fresh == [SHAPE, SHAPE]


def test_a_patched_gate_walks_afresh(repos, fresh, monkeypatch):
    caller, _ = repos
    gate._bypass_targets(SHAPE, caller)
    monkeypatch.setattr(gate, "_has_bypass", lambda *_a, **_k: False)
    gate._bypass_targets(SHAPE, caller)
    gate._bypass_targets(SHAPE, caller)
    assert fresh == [SHAPE] * 3


def test_other_own_codes_are_no_patch(repos, fresh, monkeypatch):
    caller, _ = repos
    for name in walks._NOT_COMPARED - {"_bypass_targets"}:
        monkeypatch.setattr(gate, name, getattr(gate, name))
    gate._bypass_targets(SHAPE, caller)
    gate.set_own_codes(["ZZ"])
    gate._bypass_targets(SHAPE, caller)
    assert fresh == [SHAPE]


def test_an_open_memo_scope_walks_afresh(repos, fresh):
    caller, _ = repos
    gate._bypass_targets(SHAPE, caller)
    token = gate._BYPASS_MEMO.set({})
    try:
        gate._bypass_targets(SHAPE, caller)
    finally:
        gate._BYPASS_MEMO.reset(token)
    assert fresh == [SHAPE, SHAPE]
