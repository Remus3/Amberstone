"""RM-2239: a stored TFT game never enters a League list, win rate or KDA.

Every League reader of match_history.db is built twice, over the League rows
alone and over the same rows plus one TFT game, and must answer the same. The
TFT game is spelled every way the mode column could hold it: right, lower case,
padded, a longer name, blank, missing and unknown. What marks it as TFT in the
last three is its own placement or comp.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta
from unittest import mock

import pytest

from core import champion_fallback, match_db
from dashboard import _context, builders, builders_home, builders_last_match, routes_last_match

_NOW = datetime.now()
_TFT_MODES = ("TFT", "tft", " Tft ", "TFT_HYPER_ROLL", "", "FOO", None)
_TFT_GID = 5_000_000_001
_COLS = ("timestamp", "mode", "champion", "grade", "kills", "deaths", "assists", "cs",
         "cs_per_min", "gold_per_min", "game_time_s", "kda_str", "game_id",
         "tft_placement", "tft_comp")


def _at(minutes):
    # Before midnight's first hour a "today" row would land on yesterday; the
    # two databases of one test still agree, and only that is compared.
    return (_NOW - timedelta(minutes=minutes)).strftime("%Y-%m-%d %H:%M:%S")


_LEAGUE = [
    (_at(90), "SR", "Garen", "A", 6, 2, 6, 180, 7.0, 420.0, 1800, "6/2/6", 11, 0, ""),
    (_at(150), "ARAM", "Lux", "S", 12, 2, 20, 60, 3.0, 700.0, 1200, "12/2/20", 12, 0, ""),
    (_at(3 * 1440), "SR", "Ahri", "B", 7, 7, 7, 190, 7.0, 430.0, 1750, "7/7/7", 13, 0, None),
]


def _tft(mode, minutes=30, placement=3, comp="K/DA 7", gid=_TFT_GID):
    return (_at(minutes), mode, comp or "?", "D", 0, 0, 0, 0, 0.0, 0.0, 2000, "", gid,
            placement, comp)


def _app(tmp_path, name, rows):
    app = tmp_path / name
    (app / "data").mkdir(parents=True)
    conn = sqlite3.connect(app / "data" / "match_history.db")
    # A missing mode needs the column to allow it.
    conn.executescript(match_db._SCHEMA.replace("mode        TEXT NOT NULL", "mode TEXT"))
    conn.executemany(f"INSERT INTO matches ({', '.join(_COLS)}) VALUES"
                     f" ({', '.join('?' * len(_COLS))})", rows)
    conn.commit()
    conn.close()
    return app


def _drop_conns(root):
    conns = getattr(_context.DB_CONN_LOCAL, "conns", {})
    for key in [k for k in conns if k.startswith(str(root))]:
        conn = conns.pop(key)
        if conn is not None:
            conn.close()


@pytest.fixture
def ask(tmp_path, monkeypatch):
    monkeypatch.setattr(builders_home, "_get_lcu_for_rank", lambda: None)
    monkeypatch.setattr(builders_last_match, "_latest_tft_record", lambda: None)

    def run(name, rows, call):
        app = _app(tmp_path, name, rows)
        db = app / "data" / "match_history.db"
        with (mock.patch.object(builders_home, "_APP_DIR", app),
              mock.patch.object(builders, "_APP_DIR", app),
              mock.patch.object(builders_last_match, "_APP_DIR", app),
              mock.patch.object(champion_fallback, "_MATCH_DB_PATH", db)):
            try:
                return call(db)
            finally:
                _drop_conns(tmp_path)

    return run


def _home(mode):
    def call(_db):
        out = builders_home._build_home_summary(mode)
        # Play days and the S/A run count every game on purpose
        # (test_home_mode_filter.py test_unfiltered_streaks_still_tft_inclusive).
        out.pop("streaks")
        out.pop("generated_at", None)
        return out
    return call


def _session(_db):
    out = builders._build_session_summary()
    out.pop("generated_at", None)
    return out


_READERS = {
    "home_all": _home(None), "home_sr": _home("SR"), "home_aram": _home("ARAM"),
    "rows": lambda _db: builders._load_match_rows(),
    "history": lambda _db: builders._build_history("all"),
    "session": _session,
    "last_match": lambda _db: builders_last_match._build_last_match(),
    "last_champion": lambda _db: champion_fallback._try_match_db_last(),
}


@pytest.mark.parametrize("mode", _TFT_MODES, ids=repr)
@pytest.mark.parametrize("reader", _READERS)
def test_a_tft_game_changes_no_league_answer(ask, reader, mode):
    want = ask("league", _LEAGUE, _READERS[reader])
    # The ids shift by one when the TFT row is written first, so it goes last.
    got = ask("mixed", [*_LEAGUE, _tft(mode)], _READERS[reader])
    assert got == want
    assert want


@pytest.mark.parametrize(("placement", "comp"), [(4, ""), (4, None), (0, "Attuned 1"),
                                                 (None, "Attuned 1")])
def test_a_placement_or_a_comp_alone_marks_a_tft_game(ask, placement, comp):
    row = _tft("", placement=placement, comp=comp)
    got = ask("mixed", [*_LEAGUE, row], _READERS["rows"])
    assert [r["champion"] for r in got] == ["Garen", "Lux", "Ahri"]


def test_a_league_game_with_an_unknown_mode_still_counts(ask):
    odd = ("NEWMODE", "Jinx")
    row = (_at(20), odd[0], odd[1], "A", 3, 1, 3, 90, 5.0, 400.0, 1500, "3/1/3", 14, "", "")
    got = ask("odd", [*_LEAGUE, row], _READERS["rows"])
    assert got[0]["champion"] == "Jinx"


@pytest.mark.parametrize("mode", _TFT_MODES, ids=repr)
def test_a_tft_game_is_never_opened_or_stamped_as_a_league_game(ask, mode):
    def call(db):
        conn = sqlite3.connect(db)
        ended_ms = int(datetime.strptime(_at(30), "%Y-%m-%d %H:%M:%S").timestamp()) * 1000
        try:
            return (builders_last_match._build_last_match(match_ts=_at(30))["found"],
                    routes_last_match._row_match_by_game_id(conn, _TFT_GID),
                    routes_last_match._row_match_by_timestamp_window(conn, ended_ms, 0))
        finally:
            conn.close()
    rows = [_LEAGUE[2], _tft(mode), _tft(mode, minutes=31, gid=0)]
    assert ask("mixed", rows, call) == (False, None, None)


def test_a_store_from_before_the_tft_columns_still_reads(tmp_path):
    conn = sqlite3.connect(tmp_path / "old.db")
    conn.execute("CREATE TABLE matches (mode TEXT)")
    conn.executemany("INSERT INTO matches VALUES (?)", [("SR",), ("tft",), ("TFT",)])
    where = match_db.league_rows_sql(conn)
    assert conn.execute(f"SELECT mode FROM matches WHERE {where}").fetchall() == [("SR",)]
    conn.close()
