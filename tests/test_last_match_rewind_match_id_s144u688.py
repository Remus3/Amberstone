"""S144-U-688: /api/last-match names the rewind store's match id.

The Post Game Review page asks /api/post-game-rubric (the player-snapshot
dial) and /api/post-game-wpa (phases + win-prob graph) for "its" match.
Both routes look the match up in data/rewind_history.db, keyed on the
Match-V5 id "<platformId>_<gameId>" ("NA1_..."). The page used to send
match.id, the match_history.db ROW id (an autoincrement integer), which
the rewind store never holds: measured read-only on the operator's stores
2026-12-04, 0 of 354 non-TFT rows resolved by row id, 72 by
"<platform>_<game_id>" (SR 62, Arena 9, ARAM 1). So the dial read
"No grade yet" and the phases strip stayed hidden for every match.

The builder now appends match.match_id, built from the row's own LCU
match detail (platformId + gameId) by builders_lcu_enrich.rewind_match_id,
the same key _attach_match_timeline already sends to Match-V5; None when
the row carries no usable detail. match.id is unchanged (History / the
baseline exclusion still key on it).

ASCII-only authored content (CLAUDE.md hard rule). Synthetic ids only
(RM-906).
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
MOCK_DIR = ROOT / "web" / "data" / "ui_mock"


# --- rewind_match_id ----------------------------------------------------

@pytest.mark.parametrize(("detail", "want"), [
    ({"platformId": "NA1", "gameId": 4242}, "NA1_4242"),
    ({"platformId": "na1", "gameId": 4242}, "NA1_4242"),
    ({"platformId": " EUW1 ", "gameId": "4242"}, "EUW1_4242"),
])
def test_rewind_match_id_builds_the_match_v5_key(detail, want):
    from dashboard.builders_lcu_enrich import rewind_match_id
    assert rewind_match_id(detail) == want


@pytest.mark.parametrize("detail", [
    None, [], "NA1_4242", {},
    {"gameId": 4242},
    {"platformId": "", "gameId": 4242},
    {"platformId": 7, "gameId": 4242},
    {"platformId": "NA1"},
    {"platformId": "NA1", "gameId": True},
    {"platformId": "NA1", "gameId": 0},
    {"platformId": "NA1", "gameId": -3},
    {"platformId": "NA1", "gameId": "12/34"},
    {"platformId": "NA1", "gameId": 4242.5},
    {"platformId": "NA1", "gameId": [4242]},
    {"platformId": "NA_1", "gameId": 4242},
])
def test_rewind_match_id_refuses_a_detail_without_a_usable_key(detail):
    from dashboard.builders_lcu_enrich import rewind_match_id
    assert rewind_match_id(detail) is None


# --- _build_last_match --------------------------------------------------

def _make_db(path: Path, raw_data: str) -> None:
    conn = sqlite3.connect(str(path))
    try:
        conn.execute(
            "CREATE TABLE matches ("
            "  id INTEGER PRIMARY KEY AUTOINCREMENT,"
            "  timestamp TEXT, mode TEXT, champion TEXT, grade TEXT,"
            "  kda_str TEXT, game_time_s INTEGER, game_id INTEGER DEFAULT 0,"
            "  kills INTEGER, deaths INTEGER, assists INTEGER,"
            "  cs INTEGER, cs_per_min REAL, gold INTEGER, gold_per_min REAL,"
            "  kp_pct REAL, label TEXT, raw_data TEXT)",
        )
        conn.execute(
            "INSERT INTO matches (id, timestamp, mode, champion, grade,"
            " kda_str, game_time_s, game_id, kills, deaths, assists, cs,"
            " cs_per_min, gold, gold_per_min, kp_pct, label, raw_data)"
            " VALUES (17, '2026-06-01 12:00:00', 'SR', 'Jinx', 'A',"
            " '10/2/8', 1800, 4242, 10, 2, 8, 200, 6.7, 14000, 467, 62,"
            " '', ?)",
            (raw_data,),
        )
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

    def _run(raw_data: str) -> dict:
        _make_db(db, raw_data)
        return blm._build_last_match()

    yield _run
    cached = getattr(_context.DB_CONN_LOCAL, "conns", {}).pop(str(db), None)
    if cached is not None:
        cached.close()


def test_last_match_carries_the_rewind_key_of_its_lcu_detail(build):
    # No tracked_puuid: the builder skips enrichment (and its Match-V5
    # timeline call), so the key must come from the detail alone.
    raw = json.dumps({"lcu_match_detail": {"platformId": "NA1",
                                           "gameId": 4242}})
    out = build(raw)
    m = out["match"]
    assert m["match_id"] == "NA1_4242"
    assert m["id"] == 17, "the row id stays the History / baseline key"
    assert list(m)[-1] == "match_id", "additive: appended at the END"


@pytest.mark.parametrize("raw", [
    "",
    "not json",
    json.dumps({"coach_action": "x"}),
    json.dumps({"lcu_match_detail": {"gameId": 4242}}),
    json.dumps({"lcu_match_detail": ["NA1", 4242]}),
])
def test_last_match_without_a_usable_detail_names_no_rewind_key(build, raw):
    m = build(raw)["match"]
    assert m["match_id"] is None
    assert m["id"] == 17


# --- the ui_mock fixtures speak the builder's rule ---------------------

@pytest.mark.parametrize("mode", ["sr", "aram", "arena", "brawl"])
def test_ui_mock_last_match_fixture_carries_the_builder_key(mode):
    # The builder's "<platformId>_<gameId>" shape over the fixture's own
    # game_id, with the synthetic platform "MOCK": RM-906 keeps every
    # platform-prefixed Riot id ("NA1_...") out of tracked fixtures.
    m = json.loads((MOCK_DIR / f"last_match_{mode}.json")
                   .read_text(encoding="utf-8"))["match"]
    gid = m["enriched"]["game_id"]
    assert isinstance(gid, int)
    assert m["match_id"] == f"MOCK_{gid}"
    from dashboard.builders_lcu_enrich import rewind_match_id
    assert rewind_match_id({"platformId": "MOCK", "gameId": gid}) == (
        m["match_id"])
