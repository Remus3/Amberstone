"""S144-Q-543: repeated ARAM / Arena advice returns to the panel after a failure.

With the same-state debounce on, both coaches skip a state they already
coached. The signature of that state used to be stored whether or not the
write landed, and the paused status did not clear it. A state seen before the
failure was then skipped with the paused status still up.

The Arena coach writes no ``immediate`` field, so there the paused status also
outlived the next good call, with the debounce on or off.

The SR and TFT halves are S144-Q-542.
"""
from __future__ import annotations

import json

import pytest

from coaches import _base_coach
from tests import test_aram_state_debounce as aram
from tests import test_arena_state_debounce as arena

_MODES = {
    "aram": (aram, aram.aram_coach, "POKE"),
    "arena": (arena, arena.arena_coach, "ALL-IN"),
}


class _Rig:
    """One coach off live state, plus what its panel file holds."""

    def __init__(self, mode, monkeypatch, tmp_path):
        self.helpers, self.module, self.advice = _MODES[mode]
        self.out = tmp_path / f"{mode}_coaching_data.json"
        self.out.write_text(json.dumps({"mode": mode}), encoding="utf-8")
        self.coach = self.helpers._make_coach(self.out)
        self.monkeypatch = monkeypatch
        self.debounce(on=True)

    def debounce(self, *, on):
        self.monkeypatch.setattr(self.module, "_STATE_DEBOUNCE", on)

    def tick(self, hp=90):
        self.coach._run_coach(self.helpers._state(hp=hp))

    def failed_tick(self, hp):
        """Run one tick whose model call raises."""
        def _raise(*_args, **_kwargs):
            raise RuntimeError("upstream")

        with self.monkeypatch.context() as patch:
            patch.setattr(self.coach._client.messages, "create", _raise)
            self.tick(hp)

    def unwritten_tick(self, hp=90):
        """Run one tick whose file write fails."""
        def _raise(*_args, **_kwargs):
            raise PermissionError("held by a reader")

        with self.monkeypatch.context() as patch:
            patch.setattr(_base_coach, "atomic_write_text", _raise)
            self.tick(hp)

    @property
    def calls(self):
        return self.coach._client.messages.calls

    @property
    def panel(self):
        return json.loads(self.out.read_text(encoding="utf-8"))

    @property
    def paused(self):
        return "coach paused" in self.panel.get("immediate", "")


@pytest.fixture(params=sorted(_MODES))
def rig(request, monkeypatch, tmp_path):
    return _Rig(request.param, monkeypatch, tmp_path)


def test_a_state_is_coached_again_after_a_paused_status(rig):
    rig.tick(hp=90)
    rig.failed_tick(hp=35)
    assert rig.paused
    rig.tick(hp=90)
    assert rig.calls == 2
    assert not rig.paused
    assert rig.panel["action"] == rig.advice


def test_the_skip_resumes_once_the_advice_is_back(rig):
    """Control: a failure costs one extra call, not one per tick."""
    rig.tick(hp=90)
    rig.failed_tick(hp=35)
    for _ in range(4):
        rig.tick(hp=90)
    assert rig.calls == 2


def test_advice_that_never_landed_is_not_skipped(rig):
    rig.unwritten_tick()
    assert "action" not in rig.panel
    rig.tick()
    assert rig.calls == 2
    assert rig.panel["action"] == rig.advice


def test_a_failed_write_keeps_the_state_still_on_the_panel(rig):
    """What is remembered is what the file holds, not what was last tried."""
    rig.tick(hp=90)
    rig.unwritten_tick(hp=35)
    rig.tick(hp=90)
    assert rig.calls == 2
    rig.tick(hp=35)
    assert rig.calls == 3


def test_good_advice_replaces_the_paused_status_with_the_debounce_off(rig):
    rig.debounce(on=False)
    rig.failed_tick(hp=90)
    assert rig.paused
    rig.tick(hp=90)
    assert not rig.paused
    assert rig.panel["action"] == rig.advice
