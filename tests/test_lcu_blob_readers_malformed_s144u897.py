"""S144-U-897 - one malformed raw_data blob never takes a match list down.

The History, Session and Home views read each match row's stored
``raw_data`` blob through the ``dashboard/builders_home.py`` readers
(``_lcu_win`` via ``_lcu_match_stats``, ``_lcu_build_items``,
``_lcu_queue_subtype``). Each one guarded only the ``json.loads`` call and
then trusted the parsed SHAPE: a blob that parsed to a JSON array, or a
detail whose lists held a non-object, raised AttributeError / TypeError /
ValueError. ``_load_match_rows`` and ``_build_home_summary`` catch only
``sqlite3.Error``, so that one row's exception escaped the whole build and
the route answered 500: History, Session or Home went blank for every
match, not just the bad one (found by the S144-U-896 pin's first draft).

Measured read-only on the local match store, 2026-12-16: 354 non-TFT
rows, every blob a JSON object, every stored stats.win a bool and every
stats.itemN an int - so no stored row trips this today. The pin is a
latent-shape contract: a bad shape at any level reads as "unknown" for
that row (win None, items [], subtype None) and the other rows still
build.

No gitignored data is read - every DB here is a throwaway temp file.
"""
from __future__ import annotations

import json
import sqlite3
from unittest import mock

import pytest

P = "tracked-puuid-synthetic"


def _ident(pid, puuid):
    return {"participantId": pid, "player": {"puuid": puuid}}


def _part(pid, win, items=(3031, 3006, 0, 0, 0, 0)):
    stats = {"win": win}
    for i, it in enumerate(items):
        stats[f"item{i}"] = it
    return {"participantId": pid, "stats": stats}


def _blob(detail=None, puuid=P, **extra):
    if detail is None:
        detail = {
            "queueId": 2400,
            "gameMode": "KIWI",
            "participantIdentities": [_ident(1, "someone-else"), _ident(2, puuid)],
            "participants": [_part(1, False), _part(2, True)],
        }
    out = {"tracked_puuid": puuid, "lcu_match_detail": detail}
    out.update(extra)
    return json.dumps(out)


def _detail(**over):
    d = {
        "queueId": 2400,
        "participantIdentities": [_ident(1, "someone-else"), _ident(2, P)],
        "participants": [_part(1, False), _part(2, True)],
    }
    d.update(over)
    return d


# Blobs that parse as JSON but carry a shape the walk cannot use. Each must
# read as unknown, never raise.
UNUSABLE = {
    "top-level array": "[1, 2]",
    "top-level number": "7",
    "top-level string": '"KIWI"',
    "top-level null": "null",
    "top-level true": "true",
    "detail is an array": json.dumps({"tracked_puuid": P, "lcu_match_detail": [1]}),
    "detail is a string": json.dumps({"tracked_puuid": P, "lcu_match_detail": "x"}),
    "puuid is a number": _blob(puuid=7),
    "puuid is an object": json.dumps(
        {"tracked_puuid": {"a": 1}, "lcu_match_detail": _detail()}),
    "identities is an object": _blob(_detail(participantIdentities={"a": 1})),
    "participants is an object": _blob(_detail(participants={"a": 1})),
    "identities is a string": _blob(_detail(participantIdentities="abc")),
    "player is a string": _blob(_detail(participantIdentities=[
        {"participantId": 2, "player": "x"}])),
    "stats is an array": _blob(_detail(participants=[
        {"participantId": 2, "stats": [1]}])),
    "stats is a string": _blob(_detail(participants=[
        {"participantId": 2, "stats": "won"}])),
}


@pytest.mark.parametrize("raw", list(UNUSABLE.values()), ids=list(UNUSABLE))
def test_unusable_shape_reads_as_unknown(raw):
    from dashboard.builders_home import (
        _lcu_build_items, _lcu_match_stats, _lcu_queue_subtype, _lcu_win)

    assert _lcu_win(raw) is None
    assert _lcu_build_items(raw) == []
    stats = _lcu_match_stats(raw)
    assert stats is None or stats == {}
    sub = _lcu_queue_subtype(raw)
    # Only the detail-is-usable rows may still name their queue.
    assert sub in (None, "Mayhem")


def test_queue_subtype_survives_a_non_object_detail():
    from dashboard.builders_home import _lcu_queue_subtype

    for raw in ("[1]", "7", "null",
                json.dumps({"lcu_match_detail": [2400]}),
                json.dumps({"lcu_match_detail": "2400"})):
        assert _lcu_queue_subtype(raw) is None, raw
    assert _lcu_queue_subtype(_blob()) == "Mayhem"


