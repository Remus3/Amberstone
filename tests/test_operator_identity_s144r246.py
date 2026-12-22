"""S144-R-246: the personal statistics count every account of the operator.

The champ-select and lobby pages took the most frequent player id in
``rewind_history.db`` as the operator. That is one account under one API key,
so the games of a second account, and of the same account after a key change,
were left out; the Post Game Review had no grade for them. The operator's ids
now come from the seat the match writer recorded (``matches.tracked_*``).

Every id here is invented, and every database is under ``tmp_path``.
"""
from __future__ import annotations

import json
import sqlite3

import pytest

from coaches import champ_pool_recommender as pool
from core import operator_rows as opr
from dashboard import routes_lobby_aux as rla
from dashboard import routes_personal_vs as rpv
from dashboard import routes_pickban as rpb
from dashboard import routes_post_game_rubric as rub
from scripts import build_champ_kda as kda

OLD, REKEYED, SECOND = "op-old-key", "op-new-key", "op-second-account"
DUO, ENEMY = "duo-partner", "enemy-seat"
ALL = {OLD, REKEYED, SECOND}
MY_CHAMP, DUO_CHAMP, ENEMY_CHAMP = 145, 412, 64

_SCHEMA = """
    CREATE TABLE matches (
        match_id TEXT PRIMARY KEY, queue_id INTEGER, game_duration_s INTEGER,
        game_creation_ts INTEGER{tracked});
    CREATE TABLE participants (
        id INTEGER PRIMARY KEY AUTOINCREMENT, match_id TEXT, team_id INTEGER,
        puuid TEXT, champion_id INTEGER, champion_name TEXT,
        team_position TEXT, win INTEGER, kills INTEGER, deaths INTEGER,
        assists INTEGER, total_minions_killed INTEGER,
        neutral_minions_killed INTEGER, vision_score INTEGER,
        total_damage_dealt_to_champs INTEGER, time_played INTEGER);
"""
_TRACKED = ", tracked_champion_id INTEGER, tracked_team_id INTEGER"


class _Handler:
    def __init__(self, path):
        self.path = path
        self.sent = []

    def _send(self, status, body, _ctype="application/json"):
        self.sent.append((status, json.loads(body)))


def _seat(conn, match, team, puuid, champ, win):
    conn.execute(
        "INSERT INTO participants (match_id, team_id, puuid, champion_id, "
        "champion_name, team_position, win, kills, deaths, assists, "
        "total_minions_killed, neutral_minions_killed, vision_score, "
        "total_damage_dealt_to_champs, time_played) "
        "VALUES (?,?,?,?,?,'BOTTOM',?,8,2,8,180,20,20,24000,1800)",
        (match, team, puuid, champ, f"Champ{champ}", win))


def _game(conn, n, puuid, *, win=1, tracked=(MY_CHAMP, 100), duo=True, ally=DUO):
    """One ranked game: the operator and an ally against one enemy."""
    match = f"XX1_{n}"
    if tracked is None:
        conn.execute("INSERT INTO matches (match_id, queue_id, game_duration_s, "
                     "game_creation_ts) VALUES (?,420,1800,?)", (match, n * 1000))
    else:
        conn.execute("INSERT INTO matches VALUES (?,420,1800,?,?,?)",
                     (match, n * 1000, *tracked))
    if duo:
        _seat(conn, match, 100, ally, DUO_CHAMP, win)
    if puuid is not None:
        _seat(conn, match, 100, puuid, MY_CHAMP, win)
    _seat(conn, match, 200, f"{ENEMY}-{n}", ENEMY_CHAMP, 1 - win)
    return match


