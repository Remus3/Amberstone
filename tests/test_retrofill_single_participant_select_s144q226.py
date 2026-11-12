"""S144-Q-226 (S144-R-46): the retrofill reads the tracked participant row once.

(a) ``scripts/retrofill_match_metrics.py`` ``retrofill_match`` used to run
    ``SELECT * FROM participants WHERE match_id=? AND participant_id=?``
    twice per match - once for ``.description``, once for ``.fetchone()`` -
    where one cursor carries both. The read now lives in ``_tracked_row``,
    which runs the statement once and returns the same dict the two-query
    form built.
(b) ``core/match_metrics.py`` ``Recorder.record``'s docstring told callers
    that "deriving values with math" should pass ``inferred_tight``, which
    contradicts both shipped writers (exact arithmetic over exact source
    counts stays ``source_truth``). The docstring now states the decision.

Every fixture is an in-memory sqlite connection with synthetic ids; the
recorder is replaced by a fake, so nothing reads or writes the runtime
``data/match_metrics.db`` or ``data/rewind_history.db``.
"""
from __future__ import annotations

import sqlite3

import pytest

import core.match_metrics as mm
import scripts.retrofill_match_metrics as RF

_MID = "TEST_0000000001"
_SELECT_STAR = "SELECT * FROM participants"

# Every participants column retrofill_match reads from the tracked row,
# plus the four the pid lookup and the team totals read.
_PARTICIPANT_VALUES = {
    "match_id": _MID,
    "participant_id": 3,
    "team_id": 100,
    "champion_name": "Ahri",
    "kills": 5,
    "deaths": 2,
    "assists": 7,
    "total_damage_dealt_to_champs": 21000,
    "total_damage_taken": 18000,
    "damage_self_mitigated": 9000,
    "time_ccing_others": 12,
    "total_time_cc_dealt": 40,
    "total_heals_on_teammates": 0,
    "total_damage_shielded_on_teammates": 0,
    "time_spent_dead": 60,
    "vision_score": 25,
    "wards_placed": 10,
    "wards_killed": 3,
    "detector_wards_placed": 2,
    "vision_wards_bought": 2,
    "turret_kills": 1,
    "turret_takedowns": 3,
    "dragon_kills": 0,
    "baron_kills": 0,
    "first_blood_kill": 1,
    "first_tower_kill": 0,
    "total_minions_killed": 180,
    "neutral_minions_killed": 8,
    "gold_earned": 12000,
    "longest_time_alive": 600,
    "item0": 3089,
    "item1": 0,
    "item2": 0,
    "item3": 0,
    "item4": 0,
    "item5": 0,
    "item6": 3340,
    "rune_keystone_id": 8112,
    "rune_primary_style": 8100,
}


def _fixture() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    cols = list(_PARTICIPANT_VALUES)
    conn.execute(f"CREATE TABLE participants ({', '.join(cols)})")
    marks = ", ".join("?" for _ in cols)
    tracked = list(_PARTICIPANT_VALUES.values())
    teammate = dict(_PARTICIPANT_VALUES, participant_id=4, champion_name="Lux",
                    kills=3, total_damage_dealt_to_champs=9000)
    conn.executemany(
        f"INSERT INTO participants ({', '.join(cols)}) VALUES ({marks})",
        [tracked, list(teammate.values())],
    )
    conn.execute(
        "CREATE TABLE timeline_frames (match_id, participant_id, timestamp_ms,"
        " current_gold, total_gold, xp, level, minions_killed, jungle_minions,"
        " total_dmg_done, total_dmg_taken, pos_x, pos_y, time_enemy_cc)"
    )
    conn.execute(
        "INSERT INTO timeline_frames VALUES (?, 3, 600000, 300, 4000, 5000, 9,"
        " 80, 0, 6000, 5000, 1, 1, 3)",
        (_MID,),
    )
    conn.execute(
        "CREATE TABLE timeline_events (match_id, event_type, timestamp_ms,"
        " killer_id, victim_id, team_id, building_type)"
    )
    conn.commit()
    return conn


def _count_select_star(conn: sqlite3.Connection) -> list[str]:
    seen: list[str] = []
    conn.set_trace_callback(seen.append)
    return seen


