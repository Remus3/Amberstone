"""Lane 8 true-audit of agents/agent4_coach_mentor/analyzer.py (S144-T-1116..1121).

The analyzer rebuilds ``adaptation_buckets`` and ``matchup_modifiers`` in
every mode DB from the ``matches`` / ``match_events`` rows. Each test below
pins one finding of the audit; every one was red on the pre-audit file.

- S144-T-1116: results follow the RM-610 rule (core.resolved_wr.classify):
  a remake (under 300 s) and an unknown result (NULL, 2, -1, "x") are not a
  game, a win or a loss anywhere - buckets, recency, matchups, item rows,
  first-legendary rows; a remake's KDA is not a sample.
- S144-T-1117: one game is one matchup sample however often the opponent is
  listed; an enemy list that is not a JSON list (a string was walked one
  character at a time) or is too deep to parse is no opponents.
- S144-T-1118: the DDragon item cache is the newest NUMERIC version (string
  order read 17.9.1 as newer than 17.10.1 and took any non-version dir
  first); a malformed item.json is skipped instead of raising.
- S144-T-1119: junk KDA / duration values are skipped, a non-text
  started_at is outside the recency window, an offset started_at is windowed
  by its UTC instant.
- S144-T-1120: a bucket or matchup row the recompute no longer produces is
  removed in the same transaction (a remake-only champion kept its old row).
- S144-T-1121: the mode DB is opened read-write without create, so a DB that
  vanishes after the existence check is never re-created empty.
"""
from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

import agents.agent4_coach_mentor.analyzer as an
from agents.agent2_backend.db_schema import SCHEMA_STATEMENTS

NOW = datetime.now(timezone.utc)
NOW_ISO = NOW.isoformat()
ENEMIES = ["Darius", "Jinx", "Garen", "Rakan", "Lux"]


@pytest.fixture
def db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    db_dir = tmp_path / "db"
    db_dir.mkdir()
    monkeypatch.setattr(an, "DB_DIR", db_dir)
    # No DDragon cache: item filtering falls back to the id range (>= 3000).
    monkeypatch.setattr(an, "_PROJECT_ROOT", tmp_path / "no_root")
    path = db_dir / "aram.db"
    with closing(sqlite3.connect(path)) as conn:
        for stmt in SCHEMA_STATEMENTS:
            conn.execute(stmt)
        conn.commit()
    return path


def _match(
    path: Path,
    champ: str,
    win,
    *,
    duration=1200,
    enemies=None,
    started=NOW_ISO,
    kda=(None, None, None),
    raw_enemies=None,
) -> int:
    enemy_json = raw_enemies if raw_enemies is not None else json.dumps(
        ENEMIES if enemies is None else enemies)
    with closing(sqlite3.connect(path)) as conn:
        cur = conn.execute(
            "INSERT INTO matches (started_at, ended_at, champion, ally_champions,"
            " enemy_champions, duration_sec, win, final_rating_json, source,"
            " kills, deaths, assists) VALUES (?, ?, ?, '[]', ?, ?, ?, NULL,"
            " 'test', ?, ?, ?)",
            (started, NOW_ISO, champ, enemy_json, duration, win, *kda),
        )
        conn.commit()
        return int(cur.lastrowid)


def _buy(path: Path, match_id: int, item_id: int, ts: float = 600.0) -> None:
    with closing(sqlite3.connect(path)) as conn:
        conn.execute(
            "INSERT INTO match_events (match_id, ts_game_sec, event_type,"
            " state_json) VALUES (?, ?, 'ITEM_PURCHASED', ?)",
            (match_id, ts, json.dumps({"item_id": item_id})),
        )
        conn.commit()


def _bucket(path: Path, champ: str):
    with closing(sqlite3.connect(path)) as conn:
        conn.row_factory = sqlite3.Row
        return conn.execute(
            "SELECT * FROM adaptation_buckets WHERE champion = ?", (champ,),
        ).fetchone()


def _matchup(path: Path, champ: str, opp: str):
    with closing(sqlite3.connect(path)) as conn:
        conn.row_factory = sqlite3.Row
        return conn.execute(
            "SELECT * FROM matchup_modifiers WHERE champion = ? AND"
            " opponent_signature = ?", (champ, opp),
        ).fetchone()


def _agg(path: Path, champ: str) -> dict:
    return json.loads(_bucket(path, champ)["aggregates_json"])


# ---- S144-T-1116: remakes and unknown results are not games -------------

