"""S144-T-1127..1133 - the temporal adaptation analyses read every stored row safely and window by instant.

``coaches/adaptation_hint_temporal.py`` backs ``GET /api/time-of-day``, ``/api/day-of-week``, ``/api/duration`` (the
supervisor HTTP handler does not catch a raise from them) and three sections of the coaching digest. Findings, each
pinned below:

* S144-T-1127: a BLOB ``started_at`` raised TypeError (``bytes.replace`` with str args) and a pre-1970 or year-1 /
  year-9999 stamp raised OSError out of ``astimezone()`` on Windows, taking the whole analysis down. Such a row is now
  skipped.
* S144-T-1128: a naive ``started_at`` was read as LOCAL time; the mode DBs store UTC (the ingest reads a naive stamp as
  UTC), so it landed in the wrong hour / weekday bucket by the local offset.
* S144-T-1129: ``since_iso`` was string-compared with ``started_at``. ``_parse_since`` returns a local-offset stamp
  ("...-06:00" on this box) while every stored stamp is "+00:00", so up to the offset's hours of games before the
  window were counted (or after it dropped, for a positive offset). Rows are now windowed by their UTC instant; a
  naive ``since`` is local wall-clock (what ``today`` means) and an unparseable one admits no game, as the string
  compare did for alphabetic junk.
* S144-T-1130: results follow the RM-610 rule through ``core.resolved_wr.classify``: a remake (1-299 s) is not a
  game, a win, a loss or a KDA sample (42 live ARAM rows); an unknown result is still a game but not a record; "1"
  text is a win.
* S144-T-1131: a TEXT kills / deaths / assists cell raised TypeError; a negative, fractional or infinite value was
  summed (inf made ``kda_ratio`` inf, which is not strict JSON). Only non-negative whole numbers are a KDA sample.
* S144-T-1132: a BLOB ``duration_sec`` (b"1500") was tiered through ``int(bytes)``; a ``min_games`` that is not an
  int raised TypeError at the insight compare and now falls back to the default 3.
* S144-T-1133: a mode DB that vanished after ``_db``'s exists() check was re-created as an empty file by a plain
  ``sqlite3.connect``; it now opens as a URI ``mode=rw`` (never create), and a '#' / '%' in the path still opens the
  right file.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from coaches import adaptation_hint
from coaches import adaptation_hint_temporal as tmod

_SCHEMA = (
    "CREATE TABLE matches (match_id INTEGER PRIMARY KEY, started_at TEXT, champion TEXT, duration_sec INTEGER, "
    "win INTEGER, kills INTEGER, deaths INTEGER, assists INTEGER)"
)

_TIMED = ("time_of_day_analysis", "day_of_week_analysis")
_ALL = ("time_of_day_analysis", "day_of_week_analysis", "duration_analysis")


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(adaptation_hint, "DB_DIR", tmp_path)
    path = tmp_path / "aram.db"
    conn = sqlite3.connect(path)
    try:
        conn.execute(_SCHEMA)
        conn.commit()
    finally:
        conn.close()
    return path


def _add(path, started_at="2026-06-01T12:00:00+00:00", win=1, duration=1500, k=5, d=2, a=7, champion="Ahri"):
    conn = sqlite3.connect(path)
    try:
        conn.execute(
            "INSERT INTO matches (started_at, champion, duration_sec, win, kills, deaths, assists) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (started_at, champion, duration, win, k, d, a),
        )
        conn.commit()
    finally:
        conn.close()


def _run(name, **kwargs):
    return getattr(tmod, name)(mode="aram", min_games=1, **kwargs)


def _bucket_with_games(out):
    return [b for b in out["buckets"] if b["games"]]


def _local(stamp):
    return datetime.fromisoformat(stamp).astimezone()


# -- S144-T-1127: a started_at the parser cannot place is skipped, never raised ----------------------------------


@pytest.mark.parametrize("name", _TIMED)
def test_blob_started_at_is_skipped_not_raised(db, name):
    _add(db)
    _add(db, started_at=b"2026-06-01T12:00:00Z")
    out = _run(name)
    assert out["total_games"] == 1


@pytest.mark.parametrize("stamp", ["1960-01-01T00:00:00+00:00", "0001-01-01T00:00:00+00:00",
                                   "9999-12-31T23:59:00+00:00"])
@pytest.mark.parametrize("name", _TIMED)
def test_out_of_range_started_at_never_raises(db, name, stamp):
    # Windows localtime() refuses a pre-1970 or edge-year instant with OSError; elsewhere the 1960 row may place.
    _add(db)
    _add(db, started_at=stamp)
    out = _run(name)
    assert out["total_games"] in (1, 2)
    assert sum(b["games"] for b in out["buckets"]) == out["total_games"]


# -- S144-T-1128: a naive started_at is UTC, like every stored stamp ------------------------------------------------


def test_naive_started_at_lands_in_the_same_hour_and_weekday_as_its_utc_twin(db):
    _add(db, started_at="2026-06-03T02:30:00")
    _add(db, started_at="2026-06-03T02:30:00+00:00")
    want = _local("2026-06-03T02:30:00+00:00")
    tod = _run("time_of_day_analysis")
    assert [(b["hour"], b["games"]) for b in _bucket_with_games(tod)] == [(want.hour, 2)]
    dow = _run("day_of_week_analysis")
    assert [(b["weekday"], b["games"]) for b in _bucket_with_games(dow)] == [(want.weekday(), 2)]


def test_z_suffix_is_utc(db):
    _add(db, started_at="2026-06-03T02:30:00Z")
    want = _local("2026-06-03T02:30:00+00:00")
    tod = _run("time_of_day_analysis")
    assert [b["hour"] for b in _bucket_with_games(tod)] == [want.hour]


# -- S144-T-1129: the since window compares instants, not strings ---------------------------------------------------


@pytest.mark.parametrize("name", _ALL)
def test_since_with_a_negative_offset_drops_games_before_it(db, name):
    _add(db, started_at="2026-06-01T03:00:00+00:00", win=0)   # 2026-05-31 21:00 at -06:00: before the window
    _add(db, started_at="2026-06-01T07:00:00+00:00", win=1)   # 01:00 at -06:00: inside
    out = _run(name, since_iso="2026-06-01T00:00:00-06:00")
    assert out["total_games"] == 1
    assert sum(b["wins"] for b in out["buckets"]) == 1
    assert out["since"] == "2026-06-01T00:00:00-06:00"


@pytest.mark.parametrize("name", _ALL)
def test_since_with_a_positive_offset_keeps_games_after_it(db, name):
    _add(db, started_at="2026-06-01T02:00:00+00:00")           # after 00:00Z = the window start
    _add(db, started_at="2026-05-31T23:00:00+00:00")           # before
    out = _run(name, since_iso="2026-06-01T05:00:00+05:00")
    assert out["total_games"] == 1


@pytest.mark.parametrize("name", _ALL)
def test_naive_since_is_local_wall_clock(db, name):
    start = datetime.fromisoformat("2026-06-01T00:00:00").astimezone().astimezone(timezone.utc)
    _add(db, started_at=(start - timedelta(hours=1)).isoformat())
    _add(db, started_at=(start + timedelta(hours=1)).isoformat())
    out = _run(name, since_iso="2026-06-01T00:00:00")
    assert out["total_games"] == 1


@pytest.mark.parametrize("name", _ALL)
def test_since_equal_to_a_start_includes_it(db, name):
    _add(db, started_at="2026-06-01T06:00:00+00:00")
    out = _run(name, since_iso="2026-06-01T00:00:00-06:00")
    assert out["total_games"] == 1


@pytest.mark.parametrize("since", ["yesterday", "not a date"])
@pytest.mark.parametrize("name", _ALL)
def test_unparseable_since_admits_no_game(db, name, since):
    _add(db)
    out = _run(name, since_iso=since)
    assert out["total_games"] == 0
    assert out["since"] == since


@pytest.mark.parametrize("since", [None, ""])
@pytest.mark.parametrize("name", _ALL)
def test_no_since_admits_every_game(db, name, since):
    _add(db, started_at="2021-01-01T00:00:00+00:00")
    _add(db)
    assert _run(name, since_iso=since)["total_games"] == 2


def test_duration_without_since_does_not_need_a_readable_started_at(db):
    _add(db, started_at=b"junk")
    _add(db, started_at="")
    out = _run("duration_analysis")
    assert out["total_games"] == 2


# -- S144-T-1130: RM-610 - a remake is not a game; an unknown result is a game but not a record ---------------------


@pytest.mark.parametrize("name", _ALL)
def test_remake_is_not_a_game(db, name):
    _add(db, win=1, duration=120, k=20, d=0, a=20)
    _add(db, win=0, duration=1500, k=1, d=4, a=3)
    out = _run(name)
    assert out["total_games"] == 1
    played = _bucket_with_games(out)
    assert [(b["wins"], b["losses"], b["kda_sample"], b["kda_ratio"]) for b in played] == [(0, 1, 1, 1.0)]


@pytest.mark.parametrize("name", _ALL)
def test_unknown_result_is_a_game_but_not_a_record(db, name):
    _add(db, win=None)
    _add(db, win=2)
    out = _run(name)
    assert out["total_games"] == 2
    played = _bucket_with_games(out)
    assert [(b["games"], b["wins"], b["losses"], b["win_rate"], b["kda_sample"]) for b in played] == [
        (2, 0, 0, None, 2)
    ]
    assert out["best"] is None and out["worst"] is None


@pytest.mark.parametrize("name", _ALL)
def test_unknown_duration_is_not_a_remake_for_the_clock_views(db, name):
    _add(db, duration=None, win=1)
    out = _run(name)
    # duration_analysis needs a duration to tier the game; the two clock views keep it.
    assert out["total_games"] == (0 if name == "duration_analysis" else 1)


def test_text_win_one_counts_as_a_win(db):
    conn = sqlite3.connect(db)
    try:
        conn.execute("DROP TABLE matches")
        conn.execute("CREATE TABLE matches (started_at TEXT, duration_sec INTEGER, win, kills INTEGER, "
                     "deaths INTEGER, assists INTEGER, champion TEXT)")
        conn.execute("INSERT INTO matches VALUES ('2026-06-01T12:00:00+00:00', 1500, '1', 1, 1, 1, 'Ahri')")
        conn.commit()
    finally:
        conn.close()
    for name in _ALL:
        out = _run(name)
        assert out["total_games"] == 1
        assert sum(b["wins"] for b in out["buckets"]) == 1, name


# -- S144-T-1131: only non-negative whole numbers are a KDA sample --------------------------------------------------


@pytest.mark.parametrize("bad", ["x", b"5", -3, 2.5, float("inf"), float("-inf")])
@pytest.mark.parametrize("name", _ALL)
def test_bad_kda_cell_is_not_a_sample(db, name, bad):
    _add(db, k=bad)
    _add(db, k=4, d=2, a=6)
    out = _run(name)
    assert out["total_games"] == 2
    played = _bucket_with_games(out)
    assert [(b["games"], b["kda_sample"], b["kda_ratio"]) for b in played] == [(2, 1, 5.0)]
    json.dumps(out, allow_nan=False)


@pytest.mark.parametrize("name", _ALL)
def test_integral_real_kda_is_a_sample(db, name):
    _add(db, k=4.0, d=2.0, a=6.0)
    played = _bucket_with_games(_run(name))
    assert [(b["kda_sample"], b["kda_ratio"]) for b in played] == [(1, 5.0)]


@pytest.mark.parametrize("name", _ALL)
def test_null_kda_is_not_a_sample(db, name):
    _add(db, k=None)
    played = _bucket_with_games(_run(name))
    assert [(b["games"], b["kda_sample"], b["kda_ratio"]) for b in played] == [(1, 0, None)]


def test_kda_columns_absent_still_counts_games(db):
    conn = sqlite3.connect(db)
    try:
        conn.execute("DROP TABLE matches")
        conn.execute("CREATE TABLE matches (started_at TEXT, champion TEXT, duration_sec INTEGER, win INTEGER)")
        conn.execute("INSERT INTO matches VALUES ('2026-06-01T12:00:00+00:00', 'Ahri', 1500, 1)")
        conn.commit()
    finally:
        conn.close()
    for name in _ALL:
        played = _bucket_with_games(_run(name))
        assert [(b["games"], b["wins"], b["kda_sample"]) for b in played] == [(1, 1, 0)], name


# -- S144-T-1132: duration and argument shapes ---------------------------------------------------------------------


@pytest.mark.parametrize("bad", [b"1500", "1500x", 0, -60, 0.5, float("nan")])
def test_duration_that_is_not_a_positive_number_is_not_tiered(db, bad):
    _add(db, duration=bad)
    _add(db, duration=1500)
    out = _run("duration_analysis")
    assert out["total_games"] == 1


def test_real_duration_is_truncated_into_its_tier(db):
    _add(db, duration=899.9)
    _add(db, duration=900.0)
    by_tier = {b["tier"]: b["games"] for b in _run("duration_analysis")["buckets"]}
    assert by_tier["stomp"] == 1 and by_tier["quick"] == 1


@pytest.mark.parametrize("bad", [None, "3", 2.5])
@pytest.mark.parametrize("name", _ALL)
def test_min_games_not_an_int_falls_back_to_three(db, name, bad):
    for _ in range(3):
        _add(db)
    out = getattr(tmod, name)(mode="aram", min_games=bad)
    assert [b["insight"] for b in out["buckets"] if b["games"]] == [True]


def test_champion_filter_reads_only_that_champion(db):
    _add(db, champion="Ahri")
    _add(db, champion="Jinx")
    _add(db, champion=None)
    out = tmod.duration_analysis(mode="aram", champion="Jinx", min_games=1)
    assert out["total_games"] == 1 and out["champion"] == "Jinx"


# -- S144-T-1133: the DB is opened, never created ------------------------------------------------------------------


@pytest.mark.parametrize("name", _ALL)
def test_a_db_that_vanished_is_not_recreated(tmp_path, monkeypatch, name):
    ghost = tmp_path / "gone" / "aram.db"
    ghost.parent.mkdir()
    monkeypatch.setattr(tmod, "_db", lambda m: ghost if m == "aram" else None)
    out = getattr(tmod, name)(mode="aram")
    assert out["total_games"] == 0
    assert not ghost.exists()


@pytest.mark.parametrize("dirname", ["a#b", "p%41q", "sp ace"])
def test_a_db_path_with_uri_characters_opens_the_right_file(tmp_path, monkeypatch, dirname):
    base = tmp_path / dirname
    base.mkdir()
    monkeypatch.setattr(adaptation_hint, "DB_DIR", base)
    conn = sqlite3.connect(base / "aram.db")
    try:
        conn.execute(_SCHEMA)
        conn.commit()
    finally:
        conn.close()
    _add(base / "aram.db")
    for name in _ALL:
        assert _run(name)["total_games"] == 1, name


# -- shape characterization (unchanged by the rewrite) -------------------------------------------------------------


def test_output_shapes_and_key_order_are_unchanged(db):
    _add(db)
    tod = _run("time_of_day_analysis")
    assert list(tod) == ["mode", "since", "total_games", "buckets", "best", "worst"]
    assert len(tod["buckets"]) == 24
    assert list(tod["buckets"][0]) == ["hour", "games", "wins", "losses", "win_rate", "kda_ratio", "kda_sample",
                                       "insight"]
    dow = _run("day_of_week_analysis")
    assert list(dow) == ["mode", "since", "total_games", "buckets", "best", "worst"]
    assert [b["name"] for b in dow["buckets"]] == ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    assert list(dow["buckets"][0]) == ["weekday", "name", "games", "wins", "losses", "win_rate", "kda_ratio",
                                       "kda_sample", "insight"]
    dur = _run("duration_analysis")
    assert list(dur) == ["mode", "champion", "since", "total_games", "buckets", "best", "worst"]
    assert list(dur["buckets"][0]) == ["tier", "lo_sec", "hi_sec", "games", "wins", "losses", "win_rate",
                                       "kda_ratio", "kda_sample", "insight"]
    assert [(b["tier"], b["lo_sec"], b["hi_sec"]) for b in dur["buckets"]] == [
        ("stomp", 0, 900), ("quick", 900, 1500), ("standard", 1500, 2100), ("long", 2100, None)
    ]
    for out in (tod, dow, dur):
        json.dumps(out, allow_nan=False)
        assert out["best"] is out["worst"] or out["best"] == out["worst"]


def test_best_and_worst_break_win_rate_ties_by_kda(db):
    for hour, kda in ((10, (9, 1, 9)), (14, (1, 9, 1))):
        for _ in range(3):
            _add(db, started_at=datetime(2026, 6, 1, hour, tzinfo=timezone.utc).isoformat(), win=1,
                 k=kda[0], d=kda[1], a=kda[2])
    out = tmod.time_of_day_analysis(mode="aram", min_games=3)
    assert out["best"]["hour"] == _local("2026-06-01T10:00:00+00:00").hour
    assert out["worst"]["hour"] == _local("2026-06-01T14:00:00+00:00").hour


def test_all_modes_sum_and_unknown_mode_reads_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(adaptation_hint, "DB_DIR", tmp_path)
    for mode in ("aram", "sr_ranked"):
        conn = sqlite3.connect(tmp_path / f"{mode}.db")
        try:
            conn.execute(_SCHEMA)
            conn.commit()
        finally:
            conn.close()
        _add(tmp_path / f"{mode}.db")
    for name in _ALL:
        assert getattr(tmod, name)()["total_games"] == 2
        assert getattr(tmod, name)(mode="nope")["total_games"] == 0
        assert getattr(tmod, name)()["mode"] == "all"