@pytest.fixture
def db(tmp_path, monkeypatch):
    path = tmp_path / "rewind_history.db"
    monkeypatch.setattr(rpv, "_REWIND_DB", path)
    monkeypatch.setattr(rpb, "_REWIND_DB", path)
    monkeypatch.setattr(rla, "_REWIND_DB", path)
    monkeypatch.setattr(rub, "_REWIND_DB", path)
    monkeypatch.setattr(rub, "_STATE_JSON", tmp_path / "state.json")
    monkeypatch.setattr(rla, "_read_live_mastery", dict)
    for mod in (rpv, rub):
        mod._CACHE.clear()
    rpb._PB_CACHE.clear()
    conn = sqlite3.connect(path)
    conn.executescript(_SCHEMA.format(tracked=_TRACKED))
    yield conn
    conn.close()


@pytest.fixture
def three_ids(db):
    """3 games on the old key, 2 after a key change, 1 on the other account."""
    for n, who in enumerate((OLD, OLD, OLD, REKEYED, REKEYED, SECOND), 1):
        _game(db, n, who, ally=f"stranger-{n}")
    db.commit()
    return db


def _get(serve, path, status=200):
    h = _Handler(path)
    serve(h)
    assert [s for s, _ in h.sent] == [status], h.sent
    return h.sent[0][1]


# -- who the operator is ------------------------------------------------

def test_every_tracked_id_is_the_operator(three_ids):
    assert set(opr.operator_puuids(three_ids)) == ALL


def test_a_duo_partner_with_the_most_rows_is_not_the_operator(three_ids):
    """The partner sits in all 6 games, more than any one operator id."""
    three_ids.execute("UPDATE participants SET puuid = ? WHERE puuid LIKE 'stranger-%'", (DUO,))
    three_ids.commit()
    assert rpv._resolve_operator_puuid(three_ids) == DUO
    assert DUO not in opr.operator_puuids(three_ids)
    out = _get(rpb._serve_personal_record,
               f"/api/champ-select/personal-record?champ={DUO_CHAMP}&queue=420")
    assert out["champ"] is None


def test_two_seats_on_the_tracked_pick_add_no_id(three_ids):
    match = _game(three_ids, 50, "mirror-a", duo=False)
    _seat(three_ids, match, 100, "mirror-b", MY_CHAMP, 1)
    assert set(opr.operator_puuids(three_ids)) == ALL


def test_blank_ids_are_never_the_operator(three_ids):
    _game(three_ids, 60, "", duo=False)
    _seat(three_ids, _game(three_ids, 61, None, duo=False), 100, None, MY_CHAMP, 1)
    assert set(opr.operator_puuids(three_ids)) == ALL


@pytest.mark.parametrize("columns", ["", _TRACKED], ids=["no-columns", "no-values"])
def test_without_a_tracked_seat_the_most_frequent_id_answers(tmp_path, columns):
    conn = sqlite3.connect(tmp_path / "plain.db")
    try:
        conn.executescript(_SCHEMA.format(tracked=columns))
        for n, who in enumerate(("b-id", "a-id", "b-id", "a-id"), 1):
            _game(conn, n, who, tracked=None, duo=False)
        assert opr.operator_puuids(conn) == ("a-id",), "a tie goes to the lower id"
        assert opr.tracked_puuids(conn) == ()
    finally:
        conn.close()


def test_an_empty_database_has_no_operator_and_answers_503(db):
    assert opr.operator_puuids(db) == ()
    _get(rpv._serve_personal_vs, "/api/personal-vs?champ_id=64", 503)
    _get(rpb._serve_personal_record, "/api/champ-select/personal-record?champ=145", 503)
    _get(rpb._serve_pickban_recs, "/api/champ-select/pickban-recs?role=BOTTOM", 503)
    assert _get(rla._serve_mains_get, "/api/mains")["main_champs"] == []


# -- the pages count every id -------------------------------------------

def test_personal_vs_counts_every_id(three_ids):
    out = _get(rpv._serve_personal_vs,
               f"/api/personal-vs?champ_id={ENEMY_CHAMP}&days=0&queue=420")
    assert (out["games_total"], out["sample_n"], out["wins"]) == (6, 6, 6)
    assert out["recent"][0]["match_id"] == "XX1_6", "the newest game is the second account's"


