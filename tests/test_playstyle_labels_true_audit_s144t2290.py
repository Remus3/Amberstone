"""True-audit of core/playstyle_labels.py (s144 cycle 575, S144-T-2290..2293).

The module backs GET /api/playstyle-labels (dashboard/routes_playstyle_labels.py)
and promises: read-only, never raises, self-relative labels over the
player's own games. Each test below was RED on the pre-fix module.

- S144-T-2290: the read-only URI was the raw f-string ``file:{path}?mode=ro``.
  A '#' in the db path ended the path (the database read as empty) and a
  '%xx' decoded, so a different file was opened (the S144-T-2114 sibling).
- S144-T-2291: stored rows were coerced with int() / float(). Non-numeric
  text or an infinite REAL raised out of the "never raises" function, a
  fractional or negative count was truncated or kept, one infinite or
  out-of-range kp poisoned the baseline kp for every champion, a NULL or
  text champion id made the final sort raise TypeError on a games tie, and
  a BLOB champion name reached the JSON body (the route answered 500).
- S144-T-2292: a remake or an unknown result was counted as a played game
  (NULL win read as a loss), against the RM-610 resolved denominator every
  other personal-WR builder uses (core.resolved_wr.classify).
- S144-T-2293: arguments were not validated. A str queue filter was read one
  character at a time, a junk / huge / bool queue id raised or matched a
  real queue, a str min_games raised, and a NaN / negative rel_threshold
  produced a NaN payload or labelled every champion. An unreadable db read
  as an empty corpus (ok True, n 0) instead of a degraded payload.
"""
from __future__ import annotations

import json
import math
import sqlite3
from pathlib import Path

import pytest

from core import playstyle_labels as pl

_COLS = ("tracked_champion_id, tracked_champion_name, tracked_win, "
         "tracked_kills, tracked_deaths, tracked_assists, tracked_kp, "
         "queue_id, game_duration_s")


def _make_db(path: Path, rows) -> Path:
    """rows: (cid, name, win, k, d, a, kp[, queue[, duration_s]])."""
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    conn.execute(
        "CREATE TABLE matches ("
        "tracked_champion_id INTEGER, tracked_champion_name TEXT,"
        "tracked_win INTEGER, tracked_kills INTEGER, tracked_deaths INTEGER,"
        "tracked_assists INTEGER, tracked_kp INTEGER, queue_id INTEGER,"
        "game_duration_s INTEGER)")
    for r in rows:
        full = tuple(r) + (450, 1500)[len(r) - 7:] if len(r) < 9 else tuple(r)
        conn.execute(f"INSERT INTO matches ({_COLS}) VALUES (?,?,?,?,?,?,?,?,?)",
                     full)
    conn.commit()
    conn.close()
    return path


def _good(cid=1, name="Aatrox", win=1, k=5, d=5, a=5, kp=50):
    return (cid, name, win, k, d, a, kp)


def _strict(payload) -> str:
    # The route serves strict JSON; NaN / Infinity / bytes must not survive.
    return json.dumps(payload, allow_nan=False)


# ---------------------------------------------------------------- S144-T-2290

def test_hash_in_db_path_still_reads_the_db(tmp_path):
    db = _make_db(tmp_path / "a#b" / "rewind.db", [_good() for _ in range(3)])
    out = pl.compute_playstyle_labels(db_path=db)
    assert out["ok"] is True
    assert out["n"] == 3


def test_percent_in_db_path_does_not_open_a_different_file(tmp_path):
    real = _make_db(tmp_path / "a%23b" / "rewind.db",
                    [_good() for _ in range(3)])
    # The decoy sits where '%23' decodes to: the pre-fix URI opened it.
    _make_db(tmp_path / "a#b" / "rewind.db", [_good()])
    out = pl.compute_playstyle_labels(db_path=real)
    assert out["n"] == 3


# ---------------------------------------------------------------- S144-T-2291

@pytest.mark.parametrize("bad", [
    {"k": "abc"}, {"d": "abc"}, {"a": "x"},
    {"k": float("inf")}, {"d": float("-inf")},
    {"k": 2.5}, {"a": 0.5},
    {"k": -1}, {"d": -3},
    {"k": b"5"},
])
def test_junk_kda_row_is_skipped_not_raised_or_truncated(tmp_path, bad):
    rows = [_good() for _ in range(5)] + [_good(**bad)]
    out = pl.compute_playstyle_labels(db_path=_make_db(tmp_path / "x.db", rows))
    assert out["ok"] is True
    assert out["n"] == 5
    assert out["rows_skipped"] == 1
    assert out["champions"][0]["games"] == 5
    _strict(out)


def test_integral_real_kda_still_reads(tmp_path):
    rows = [_good(k=4.0, d=2.0, a=6.0) for _ in range(5)]
    out = pl.compute_playstyle_labels(db_path=_make_db(tmp_path / "x.db", rows))
    assert out["n"] == 5
    assert out["rows_skipped"] == 0
    assert out["baseline"]["kills"] == 4.0


