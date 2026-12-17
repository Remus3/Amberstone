"""True-audit (lane 8, s144 cycle 546) of dashboard/builders_home.py.

Each test pins one finding (provisional ids S144-T-2153..2157):

* S144-T-2153 (closes the S144-T-2115 filing) - the puuid -> participantId
  -> stats walk raised on a non-object blob / detail / identity / player /
  participant / stats, a non-list roster or a non-str puuid. The route turns
  any raise into a 500 for the WHOLE home page, and ``_lcu_win`` raised the
  same way out of the History loader.
* S144-T-2154 - item ids and the queueId were coerced with int(): "abc"
  raised ValueError, an Infinity raised OverflowError, a 5000-digit string
  raised ValueError, True counted as item 1 and 3078.9 as item 3078.
* S144-T-2155 - stats.win was read by truthiness: "false" / "Fail" / 1 read
  as a WIN.
* S144-T-2156 - a junk TEXT in a numeric column raised out of the summary,
  and an inf cs_per_min reached the strict encoder (a 500).
* S144-T-2157 - a BLOB text cell (grade, champion, mode, kda, label) raised
  in the week's best-grade test or could not be JSON-encoded, and the best
  grade used a substring test, so a junk "SA" ranked as S.

ASCII only. Synthetic ids only (RM-906).
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path
from unittest import mock

import pytest

import dashboard.builders_home as H

_TP = "tracked-puuid-ta"


def _detail(stats=None, *, puuid=_TP, queue_id=2400):
    return {
        "tracked_puuid": puuid,
        "lcu_match_detail": {
            "queueId": queue_id,
            "participantIdentities": [
                {"participantId": 1, "player": {"puuid": puuid}},
            ],
            "participants": [{"participantId": 1, "stats": stats}],
        },
    }


def _good(win=True):
    return json.dumps(_detail({"win": win, "item0": 3078, "item1": 3047}))


# -- S144-T-2153: a malformed blob is a mismatch, never a raise ------------------

_MALFORMED = [
    pytest.param("[1, 2]", id="blob-is-list"),
    pytest.param('"text"', id="blob-is-str"),
    pytest.param("7", id="blob-is-number"),
    pytest.param("{", id="blob-not-json"),
    pytest.param(b'{"lcu_match_detail": "\xff\xfe"}', id="blob-not-utf8"),
    pytest.param("[" * 100000 + "]" * 100000, id="blob-too-deep"),
    pytest.param(12345, id="blob-is-int-cell"),
    pytest.param(json.dumps({"tracked_puuid": _TP, "lcu_match_detail": [1]}),
                 id="detail-is-list"),
    pytest.param(json.dumps({"tracked_puuid": _TP, "lcu_match_detail": "x"}),
                 id="detail-is-str"),
    pytest.param(json.dumps({"tracked_puuid": {"x": 1}, "lcu_match_detail": {
        "participantIdentities": [], "participants": []}}),
        id="tracked-puuid-dict"),
    pytest.param(json.dumps({"tracked_puuid": 77, "lcu_match_detail": {
        "participantIdentities": [
            {"participantId": 1, "player": {"puuid": 77}}],
        "participants": [{"participantId": 1, "stats": {"win": True}}]}}),
        id="tracked-puuid-int"),
    pytest.param(json.dumps({"tracked_puuid": _TP, "lcu_match_detail": {
        "participantIdentities": ["junk"],
        "participants": [{"participantId": 1, "stats": {"win": True}}]}}),
        id="identity-not-dict"),
    pytest.param(json.dumps({"tracked_puuid": _TP, "lcu_match_detail": {
        "participantIdentities": [{"participantId": 1, "player": ["junk"]}],
        "participants": [{"participantId": 1, "stats": {"win": True}}]}}),
        id="player-not-dict"),
    pytest.param(json.dumps({"tracked_puuid": _TP, "lcu_match_detail": {
        "participantIdentities": [
            {"participantId": 1, "player": {"puuid": ["x"]}}],
        "participants": [{"participantId": 1, "stats": {"win": True}}]}}),
        id="puuid-not-str"),
    pytest.param(json.dumps({"tracked_puuid": _TP, "lcu_match_detail": {
        "participantIdentities": [
            {"participantId": 1, "player": {"puuid": _TP}}],
        "participants": ["junk"]}}), id="participant-not-dict"),
    pytest.param(json.dumps({"tracked_puuid": _TP, "lcu_match_detail": {
        "participantIdentities": "junk", "participants": 7}}),
        id="rosters-not-lists"),
    pytest.param(json.dumps({"tracked_puuid": _TP, "lcu_match_detail": {
        "participantIdentities": {"a": 1}, "participants": {"b": 2}}}),
        id="rosters-are-dicts"),
    pytest.param(json.dumps(_detail(["junk"], queue_id=None)), id="stats-not-dict"),
    pytest.param(json.dumps(_detail("win", queue_id=None)), id="stats-is-str"),
]


@pytest.mark.parametrize("raw", _MALFORMED)
def test_malformed_blob_never_raises(raw):
    assert H._lcu_match_stats(raw) is None
    assert H._lcu_build_items(raw) == []
    assert H._lcu_win(raw) is None
    assert H._lcu_queue_subtype(raw) is None


def test_good_blob_characterization():
    raw = _good()
    assert H._lcu_build_items(raw) == [3078, 3047, 0, 0, 0, 0]
    assert H._lcu_win(raw) is True
    assert H._lcu_win(_good(False)) is False
    assert H._lcu_queue_subtype(raw) == "Mayhem"


def test_absent_stats_keeps_six_empty_slots():
    # Pre-audit behaviour kept: an identified player with no stats object
    # yields six empty slots, not the no-detail [].
    raw = json.dumps(_detail(None))
    assert H._lcu_build_items(raw) == [0] * 6
    assert H._lcu_win(raw) is None


def test_padded_puuid_still_matches():
    raw = json.dumps(_detail({"win": True, "item0": 1001}, puuid=" " + _TP + " "))
    assert H._lcu_build_items(raw) == [1001, 0, 0, 0, 0, 0]


def test_history_loader_survives_a_malformed_row(tmp_path):
    # _lcu_win is also the History loader's per-row win source.
    from dashboard import _context
    from dashboard import builders as B
    data = tmp_path / "data"
    data.mkdir()
    db = data / "match_history.db"
    conn = sqlite3.connect(str(db))
    conn.execute(
        "CREATE TABLE matches (id INTEGER PRIMARY KEY, timestamp TEXT,"
        " mode TEXT, champion TEXT, grade TEXT, kda_str TEXT,"
        " game_time_s INTEGER, kills INTEGER, deaths INTEGER,"
        " assists INTEGER, label TEXT, raw_data TEXT)")
    for i, raw in enumerate([json.dumps(_detail(["junk"])), _good()]):
        conn.execute(
            "INSERT INTO matches (timestamp, mode, champion, grade, kda_str,"
            " game_time_s, kills, deaths, assists, label, raw_data)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (f"2026-01-0{i + 1} 10:00:00", "ARAM", "Ahri", "A", "1/1/1",
             1500, 1, 1, 1, "", raw))
    conn.commit()
    conn.close()
    try:
        with mock.patch.object(B, "_APP_DIR", tmp_path):
            rows = B._load_match_rows()
    finally:
        conns = getattr(_context.DB_CONN_LOCAL, "conns", {})
        c = conns.pop(str(db), None)
        if c is not None:
            c.close()
    assert [r["win"] for r in rows] == [True, None]


# -- S144-T-2154: id coercion --------------------------------------------------------

def test_item_slots_junk_reads_as_empty():
    stats = {"item0": True, "item1": 12.7, "item2": -4, "item3": "abc",
             "item4": " 3078 ", "item5": 3047.0}
    assert H._lcu_build_items(json.dumps(_detail(stats))) == [
        0, 0, 0, 0, 3078, 3047]


def test_item_slots_overflow_values_read_as_empty():
    # json.dumps writes the Infinity / NaN tokens json.loads accepts back;
    # int() of an Infinity raised OverflowError, of 5000 digits ValueError.
    raw = json.dumps(_detail({
        "item0": float("inf"), "item1": float("nan"), "item2": "9" * 5000,
        "item3": 1e300, "item4": 99999999999, "item5": 6672}))
    assert "Infinity" in raw
    assert H._lcu_build_items(raw) == [0, 0, 0, 0, 0, 6672]


def test_item_slots_non_ascii_digits_are_not_ids():
    stats = {"item0": chr(0x661) + chr(0x662), "item1": 9}
    assert H._lcu_build_items(json.dumps(_detail(stats)))[:2] == [0, 9]


@pytest.mark.parametrize(("qid", "want"), [
    (450, "Classic"), (2400, "Mayhem"), ("450", "Classic"), (2400.0, "Mayhem"),
    (420, None), (True, None), ([2400], None), ({"q": 1}, None), (None, None),
    (450.5, None), ("Mayhem", None), (-450, None),
])
def test_queue_subtype_coercion(qid, want):
    assert H._lcu_queue_subtype(json.dumps(_detail({}, queue_id=qid))) == want


def test_queue_subtype_infinity_never_raises():
    raw = json.dumps({"lcu_match_detail": {"queueId": float("inf")}})
    assert H._lcu_queue_subtype(raw) is None


# -- S144-T-2155: win must be a real bool --------------------------------------------

@pytest.mark.parametrize("win", ["false", "Fail", "Win", 1, 0, [True], None])
def test_non_bool_win_is_unknown(win):
    assert H._lcu_win(json.dumps(_detail({"win": win}))) is None


# -- S144-T-2156 / 2157: the summary survives junk cells -----------------------------

def _summary_db(path: Path, rows) -> None:
    conn = sqlite3.connect(str(path))
    conn.execute(
        # Column affinities as core/match_db.py _SCHEMA declares them, so a
        # junk cell keeps the storage class the live store would give it.
        "CREATE TABLE matches ("
        "  id INTEGER PRIMARY KEY AUTOINCREMENT,"
        "  timestamp TEXT, mode TEXT, champion TEXT DEFAULT '',"
        "  grade TEXT DEFAULT '', game_time_s REAL DEFAULT 0,"
        "  kills INTEGER DEFAULT 0, deaths INTEGER DEFAULT 0,"
        "  assists INTEGER DEFAULT 0, cs INTEGER DEFAULT 0,"
        "  cs_per_min REAL DEFAULT 0, gold_per_min REAL DEFAULT 0,"
        "  kda_str TEXT DEFAULT '', label TEXT DEFAULT '', raw_data TEXT)")
    for row in rows:
        conn.execute(
            "INSERT INTO matches (timestamp, mode, champion, grade,"
            " game_time_s, kills, deaths, assists, cs, cs_per_min,"
            " gold_per_min, kda_str, label, raw_data)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", row)
    conn.commit()
    conn.close()


def _summary(tmp_path, rows, mode_filter=None):
    from dashboard import _context
    data = tmp_path / "data"
    data.mkdir()
    _summary_db(data / "match_history.db", rows)
    try:
        with mock.patch.object(H, "_get_lcu_for_rank", return_value=None), \
                mock.patch.object(H, "_APP_DIR", tmp_path):
            return H._build_home_summary(mode_filter)
    finally:
        conns = getattr(_context.DB_CONN_LOCAL, "conns", {})
        for k in [k for k in list(conns) if k.startswith(str(tmp_path))]:
            c = conns.pop(k, None)
            if c is not None:
                c.close()


def _now(sec):
    return datetime.now().strftime("%Y-%m-%d") + f" 0{sec}:00:00"


def _good_row(ts, champ="Ahri", grade="A"):
    return (ts, "ARAM", champ, grade, 1200, 5, 2, 7, 120, 6.0, 400.0,
            "5/2/7", "", _good())


def test_junk_numeric_cells_never_sink_the_summary(tmp_path):
    junk = (_now(2), "ARAM", "Lux", "B", "long", "abc", "1e999", "x",
            "lots", float("inf"), float("-inf"), None, None,
            json.dumps(_detail(["junk"])))
    out = _summary(tmp_path, [_good_row(_now(1)), junk])
    # Strict, like routes_history._encode: a NaN / inf would raise here.
    json.dumps(out, allow_nan=False)
    by_champ = {r["champion"]: r for r in out["recent"]}
    lux = by_champ["Lux"]
    assert (lux["duration_s"], lux["cs"], lux["cs_per_min"]) == (0, 0, 0.0)
    assert lux["kda"] == "0/0/0"
    assert lux["items"] == [] and lux["win"] is None
    assert by_champ["Ahri"]["items"] == [3078, 3047, 0, 0, 0, 0]
    assert by_champ["Ahri"]["win"] is True
    assert out["today"]["games"] == 2
    assert out["today"]["total_kda"] == "5/2/7"
    week = {r["champion"]: r for r in out["this_week"]}
    assert week["Lux"]["kills"] == 0 and week["Lux"]["cs_per_min"] == 0.0
    assert week["Ahri"]["cs_total"] == 120


def test_numeric_text_cells_still_count(tmp_path):
    row = (_now(1), "ARAM", "Ahri", "A", "1200", "5", "2", "7", "120",
           " 6.5 ", "400", None, "", None)
    out = _summary(tmp_path, [row])
    rec = out["recent"][0]
    assert (rec["duration_s"], rec["cs"], rec["cs_per_min"]) == (1200, 120, 6.5)
    assert rec["kda"] == "5/2/7"
    today_cs = [p["value"] for p in out["trends"]["cs_per_min"]][-1]
    assert today_cs == 6.5


def test_blob_text_cells_never_sink_the_summary(tmp_path):
    junk = (_now(2).encode(), b"ARAM", b"Zed", b"S", 900, 1, 1, 1, 10, 1.0,
            1.0, b"1/1/1", b"lbl", None)
    out = _summary(tmp_path, [_good_row(_now(1)), junk])
    json.dumps(out, allow_nan=False)
    assert all(isinstance(r["champion"], str) for r in out["recent"])
    assert all(r["champion"] != "Zed" for r in out["this_week"])


def test_week_best_grade_is_an_exact_lookup(tmp_path):
    rows = [_good_row(_now(1), champ="Ahri", grade="SA"),
            _good_row(_now(2), champ="Ahri", grade="B")]
    out = _summary(tmp_path, rows)
    assert out["this_week"][0]["best_grade"] == "B"


def test_week_best_grade_characterization(tmp_path):
    rows = [_good_row(_now(1), grade="B"), _good_row(_now(2), grade="S"),
            _good_row(_now(3), grade=None)]
    out = _summary(tmp_path, rows)
    assert out["this_week"][0]["best_grade"] == "S"


def test_trends_skip_inf_and_text_stats(tmp_path):
    rows = [_good_row(_now(1)),
            (_now(2), "ARAM", "Lux", "B", 900, 1, 1, 1, 10, float("inf"),
             "fast", "1/1/1", "", None)]
    out = _summary(tmp_path, rows)
    json.dumps(out, allow_nan=False)
    assert out["trends"]["cs_per_min"][-1]["value"] == 6.0
    assert out["trends"]["gold_per_min"][-1]["value"] == 400.0
