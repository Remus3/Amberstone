"""Lane 8 audit of core/laning_cv_overrides.py (S144-T-3369, S144-T-2946, S144-T-754).

The fog file outlives the game that wrote it. The loader must not hand a past
game's fog to the served chips, must retry a read that overlaps the writer's
replace, and the pure layer must not raise on a number it cannot use.
"""
from __future__ import annotations

import json
import math
import time
from pathlib import Path

import pytest

from core import laning_cv_overrides as cvo
from core.vision_tracker import VisionTracker


def _doc(**over: object) -> dict:
    doc = {
        "t_now": time.time(),
        "game_time": 600.0,
        "enemies": {"Zed": {"champion": "Zed", "is_dead": True,
                            "respawn_in_s": 20.0, "visible": False,
                            "missing_for_s": None, "last_seen_zone": None}},
        "summary": {"dead_count": 1},
    }
    doc.update(over)
    return doc


def _write(tmp_path: Path, doc: object) -> Path:
    path = tmp_path / "vision_state.json"
    path.write_text(json.dumps(doc), encoding="utf-8")
    return path


@pytest.fixture
def refuse(monkeypatch: pytest.MonkeyPatch):
    """Make the next ``times`` reads of ``path`` fail; returns the read log."""
    def _install(path: Path, times: int, exc: type[OSError]) -> list[int]:
        real = Path.read_text
        reads: list[int] = []

        def _read(self: Path, *a: object, **k: object) -> str:
            if self == path:
                reads.append(1)
                if len(reads) <= times:
                    raise exc("refused")
            return real(self, *a, **k)

        monkeypatch.setattr(Path, "read_text", _read)
        monkeypatch.setattr(cvo.time, "sleep", lambda _s: None)
        return reads
    return _install


# -- freshness ---------------------------------------------------------------

def test_fresh_file_is_served(tmp_path):
    doc = _doc()
    assert cvo.load_vision_state(_write(tmp_path, doc)) == doc


def test_a_real_tracker_file_is_served(tmp_path):
    out = tmp_path / "vision_state.json"
    vt = VisionTracker(output_path=out)
    vt.ingest({
        "gameData": {"gameTime": 600.0, "gameMode": "CLASSIC"},
        "activePlayer": {"riotIdGameName": "SyntheticMe"},
        "allPlayers": [
            {"riotIdGameName": "SyntheticMe", "team": "ORDER",
             "championName": "Ahri"},
            {"riotIdGameName": "SyntheticEnemy", "team": "CHAOS",
             "championName": "Zed", "isDead": True, "respawnTimer": 12.0},
        ],
    })
    vt._write_atomic()
    ov = cvo.resolve_cv_override("Zed", 0.9, "trade", path=out)
    assert ov is not None and ov["kind"] == "enemy_dead"


@pytest.mark.parametrize("t_now", [
    pytest.param(-3600.0, id="an-hour-old"),
    pytest.param(-10.0, id="just-past-the-limit"),
    pytest.param(3600.0, id="from-the-future"),
])
def test_a_file_from_another_time_is_not_served(tmp_path, t_now):
    path = _write(tmp_path, _doc(t_now=time.time() + t_now))
    assert cvo.load_vision_state(path) == {}


@pytest.mark.parametrize("t_now", [None, "junk", True, math.nan])
def test_a_file_without_a_usable_stamp_is_not_served(tmp_path, t_now):
    assert cvo.load_vision_state(_write(tmp_path, _doc(t_now=t_now))) == {}


def test_a_few_seconds_old_is_still_live(tmp_path):
    path = _write(tmp_path, _doc(t_now=time.time() - 4.0))
    assert cvo.load_vision_state(path)["summary"] == {"dead_count": 1}


def test_last_games_death_does_not_drive_the_served_chip(tmp_path):
    path = _write(tmp_path, _doc(t_now=time.time() - 900.0))
    base: list = []
    assert cvo.apply_cv_to_choices(base, "Zed", 0.9, base_verdict="trade",
                                   path=path) is base


def test_low_hp_still_fires_when_the_fog_is_stale(tmp_path):
    path = _write(tmp_path, _doc(t_now=time.time() - 900.0))
    ov = cvo.resolve_cv_override("Zed", 0.1, "all_in", path=path)
    assert ov is not None and ov["kind"] == "low_hp"


# -- the read overlaps the writer's replace ----------------------------------

def test_a_refused_read_is_tried_again(tmp_path, refuse):
    path = _write(tmp_path, _doc())
    reads = refuse(path, 1, PermissionError)
    assert cvo.load_vision_state(path)["summary"] == {"dead_count": 1}
    assert len(reads) == 2


def test_a_file_that_stays_refused_gives_up(tmp_path, refuse):
    path = _write(tmp_path, _doc())
    reads = refuse(path, 1000, PermissionError)
    assert cvo.load_vision_state(path) == {}
    assert 2 <= len(reads) <= 10


def test_an_absent_file_is_not_retried(tmp_path, refuse):
    path = tmp_path / "vision_state.json"
    reads = refuse(path, 1000, FileNotFoundError)
    assert cvo.load_vision_state(path) == {}
    assert len(reads) == 1


# -- numbers the pure layer cannot use ---------------------------------------

@pytest.mark.parametrize("respawn", [math.inf, math.nan, 10 ** 400])
def test_unusable_respawn_reads_as_unknown(respawn):
    ov = cvo.cv_override({"is_dead": True, "respawn_in_s": respawn}, 0.9, "trade")
    assert ov is not None
    assert ov["reason"] == "Enemy dead - shove + take plates/prio"


@pytest.mark.parametrize("missing", [math.inf, 10 ** 400])
def test_unusable_missing_time_is_no_reading(missing):
    status = {"visible": False, "missing_for_s": missing}
    assert cvo.cv_override(status, 0.9, "trade") is None
    low = cvo.cv_override(status, 0.1, "trade")
    assert low is not None and low["kind"] == "low_hp"


@pytest.mark.parametrize("hp", [-math.inf, 10 ** 400])
def test_unusable_hp_is_no_reading(hp):
    assert cvo.cv_override({}, hp, "trade") is None


def test_only_a_true_flag_reads_as_dead():
    vs = {"enemies": {"Zed": {"champion": "Zed", "is_dead": "false"}}}
    assert cvo.enemy_cv_status(vs, "Zed")["is_dead"] is False
