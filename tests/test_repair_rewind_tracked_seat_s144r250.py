"""S144-R-250: stored games without the operator's team are repaired, and a new
scrape does not store the defect again.

The defect: ``scripts/rewind_scraper.py`` found the operator by Riot ID only.
For games where Riot sent no Riot ID it stored ``tracked_team_id`` 0 and an
empty ``tracked_champion_name``, so every reader that joins the operator on
(champion id, team id) left the game out. The champion id, kills, deaths and
assists come from the history list and are stored; they find the player.

Every id here is synthetic (RM-906); every store lives under ``tmp_path``.
"""

from __future__ import annotations

import hashlib
import importlib
import json
import sqlite3
import sys
from typing import TYPE_CHECKING

from core import perf_curve, player_gpi
from scripts import rewind_scraper

if TYPE_CHECKING:
    from pathlib import Path

GAME_LEN_S = 1800


def _rep():
    return importlib.import_module("scripts.repair_rewind_tracked_seat")


def _player(pid, team, cid, name, k, d, a, riot_name=""):
    return {
        "participantId": pid, "teamId": team, "championId": cid,
        "championName": name, "kills": k, "deaths": d, "assists": a,
        "riotIdGameName": riot_name, "puuid": f"synthetic-puuid-{pid}",
        "win": team == 100, "goldEarned": 9000, "totalMinionsKilled": 150,
        "visionScore": 20,
    }


def _ten(mirror=False, op_team=200, op_line=(7, 2, 9), riot=False):
    """Ten players; the operator (champion 114) sits on ``op_team``. With
    ``mirror`` the other team also has champion 114, on another line."""
    out = []
    for i in range(10):
        pid = i + 1
        team = 100 if i < 5 else 200
        out.append(_player(pid, team, 1 + i, f"Champ{1 + i}", 1, 1, 1))
    op_idx = 7 if op_team == 200 else 2
    k, d, a = op_line
    out[op_idx] = _player(op_idx + 1, op_team, 114, "Fiora", k, d, a,
                          "SamplePlayer" if riot else "")
    if mirror:
        other = 2 if op_team == 200 else 7
        out[other] = _player(other + 1, 300 - op_team, 114, "Fiora", 3, 5, 4)
    return out


def _db(tmp_path: Path) -> Path:
    path = tmp_path / "rewind_history.db"
    conn = sqlite3.connect(str(path))
    conn.executescript(rewind_scraper.SCHEMA)
    conn.commit()
    conn.close()
    return path


def _add_game(path: Path, mid: str, players: list[dict], *, team=0, name="",
              queue=420, line=(7, 2, 9), cid=114, map_id=11, frames=True):
    conn = sqlite3.connect(str(path))
    k, d, a = line
    conn.execute(
        "INSERT INTO matches (match_id, platform, queue_id, map_id, "
        "game_duration_s, game_creation_ts, tracked_champion_id, "
        "tracked_champion_name, tracked_team_id, tracked_win, tracked_kills, "
        "tracked_deaths, tracked_assists, tracked_side, has_stats, "
        "has_timeline) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,1,?)",
        (mid, "NA1", queue, map_id, GAME_LEN_S, 1_690_000_000_000, cid, name,
         team, 0, k, d, a, "2", int(frames)))
    rewind_scraper.insert_rows(
        conn, "participants",
        [rewind_scraper.parse_participant(p, mid) for p in players])
    if frames:
        conn.executemany(
            "INSERT INTO timeline_frames (match_id, timestamp_ms, "
            "participant_id, total_gold, minions_killed, jungle_minions) "
            "VALUES (?,?,?,?,?,?)",
            [(mid, minute * 60_000, p["participantId"], 500 * minute,
              8 * minute, 0) for p in players for minute in range(0, 4)])
    conn.commit()
    conn.close()


def _seat(path: Path, mid: str):
    conn = sqlite3.connect(str(path))
    try:
        return conn.execute(
            "SELECT tracked_team_id, tracked_champion_name FROM matches "
            "WHERE match_id = ?", (mid,)).fetchone()
    finally:
        conn.close()


def _rows(path: Path):
    conn = sqlite3.connect(str(path))
    try:
        return conn.execute("SELECT * FROM matches ORDER BY match_id").fetchall()
    finally:
        conn.close()


def _plan(path: Path):
    conn = sqlite3.connect(str(path))
    try:
        return _rep().plan_repair(conn)
    finally:
        conn.close()


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _apply(path: Path, tmp_path: Path, capsys=None) -> tuple[int, str]:
    rc = _rep().main(["--db", str(path), "--apply",
                      "--backup-dir", str(tmp_path / "backups")])
    out = capsys.readouterr().out if capsys else ""
    return rc, out


