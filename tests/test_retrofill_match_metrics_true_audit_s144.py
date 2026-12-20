"""True-audit pass on scripts/retrofill_match_metrics.py (S144-T-2886..2892).

S144-T-2886  first_tower_self_team was inverted: Riot's BUILDING_KILL teamId
             is the team that LOST the structure (dashboard/
             builders_lcu_enrich.py, core/post_game_score.py), and the
             retrofill compared it as the taker.
S144-T-2887  every queue but 420 / 440 was labelled "sr" (ARAM, Arena, ...);
             the label now comes from core.queue_modes.
S144-T-2888  a match that failed part-way left its first rows in the shared
             recorder buffer; the next match's flush wrote them, so the failed
             match read as processed and was never retried. Rows are now
             staged per match and reach the recorder only when the match
             completed. The return value is this match's row count, not the
             whole buffer.
S144-T-2889  a NULL source column raised TypeError (killing the match) or was
             written as an invented 0; an unknown duration invented 0% dead /
             100% alive. Each metric is now skipped when its columns are NULL.
S144-T-2890  --limit 0 (or a negative limit) processed EVERY match.
S144-T-2891  a missing source DB was a traceback; the source URI is now built
             with Path.as_uri (a '#' or '%' in the path no longer cuts or
             decodes it) and a failed final flush is one line and exit 1.
S144-T-2892  --repair re-derives first_tower_self_team and the mis-labelled
             mode of rows an earlier run already wrote (idempotent).

Every fixture is a tmp_path / in-memory sqlite DB with synthetic ids; nothing
reads or writes the runtime data/ DBs.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

import core.match_metrics as mm
import scripts.retrofill_match_metrics as RF
from tests._tracked_db import tracked_db

_MID = "TEST_0000000101"

_P = {
    "match_id": _MID, "participant_id": 3, "team_id": 100,
    "champion_name": "Ahri", "kills": 5, "deaths": 2, "assists": 7,
    "total_damage_dealt_to_champs": 21000, "total_damage_taken": 18000,
    "damage_self_mitigated": 9000, "time_ccing_others": 12,
    "total_time_cc_dealt": 40, "total_heals_on_teammates": 0,
    "total_damage_shielded_on_teammates": 0, "time_spent_dead": 60,
    "vision_score": 25, "wards_placed": 10, "wards_killed": 3,
    "detector_wards_placed": 2, "vision_wards_bought": 2,
    "turret_kills": 1, "turret_takedowns": 3, "dragon_kills": 0,
    "baron_kills": 0, "first_blood_kill": 1, "first_tower_kill": 0,
    "total_minions_killed": 180, "neutral_minions_killed": 8,
    "gold_earned": 12000, "longest_time_alive": 600,
    "item0": 3089, "item1": 0, "item2": 0, "item3": 0, "item4": 0,
    "item5": 0, "item6": 3340, "rune_keystone_id": 8112,
    "rune_primary_style": 8100,
}


def _build(conn: sqlite3.Connection, *, tower_team: int | None = 200,
           queue_id: int = 420, mid: str = _MID, **overrides) -> None:
    cols = list(_P)
    conn.execute(f"CREATE TABLE IF NOT EXISTS participants ({', '.join(cols)})")
    marks = ", ".join("?" for _ in cols)
    tracked = dict(_P, match_id=mid, **overrides)
    mate = dict(_P, match_id=mid, participant_id=4, champion_name="Lux",
                kills=3)
    conn.executemany(
        f"INSERT INTO participants ({', '.join(cols)}) VALUES ({marks})",
        [list(tracked.values()), list(mate.values())])
    conn.execute(
        "CREATE TABLE IF NOT EXISTS timeline_frames (match_id, participant_id,"
        " timestamp_ms, current_gold, total_gold, xp, level, minions_killed,"
        " jungle_minions, total_dmg_done, total_dmg_taken, pos_x, pos_y,"
        " time_enemy_cc)")
    conn.execute("INSERT INTO timeline_frames VALUES (?, 3, 600000, 300, 4000,"
                 " 5000, 9, 80, 0, 6000, 5000, 1, 1, 3)", (mid,))
    conn.execute(
        "CREATE TABLE IF NOT EXISTS timeline_events (match_id, event_type,"
        " timestamp_ms, killer_id, victim_id, team_id, building_type)")
    if tower_team is not None:
        conn.execute("INSERT INTO timeline_events VALUES (?, 'BUILDING_KILL',"
                     " 700000, 3, NULL, ?, 'TOWER_BUILDING')", (mid, tower_team))
    conn.execute(
        "CREATE TABLE IF NOT EXISTS matches (match_id, tracked_champion_name,"
        " tracked_team_id, game_duration_s, queue_id, has_stats, has_timeline,"
        " game_end_ts)")
    conn.execute("INSERT INTO matches VALUES (?, 'Ahri', 100, 1800, ?, 1, 1, 1)",
                 (mid, queue_id))
    conn.commit()


def _match(**kw) -> dict:
    m = {"match_id": _MID, "tracked_champion_name": "Ahri",
         "tracked_team_id": 100, "game_duration_s": 1800, "queue_id": 420}
    m.update(kw)
    return m


class _FakeRecorder:
    def __init__(self) -> None:
        self.rows: list[dict] = []

    def record(self, **kwargs) -> None:
        self.rows.append(kwargs)

    def buffered(self) -> int:
        return len(self.rows)


@pytest.fixture
def fake(monkeypatch):
    f = _FakeRecorder()
    monkeypatch.setattr(RF, "recorder", f)
    return f


def _run(fake, conn=None, match=None, **build_kw) -> dict:
    own = conn is None
    if own:
        conn = tracked_db()
        _build(conn, **build_kw)
    try:
        RF.retrofill_match(conn, match or _match())
    finally:
        if own:
            conn.close()
    return {r["key"]: r for r in fake.rows}


# --- S144-T-2886 first tower team ------------------------------------------

class TestFirstTowerTeam:
    def test_enemy_tower_lost_means_our_team_took_it(self, fake):
        # The event's team_id 200 is the team that LOST the tower.
        rows = _run(fake, tower_team=200)
        assert rows["first_tower_self_team"]["value"] == "1"

    def test_our_tower_lost_means_the_enemy_took_it(self, fake):
        rows = _run(fake, tower_team=100)
        assert rows["first_tower_self_team"]["value"] == "0"

    def test_unknown_team_stamp_records_no_flag(self, fake):
        rows = _run(fake, tower_team=0)
        assert "first_tower_self_team" not in rows
        # The time is still a real event read.
        assert rows["first_tower_time_s"]["value"] == "700"


# --- S144-T-2887 mode label ------------------------------------------------

class TestModeLabel:
    @pytest.mark.parametrize(("queue", "want"), [
        (420, "sr_ranked"), (440, "sr_flex"), (400, "sr"),
        (450, "aram"), (1700, "arena"), (0, None), (987654, None),
    ])
    def test_mode_follows_the_queue_map(self, fake, queue, want):
        _run(fake, match=_match(queue_id=queue), queue_id=queue)
        assert fake.rows
        assert {r["mode"] for r in fake.rows} == {want}


# --- S144-T-2888 partial rows on a mid-match failure -----------------------

class TestNoPartialRows:
    def test_failure_part_way_leaves_nothing_buffered(self, fake, monkeypatch):
        def boom(*_a, **_k):
            raise sqlite3.OperationalError("database is locked")
        monkeypatch.setattr(RF, "_nearest_frame", boom)
        conn = tracked_db()
        _build(conn)
        try:
            with pytest.raises(sqlite3.OperationalError):
                RF.retrofill_match(conn, _match())
        finally:
            conn.close()
        assert fake.rows == []

    def test_returns_this_matchs_rows_not_the_whole_buffer(self, fake):
        fake.rows.extend([{"key": "left_over"}] * 5)
        conn = tracked_db()
        _build(conn)
        try:
            n = RF.retrofill_match(conn, _match())
        finally:
            conn.close()
        assert n == len(fake.rows) - 5 > 0

    def test_failed_match_is_not_marked_processed(self, tmp_path, monkeypatch,
                                                  capsys):
        src, dst = _dbs(tmp_path, monkeypatch)
        real = RF._nearest_frame
        calls = {"n": 0}

        def flaky(*a, **k):
            calls["n"] += 1
            if calls["n"] == 1:
                raise sqlite3.OperationalError("database is locked")
            return real(*a, **k)
        monkeypatch.setattr(RF, "_nearest_frame", flaky)
        assert _main(monkeypatch, []) == 0
        assert _keys(dst) == set()  # nothing half-written
        monkeypatch.setattr(RF, "_nearest_frame", real)
        assert _main(monkeypatch, []) == 0
        assert "kda_string" in _keys(dst)
        capsys.readouterr()


# --- S144-T-2889 NULL columns ----------------------------------------------

class TestNullColumns:
    def test_null_damage_taken_skips_that_metric_only(self, fake):
        rows = _run(fake, total_damage_taken=None)
        assert "damage_taken_summary" not in rows
        assert rows["kda_string"]["value"] == "5/2/7"

    def test_null_deaths_skips_kda_without_raising(self, fake):
        rows = _run(fake, deaths=None)
        assert "kda_string" not in rows and "kda_ratio" not in rows
        assert "vision_summary" in rows

    def test_null_heal_and_shield_does_not_raise(self, fake):
        rows = _run(fake, total_heals_on_teammates=None,
                    total_damage_shielded_on_teammates=None)
        assert "heal_shield_summary" not in rows

    def test_null_heal_with_a_shield_skips_rather_than_raising(self, fake):
        rows = _run(fake, total_heals_on_teammates=None,
                    total_damage_shielded_on_teammates=4000)
        assert "heal_shield_summary" not in rows

    @pytest.mark.parametrize(("col", "key"), [
        ("first_blood_kill", "first_blood_flag"),
        ("first_tower_kill", "first_tower_flag"),
        ("gold_earned", "gold_earned_total"),
        ("longest_time_alive", "longest_alive_s"),
        ("time_spent_dead", "time_dead_summary"),
    ])
    def test_null_is_not_written_as_an_invented_zero(self, fake, col, key):
        rows = _run(fake, **{col: None})
        assert key not in rows

    def test_unknown_duration_writes_no_percentage(self, fake):
        rows = _run(fake, match=_match(game_duration_s=None))
        got = {k: r["value"] for k, r in rows.items()}
        assert "time_alive_pct" not in got
        assert got["time_dead_summary"] == "60s"

    def test_known_values_unchanged(self, fake):
        rows = _run(fake)
        got = {k: r["value"] for k, r in rows.items()}
        assert got["kda_ratio"] == "6.00"
        assert got["time_dead_summary"] == "60s \xb7 3% of game"
        assert got["time_alive_pct"] == "97%"
        assert got["first_blood_flag"] == "1"
        assert got["gold_earned_total"] == "12000"
        assert got["kill_participation_pct"].endswith("12/8 team")


# --- main(): S144-T-2888 / 2890 / 2891 / 2892 ------------------------------

def _dbs(tmp_path: Path, monkeypatch, **build_kw) -> tuple[Path, Path]:
    src = tmp_path / "src dir #1" / "rewind_history.db"
    src.parent.mkdir()
    conn = sqlite3.connect(src)
    _build(conn, **build_kw)
    conn.close()
    dst = tmp_path / "match_metrics.db"
    monkeypatch.setattr(RF, "REWIND_DB", src)
    monkeypatch.setattr(RF, "METRICS_DB", dst)
    monkeypatch.setattr(mm, "DB_PATH", dst)
    monkeypatch.setattr(RF, "recorder", mm.Recorder())
    return src, dst


def _main(monkeypatch, argv: list[str]) -> int:
    monkeypatch.setattr("sys.argv", ["retrofill_match_metrics.py", *argv])
    try:
        RF.main()
    except SystemExit as exc:
        return int(exc.code or 0)
    return 0


def _keys(dst: Path) -> set[str]:
    conn = sqlite3.connect(dst)
    try:
        return {r[0] for r in conn.execute("SELECT metric_key FROM match_metrics")}
    finally:
        conn.close()


class TestMain:
    def test_happy_path_through_a_hash_in_the_path(self, tmp_path, monkeypatch,
                                                   capsys):
        _src, dst = _dbs(tmp_path, monkeypatch)
        assert _main(monkeypatch, []) == 0
        assert {"kda_string", "first_tower_self_team"} <= _keys(dst)
        assert "processed: 1" in capsys.readouterr().out

    @pytest.mark.parametrize("bad", ["0", "-3", "x"])
    def test_non_positive_limit_is_refused(self, tmp_path, monkeypatch, bad,
                                           capsys):
        _src, dst = _dbs(tmp_path, monkeypatch)
        assert _main(monkeypatch, ["--limit", bad]) == 2
        assert not dst.exists() or _keys(dst) == set()
        capsys.readouterr()

    def test_missing_source_is_a_clean_exit(self, tmp_path, monkeypatch, capsys):
        _src, _dst = _dbs(tmp_path, monkeypatch)
        monkeypatch.setattr(RF, "REWIND_DB", tmp_path / "absent.db")
        assert _main(monkeypatch, []) == 2
        out = capsys.readouterr()
        assert "Traceback" not in out.err
        assert "source" in (out.out + out.err).lower()
        assert not (tmp_path / "absent.db").exists()

    def test_failed_final_flush_is_one_line_exit_1(self, tmp_path, monkeypatch,
                                                   capsys):
        _dbs(tmp_path, monkeypatch)

        class _Rec(mm.Recorder):
            def flush(self) -> int:
                raise sqlite3.OperationalError("database is locked")
        monkeypatch.setattr(RF, "recorder", _Rec())
        assert _main(monkeypatch, []) == 1
        out = capsys.readouterr()
        assert "Traceback" not in out.err
        assert "database is locked" in out.out + out.err


class TestRepair:
    def _seed(self, dst: Path, rows: list[tuple]) -> None:
        mm.init_db()
        conn = sqlite3.connect(dst)
        conn.executemany(
            "INSERT INTO match_metrics (match_id, champion, mode, metric_key,"
            " metric_value, metric_type, recorded_at_wall_time, milestone_tag)"
            " VALUES (?, 'Ahri', ?, ?, ?, 'numeric', 'w', ?)", rows)
        conn.commit()
        conn.close()

    def _rows(self, dst: Path) -> set[tuple]:
        conn = sqlite3.connect(dst)
        try:
            return set(conn.execute(
                "SELECT match_id, mode, metric_key, metric_value FROM match_metrics"))
        finally:
            conn.close()

    def test_repair_flips_inverted_flag_and_relabels_mode(self, tmp_path,
                                                          monkeypatch, capsys):
        _src, dst = _dbs(tmp_path, monkeypatch, tower_team=200, queue_id=450)
        # What the pre-fix retrofill wrote: inverted flag, "sr" for ARAM.
        self._seed(dst, [
            (_MID, "sr", "first_tower_self_team", "0", "first_tower"),
            (_MID, "sr", "kda_string", "5/2/7", "game_end"),
            ("TEST_0000000999", "sr", "kda_string", "1/1/1", "game_end"),
        ])
        assert _main(monkeypatch, ["--repair"]) == 0
        want = {
            (_MID, "aram", "first_tower_self_team", "1"),
            (_MID, "aram", "kda_string", "5/2/7"),
            # A match absent from the source is left as it was.
            ("TEST_0000000999", "sr", "kda_string", "1/1/1"),
        }
        assert self._rows(dst) == want
        # Idempotent: a second run changes nothing.
        assert _main(monkeypatch, ["--repair"]) == 0
        assert self._rows(dst) == want
        out = capsys.readouterr().out
        assert "first_tower_self_team fixed: 0" in out
        assert "mode relabelled: 0" in out

    def test_repair_never_relabels_an_sr_queue(self, tmp_path, monkeypatch,
                                               capsys):
        _src, dst = _dbs(tmp_path, monkeypatch, queue_id=420)
        self._seed(dst, [(_MID, "sr", "kda_string", "5/2/7", "game_end")])
        assert _main(monkeypatch, ["--repair"]) == 0
        assert self._rows(dst) == {(_MID, "sr", "kda_string", "5/2/7")}
        capsys.readouterr()
