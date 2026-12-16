"""S144-U-898: one wrong-shaped field in a match row's raw_data blob never
drops the rest of the Post Game Review's LCU data.

dashboard/builders_last_match.py `_build_last_match` read the five blob
fields (daemon_slayer_picks, coach_action, lcu_match_detail,
tracked_puuid, lcu_ingested_at) one after another inside ONE try. A
coach_action that was not a string raised on `.strip()`, so the fields
read after it - the LCU match detail, the tracked puuid, the ingest stamp
- were all dropped: the review lost its build, roster and its rewind key
(match.match_id, the key the rubric dial and the WPA graph look the game
up by). A tracked_puuid that was not a string dropped the ingest stamp
the same way. And a truthy wrong-shaped daemon_slayer_picks or
lcu_ingested_at went into the payload as-is, so match.ds_picks was not
always a list and match.lcu_ingested_at not always a string.

Each field is now read on its own: a wrong-shaped field reads as its
empty value ([] / "" / {}) and every other field survives. ds_picks keeps
only its object entries (measured read-only 2026-12-16: 163 stored lists,
815 entries, all objects).

Latent contract, not a live outage: measured read-only 2026-12-16, all
354 stored non-TFT blobs are objects whose five fields are the right
type or null.

ASCII-only authored content (CLAUDE.md hard rule). Synthetic ids only
(RM-906).
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

GOOD_DETAIL = {"platformId": "NA1", "gameId": 4242}
GOOD_PICK = {"item_id": 3031, "item_name": "Infinity Edge",
             "delta_dps": 41.5, "gold": 3450}


def _make_db(path: Path, raw_data: str) -> None:
    if path.exists():
        path.unlink()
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
    # Never a Match-V5 call from a test.
    monkeypatch.setattr(blm, "_attach_match_timeline", lambda e, d: None)

    def _run(raw_data: str) -> dict:
        cached = getattr(_context.DB_CONN_LOCAL, "conns", {}).pop(
            str(db), None)
        if cached is not None:
            cached.close()
        _make_db(db, raw_data)
        out = blm._build_last_match()
        assert out["found"] is True, out
        assert "error" not in out, out
        return out["match"]

    yield _run
    cached = getattr(_context.DB_CONN_LOCAL, "conns", {}).pop(str(db), None)
    if cached is not None:
        cached.close()


def _blob(**over) -> str:
    rd = {
        "daemon_slayer_picks": [GOOD_PICK],
        "coach_action": "  Buy Infinity Edge  ",
        "lcu_match_detail": GOOD_DETAIL,
        "tracked_puuid": "synthetic-puuid-0001",
        "lcu_ingested_at": "2026-06-01 12:05:00",
    }
    rd.update(over)
    return json.dumps(rd)


def _assert_types(m: dict) -> None:
    assert isinstance(m["ds_picks"], list)
    assert all(isinstance(p, dict) for p in m["ds_picks"])
    assert isinstance(m["coach_action"], str)
    assert isinstance(m["lcu_ingested_at"], str)


# --- control: a well-formed blob reads exactly as before -----------------

def test_a_well_formed_blob_keeps_every_field(build):
    m = build(_blob())
    assert m["ds_picks"] == [GOOD_PICK]
    assert m["coach_action"] == "Buy Infinity Edge"
    assert m["lcu_ingested_at"] == "2026-06-01 12:05:00"
    assert m["match_id"] == "NA1_4242"


@pytest.mark.parametrize("over", [
    {"daemon_slayer_picks": None},
    {"coach_action": None},
    {"lcu_ingested_at": None},
    {"tracked_puuid": None},
])
def test_a_null_field_reads_as_its_empty_value(build, over):
    m = build(_blob(**over))
    _assert_types(m)
    assert m["match_id"] == "NA1_4242"


# --- one bad field never drops the others -------------------------------

@pytest.mark.parametrize("bad", [7, 1.5, True, ["Buy"], {"a": "b"}])
def test_a_non_string_coach_action_keeps_the_lcu_detail(build, bad):
    m = build(_blob(coach_action=bad))
    _assert_types(m)
    assert m["coach_action"] == ""
    assert m["match_id"] == "NA1_4242", "the rewind key survives"
    assert m["lcu_ingested_at"] == "2026-06-01 12:05:00"
    assert m["ds_picks"] == [GOOD_PICK]


@pytest.mark.parametrize("bad", [7, ["synthetic-puuid-0001"], {"p": 1}])
def test_a_non_string_tracked_puuid_keeps_the_ingest_stamp(build, bad):
    m = build(_blob(tracked_puuid=bad))
    _assert_types(m)
    assert m["lcu_ingested_at"] == "2026-06-01 12:05:00"
    assert m["match_id"] == "NA1_4242"
    assert m["enriched"] is None, "no puuid, no enrichment"


@pytest.mark.parametrize("bad", [
    {"item_id": 3031}, "IE", 3031, True,
])
def test_a_non_list_ds_picks_reads_as_no_picks(build, bad):
    m = build(_blob(daemon_slayer_picks=bad))
    _assert_types(m)
    assert m["ds_picks"] == []
    assert m["coach_action"] == "Buy Infinity Edge"
    assert m["match_id"] == "NA1_4242"


def test_ds_picks_keeps_only_its_object_entries(build):
    m = build(_blob(daemon_slayer_picks=[GOOD_PICK, "IE", 3031, None,
                                         [1, 2], GOOD_PICK]))
    assert m["ds_picks"] == [GOOD_PICK, GOOD_PICK]


@pytest.mark.parametrize("bad", [1717243500, ["2026-06-01"], {"t": 1},
                                 True])
def test_a_non_string_ingest_stamp_reads_as_empty(build, bad):
    m = build(_blob(lcu_ingested_at=bad))
    _assert_types(m)
    assert m["lcu_ingested_at"] == ""
    assert m["match_id"] == "NA1_4242"
    assert m["coach_action"] == "Buy Infinity Edge"


@pytest.mark.parametrize("bad", [["NA1", 4242], "NA1_4242", 4242, True])
def test_a_non_object_lcu_detail_keeps_the_other_fields(build, bad):
    m = build(_blob(lcu_match_detail=bad))
    _assert_types(m)
    assert m["match_id"] is None
    assert m["enriched"] is None
    assert m["coach_action"] == "Buy Infinity Edge"
    assert m["lcu_ingested_at"] == "2026-06-01 12:05:00"
    assert m["ds_picks"] == [GOOD_PICK]


# --- a blob that is not an object still builds the review --------------

@pytest.mark.parametrize("raw", [
    "", "not json", "null", "[]", "[1, 2]", '"text"', "7", "true",
])
def test_a_non_object_blob_still_builds_the_review(build, raw):
    m = build(raw)
    _assert_types(m)
    assert m["ds_picks"] == []
    assert m["coach_action"] == ""
    assert m["lcu_ingested_at"] == ""
    assert m["match_id"] is None
    assert m["enriched"] is None
    assert m["kills"] == 10, "the row's own stats still render"