def test_remake_is_not_a_game(db: Path) -> None:
    _match(db, "Ahri", 1)
    _match(db, "Ahri", 0)
    _match(db, "Ahri", 1, duration=200)     # remake (< 300 s)
    an.Analyzer("aram").analyze()
    row = _bucket(db, "Ahri")
    assert (row["games_played"], row["wins"], row["losses"]) == (2, 1, 1)
    assert row["avg_rating"] == 0.5
    agg = _agg(db, "Ahri")
    assert agg["recent_sample_size"] == 2
    assert agg["recency_30d"]["games"] == 2


@pytest.mark.parametrize("junk", [2, -1, "x", 0.5])
def test_unknown_result_is_not_a_loss(db: Path, junk) -> None:
    _match(db, "Ahri", 1)
    _match(db, "Ahri", junk)
    summary = an.Analyzer("aram").analyze()
    row = _bucket(db, "Ahri")
    assert (row["games_played"], row["wins"], row["losses"]) == (1, 1, 0)
    assert _agg(db, "Ahri")["recent_win_rate"] == 1.0
    assert _matchup(db, "Ahri", "Darius")["sample_count"] == 1
    assert summary["matches_scanned"] == 2


def test_remake_never_builds_a_matchup(db: Path) -> None:
    for _ in range(5):
        _match(db, "Ahri", 1, duration=120, enemies=["Darius"])
    _match(db, "Ahri", 1, enemies=["Zed"])
    an.Analyzer("aram").analyze()
    assert _matchup(db, "Ahri", "Darius") is None
    assert _matchup(db, "Ahri", "Zed")["sample_count"] == 1


def _seed_items(db: Path) -> None:
    # Jinx: 5 real wins with item 9001, 5 real losses without it.
    for _ in range(5):
        mid = _match(db, "Jinx", 1)
        _buy(db, mid, 9001, ts=700.0)
    for _ in range(5):
        _match(db, "Jinx", 0)
    # 5 remake "wins" where 9002 is the first (and only) legendary.
    for _ in range(5):
        mid = _match(db, "Jinx", 1, duration=180)
        _buy(db, mid, 9002, ts=60.0)


def test_remake_purchases_never_reach_top_items(db: Path) -> None:
    _seed_items(db)
    an.Analyzer("aram").analyze()
    agg = _agg(db, "Jinx")
    ids = [t["item_id"] for t in agg["top_items"]]
    assert ids == [9001]
    assert agg["top_items"][0]["baseline_wr"] == 0.5


def test_remake_purchases_never_reach_first_legendary(db: Path) -> None:
    _seed_items(db)
    an.Analyzer("aram").analyze()
    flg = _agg(db, "Jinx")["first_legendary"]
    assert [f["item_id"] for f in flg] == [9001]
    assert flg[0]["avg_timing_sec"] == 700.0


def test_remake_kda_is_not_a_sample(db: Path) -> None:
    _match(db, "Ahri", 1, kda=(10, 2, 8))
    _match(db, "Ahri", 1, duration=150, kda=(0, 9, 0))
    an.Analyzer("aram").analyze()
    kda = _agg(db, "Ahri")["avg_kda"]
    assert kda["sample"] == 1
    assert kda["d"] == 2.0


def test_unknown_result_still_counts_kda(db: Path) -> None:
    # Characterization: a live row pending reconcile (win NULL) keeps
    # feeding avg_kda, as the module documents.
    _match(db, "Ahri", 1, kda=(4, 4, 4))
    _match(db, "Ahri", None, kda=(8, 2, 6))
    an.Analyzer("aram").analyze()
    assert _agg(db, "Ahri")["avg_kda"]["sample"] == 2


# ---- S144-T-1117: one game is one matchup sample ------------------------

def test_duplicate_opponent_is_one_sample(db: Path) -> None:
    _match(db, "Thresh", 1, enemies=["Bard"] * 5)
    an.Analyzer("aram").analyze()
    row = _matchup(db, "Thresh", "Bard")
    assert row["sample_count"] == 1
    assert row["activated"] == 0
    assert json.loads(row["modifier_json"])["sample"] == 1


def test_string_enemy_json_is_not_walked_per_character(db: Path) -> None:
    _match(db, "Ahri", 1, raw_enemies=json.dumps("Zed"))
    an.Analyzer("aram").analyze()
    with closing(sqlite3.connect(db)) as conn:
        assert conn.execute("SELECT COUNT(*) FROM matchup_modifiers").fetchone()[0] == 0
    assert _bucket(db, "Ahri")["games_played"] == 1


def test_too_deep_enemy_json_is_no_opponents(db: Path) -> None:
    _match(db, "Ahri", 1, raw_enemies="[" * 200000 + "]" * 200000)
    _match(db, "Ahri", 0)
    an.Analyzer("aram").analyze()
    assert _bucket(db, "Ahri")["games_played"] == 2
    assert _matchup(db, "Ahri", "Darius")["sample_count"] == 1


