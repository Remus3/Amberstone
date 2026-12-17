"""
tests/test_pgr_detail_later_game_s144u929.py
A Post Game Review never paints a LATER game's LCU detail under a row's own
stats (session 144, lane uiux, S144-U-929).

THE GAP. Filed as "two ARAM Mayhem games stored as SR". Measured read-only
over data/match_history.db on 2026-12-16 it is not a mode bug: both rows
are real Summoner's Rift games (raw game_mode CLASSIC from the Live Client,
26 and 15 minutes long) carrying the LCU detail of the NEXT game, an ARAM
Mayhem game created 108 s and 374 s AFTER the row was saved. The
pre-item-211 ingest (`ORDER BY timestamp DESC LIMIT 1`, fixed 2026-05-28)
stamped each game's detail on the previous row; the item-211 backfill
(tools/backfill_match_ingest_misattribution.py) moves a detail only on a
champion MISMATCH, so a same-champion run (Jinx, Jinx) kept it. The whole
class: 10 of 247 non-empty details sit on a row saved before the detail's
game could have run that row's own play time (all saved 2026-05-16..05-24,
by 561 s to 5.1 h), 4 of them KIWI (2 on SR rows, 2 on ARAM rows). The PGR
then showed the other game's scoreboard, win/loss, gold and damage share,
and benched an SR game against the ARAM corpus.

THE FIX. dashboard/builders_lcu_enrich.py detail_is_later_game(): the row
was saved at row_ts having played game_time_s, so its game was created no
later than row_ts - game_time_s; a detail created after that by more than
180 s (the ingest route's own window) is a later game. _build_last_match
then reads the row as having no detail. Only that impossible direction
fires: an early leaver is saved before the game ends (one such row
measured, 458 s of a 946 s game) and keeps its detail. Missing or unreadable
values keep the detail (no evidence is never a mismatch).

Every clock value is built through the local timezone, the way
performance_tracker writes the column, so the pins hold in any timezone.
Synthetic ids only (RM-906). ASCII only.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path

import pytest

CREATED_MS = 1_780_000_000_000  # synthetic, mid-2026
PUUID = "synthetic-puuid-s144u929"


def _local(unix_s: float) -> str:
    return datetime.fromtimestamp(unix_s).strftime("%Y-%m-%d %H:%M:%S")


def _saved_after_creation(offset_s: float) -> str:
    """The row stamp `offset_s` after the detail's game was created."""
    return _local(CREATED_MS / 1000 + offset_s)


def _later(detail, ts, gt):
    from dashboard.builders_lcu_enrich import detail_is_later_game
    return detail_is_later_game(detail, ts, gt)


# --- the helper ----------------------------------------------------------

@pytest.mark.parametrize(("label", "offset_s", "game_time_s"), [
    # The measured shapes, as (saved - created, the row's own play time).
    ("next game created 108 s after a 1575 s SR row", -108, 1575.3),
    ("next game created 374 s after a 923 s SR row", -374, 923.3),
    ("next game created 308 s after a 2249 s row", -308, 2249.0),
    ("detail created 5 h after the row", -17308, 1135.0),
    ("row saved mid-game, 1000 s short of its own play time", 1033 - 1000,
     1033.0),
    ("one second past the slack", 1033 - 181, 1033.0),
])
def test_a_detail_from_a_later_game_is_refused(label, offset_s, game_time_s):
    detail = {"gameCreation": CREATED_MS, "gameDuration": 1033}
    assert _later(detail, _saved_after_creation(offset_s), game_time_s), label


@pytest.mark.parametrize(("label", "offset_s", "game_time_s", "duration"), [
    ("ordinary game, saved 90 s after load plus play", 1033 + 90, 1033.0,
     1033),
    ("saved at the instant play time elapsed", 1033, 1033.0, 1033),
    ("exactly at the slack", 1033 - 180, 1033.0, 1033),
    # The early leaver: 458 s played of a 946 s game, saved 114 s after
    # that, i.e. long before the detail's game ended. Legitimate.
    ("early leaver saved before the game ended", 458 + 114, 458.0, 946),
    ("remake-short row", 200, 180.0, 180),
])
def test_the_rows_own_game_keeps_its_detail(label, offset_s, game_time_s,
                                            duration):
    detail = {"gameCreation": CREATED_MS, "gameDuration": duration}
    assert not _later(detail, _saved_after_creation(offset_s),
                      game_time_s), label


