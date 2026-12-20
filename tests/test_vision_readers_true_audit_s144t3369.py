"""s144 true-audit cycle 859: the last two direct readers of data/vision_state.json (S144-T-3369).

coach_integration/_sr_prompt.py _vision_tracker_locs (the SR coach prompt's
"Enemy locations" line) and core/live_session_recorder.py
default_vision_provider each read the file by hand:

* a read refused while core/vision_tracker.py replaces the file lost the fog
  for that call. It is tried again now;
* the age was the file's write time, so a file from the future (a clock
  stepped back) was fresh however old it was, and a copied or restored file was
  fresh with a past game's fog in it. The age is the document's own t_now now,
  through core.laning_cv_overrides.load_vision_state.

The 10 s limit of both readers is unchanged.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

import pytest

import coach_integration._sr_prompt as sp
from core import live_session_recorder as lsr


def _doc(age: float = 0.0) -> dict:
    return {"t_now": time.time() - age, "game_time": 587.0,
            "enemies": {"Lux": {"visible": True, "last_seen_zone": "mid"}}}


def _prompt_reads_fog() -> bool:
    out = sp._vision_tracker_locs()
    assert out in ("", "Lux [mid]"), out
    return bool(out)


def _recorder_reads_fog() -> bool:
    out = lsr.default_vision_provider()
    assert out is None or out["enemies"]["Lux"]["visible"] is True, out
    return out is not None


@pytest.fixture(params=[(sp, _prompt_reads_fog), (lsr, _recorder_reads_fog)],
                ids=["sr_prompt", "session_recorder"])
def reader(request, tmp_path, monkeypatch):
    """(the state file, a call that says whether this reader used its fog)."""
    module, reads_fog = request.param
    path = tmp_path / "vision_state.json"
    monkeypatch.setattr(module, "_VISION_STATE_PATH", path)
    return path, reads_fog


def _refuse(monkeypatch, path: Path, times: float) -> list[int]:
    """Refuse the first ``times`` reads of ``path``, as Windows does mid-replace."""
    refused: list[int] = []
    for name in ("read_text", "read_bytes"):
        real = getattr(Path, name)

        def read(self, *a, _real=real, **k):
            if self == path and len(refused) < times:
                refused.append(1)
                raise PermissionError(5, "Access is denied")
            return _real(self, *a, **k)

        monkeypatch.setattr(Path, name, read)
    return refused


@pytest.mark.parametrize("age", [0.0, 5.0, 9.0])
def test_fog_inside_the_limit_is_used(reader, age):
    path, reads_fog = reader
    path.write_text(json.dumps(_doc(age)), encoding="utf-8")
    assert reads_fog()


def test_refused_read_is_tried_again(reader, monkeypatch):
    path, reads_fog = reader
    path.write_text(json.dumps(_doc()), encoding="utf-8")
    refused = _refuse(monkeypatch, path, 1)
    assert reads_fog()
    assert refused == [1]


def test_a_read_that_stays_refused_ends_without_fog(reader, monkeypatch):
    path, reads_fog = reader
    path.write_text(json.dumps(_doc()), encoding="utf-8")
    refused = _refuse(monkeypatch, path, float("inf"))
    assert not reads_fog()
    assert 1 < len(refused) < 10


@pytest.mark.parametrize("age", [11.0, 3600.0, -3600.0])
def test_old_fog_in_a_newly_written_file_is_not_used(reader, age):
    """A copied or restored file, or a clock that stepped back."""
    path, reads_fog = reader
    path.write_text(json.dumps(_doc(age)), encoding="utf-8")
    assert not reads_fog()


def test_file_from_the_future_is_not_used(reader):
    path, reads_fog = reader
    path.write_text(json.dumps(_doc(-3600.0)), encoding="utf-8")
    ahead = time.time() + 3600.0
    os.utime(path, (ahead, ahead))
    assert not reads_fog()


@pytest.mark.parametrize("raw", [None, "", "{", "[1]", "{}", '{"enemies": {"Lux": {"visible": true}}}'])
def test_absent_unusable_or_unstamped_file_is_not_used(reader, raw):
    path, reads_fog = reader
    if raw is not None:
        path.write_text(raw, encoding="utf-8")
    assert not reads_fog()


def test_the_prompt_falls_back_to_the_game_reader_locations(tmp_path, monkeypatch):
    path = tmp_path / "vision_state.json"
    monkeypatch.setattr(sp, "_VISION_STATE_PATH", path)
    gs = {"enemy_locs": "Lux seen bot"}
    path.write_text(json.dumps(_doc()), encoding="utf-8")
    assert "Enemy locations: Lux [mid]" in sp._build_user_prompt(gs, "neutral")
    path.write_text(json.dumps(_doc(3600.0)), encoding="utf-8")
    assert "Enemy locations: Lux seen bot" in sp._build_user_prompt(gs, "neutral")