def test_personal_record_counts_every_id(three_ids):
    out = _get(rpb._serve_personal_record,
               f"/api/champ-select/personal-record?champ={MY_CHAMP}&role=BOTTOM"
               f"&allies={DUO_CHAMP}&enemies={ENEMY_CHAMP}&queue=420")
    assert (out["champ"]["games"], out["champ"]["role_games"]) == (6, 6)
    assert out["with_allies"][0]["games"] == 6
    assert out["vs_enemies"][0]["games"] == 6


def test_pick_and_ban_suggestions_count_every_id(db, monkeypatch):
    monkeypatch.setattr(rpb, "_counters_for_champion", lambda _name: [])
    for n, who in enumerate((OLD, OLD, OLD, REKEYED, REKEYED, SECOND), 1):
        _game(db, n, who, win=0, ally=f"stranger-{n}")
    db.commit()
    out = _get(rpb._serve_pickban_recs,
               "/api/champ-select/pickban-recs?role=BOTTOM&queue=420")
    assert out["performance"]["games"] == 6
    assert out["performance_bans"][0]["encounters"] == 6


def test_the_lobby_mains_count_every_id(three_ids):
    rows = _get(rla._serve_mains_get, "/api/mains")["main_champs"]
    assert [(r["champion_id"], r["overall"]["games"]) for r in rows] == [(MY_CHAMP, 6)]
    assert rows[0]["averaged"]["kp"] == 100.0
    assert rows[0]["last_match"]["ts"] == 6


def test_the_lobby_mains_of_a_named_player_stay_that_player(three_ids):
    rows = _get(rla._serve_mains_get, f"/api/mains?puuid={OLD}")["main_champs"]
    assert [r["overall"]["games"] for r in rows] == [3]


# -- one game counts once -------------------------------------------------

def test_a_game_with_both_accounts_counts_once_on_the_tracked_seat(three_ids):
    match = _game(three_ids, 7, None, duo=False)
    _seat(three_ids, match, 100, SECOND, DUO_CHAMP, 1)   # the lower rowid
    _seat(three_ids, match, 100, OLD, MY_CHAMP, 1)       # the tracked seat
    three_ids.commit()
    out = _get(rpv._serve_personal_vs,
               f"/api/personal-vs?champ_id={ENEMY_CHAMP}&days=0&queue=420")
    assert out["games_total"] == 7
    rows = _get(rla._serve_mains_get, "/api/mains")["main_champs"]
    assert [(r["champion_id"], r["overall"]["games"]) for r in rows] == [(MY_CHAMP, 7)]


@pytest.mark.parametrize("blank", ["", None], ids=["empty", "null"])
def test_the_recorded_seat_counts_even_without_an_id(three_ids, blank):
    match = _game(three_ids, 7, None, duo=False)
    _seat(three_ids, match, 100, blank, MY_CHAMP, 1)
    three_ids.commit()
    assert set(opr.operator_puuids(three_ids)) == ALL
    out = _get(rpv._serve_personal_vs,
               f"/api/personal-vs?champ_id={ENEMY_CHAMP}&days=0&queue=420")
    assert out["games_total"] == 7


def test_an_ambiguous_seat_without_ids_counts_nothing(three_ids):
    match = _game(three_ids, 7, None, duo=False)
    _seat(three_ids, match, 100, None, MY_CHAMP, 1)
    _seat(three_ids, match, 100, None, MY_CHAMP, 1)
    three_ids.commit()
    assert len(json.loads(opr.operator_rows(three_ids).rowids_json)) == 6


def test_a_duplicate_seat_row_counts_once(three_ids):
    _seat(three_ids, "XX1_1", 100, OLD, MY_CHAMP, 1)
    three_ids.commit()
    out = _get(rpv._serve_personal_vs,
               f"/api/personal-vs?champ_id={ENEMY_CHAMP}&days=0&queue=420")
    assert out["games_total"] == 6