def test_a_row_with_no_play_time_falls_back_to_creation_alone():
    detail = {"gameCreation": CREATED_MS}
    assert _later(detail, _saved_after_creation(-181), None)
    assert not _later(detail, _saved_after_creation(-180), None)
    assert not _later(detail, _saved_after_creation(600), 0)


@pytest.mark.parametrize("detail", [
    None, [], "x", {}, {"gameDuration": 900},
    {"gameCreation": 0}, {"gameCreation": -5}, {"gameCreation": None},
    {"gameCreation": "abc"}, {"gameCreation": float("nan")},
    {"gameCreation": float("inf")}, {"gameCreation": [CREATED_MS]},
])
def test_a_detail_without_a_usable_creation_is_kept(detail):
    assert not _later(detail, _saved_after_creation(-100000), 1500.0)


@pytest.mark.parametrize("row_ts", [
    None, "", "not a date", "2026-13-40 99:99:99", 1780000000,
    "2026-06-01T12:00:00", b"2026-06-01 12:00:00",
])
def test_an_unreadable_row_stamp_keeps_the_detail(row_ts):
    assert not _later({"gameCreation": CREATED_MS}, row_ts, 1500.0)


@pytest.mark.parametrize("game_time_s", [
    None, "x", float("nan"), float("-inf"), -50, [1500], {"s": 1}])
def test_an_unreadable_play_time_counts_as_zero(game_time_s):
    detail = {"gameCreation": CREATED_MS}
    # Saved 100 s before creation: inside the slack with zero play time.
    assert not _later(detail, _saved_after_creation(-100), game_time_s)
    assert _later(detail, _saved_after_creation(-400), game_time_s)


def test_a_numeric_string_creation_is_read():
    detail = {"gameCreation": str(CREATED_MS)}
    assert _later(detail, _saved_after_creation(-400), 900.0)


# --- _build_last_match ---------------------------------------------------

def _detail(game_mode: str, queue_id: int, duration: int) -> dict:
    return {
        "gameId": 4242, "gameCreation": CREATED_MS, "gameDuration": duration,
        "gameMode": game_mode, "queueId": queue_id, "mapId": 12,
        "participantIdentities": [
            {"participantId": 1, "player": {"puuid": PUUID}},
            {"participantId": 6, "player": {"puuid": "synthetic-other"}},
        ],
        "participants": [
            {"participantId": 1, "teamId": 100, "championId": 222,
             "stats": {"win": True, "kills": 9, "deaths": 1, "assists": 20,
                       "goldEarned": 9000,
                       "totalDamageDealtToChampions": 30000}},
            {"participantId": 6, "teamId": 200, "championId": 22,
             "stats": {"win": False, "kills": 1, "deaths": 9, "assists": 2,
                       "goldEarned": 6000,
                       "totalDamageDealtToChampions": 9000}},
        ],
        "teams": [{"teamId": 100, "win": "Win"},
                  {"teamId": 200, "win": "Fail"}],
    }


def _make_db(path: Path, ts: str, game_time_s: float, raw: dict) -> None:
    conn = sqlite3.connect(str(path))
    try:
        conn.execute(
            "CREATE TABLE matches ("
            "  id INTEGER PRIMARY KEY AUTOINCREMENT,"
            "  timestamp TEXT, mode TEXT, champion TEXT, grade TEXT,"
            "  kda_str TEXT, game_time_s REAL, game_id INTEGER DEFAULT 0,"
            "  kills INTEGER, deaths INTEGER, assists INTEGER,"
            "  cs INTEGER, cs_per_min REAL, gold INTEGER, gold_per_min REAL,"
            "  kp_pct REAL, label TEXT, raw_data TEXT)")
        conn.execute(
            "INSERT INTO matches (id, timestamp, mode, champion, grade,"
            " kda_str, game_time_s, game_id, kills, deaths, assists, cs,"
            " cs_per_min, gold, gold_per_min, kp_pct, label, raw_data)"
            " VALUES (17, ?, 'SR', 'Jinx', 'C', '1/11/4', ?, 4242, 1, 11, 4,"
            " 180, 6.9, 9500, 362, 30.0, '', ?)",
            (ts, game_time_s, json.dumps(raw)))
        conn.commit()
    finally:
        conn.close()


