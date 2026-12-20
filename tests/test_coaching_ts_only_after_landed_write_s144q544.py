"""S144-Q-544: a coaching timestamp is stamped only when the advice landed.

core/coaching_timestamps.py is for successful payload writes only, and
core/metrics_cache.py publishes the newest stamp as the last successful
coaching time. The ARAM, Arena and Brawl coaches stamped after ``safe_write``
whatever it returned, so a coach whose file never took the write still read as
freshly coached. SR and TFT already stamp only after a write that landed.
"""
from __future__ import annotations

import json

import pytest

from coaches import _base_coach, brawl_coach
from core import coaching_timestamps, live_metrics
from tests import test_aram_state_debounce as aram
from tests import test_arena_state_debounce as arena


def _brawl_coach(out):
    """Build a Brawl coach off live state, as the ARAM helper does."""
    coach = brawl_coach.Coach.__new__(brawl_coach.Coach)
    coach._client = aram._FakeClient()
    coach._out = out
    coach._vision_state = {}
    coach._api_key = "sk-ant-test"
    coach._MODE_NAME = "brawl"
    return coach


_MODES = {
    "aram": (aram._make_coach, aram._state),
    "arena": (arena._make_coach, arena._state),
    "brawl": (_brawl_coach, lambda: aram._state() | {"game_mode": "URF"}),
}


class _Rig:
    """One coach off live state, its panel file and its stamp file."""

    def __init__(self, mode, monkeypatch, tmp_path):
        make, self.state = _MODES[mode]
        runtime = tmp_path / "runtime"
        runtime.mkdir()
        monkeypatch.setattr(coaching_timestamps, "_RUNTIME_DIR", runtime)
        self.streamed = []
        monkeypatch.setattr(
            live_metrics, "stream", lambda *args: self.streamed.append(args[3]))
        self.monkeypatch = monkeypatch
        self.mode = mode
        self.runtime = runtime
        self.out = tmp_path / f"{mode}_coaching_data.json"
        self.out.write_text(json.dumps({"mode": mode}), encoding="utf-8")
        self.coach = make(self.out)

    def tick(self):
        self.coach._run_coach(self.state())

    def unwritten_tick(self):
        """Run one tick whose panel write fails; the stamp's own write works."""
        def _raise(*_args, **_kwargs):
            raise PermissionError("held by a reader")

        with self.monkeypatch.context() as patch:
            patch.setattr(_base_coach, "atomic_write_text", _raise)
            self.tick()

    @property
    def panel(self):
        return json.loads(self.out.read_text(encoding="utf-8"))

    @property
    def stamps(self):
        return {p.name: p.read_bytes() for p in self.runtime.iterdir()}


@pytest.fixture(params=sorted(_MODES))
def rig(request, monkeypatch, tmp_path):
    return _Rig(request.param, monkeypatch, tmp_path)


def test_a_failed_write_leaves_no_stamp(rig):
    rig.unwritten_tick()
    assert rig.coach._client.messages.calls == 1
    assert "action" not in rig.panel
    assert rig.stamps == {}


def test_a_failed_write_keeps_the_last_good_stamp(rig):
    rig.tick()
    good = rig.stamps
    rig.unwritten_tick()
    assert rig.coach._client.messages.calls == 2
    assert rig.stamps == good


def test_a_landed_write_stamps_its_own_mode(rig):
    """Control: advice in the file is stamped, once, under its mode."""
    rig.tick()
    assert rig.panel["action"]
    assert list(rig.stamps) == [f"coaching_ts_{rig.mode}.json"]
    assert json.loads(*rig.stamps.values())["mode"] == rig.mode


def test_game_metrics_are_still_recorded_when_the_write_fails(rig):
    """The metric rows are game state for the match DB, not panel contents."""
    rig.unwritten_tick()
    assert rig.streamed == [rig.mode]