# -- the grade ------------------------------------------------------------

def test_the_grade_finds_a_game_under_an_id_the_state_does_not_name(three_ids, tmp_path):
    (tmp_path / "state.json").write_text(
        json.dumps({"puuid": "op-unseen-key", "stale_puuid": OLD}), encoding="utf-8")
    out = _get(rub._serve_post_game_rubric, "/api/post-game-rubric?match_id=XX1_6")
    assert out["ok"] is True
    assert out["percentile_grade"]


def test_the_grade_never_falls_back_to_a_frequent_stranger(db, tmp_path):
    """No tracked seat anywhere: the most frequent id must not be graded."""
    match = _game(db, 1, "somebody", tracked=(None, None))
    db.commit()
    (tmp_path / "state.json").write_text(json.dumps({"puuid": OLD}), encoding="utf-8")
    _get(rub._serve_post_game_rubric, f"/api/post-game-rubric?match_id={match}", 404)


# -- the pool recommender and its KDA file --------------------------------

def _kills(conn):
    conn.executescript("""
        ALTER TABLE participants ADD COLUMN participant_id INTEGER;
        UPDATE participants SET participant_id = id;
        CREATE TABLE teams (match_id TEXT, team_id INTEGER, win INTEGER);
        CREATE TABLE timeline_events (match_id TEXT, event_type TEXT,
            killer_id INTEGER, victim_id INTEGER, assisting_ids_json TEXT);
        INSERT INTO timeline_events
            SELECT match_id, 'CHAMPION_KILL', id, 0, '[]' FROM participants;
    """)


def test_the_kda_file_counts_every_id(three_ids, tmp_path, monkeypatch):
    _kills(three_ids)
    monkeypatch.setattr(kda, "REWIND_DB", tmp_path / "rewind_history.db")
    monkeypatch.setattr(kda, "OUT", tmp_path / "champ_kda.json")
    monkeypatch.setattr(kda, "DDR", tmp_path / "no-names.json")
    assert kda.main() == 0
    champs = json.loads(kda.OUT.read_text(encoding="utf-8"))["champions"]
    assert {c: (v["games"], v["kills"]) for c, v in champs.items()} == {str(MY_CHAMP): (6, 6)}


def test_the_kda_file_and_its_log_hold_no_player_id(three_ids, tmp_path, monkeypatch, capsys):
    """The file is tracked in a public repository: no id, and no part of one."""
    _kills(three_ids)
    monkeypatch.setattr(kda, "REWIND_DB", tmp_path / "rewind_history.db")
    monkeypatch.setattr(kda, "OUT", tmp_path / "champ_kda.json")
    monkeypatch.setattr(kda, "DDR", tmp_path / "no-names.json")
    assert kda.main() == 0
    text = kda.OUT.read_text(encoding="utf-8")
    assert set(json.loads(text)) == {"generated_at", "champions"}
    log = capsys.readouterr()
    for puuid in ALL:
        assert puuid[:6] not in text + log.out.replace(str(kda.OUT), "")


def test_the_pool_recommender_counts_every_id(three_ids, tmp_path, monkeypatch):
    _kills(three_ids)
    monkeypatch.setattr(pool, "_REWIND_DB", tmp_path / "rewind_history.db")
    monkeypatch.setattr(pool, "_KDA_FILE", tmp_path / "no-kda.json")
    monkeypatch.setattr(pool, "_name_to_id", {"mine": MY_CHAMP})
    monkeypatch.setattr(pool, "_id_to_name", {MY_CHAMP: "Mine"})
    out = pool.recommend(["Mine"], [])
    assert [(r["games"], r["total_games_on_champ"], r["avg_kda"]) for r in out] == [(6, 6, 6.0)]