@pytest.mark.parametrize("bad_kp", [float("inf"), float("-inf"), 250, -5,
                                    "abc", b"50", 100.5])
def test_junk_kp_drops_from_kp_means_only(tmp_path, bad_kp):
    rows = [_good(kp=40) for _ in range(5)] + [_good(kp=bad_kp)]
    out = pl.compute_playstyle_labels(db_path=_make_db(tmp_path / "x.db", rows))
    assert out["ok"] is True
    assert out["n"] == 6
    assert out["baseline"]["kp"] == 40.0
    assert out["champions"][0]["means"]["kp"] == 40.0
    _strict(out)


def test_kp_bounds_are_inclusive(tmp_path):
    rows = [_good(kp=0), _good(kp=100), _good(kp=50.5)]
    out = pl.compute_playstyle_labels(db_path=_make_db(tmp_path / "x.db", rows))
    assert out["baseline"]["kp"] == round((0 + 100 + 50.5) / 3, 3)


@pytest.mark.parametrize("bad_cid", [None, "abc", 0, -7, 7.5, b"7"])
def test_unusable_champion_id_row_is_skipped(tmp_path, bad_cid):
    # One game each, so the pre-fix sort compared the two ids on a tie.
    rows = [_good(cid=bad_cid), _good(cid=7, name="Ahri")]
    out = pl.compute_playstyle_labels(db_path=_make_db(tmp_path / "x.db", rows))
    assert out["ok"] is True
    assert [c["champion_id"] for c in out["champions"]] == [7]
    assert out["rows_skipped"] == 1
    _strict(out)


def test_integral_real_champion_id_reads_as_int(tmp_path):
    rows = [_good(cid=7.0), _good(cid=7)]
    out = pl.compute_playstyle_labels(db_path=_make_db(tmp_path / "x.db", rows))
    assert len(out["champions"]) == 1
    champ = out["champions"][0]
    assert champ["games"] == 2
    assert type(champ["champion_id"]) is int


def test_blob_champion_name_reads_as_empty(tmp_path):
    # TEXT affinity stores a number as text, so a BLOB is the one non-text
    # name a TEXT column can hold; json.dumps refused it (route 500).
    rows = [_good(name=b"Ahri")]
    out = pl.compute_playstyle_labels(db_path=_make_db(tmp_path / "x.db", rows))
    assert out["champions"][0]["champion_name"] == ""
    _strict(out)


@pytest.mark.parametrize("bad_name", [5, 2.5, b"Ahri"])
def test_non_text_champion_name_from_untyped_column_reads_as_empty(
        tmp_path, bad_name):
    # A column without type affinity keeps an int / REAL name as a number.
    db = tmp_path / "x.db"
    conn = sqlite3.connect(str(db))
    conn.execute(
        "CREATE TABLE matches (tracked_champion_id INTEGER,"
        " tracked_champion_name, tracked_win INTEGER,"
        " tracked_kills INTEGER, tracked_deaths INTEGER,"
        " tracked_assists INTEGER, tracked_kp INTEGER, queue_id INTEGER)")
    conn.execute("INSERT INTO matches VALUES (1,?,1,5,5,5,50,450)",
                 (bad_name,))
    conn.commit()
    conn.close()
    out = pl.compute_playstyle_labels(db_path=db)
    assert out["champions"][0]["champion_name"] == ""
    _strict(out)


def test_later_text_name_still_fills_an_empty_one(tmp_path):
    rows = [_good(name=b"x"), _good(name="Aatrox")]
    out = pl.compute_playstyle_labels(db_path=_make_db(tmp_path / "x.db", rows))
    assert out["champions"][0]["champion_name"] == "Aatrox"


# ---------------------------------------------------------------- S144-T-2292

def test_remake_is_not_a_played_game(tmp_path):
    rows = [_good(win=1, k=6, d=2, a=8) + (450, 1500) for _ in range(5)]
    rows += [_good(win=0, k=0, d=0, a=0) + (450, 200) for _ in range(5)]
    out = pl.compute_playstyle_labels(db_path=_make_db(tmp_path / "x.db", rows))
    assert out["n"] == 5
    assert out["unresolved"] == 5
    assert out["overall_wins"] == 5
    champ = out["champions"][0]
    assert champ["games"] == 5
    assert champ["wins"] == 5
    assert champ["means"]["kills"] == 6.0


@pytest.mark.parametrize("win", [None, 2, "maybe"])
def test_unknown_result_is_not_a_loss(tmp_path, win):
    rows = [_good(win=1) for _ in range(5)] + [_good(win=win)]
    out = pl.compute_playstyle_labels(db_path=_make_db(tmp_path / "x.db", rows))
    assert out["n"] == 5
    assert out["unresolved"] == 1
    assert out["champions"][0]["wins"] == 5
    assert out["champions"][0]["games"] == 5


