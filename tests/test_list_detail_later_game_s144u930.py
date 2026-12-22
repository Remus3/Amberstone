"""
tests/test_list_detail_later_game_s144u930.py
The History, Session and Home match lists never paint a LATER game's LCU
detail on a row (session 144, lane uiux, S144-U-930).

THE GAP. S144-U-929 taught the Post Game Review to refuse an LCU detail that
records a game created after the row's own game could have started
(dashboard/builders_lcu_enrich.py detail_is_later_game; the pre-item-211
ingest race stamped the next game's detail on the previous row). The match
LISTS read the same raw_data blob through dashboard/builders_home.py
(_lcu_win, _lcu_build_items, _lcu_queue_subtype, _lcu_game_mode) with no
such check. Measured read-only over data/match_history.db on 2026-12-16:
10 of 354 non-TFT rows (all saved 2026-05-23..05-24) carry a later game's
detail, so History and Session tinted them with the other game's WIN or
LOSS (and counted it in the W-L tally), and an ARAM row holding a later
ARAM Mayhem game's detail was named "ARAM MAYHEM"; Home's Recent strip
would show the other game's six items and its Classic / Mayhem pill.

THE FIX. dashboard/builders_home.py _own_game_raw(raw_data, ts, game_time_s)
hands the readers no blob for such a row, in _load_match_rows (History,
Session) and _build_home_summary (Home Recent), so the row renders exactly
like a pre-ingest row (win None, no items, no subtype, no gameMode). An
early leaver, a row's own detail, a row with no detail and an unreadable
blob keep today's reads.

Every clock value is built through the local timezone, the way
performance_tracker writes the column, so the pins hold in any timezone.
Synthetic ids only (RM-906). ASCII only.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from unittest import mock

import pytest

P = "synthetic-puuid-s144u930"
CREATED_MS = 1_780_000_000_000  # synthetic, mid-2026


def _local(unix_s: float) -> str:
    return datetime.fromtimestamp(unix_s).strftime("%Y-%m-%d %H:%M:%S")


def _detail(created_ms=CREATED_MS, game_mode="KIWI", queue_id=2400,
            win=True, items=(3031, 3006, 3094, 0, 0, 0)):
    stats = {"win": win}
    for i, it in enumerate(items):
        stats[f"item{i}"] = it
    return {
        "gameCreation": created_ms,
        "gameMode": game_mode,
        "queueId": queue_id,
        "participantIdentities": [
            {"participantId": 1, "player": {"puuid": "someone-else"}},
            {"participantId": 2, "player": {"puuid": P}},
        ],
        "participants": [
            {"participantId": 1, "stats": {"win": not win}},
            {"participantId": 2, "stats": stats},
        ],
    }


def _blob(detail):
    return json.dumps({"tracked_puuid": P, "lcu_match_detail": detail})


# Row shapes, as (label, saved - created in s, the row's own play time).
# A later game: the measured 1640 shape (an ARAM row saved 5 min before the
# detail's game was even created) and a row saved 1000 s short of its play.
LATER = [
    ("detail created 300 s after the row was saved", -300, 938.0),
    ("row saved 1000 s short of its own play time", 1033 - 1000, 1033.0),
    ("one second past the 180 s slack", 1033 - 181, 1033.0),
]
# The row's own game, and the early leaver (458 s of a 946 s game).
OWN = [
    ("ordinary game, saved 90 s after load plus play", 1033 + 90, 1033.0),
    ("early leaver, saved 458 s into a 946 s game", 458 + 60, 458.0),
    ("exactly at the 180 s slack", 1033 - 180, 1033.0),
]


# --------------------------------------------------------------- the helper

@pytest.mark.parametrize(("label", "offset_s", "game_time_s"), LATER)
def test_a_later_games_blob_is_withheld(label, offset_s, game_time_s):
    from dashboard.builders_home import _own_game_raw

    raw = _blob(_detail())
    ts = _local(CREATED_MS / 1000 + offset_s)
    assert _own_game_raw(raw, ts, game_time_s) is None, label


@pytest.mark.parametrize(("label", "offset_s", "game_time_s"), OWN)
def test_the_rows_own_blob_is_kept_verbatim(label, offset_s, game_time_s):
    from dashboard.builders_home import _own_game_raw

    raw = _blob(_detail())
    ts = _local(CREATED_MS / 1000 + offset_s)
    assert _own_game_raw(raw, ts, game_time_s) is raw, label


@pytest.mark.parametrize("raw", [
    None, "", "not json", "[1, 2]", json.dumps({"tracked_puuid": P}),
    json.dumps({"lcu_match_detail": {}}),
    _blob({"gameMode": "KIWI"}),                      # no gameCreation
    _blob(_detail(created_ms="soon")),                # unreadable creation
])
def test_no_evidence_keeps_the_blob(raw):
    from dashboard.builders_home import _own_game_raw

    ts = _local(CREATED_MS / 1000 - 3600)
    assert _own_game_raw(raw, ts, 1000.0) is raw


@pytest.mark.parametrize("ts", [None, 17, "", "yesterday", "2026-13-40 99:99"])
def test_an_unreadable_row_stamp_keeps_the_blob(ts):
    from dashboard.builders_home import _own_game_raw

    raw = _blob(_detail())
    assert _own_game_raw(raw, ts, 1000.0) is raw


# ------------------------------------------------------- whole-view builds

def _make_db(path, rows):
    conn = sqlite3.connect(str(path))
    conn.execute(
        "CREATE TABLE matches (id INTEGER PRIMARY KEY AUTOINCREMENT,"
        " timestamp TEXT, mode TEXT, champion TEXT, grade TEXT,"
        " game_time_s REAL, kills INTEGER, deaths INTEGER, assists INTEGER,"
        " cs INTEGER, cs_per_min REAL, gold_per_min REAL, kda_str TEXT, label TEXT,"
        " raw_data TEXT)")
    for ts, mode, champ, dur, raw in rows:
        conn.execute(
            "INSERT INTO matches (timestamp, mode, champion, grade, game_time_s,"
            " kills, deaths, assists, cs, cs_per_min, kda_str, label, raw_data)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (ts, mode, champ, "A", dur, 5, 3, 7, 30, 1.2, "5/3/7", "", raw))
    conn.commit()
    conn.close()


# Newest first, one session (gaps under the session break). Row 0 holds its
# own ARAM Mayhem game; row 1 is an ARAM row holding the detail of row 0's
# game (created 300 s after row 1 was saved: the ingest race); row 2 is an
# SR row holding a later ranked LOSS; row 3 is a pre-ingest row.
T0 = CREATED_MS / 1000
ROWS = [
    (_local(T0 + 1100), "ARAM", "Jinx", 1033.0, _blob(_detail())),
    (_local(T0 - 300), "ARAM", "Xayah", 938.0, _blob(_detail())),
    (_local(T0 - 1500), "SR", "Kai'Sa", 1707.0, _blob(_detail(
        created_ms=CREATED_MS - 1_000_000, game_mode="CLASSIC", queue_id=420,
        win=False, items=(6672, 3006, 3031, 3036, 3072, 0)))),
    (_local(T0 - 3300), "SR", "Ezreal", 1500.0, None),
]
WIN = [True, None, None, None]
GAME_MODE = ["KIWI", None, None, None]


def _with_db(tmp_path, module, fn):
    from dashboard import _context

    (tmp_path / "data").mkdir()
    db = tmp_path / "data" / "match_history.db"
    _make_db(db, ROWS)
    try:
        with mock.patch.object(module, "_APP_DIR", tmp_path):
            return fn()
    finally:
        cached = getattr(_context.DB_CONN_LOCAL, "conns", {}).pop(str(db), None)
        if cached is not None:
            cached.close()


def test_history_and_session_rows_read_a_later_games_detail_as_none(tmp_path):
    import dashboard.builders as B

    def build():
        return (B._load_match_rows(), B._build_history("all"),
                B._build_session_summary())

    rows, hist, summary = _with_db(tmp_path, B, build)
    assert [r["win"] for r in rows] == WIN
    assert [r["game_mode"] for r in rows] == GAME_MODE
    # A withheld row reads exactly like the pre-ingest row (row 3).
    assert rows[1]["result"] == rows[3]["result"]
    assert rows[2]["result"] == rows[3]["result"]
    listed = [m for s in hist["sessions"] for m in s["matches"]]
    assert [m["win"] for m in listed] == WIN
    assert [m["game_mode"] for m in listed] == GAME_MODE
    assert [m["win"] for m in summary["matches"]] == WIN


def test_home_recent_reads_a_later_games_detail_as_none(tmp_path):
    import dashboard.builders_home as H

    with mock.patch.object(H, "_get_lcu_for_rank", return_value=None):
        out = _with_db(tmp_path, H, H._build_home_summary)
    recent = out.get("recent") or []
    assert [r["champion"] for r in recent] == ["Jinx", "Xayah", "Kai'Sa"]
    assert [r["win"] for r in recent] == WIN[:3]
    assert [r["items"] for r in recent] == [[3031, 3006, 3094, 0, 0, 0], [],
                                            []]
    assert [r["mode_subtype"] for r in recent] == ["Mayhem", None, None]


def test_the_list_guard_and_the_pgr_guard_agree():
    # One rule for the whole dashboard: the list helper withholds a blob
    # exactly when the PGR (S144-U-929) empties its detail.
    from dashboard.builders_home import _own_game_raw
    from dashboard.builders_lcu_enrich import detail_is_later_game

    for _label, offset_s, game_time_s in LATER + OWN:
        detail = _detail()
        ts = _local(CREATED_MS / 1000 + offset_s)
        raw = _blob(detail)
        withheld = _own_game_raw(raw, ts, game_time_s) is None
        assert withheld == detail_is_later_game(detail, ts, game_time_s)