# (1) -------------------------------------------------------------------------
def test_team_zero_game_gets_the_operators_team_and_name(tmp_path):
    path = _db(tmp_path)
    _add_game(path, "NA1_9001", _ten(op_team=200))
    _add_game(path, "NA1_9002", _ten(op_team=100, op_line=(2, 6, 11)),
              line=(2, 6, 11))
    rc, _ = _apply(path, tmp_path)
    assert rc == 0
    assert _seat(path, "NA1_9001") == (200, "Fiora")
    assert _seat(path, "NA1_9002") == (100, "Fiora")


def test_both_teams_have_the_champion_and_the_stat_line_picks_one(tmp_path):
    path = _db(tmp_path)
    _add_game(path, "NA1_9003", _ten(mirror=True, op_team=200))
    _add_game(path, "NA1_9004", _ten(mirror=True, op_team=100))
    rc, _ = _apply(path, tmp_path)
    assert rc == 0
    assert _seat(path, "NA1_9003") == (200, "Fiora")
    assert _seat(path, "NA1_9004") == (100, "Fiora")


# (2) -------------------------------------------------------------------------
def test_two_fits_or_none_stay_unchanged_and_are_counted(tmp_path, capsys):
    path = _db(tmp_path)
    two = _ten(mirror=True)
    two[2] = _player(3, 100, 114, "Fiora", 7, 2, 9)   # same line on team 100
    _add_game(path, "NA1_9005", two)
    _add_game(path, "NA1_9006", _ten(), line=(0, 0, 0))  # nobody fits
    _add_game(path, "NA1_9007", [])                      # no player rows
    plan = _plan(path)
    assert plan.fixes == []
    assert plan.ambiguous == ["NA1_9005"]
    assert plan.no_fit == ["NA1_9006", "NA1_9007"]
    before = _rows(path)
    rc, out = _apply(path, tmp_path, capsys)
    assert rc == 0
    assert _rows(path) == before
    assert "ambiguous 1" in out and "no fit 2" in out


# (3) -------------------------------------------------------------------------
def test_queue_830_bot_game_is_left_alone(tmp_path, capsys):
    path = _db(tmp_path)
    _add_game(path, "NA1_9008", _ten(), queue=830)
    before = _rows(path)
    rc, out = _apply(path, tmp_path, capsys)
    assert rc == 0
    assert _rows(path) == before
    assert "bot games left alone 1" in out


# (4) -------------------------------------------------------------------------
def test_a_game_that_has_a_team_is_unchanged(tmp_path):
    path = _db(tmp_path)
    # Stored as team 100 although the line fits the team-200 player: the
    # repair only fills missing seats, it never second-guesses a stored one.
    _add_game(path, "NA1_9009", _ten(op_team=200), team=100, name="Fiora")
    _add_game(path, "NA1_9010", _ten(op_team=200), team=200, name="")
    before = _rows(path)
    plan = _plan(path)
    assert plan.fixes == []
    rc, _ = _apply(path, tmp_path)
    assert rc == 0
    assert _rows(path) == before


# (5) -------------------------------------------------------------------------
def test_dry_run_leaves_the_file_bytes_unchanged(tmp_path, capsys):
    path = _db(tmp_path)
    _add_game(path, "NA1_9011", _ten())
    digest = _sha(path)
    rc = _rep().main(["--db", str(path), "--backup-dir",
                      str(tmp_path / "backups")])
    out = capsys.readouterr().out
    assert rc == 0
    assert _sha(path) == digest
    assert _seat(path, "NA1_9011") == (0, "")
    assert "NA1_9011 -> team 200 Fiora" in out
    assert "dry run" in out
    assert not (tmp_path / "backups").exists()


# (6) -------------------------------------------------------------------------
def test_a_second_apply_changes_nothing(tmp_path, capsys):
    path = _db(tmp_path)
    _add_game(path, "NA1_9012", _ten())
    rc, out = _apply(path, tmp_path, capsys)
    assert rc == 0 and "fixed 1" in out
    backups = sorted((tmp_path / "backups").iterdir())
    assert len(backups) == 1
    digest = _sha(path)
    rc, out = _apply(path, tmp_path, capsys)
    assert rc == 0
    assert "fixed 0" in out
    assert _sha(path) == digest
    assert sorted((tmp_path / "backups").iterdir()) == backups


