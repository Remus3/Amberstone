"""s144 true-audit second pass - core/match_metrics.py (S144-T-2671..2672).

First pass: tests/test_match_metrics_true_audit_s144.py (RM-1448 .. RM-1452).

Both findings here are ONE poison row wedging the shared recorder: the row is
accepted by record(), then every flush raises on it, re-queues it at the FRONT
of the buffer and takes every healthy row behind it down too, for every later
match, until the 5000-row re-queue cap drops it. Every test points DB_PATH at
tmp_path; nothing here touches the live data/match_metrics.db.
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

import core.match_metrics as mm


@pytest.fixture
def rec(monkeypatch, tmp_path):
    monkeypatch.setattr(mm, "DB_PATH", tmp_path / "match_metrics.db")
    return mm.Recorder()


def _rows(db: Path) -> list[tuple]:
    conn = sqlite3.connect(db)
    try:
        return conn.execute(
            "SELECT match_id, session_id, champion, mode, metric_key, "
            "metric_value, metric_type, recorded_at_game_time_s, "
            "milestone_tag FROM match_metrics ORDER BY id").fetchall()
    finally:
        conn.close()


def _lone_surrogate(text: str) -> str:
    r"""A str holding a lone surrogate, the way json.loads hands one back
    for a "\udXXX" escape (it accepts unpaired surrogates)."""
    return json.loads(json.dumps(text).replace("SURR", "\\ud800"))


# ---------------------------------------------------------------------------
# S144-T-2671 - a game clock past any real game is not a game time
# ---------------------------------------------------------------------------

class TestGameClockCeiling:
    @pytest.mark.parametrize("clock", [10**30, 2**63, 1e300, 9e15])
    def test_huge_clock_is_null_and_flush_succeeds(self, rec, clock):
        """HEAD truncated any non-negative finite clock to int: 10**30 or
        1e300 bound as a Python int past SQLite INTEGER, so flush raised
        OverflowError and re-queued the row (and the healthy one behind
        it) forever. A clock above MAX_GAME_TIME_S is now NULL."""
        rec.record(match_id="M-SYNTH-1", key="k", value=1, game_time_s=clock)
        rec.record(match_id="M-SYNTH-2", key="k", value=2, game_time_s=600)
        assert rec.flush() == 2
        assert rec.buffered() == 0
        rows = _rows(mm.DB_PATH)
        assert [r[7] for r in rows] == [None, 600]

    def test_ceiling_is_24h_and_inclusive(self, rec):
        assert mm.MAX_GAME_TIME_S == 86400
        rec.record(match_id="M-SYNTH", key="a", value=1,
                   game_time_s=mm.MAX_GAME_TIME_S)
        rec.record(match_id="M-SYNTH", key="b", value=1,
                   game_time_s=mm.MAX_GAME_TIME_S + 1)
        rec.record(match_id="M-SYNTH", key="c", value=1, game_time_s=1799.9)
        rec.flush()
        assert [r[7] for r in _rows(mm.DB_PATH)] == [86400, None, 1799]

    def test_snapshot_payload_clock_past_ceiling_is_null(self, rec):
        n = rec.record_state_snapshot(
            {"cs": 42, "game_time_s": 10**40}, match_id="M-SYNTH")
        assert n == 1
        assert rec.flush() == 1
        assert _rows(mm.DB_PATH)[0][7] is None


# ---------------------------------------------------------------------------
# S144-T-2672 - a lone surrogate in any text column poisoned the batch
# ---------------------------------------------------------------------------

class TestLoneSurrogateText:
    @pytest.mark.parametrize("column", [
        "value", "champion", "mode", "session_id", "milestone_tag",
        "match_id", "key", "metric_type"])
    def test_lone_surrogate_is_bound_not_raised(self, rec, column):
        """HEAD kept any str as-is; sqlite3 refuses to encode a lone
        surrogate, so flush raised UnicodeEncodeError for the whole batch
        and the healthy row behind it was re-queued with the poison one.
        The surrogate is now replaced at record() time."""
        kw = {"match_id": "M-SYNTH-1", "key": "k", "value": "v",
              "metric_type": "text", "champion": "Ahri", "mode": "SR",
              "session_id": "S-1", "milestone_tag": "kill"}
        kw[column] = _lone_surrogate("xSURRy")
        rec.record(**kw)
        rec.record(match_id="M-SYNTH-2", key="k", value="ok")
        assert rec.flush() == 2
        assert rec.buffered() == 0
        rows = _rows(mm.DB_PATH)
        assert len(rows) == 2
        for cell in rows[0]:
            if isinstance(cell, str):
                cell.encode("utf-8")  # every stored cell is valid UTF-8
        stored = {
            "match_id": rows[0][0], "session_id": rows[0][1],
            "champion": rows[0][2], "mode": rows[0][3], "key": rows[0][4],
            "value": rows[0][5], "metric_type": rows[0][6],
            "milestone_tag": rows[0][8]}[column]
        assert stored == "x?y"
        assert rows[1][0] == "M-SYNTH-2"

    def test_valid_unicode_is_unchanged(self, rec):
        rec.record(match_id="M-SYNTH", key="k", value="Kai'Sa \u00e9 \U0001F600",
                   champion="Nunu & Willump")
        rec.flush()
        row = _rows(mm.DB_PATH)[0]
        assert row[5] == "Kai'Sa \u00e9 \U0001F600"
        assert row[2] == "Nunu & Willump"

    def test_snapshot_with_surrogate_value_flushes(self, rec):
        payload = json.loads('{"kda": "1/2/3\\udc80", "cs": 10}')
        assert rec.record_state_snapshot(payload, match_id="M-SYNTH") == 2
        assert rec.flush() == 2
        values = sorted(r[5] for r in _rows(mm.DB_PATH))
        assert values == ["1/2/3?", "10"]