def test_db_without_duration_column_judges_on_result_only(tmp_path):
    db = tmp_path / "x.db"
    conn = sqlite3.connect(str(db))
    conn.execute(
        "CREATE TABLE matches (tracked_champion_id INTEGER,"
        " tracked_champion_name TEXT, tracked_win INTEGER,"
        " tracked_kills INTEGER, tracked_deaths INTEGER,"
        " tracked_assists INTEGER, tracked_kp INTEGER, queue_id INTEGER)")
    conn.executemany("INSERT INTO matches VALUES (1,'Aatrox',?,5,5,5,50,450)",
                     [(1,), (0,), (None,)])
    conn.commit()
    conn.close()
    out = pl.compute_playstyle_labels(db_path=db)
    assert out["n"] == 2
    assert out["unresolved"] == 1
    assert out["overall_wins"] == 1


# ---------------------------------------------------------------- S144-T-2293

def _db5(tmp_path):
    rows = [_good(k=5, d=5, a=5) + (450,) for _ in range(5)]
    rows += [_good(cid=2, name="Ahri") + (420,) for _ in range(5)]
    return _make_db(tmp_path / "x.db", rows)


@pytest.mark.parametrize("queue_ids", [
    "450", b"450", {450: 1}, ["abc"], [2 ** 70], [-1], [True], [450.0],
    [450, None], 450, list(range(65)),
])
def test_junk_queue_filter_is_refused(tmp_path, queue_ids):
    out = pl.compute_playstyle_labels(db_path=_db5(tmp_path),
                                      queue_ids=queue_ids)
    assert out == {"ok": False, "source": "invalid_argument",
                   "error": "queue_ids"}


def test_valid_queue_filters_still_work(tmp_path):
    db = _db5(tmp_path)
    assert pl.compute_playstyle_labels(db_path=db, queue_ids=[450])["n"] == 5
    assert pl.compute_playstyle_labels(db_path=db,
                                       queue_ids=(450, 420, 450))["n"] == 10
    assert pl.compute_playstyle_labels(db_path=db,
                                       queue_ids=iter([420]))["n"] == 5
    empty = pl.compute_playstyle_labels(db_path=db, queue_ids=[])
    assert empty["ok"] is True
    assert empty["n"] == 0


@pytest.mark.parametrize("min_games", ["5", 2.5, -1, True, None])
def test_junk_min_games_is_refused(tmp_path, min_games):
    out = pl.compute_playstyle_labels(db_path=_db5(tmp_path),
                                      min_games=min_games)
    assert out == {"ok": False, "source": "invalid_argument",
                   "error": "min_games"}


@pytest.mark.parametrize("rel", [float("nan"), float("inf"), -0.1, True,
                                 "0.2", None])
def test_junk_rel_threshold_is_refused(tmp_path, rel):
    out = pl.compute_playstyle_labels(db_path=_db5(tmp_path),
                                      rel_threshold=rel)
    assert out == {"ok": False, "source": "invalid_argument",
                   "error": "rel_threshold"}


def test_integral_rel_threshold_and_zero_min_games_still_read(tmp_path):
    out = pl.compute_playstyle_labels(db_path=_db5(tmp_path),
                                      rel_threshold=1, min_games=0)
    assert out["ok"] is True
    assert out["rel_threshold"] == 1
    assert out["min_games"] == 0


def test_junk_conn_is_refused(tmp_path):
    out = pl.compute_playstyle_labels(db_path=_db5(tmp_path), conn="x")
    assert out == {"ok": False, "source": "invalid_argument", "error": "conn"}


def test_junk_db_path_is_refused():
    out = pl.compute_playstyle_labels(db_path=12345)
    assert out == {"ok": False, "source": "invalid_argument",
                   "error": "db_path"}


def test_unreadable_db_is_degraded_not_an_empty_corpus(tmp_path):
    db = tmp_path / "x.db"
    db.write_bytes(b"this is not a sqlite database, " * 64)
    out = pl.compute_playstyle_labels(db_path=db)
    assert out == {"ok": False, "source": "unavailable", "error": "query"}


def test_db_without_matches_table_is_degraded(tmp_path):
    db = tmp_path / "x.db"
    sqlite3.connect(str(db)).close()
    out = pl.compute_playstyle_labels(db_path=db)
    assert out == {"ok": False, "source": "unavailable", "error": "query"}


def test_injected_conn_is_not_closed(tmp_path):
    conn = sqlite3.connect(str(_db5(tmp_path)))
    try:
        out = pl.compute_playstyle_labels(conn=conn)
        assert out["n"] == 10
        conn.execute("SELECT 1").fetchone()
    finally:
        conn.close()


def test_absent_db_is_still_ok_and_empty(tmp_path):
    out = pl.compute_playstyle_labels(db_path=tmp_path / "missing.db")
    assert out["ok"] is True
    assert out["n"] == 0
    assert out["champions"] == []
    assert out["rows_skipped"] == 0
    assert out["unresolved"] == 0
    assert math.isfinite(out["overall_wr"])