@pytest.fixture
def build(tmp_path, monkeypatch):
    import dashboard.builders_last_match as blm
    from dashboard import _context

    (tmp_path / "data").mkdir()
    db = tmp_path / "data" / "match_history.db"
    monkeypatch.setattr(blm, "_APP_DIR", tmp_path)
    monkeypatch.setattr(blm, "_latest_tft_record", lambda: None)
    monkeypatch.setattr(blm, "_attach_match_timeline", lambda *a: None)

    def _run(ts: str, game_time_s: float, raw: dict) -> dict:
        if db.exists():
            cached = getattr(_context.DB_CONN_LOCAL, "conns", {}).pop(
                str(db), None)
            if cached is not None:
                cached.close()
            db.unlink()
        _make_db(db, ts, game_time_s, raw)
        return blm._build_last_match()

    yield _run
    cached = getattr(_context.DB_CONN_LOCAL, "conns", {}).pop(str(db), None)
    if cached is not None:
        cached.close()


def _raw(detail=None) -> dict:
    raw = {"coach_action": "Group mid.", "game_mode": "CLASSIC",
           "tracked_puuid": PUUID}
    if detail is not None:
        raw["lcu_match_detail"] = detail
        raw["lcu_ingested_at"] = "2026-06-01T12:10:00"
    return raw


# The measured row: a 1575 s SR game saved 108 s before the next (ARAM
# Mayhem, 490 s) game was created.
LATER_TS_OFFSET, LATER_GT = -108, 1575.3


def test_an_sr_row_holding_the_next_mayhem_games_detail_reads_unenriched(
        build):
    ts = _saved_after_creation(LATER_TS_OFFSET)
    out = build(ts, LATER_GT, _raw(_detail("KIWI", 2400, 490)))
    m = out["match"]
    assert out["found"] is True
    assert m["enriched"] is None, "another game's scoreboard was painted"
    assert m["match_id"] is None
    assert m["lcu_ingested_at"] == ""
    assert m["gold_share_pct"] is None and m["dmg_share_pct"] is None
    bench = (m["carry_normalized"] or {}).get("bench_key") or ""
    assert not bench.startswith(("ARAM|", "KIWI|")), bench
    # The row's own stats are untouched.
    assert (m["mode"], m["champion"], m["kills"], m["deaths"]) == (
        "SR", "Jinx", 1, 11)
    assert m["coach_action"] == "Group mid."


def test_a_refused_detail_reads_exactly_like_no_detail(build):
    ts = _saved_after_creation(LATER_TS_OFFSET)
    with_bad = build(ts, LATER_GT, _raw(_detail("KIWI", 2400, 490)))
    without = build(ts, LATER_GT, _raw(None))
    assert with_bad == without


def test_the_rows_own_detail_still_enriches(build):
    # Same row, its own SR game: created 1575 + 80 s before the save.
    ts = _saved_after_creation(1575 + 80)
    out = build(ts, LATER_GT, _raw(_detail("CLASSIC", 420, 1580)))
    m = out["match"]
    assert m["enriched"] is not None
    assert m["enriched"]["game_mode"] == "CLASSIC"
    assert m["match_id"] is None  # no platformId in the synthetic detail
    assert m["lcu_ingested_at"] == "2026-06-01T12:10:00"
    assert m["gold_share_pct"] is not None


def test_an_early_leaver_keeps_the_detail(build):
    # 458 s played of a 946 s game, saved 114 s after that.
    ts = _saved_after_creation(458 + 114)
    out = build(ts, 458.0, _raw(_detail("KIWI", 2400, 946)))
    assert out["match"]["enriched"] is not None
    assert out["match"]["enriched"]["game_mode"] == "KIWI"


def test_the_builder_imports_the_helper_it_documents():
    import dashboard.builders_last_match as blm
    from dashboard import builders_lcu_enrich as ble
    assert blm.detail_is_later_game is ble.detail_is_later_game