def test_apply_backs_up_the_store_before_writing(tmp_path):
    path = _db(tmp_path)
    _add_game(path, "NA1_9013", _ten())
    before = _rows(path)
    rc, _ = _apply(path, tmp_path)
    assert rc == 0
    (bak_dir,) = (tmp_path / "backups").iterdir()
    assert _rows(bak_dir / "rewind_history.db") == before
    manifest = json.loads((bak_dir / "manifest.json").read_text("utf-8"))
    assert manifest["fixes"] == 1


# (7) -------------------------------------------------------------------------
def test_an_error_in_the_middle_leaves_every_row_as_it_was(tmp_path, monkeypatch):
    rep = _rep()
    path = _db(tmp_path)
    _add_game(path, "NA1_9014", _ten())
    _add_game(path, "NA1_9015", _ten(op_team=100))
    before = _rows(path)
    real = rep._write_seat
    calls = []

    def boom(conn, fix):
        calls.append(fix.match_id)
        if len(calls) == 2:
            raise sqlite3.OperationalError("injected")
        return real(conn, fix)

    monkeypatch.setattr(rep, "_write_seat", boom)
    rc = rep.main(["--db", str(path), "--apply",
                   "--backup-dir", str(tmp_path / "backups")])
    assert rc != 0
    assert len(calls) == 2
    assert _rows(path) == before


def test_a_write_that_reads_back_wrong_is_rolled_back(tmp_path, monkeypatch):
    rep = _rep()
    path = _db(tmp_path)
    _add_game(path, "NA1_9018", _ten())
    before = _rows(path)

    def wrong(conn, fix):
        conn.execute("UPDATE matches SET tracked_team_id = 100, "
                     "tracked_champion_name = 'Fiora' WHERE match_id = ?",
                     (fix.match_id,))

    monkeypatch.setattr(rep, "_write_seat", wrong)
    rc = rep.main(["--db", str(path), "--apply",
                   "--backup-dir", str(tmp_path / "backups")])
    assert rc != 0
    assert _rows(path) == before


# (8) -------------------------------------------------------------------------
def test_scraper_stores_team_and_name_for_a_payload_without_riot_ids(
        tmp_path, monkeypatch):
    players = _ten(mirror=True, op_team=200)
    stats = {"info": {"participants": players, "teams": [], "queueId": 420,
                      "mapId": 11, "gameDuration": GAME_LEN_S}}
    history = [{"mid": 9016, "cid": 114, "K": 7, "D": 2, "A": 9,
                "win": False, "side": "2", "qid": 420}]

    def fake_fetch(url, _retries=0):
        if url.endswith("/history"):
            return history
        if url.endswith("/stats"):
            return stats
        return None

    db = tmp_path / "data" / "rewind_history.db"
    monkeypatch.setattr(rewind_scraper, "DB_PATH", db)
    monkeypatch.setattr(rewind_scraper, "CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(rewind_scraper, "fetch_json", fake_fetch)
    monkeypatch.setattr(rewind_scraper, "REQUEST_DELAY", 0)
    monkeypatch.setattr(sys, "argv", ["rewind_scraper", "--no-timeline"])
    rewind_scraper.main()
    assert _seat(db, "NA1_9016") == (200, "Fiora")


def test_scraper_lookup_prefers_the_riot_id_and_refuses_two_fits():
    by_name = _ten(riot=True)
    entry = {"cid": 114, "K": 0, "D": 0, "A": 0}   # line fits nobody
    assert rewind_scraper.find_tracked_player(by_name, entry)["teamId"] == 200
    two = _ten(mirror=True)
    two[2] = _player(3, 100, 114, "Fiora", 7, 2, 9)
    assert rewind_scraper.find_tracked_player(
        two, {"cid": 114, "K": 7, "D": 2, "A": 9}) is None


# (9) -------------------------------------------------------------------------
def test_after_the_repair_the_readers_count_the_game(tmp_path):
    path = _db(tmp_path)
    _add_game(path, "NA1_9017", _ten(op_team=200))

    def counts():
        conn = sqlite3.connect(str(path))
        try:
            gpi = player_gpi.compute_gpi(mode="sr", conn=conn)["n_games"]
            curve = perf_curve.compute_perf_curve(mode="sr", conn=conn)
        finally:
            conn.close()
        return gpi, curve["n_games"]

    assert counts() == (0, 0)
    rc, _ = _apply(path, tmp_path)
    assert rc == 0
    assert counts() == (1, 1)
