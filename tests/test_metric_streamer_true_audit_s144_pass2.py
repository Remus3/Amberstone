"""Lane 8 (true-audit) s144 cycle 662: core/metric_streamer.py second pass.

First pass: tests/test_metric_streamer_true_audit_s144.py (cycle 179). This
pass pins two out-of-range readings the first pass let through, both of
which a single junk tick turned into a whole-match (or whole-process)
fault:

  - S144-T-2669: a game clock that is finite but past any real game (1e300,
    10**30, 9e15) was a "reading". A clock past the SQLite INTEGER range
    was buffered into the PROCESS-WIDE recorder and every later flush - for
    every match - raised OverflowError and re-queued the poison row (until
    the 5000-row re-queue cap dropped it). A huge in-range clock pushed the
    periodic watermark so far ahead that the rest of the match recorded no
    periodic sample. A clock above MAX_GAME_TIME_S is now UNKNOWN, and the
    recorder is handed the clock as NULL rather than re-reading the junk
    from the payload.
  - S144-T-2670: a level above MAX_LEVEL (100; a junk 999 in the tests)
    latched the level watermark,
    consuming l6 / l11 / l16 so the real spikes later in the match never
    snapshotted. Such a level is now UNKNOWN.
"""
from __future__ import annotations

import sqlite3

import pytest

from core import metric_streamer as ms


class _FakeRecorder:
    def __init__(self) -> None:
        self.snaps: list[dict] = []
        self.payloads: list[dict] = []
        self.flushes = 0

    def record_state_snapshot(self, payload, **kw):
        self.payloads.append(payload)
        self.snaps.append(dict(kw))
        return 1

    def flush(self):
        self.flushes += 1
        return 0


@pytest.fixture
def rec(monkeypatch):
    fake = _FakeRecorder()
    monkeypatch.setattr(ms, "recorder", fake)
    return fake


def _tags(rec):
    return [s["milestone_tag"] for s in rec.snaps]


def _streamer():
    return ms.MetricStreamer(match_id="M-SYNTH-PASS2")


# ---------- S144-T-2669: out-of-range game clock --------------------------

def test_ceilings_are_generous():
    # No real League / TFT / Arena game reaches either ceiling.
    assert ms.MAX_GAME_TIME_S >= 6 * 3600
    assert ms.MAX_GAME_TIME_S < 2 ** 63
    assert ms.MAX_LEVEL >= 18


@pytest.mark.parametrize("junk", [1e300, 10 ** 30, 9e15, 2 ** 63])
def test_clock_past_ceiling_is_unknown(rec, junk):
    s = _streamer()
    s.on_state({"game_time_s": junk})
    assert _tags(rec) == ["game_start"]
    assert rec.snaps[0]["game_time_s"] is None
    # The recorder must not be able to re-read the junk from the payload.
    assert rec.payloads[0].get("game_time_s") is None


def test_clock_at_ceiling_is_still_a_reading(rec):
    s = _streamer()
    s.on_state({"game_time_s": ms.MAX_GAME_TIME_S})
    assert rec.snaps[0]["game_time_s"] == ms.MAX_GAME_TIME_S


def test_caller_payload_is_not_mutated(rec):
    payload = {"game_time_s": 1e300, "gold": 5}
    _streamer().on_state(payload)
    assert payload == {"game_time_s": 1e300, "gold": 5}


def test_junk_clock_does_not_stop_periodic_sampling(rec):
    s = _streamer()
    s.on_state({"game_time_s": 70})
    s.on_state({"game_time_s": 9e15})
    rec.snaps.clear()
    s.on_state({"game_time_s": 130})
    assert _tags(rec) == [None]
    assert rec.snaps[0]["game_time_s"] == 130


def test_junk_clock_does_not_poison_the_real_recorder(rec, monkeypatch,
                                                      tmp_path):
    from core import match_metrics as mm
    db = tmp_path / "match_metrics.db"
    monkeypatch.setattr(mm, "DB_PATH", db)
    real = mm.Recorder()
    monkeypatch.setattr(ms, "recorder", real)
    a = ms.MetricStreamer(match_id="M-SYNTH-A")
    a.on_state({"digest_state": "hot", "game_time_s": 1e300})
    b = ms.MetricStreamer(match_id="M-SYNTH-B")
    b.on_state({"digest_state": "hot", "game_time_s": 70})
    assert real.buffered() == 0
    conn = sqlite3.connect(db)
    try:
        got = conn.execute(
            "SELECT match_id, recorded_at_game_time_s FROM match_metrics "
            "ORDER BY id").fetchall()
    finally:
        conn.close()
    assert got == [("M-SYNTH-A", None), ("M-SYNTH-B", 70)]


# ---------- S144-T-2670: out-of-range level -------------------------------

@pytest.mark.parametrize("junk", [999, 10 ** 30, 1e300])
def test_level_past_ceiling_does_not_latch_spikes(rec, junk):
    s = _streamer()
    s.on_state({"game_time_s": 70, "level": 3})
    s.on_state({"game_time_s": 80, "level": junk})
    s.on_state({"game_time_s": 90, "level": 6})
    s.on_state({"game_time_s": 100, "level": 11})
    assert _tags(rec) == ["game_start", "l6_spike", "l11_spike"]


def test_junk_first_level_does_not_seed(rec):
    s = _streamer()
    s.on_state({"game_time_s": 0, "level": 999})
    s.on_state({"game_time_s": 10, "level": 1})
    s.on_state({"game_time_s": 20, "level": 6})
    assert _tags(rec) == ["game_start", "l6_spike"]


def test_level_at_ceiling_is_still_a_reading(rec):
    s = _streamer()
    s.on_state({"game_time_s": 0, "level": 1})
    s.on_state({"game_time_s": 10, "level": ms.MAX_LEVEL})
    assert _tags(rec) == ["game_start", "l16_spike"]