def test_junk_entries_are_skipped_not_fatal():
    # A non-object entry beside the real ones is skipped: the tracked
    # player's row still resolves.
    from dashboard.builders_home import _lcu_build_items, _lcu_win

    raw = _blob(_detail(
        participantIdentities=[7, "x", None, _ident(1, "someone-else"),
                               {"participantId": 3, "player": None},
                               _ident(2, P)],
        participants=[None, "x", [2], _part(1, False), _part(2, True)],
    ))
    assert _lcu_win(raw) is True
    assert _lcu_build_items(raw) == [3031, 3006, 0, 0, 0, 0]


def test_a_bad_item_slot_reads_empty_and_keeps_the_others():
    from dashboard.builders_home import _lcu_build_items

    raw = _blob(_detail(participants=[
        _part(2, True, items=(3031, "abc", [1], {"x": 1}, None, 3006))]))
    assert _lcu_build_items(raw) == [3031, 0, 0, 0, 0, 3006]
    # Strings int() refuses even though str.isdigit() passes them (a
    # superscript two, an over-long digit run), an infinite float, and a
    # numeric string / integral float that still read as their id.
    raw = _blob(_detail(participants=[_part(
        2, True, items=("\u00b2", "9" * 5000, 1e999, "3031", 3006.0, True))]))
    assert _lcu_build_items(raw) == [0, 0, 0, 3031, 3006, 0]


def test_queue_subtype_survives_an_infinite_queue_id():
    from dashboard.builders_home import _lcu_queue_subtype

    raw = _blob(_detail(queueId=1e999))
    assert '"queueId": Infinity' in raw
    assert _lcu_queue_subtype(raw) is None


@pytest.mark.parametrize("win", ["false", "true", 0, 1, [True], {"a": 1}])
def test_win_that_is_not_a_bool_reads_unknown(win):
    # The store holds bools only (2272 of 2272 measured). A string "false"
    # used to read as a WIN through bool("false"); a non-bool is unknown.
    from dashboard.builders_home import _lcu_win

    raw = _blob(_detail(participants=[_part(2, win)]))
    assert _lcu_win(raw) is None


def test_good_blob_still_resolves():
    from dashboard.builders_home import (
        _lcu_build_items, _lcu_queue_subtype, _lcu_win)

    assert _lcu_win(_blob()) is True
    assert _lcu_win(_blob(_detail(participants=[_part(2, False)]))) is False
    assert _lcu_build_items(_blob()) == [3031, 3006, 0, 0, 0, 0]
    assert _lcu_queue_subtype(_blob()) == "Mayhem"


# ------------------------------------------------------- whole-view builds

def _make_db(path, rows):
    conn = sqlite3.connect(str(path))
    conn.execute(
        "CREATE TABLE matches (id INTEGER PRIMARY KEY AUTOINCREMENT,"
        " timestamp TEXT, mode TEXT, champion TEXT, grade TEXT,"
        " game_time_s INTEGER, kills INTEGER, deaths INTEGER, assists INTEGER,"
        " cs INTEGER, cs_per_min REAL, kda_str TEXT, label TEXT,"
        " raw_data TEXT)")
    for ts, raw in rows:
        conn.execute(
            "INSERT INTO matches (timestamp, mode, champion, grade, game_time_s,"
            " kills, deaths, assists, cs, cs_per_min, kda_str, label, raw_data)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (ts, "ARAM", "Lux", "A", 1500, 5, 3, 7, 30, 1.2, "5/3/7", "", raw))
    conn.commit()
    conn.close()


# Newest first: the good row is the newest so it lands in Home's Recent 3,
# and the two bad rows sit beside it in the same session.
ROWS = [
    ("2026-06-19 23:00:00", _blob()),
    ("2026-06-19 22:20:00", "[1, 2]"),
    ("2026-06-19 21:40:00", _blob(_detail(participants=[
        {"participantId": 2, "stats": [1]}]))),
]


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


def test_history_and_session_build_with_a_bad_row(tmp_path):
    import dashboard.builders as B

    def build():
        return (B._load_match_rows(), B._build_history("all"),
                B._build_session_summary())

    rows, hist, summary = _with_db(tmp_path, B, build)
    assert [r["win"] for r in rows] == [True, None, None]
    listed = [m for s in hist["sessions"] for m in s["matches"]]
    assert len(listed) == len(ROWS)
    assert summary.get("games") == len(ROWS)


def test_home_recent_builds_with_a_bad_row(tmp_path):
    import dashboard.builders_home as H

    with mock.patch.object(H, "_get_lcu_for_rank", return_value=None):
        out = _with_db(tmp_path, H, H._build_home_summary)
    recent = out.get("recent") or []
    assert [r["win"] for r in recent] == [True, None, None]
    assert [r["items"] for r in recent] == [[3031, 3006, 0, 0, 0, 0], [], []]
    assert [r["mode_subtype"] for r in recent] == ["Mayhem", None, "Mayhem"]