def _two_query_row(conn: sqlite3.Connection, mid: str, pid: int) -> dict:
    """The pre-fix shape, kept here as the reference the helper must match."""
    sql = "SELECT * FROM participants WHERE match_id=? AND participant_id=?"
    return dict(zip(
        [d[0] for d in conn.execute(sql, (mid, pid)).description],
        conn.execute(sql, (mid, pid)).fetchone(),
    ))


class _FakeRecorder:
    def __init__(self) -> None:
        self.rows: list[dict] = []

    def record(self, **kwargs) -> None:
        self.rows.append(kwargs)

    def buffered(self) -> int:
        return len(self.rows)


class TestTrackedRowHelper:
    def test_one_select_and_same_dict_as_the_two_query_form(self):
        conn = _fixture()
        try:
            want = _two_query_row(conn, _MID, 3)
            seen = _count_select_star(conn)
            got = RF._tracked_row(conn, _MID, 3)
            conn.set_trace_callback(None)
            assert got == want
            assert got["kills"] == 5 and got["champion_name"] == "Ahri"
            assert sum(_SELECT_STAR in s for s in seen) == 1, seen
        finally:
            conn.close()

    def test_missing_row_returns_none(self):
        conn = _fixture()
        try:
            assert RF._tracked_row(conn, _MID, 99) is None
            assert RF._tracked_row(conn, "TEST_0000000404", 3) is None
        finally:
            conn.close()


class TestRetrofillMatchReadsTheRowOnce:
    def _match(self) -> dict:
        return {"match_id": _MID, "tracked_champion_name": "Ahri",
                "tracked_team_id": 100, "game_duration_s": 1800,
                "queue_id": 420}

    def test_retrofill_match_runs_the_participant_select_once(self, monkeypatch):
        fake = _FakeRecorder()
        monkeypatch.setattr(RF, "recorder", fake)
        conn = _fixture()
        try:
            seen = _count_select_star(conn)
            n = RF.retrofill_match(conn, self._match())
            conn.set_trace_callback(None)
        finally:
            conn.close()
        assert sum(_SELECT_STAR in s for s in seen) == 1, seen
        assert n == len(fake.rows) > 0
        by_key = {r["key"]: r["value"] for r in fake.rows}
        # Values come from the tracked row, so the dict was built right.
        assert by_key["kda_string"] == "5/2/7"
        assert by_key["gold_earned_total"] == "12000"
        assert by_key["item_slot_0"] == "3089"
        assert by_key["cs_at_10"] == "80 CS"
        # Team totals still sum both team rows (5 + 3 kills).
        assert by_key["kill_participation_pct"].endswith("12/8 team")

    def test_an_unmapped_match_records_nothing(self, monkeypatch):
        fake = _FakeRecorder()
        monkeypatch.setattr(RF, "recorder", fake)
        conn = _fixture()
        try:
            match = dict(self._match(), tracked_champion_name="Zed")
            assert RF.retrofill_match(conn, match) == 0
        finally:
            conn.close()
        assert fake.rows == []

    def test_a_vanished_tracked_row_skips_the_match(self, monkeypatch):
        """The pid resolved but the row read found nothing (a row deleted
        between the two reads): skip the match, as for an unmapped pid,
        instead of zipping None."""
        fake = _FakeRecorder()
        monkeypatch.setattr(RF, "recorder", fake)
        monkeypatch.setattr(RF, "_tracked_row", lambda *_a: None)
        conn = _fixture()
        try:
            assert RF.retrofill_match(conn, self._match()) == 0
        finally:
            conn.close()
        assert fake.rows == []


class TestRecordDocstringStatesTheProvenanceDecision:
    def test_docstring_no_longer_says_math_means_inferred(self):
        doc = mm.Recorder.record.__doc__ or ""
        assert "deriving values with math" not in doc

    @pytest.mark.parametrize("phrase", [
        "exact arithmetic", "source_truth", "inferred_tight", "inferred_wide",
    ])
    def test_docstring_names_the_decision(self, phrase):
        doc = " ".join((mm.Recorder.record.__doc__ or "").split())
        assert phrase in doc