# ---- S144-T-1118: DDragon item cache --------------------------------------

def _ddragon(root: Path, version: str, payload) -> None:
    d = root / "data" / "meta_build" / "ddragon" / version
    d.mkdir(parents=True)
    body = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
    (d / "item.json").write_bytes(body)


def _items(gold: int) -> dict:
    return {"data": {"9001": {"name": "Blade", "gold": {"total": gold}}}}


def test_ddragon_newest_is_numeric_order(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(an, "_PROJECT_ROOT", tmp_path)
    _ddragon(tmp_path, "17.9.1", _items(100))
    _ddragon(tmp_path, "17.10.1", _items(3000))
    assert an._load_item_metadata()[9001]["gold_total"] == 3000


def test_ddragon_non_version_dir_is_ignored(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(an, "_PROJECT_ROOT", tmp_path)
    _ddragon(tmp_path, "16.22.1", _items(3000))
    _ddragon(tmp_path, "zz_scratch", _items(1))
    assert an._load_item_metadata()[9001]["gold_total"] == 3000


@pytest.mark.parametrize("bad", [
    [1, 2, 3],
    {"data": [1, 2]},
    b"\xff\xfe not utf-8",
])
def test_malformed_newest_item_json_falls_back(tmp_path: Path, monkeypatch, bad) -> None:
    monkeypatch.setattr(an, "_PROJECT_ROOT", tmp_path)
    _ddragon(tmp_path, "16.21.1", _items(2500))
    _ddragon(tmp_path, "16.22.1", bad)
    assert an._load_item_metadata()[9001]["gold_total"] == 2500


def test_malformed_item_entries_are_skipped(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(an, "_PROJECT_ROOT", tmp_path)
    _ddragon(tmp_path, "16.22.1", {"data": {
        "9001": "not a dict",
        "9002": {"name": "Bad Gold", "gold": {"total": "abc"}},
        "9003": {"name": "Gold List", "gold": [1]},
        "+9004": {"name": "Signed", "gold": {"total": 3000}},
        "9005": {"name": "Good", "gold": {"total": 3100}},
    }})
    meta = an._load_item_metadata()
    assert 9001 not in meta
    assert 9004 not in meta
    assert meta[9002]["gold_total"] == 0
    assert meta[9003]["gold_total"] == 0
    assert meta[9005] == {"name": "Good", "gold_total": 3100, "maps": {}}


# ---- S144-T-1119: junk KDA, duration and started_at ---------------------

@pytest.mark.parametrize("kda", [("x", 1, 1), (-3, 1, 1), (2.5, 1, 1), (1, 1, b"7")])
def test_junk_kda_is_skipped(db: Path, kda) -> None:
    _match(db, "Ahri", 1, kda=(6, 3, 9))
    _match(db, "Ahri", 1, kda=kda)
    an.Analyzer("aram").analyze()
    avg = _agg(db, "Ahri")["avg_kda"]
    assert avg["sample"] == 1
    assert (avg["k"], avg["d"], avg["a"]) == (6.0, 3.0, 9.0)


def test_junk_duration_is_skipped(db: Path) -> None:
    _match(db, "Ahri", 1, duration=1000)
    _match(db, "Ahri", 1, duration="long")
    an.Analyzer("aram").analyze()
    row = _bucket(db, "Ahri")
    assert row["games_played"] == 2
    assert _agg(db, "Ahri")["avg_duration_sec"] == 1000.0


def test_non_text_started_at_is_outside_window(db: Path) -> None:
    _match(db, "Ahri", 1)
    _match(db, "Ahri", 0, started=b"2026-11-12")
    an.Analyzer("aram").analyze()
    agg = _agg(db, "Ahri")
    assert _bucket(db, "Ahri")["games_played"] == 2
    assert agg["recency_30d"]["games"] == 1


def test_offset_started_at_is_windowed_by_utc_instant(db: Path) -> None:
    inside = NOW - timedelta(days=an.RECENCY_WINDOW_DAYS) + timedelta(hours=2)
    local = inside.astimezone(timezone(timedelta(hours=-12)))
    _match(db, "Ahri", 1, started=local.isoformat())
    an.Analyzer("aram").analyze()
    assert _agg(db, "Ahri")["recency_30d"]["games"] == 1


# ---- S144-T-1120: stale rows are removed ---------------------------------

def test_stale_rows_are_removed(db: Path) -> None:
    with closing(sqlite3.connect(db)) as conn:
        conn.execute(
            "INSERT INTO adaptation_buckets (champion, games_played, wins,"
            " losses, avg_rating, last_updated, aggregates_json) VALUES"
            " ('Ghost', 9, 9, 0, 1.0, 'x', '{}'), ('Remaker', 3, 3, 0, 1.0, 'x', '{}')")
        conn.execute(
            "INSERT INTO matchup_modifiers (champion, opponent_signature,"
            " sample_count, activated, modifier_json, last_updated) VALUES"
            " ('Ghost', 'Zed', 7, 1, '{}', 'x'), ('Ahri', 'Bard', 6, 1, '{}', 'x')")
        conn.commit()
    _match(db, "Ahri", 1, enemies=["Zed"])
    for _ in range(3):
        _match(db, "Remaker", 1, duration=100)
    summary = an.Analyzer("aram").analyze()
    assert _bucket(db, "Ghost") is None
    assert _bucket(db, "Remaker") is None
    assert _matchup(db, "Ghost", "Zed") is None
    assert _matchup(db, "Ahri", "Bard") is None
    assert _matchup(db, "Ahri", "Zed")["sample_count"] == 1
    assert _bucket(db, "Ahri")["games_played"] == 1
    assert summary["buckets_removed"] == 2
    assert summary["matchups_removed"] == 2
    assert summary["matches_unresolved"] == 3


# ---- S144-T-1121: open without create ------------------------------------

def test_vanished_db_is_not_recreated(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(an, "DB_DIR", tmp_path)
    analyzer = an.Analyzer("aram")
    gone = tmp_path / "aram.db"

    class _Exists(type(gone)):
        def exists(self, *a, **k) -> bool:     # passes the pre-check only
            return True

    analyzer._db_path = _Exists(gone)
    with pytest.raises((sqlite3.OperationalError, FileNotFoundError)):
        analyzer.analyze()
    assert not gone.exists()


def test_cli_main_prints_and_closes(db: Path, capsys) -> None:
    _match(db, "Ahri", 1)
    assert an.main(["--mode", "aram", "--top", "3"]) == 0
    out = capsys.readouterr().out
    assert "Ahri" in out
    assert '"champion_buckets": 1' in out


# ---- item events that are not well-formed -----------------------------

def test_malformed_event_json_is_skipped(db: Path) -> None:
    for _ in range(5):
        mid = _match(db, "Jinx", 1)
        _buy(db, mid, 9001, ts=700.0)
    for _ in range(5):
        _match(db, "Jinx", 0)
    with closing(sqlite3.connect(db)) as conn:
        conn.execute(
            "INSERT INTO match_events (match_id, ts_game_sec, event_type,"
            " state_json) VALUES (1, 5.0, 'ITEM_PURCHASED', '{not json')")
        conn.commit()
    an.Analyzer("aram").analyze()
    agg = _agg(db, "Jinx")
    assert [t["item_id"] for t in agg["top_items"]] == [9001]
    assert [f["item_id"] for f in agg["first_legendary"]] == [9001]


def test_negative_timed_purchase_is_never_first(db: Path) -> None:
    for _ in range(5):
        mid = _match(db, "Jinx", 1)
        _buy(db, mid, 9001, ts=700.0)
        with closing(sqlite3.connect(db)) as conn:
            conn.execute(
                "INSERT INTO match_events (match_id, ts_game_sec, event_type,"
                " state_json) VALUES (?, -5.0, 'ITEM_PURCHASED', ?)",
                (mid, json.dumps({"item_id": 9002})))
            conn.commit()
    for _ in range(5):
        _match(db, "Jinx", 0)
    an.Analyzer("aram").analyze()
    flg = _agg(db, "Jinx")["first_legendary"]
    assert [f["item_id"] for f in flg] == [9001]
    assert flg[0]["avg_timing_sec"] == 700.0


def test_sqlite_uri_never_creates_and_skips_unc(tmp_path: Path) -> None:
    local = tmp_path / "a#b" / "aram.db"
    uri = an._sqlite_uri(local, "rw")
    assert uri.endswith("?mode=rw")
    assert "%23" in uri and "#" not in uri
    assert an._sqlite_uri(Path("\\\\server\\share\\aram.db"), "rw") is None
    assert an._sqlite_uri(Path("//server/share/aram.db"), "ro") is None


@pytest.mark.parametrize("junk", [2, -1, "1", 0.5, True])
def test_champion_stats_observe_ignores_junk_result(junk) -> None:
    stats = an._ChampionStats(champion="Ahri")
    stats.observe(junk, 1200, within_30d=True)
    assert (stats.games, stats.wins, stats.losses) == (0, 0, 0)
    assert stats.recent_results == []
    stats.observe(1, 1200, within_30d=True)
    assert (stats.games, stats.wins, stats.recency_30d_games) == (1, 1, 1)
