"""S144-T-3084..3088 - the post-game rows say who played, who the operator is and who won.

Every stored row had a blank ``champion_name`` (the LCU sends ``championId`` alone) and ``is_local_player = 0``, so
``best_wr_spell_pair`` and ``win_reconcile`` matched nothing. The LCU end-of-game block also names the winner
``isWinningTeam`` and its stats ``CHAMPIONS_KILLED`` / ``NUM_DEATHS``, none of which were read. All ids are synthetic.
"""
from __future__ import annotations

import json
import logging
import sqlite3
import threading

import pytest

from tests._asyncio_isolation import run_coro

OWN = {"puuid": "own-synthetic", "summonerId": 77}


def _rows(db, sql):
    conn = sqlite3.connect(str(db))
    conn.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in conn.execute(sql)]
    finally:
        conn.close()


@pytest.fixture
def pgc(tmp_path, monkeypatch):
    import lcu.lcu_postgame_collector as mod
    from lib import rewind_live_writer
    monkeypatch.setattr(mod, "_DB_PATH", tmp_path / "pg.db")
    monkeypatch.setattr(rewind_live_writer, "PIN_PATH", tmp_path / "pin.json")
    monkeypatch.setenv("RC_ITEM_TAPE", "0")
    mod._ensure_schema()
    return mod


@pytest.fixture
def db(pgc, tmp_path):
    return tmp_path / "pg.db"


def _eog(**extra):
    """Ten players in the documented launcher shape; the operator is player 3 on the winning team."""
    def player(n, team):
        return {"puuid": f"p{n}-synthetic", "summonerId": 1000 + n, "championId": 62 if n == 3 else 145,
                "items": [3071, 0, 0, 0, 0, 0, 3340], "detectedTeamPosition": "TOP",
                "stats": {"CHAMPIONS_KILLED": n, "NUM_DEATHS": 2, "ASSISTS": 5, "LEVEL": 16, "WARD_PLACED": 11,
                          "WARD_KILLED": 4, "VISION_WARDS_BOUGHT_IN_GAME": 3, "SIGHT_WARDS_BOUGHT_IN_GAME": 9,
                          "TOTAL_DAMAGE_DEALT_TO_OBJECTIVES": 700, "TOTAL_DAMAGE_DEALT_TO_TURRETS": 600},
                "teamId": team}
    teams = [{"teamId": 100, "isWinningTeam": True, "players": [player(n, 100) for n in range(1, 6)]},
             {"teamId": 200, "isWinningTeam": False, "players": [player(n, 200) for n in range(6, 11)]}]
    teams[0]["players"][2].update(OWN)
    return {"gameId": 9001, "gameMode": "CLASSIC", "teams": teams, **extra}


def _history_game(**participant):
    part = {"participantId": 1, "teamId": 100, "championId": 145, "spell1Id": 4, "spell2Id": 7, "stats": {}}
    return {"gameId": 9002, "gameMode": "ARAM", "gameDuration": 1100, "participants": [{**part, **participant}],
            "participantIdentities": [{"participantId": 1, "player": dict(OWN)}],
            "teams": [{"teamId": 100, "win": "Win"}]}


def _collector(mod, *, eog=None, game=None, summoner=OWN):
    c = object.__new__(mod.PostgameCollector)
    c._fetch_eog_stats_block = lambda: eog
    c._attach_moment_marks = lambda *a, **k: None
    c._try_fetch_timeline = lambda *a: None
    c._lcu_get = lambda path: summoner if path.startswith("/lol-summoner/") else {"games": {"games": [game]}}
    return c


# -- S144-T-3084: the champion name ------------------------------------------------------------------------------

def test_an_id_only_player_is_stored_with_the_display_name(pgc, db):
    pgc._save_eog(_eog(), "CLASSIC", {}, {})
    rows = _rows(db, "SELECT champion_id, champion_name, team_comp_json FROM sr_player_stats")
    assert {(r["champion_id"], r["champion_name"]) for r in rows} == {(62, "Wukong"), (145, "Kai'Sa")}
    assert json.loads(rows[0]["team_comp_json"]) == ["Kai'Sa", "Kai'Sa", "Wukong", "Kai'Sa", "Kai'Sa"]


def test_the_id_outranks_the_ddragon_spelling_of_the_name(pgc):
    row = pgc._parse_player({"championId": 62, "championName": "MonkeyKing", "stats": {}}, "WIN", [], [], {}, {}, "SR")
    assert row["champion_name"] == "Wukong"


def test_an_unknown_id_keeps_the_payload_name(pgc):
    row = pgc._parse_player({"championId": 999999, "championName": "Newcomer", "stats": {}},
                            "WIN", [], [], {}, {}, "SR")
    assert row["champion_name"] == "Newcomer"


def test_the_spell_winrate_reader_finds_a_captured_history_game(pgc, db):
    from dashboard.routes_adaptive_summoners import best_wr_spell_pair
    assert _collector(pgc, game=_history_game())._capture_via_history("ARAM") is True
    conn = sqlite3.connect(str(db))
    try:
        assert best_wr_spell_pair(conn, "Kai'Sa", "ARAM", min_n=1) == (4, 7)
    finally:
        conn.close()


def test_blank_names_already_stored_are_filled_at_start(pgc, db):
    conn = sqlite3.connect(str(db))
    conn.execute("INSERT INTO aram_matches (match_id, game_mode, captured_at) VALUES ('1', 'ARAM', 'x')")
    conn.executemany("INSERT INTO aram_player_stats (match_id, game_mode, champion_id, champion_name) "
                     "VALUES ('1', 'ARAM', ?, ?)",
                     [(145, ""), (62, None), (999999, ""), (0, ""), (145, "Kept")])
    conn.commit()
    conn.close()
    pgc._ensure_schema()
    names = [r["champion_name"] for r in _rows(db, "SELECT champion_name FROM aram_player_stats ORDER BY id")]
    assert names == ["Kai'Sa", "Wukong", "", "", "Kept"]


# -- S144-T-3085: the operator's own row (RM-2018) ---------------------------------------------------------------

def test_a_ten_player_capture_flags_exactly_the_operator(pgc, db):
    assert _collector(pgc, eog=_eog())._capture_from_eog("CLASSIC") is True
    rows = _rows(db, "SELECT puuid, is_local_player FROM sr_player_stats")
    assert len(rows) == 10
    assert [r["puuid"] for r in rows if r["is_local_player"]] == [OWN["puuid"]]


def test_the_summoner_id_alone_identifies_the_operator(pgc, db):
    c = _collector(pgc, eog=_eog(), summoner={"summonerId": "77"})
    assert c._capture_from_eog("CLASSIC") is True
    assert len(_rows(db, "SELECT 1 FROM sr_player_stats WHERE is_local_player = 1")) == 1


def test_a_history_capture_flags_the_operator(pgc, db):
    assert _collector(pgc, game=_history_game())._capture_via_history("ARAM") is True
    assert [r["is_local_player"] for r in _rows(db, "SELECT is_local_player FROM aram_player_stats")] == [1]


def test_a_history_player_is_matched_on_the_summoner_id_too(pgc, db):
    game = _history_game()
    game["participantIdentities"][0]["player"]["puuid"] = ""
    assert _collector(pgc, game=game)._capture_via_history("ARAM") is True
    assert [r["is_local_player"] for r in _rows(db, "SELECT is_local_player FROM aram_player_stats")] == [1]


def test_identity_beats_the_flag_and_an_ambiguous_flag_names_nobody(pgc, db):
    eog = _eog(localPlayer=dict(OWN))
    for team in eog["teams"]:
        for player in team["players"]:
            player["isLocalPlayer"] = True
    pgc._save_eog(eog, "CLASSIC", {}, {})
    assert [r["puuid"] for r in _rows(db, "SELECT puuid FROM sr_player_stats WHERE is_local_player = 1")] \
        == [OWN["puuid"]]
    pgc._save_eog({**eog, "gameId": 9003, "localPlayer": None}, "CLASSIC", {}, {})
    assert not _rows(db, "SELECT 1 FROM sr_player_stats WHERE is_local_player = 1 AND match_id = '9003'")


def test_blank_ids_never_match_each_other(pgc, db):
    eog = _eog(localPlayer={"puuid": " ", "summonerId": 0})
    for player in eog["teams"][0]["players"]:
        player.update(puuid=" ", summonerId=0)
    eog["teams"][0]["players"] = eog["teams"][0]["players"][:1]
    pgc._save_eog(eog, "CLASSIC", {}, {})
    assert not _rows(db, "SELECT 1 FROM sr_player_stats WHERE is_local_player = 1")


def test_the_raw_document_is_stored_as_the_client_sent_it(pgc, db):
    from core import raw_documents
    sent = _eog()
    assert _collector(pgc, eog=sent)._capture_from_eog("CLASSIC") is True
    conn = sqlite3.connect(str(db))
    try:
        assert raw_documents.load(conn, "9001", "eog") == _eog()
    finally:
        conn.close()


def test_a_capture_flags_the_operators_older_rows_only(pgc, db):
    pgc._save_eog(_eog(), "CLASSIC", {}, {})
    assert not _rows(db, "SELECT 1 FROM sr_player_stats WHERE is_local_player = 1")
    assert _collector(pgc, game=_history_game())._capture_via_history("ARAM") is True
    assert [r["puuid"] for r in _rows(db, "SELECT puuid FROM sr_player_stats WHERE is_local_player = 1")] \
        == [OWN["puuid"]]


def test_an_end_of_game_capture_flags_the_older_rows_too(pgc, db):
    pgc._save_eog(_eog(gameId=9010), "CLASSIC", {}, {})
    assert _collector(pgc, eog=_eog())._capture_from_eog("CLASSIC") is True
    rows = _rows(db, "SELECT match_id FROM sr_player_stats WHERE is_local_player = 1 ORDER BY match_id")
    assert [r["match_id"] for r in rows] == ["9001", "9010"]


# -- S144-T-3086: who won ----------------------------------------------------------------------------------------

def test_is_winning_team_decides_the_result(pgc, db):
    pgc._save_eog(_eog(), "CLASSIC", {}, {})
    rows = _rows(db, "SELECT DISTINCT team_id, team_result FROM sr_player_stats ORDER BY team_id")
    assert [(r["team_id"], r["team_result"]) for r in rows] == [(100, "WIN"), (200, "LOSS")]


@pytest.mark.parametrize(("team", "stats", "want"), [
    ({"win": "Win"}, {}, "WIN"),
    ({"win": "Fail"}, {}, "LOSS"),
    ({"win": True}, {}, "WIN"),
    ({"isWinningTeam": True}, {"WIN": 0}, "WIN"),
    ({"win": "Fail"}, {"WIN": 1}, "WIN"),
    ({"win": "Win"}, {"LOSE": 1}, "LOSS"),
    ({"win": "Win"}, {"win": False}, "LOSS"),
    ({}, {"win": True}, "WIN"),
    ({}, {}, ""),
    ({"win": None}, {}, ""),
])
def test_the_result_is_read_never_assumed(pgc, db, team, stats, want):
    pgc._save_eog({"gameId": 5, "teams": [{"teamId": 100, **team, "players": [{"stats": stats}]}]}, "CLASSIC", {}, {})
    assert [r["team_result"] for r in _rows(db, "SELECT team_result FROM sr_player_stats")] == [want]


def test_a_flat_player_list_is_not_a_team_of_winners(pgc, db):
    pgc._save_eog({"gameId": 6, "players": [{"stats": {"WIN": 1}}, {"stats": {"LOSE": 1}}, {"stats": {}}]},
                  "CLASSIC", {}, {})
    assert [r["team_result"] for r in _rows(db, "SELECT team_result FROM sr_player_stats ORDER BY id")] \
        == ["WIN", "LOSS", ""]


def test_a_history_game_without_its_team_entry_has_no_invented_loss(pgc, db):
    game = {**_history_game(), "teams": []}
    assert _collector(pgc, game=game)._capture_via_history("ARAM") is True
    assert [r["team_result"] for r in _rows(db, "SELECT team_result FROM aram_player_stats")] == [""]


# -- S144-T-3087: the end-of-game stat names ---------------------------------------------------------------------

def test_the_end_of_game_stat_names_are_read(pgc, db):
    pgc._save_eog(_eog(), "CLASSIC", {3071: "Black Cleaver"}, {})
    row = _rows(db, "SELECT * FROM sr_player_stats WHERE puuid = 'own-synthetic'")[0]
    got = {k: row[k] for k in ("kills", "deaths", "assists", "level", "wards_placed", "wards_killed",
                               "ctrl_wards_bought", "dmg_to_obj", "dmg_to_turrets", "item0_id", "item0_name",
                               "item1_id", "item6_id", "position")}
    assert got == {"kills": 3, "deaths": 2, "assists": 5, "level": 16, "wards_placed": 11, "wards_killed": 4,
                   "ctrl_wards_bought": 3, "dmg_to_obj": 700, "dmg_to_turrets": 600, "item0_id": 3071,
                   "item0_name": "Black Cleaver", "item1_id": 0, "item6_id": 3340, "position": "TOP"}


def test_the_stats_item_slots_outrank_the_player_item_list(pgc):
    row = pgc._parse_player({"items": [1, 2], "stats": {"item0": 3031}}, "WIN", [], [], {}, {}, "SR")
    assert (row["item0_id"], row["item1_id"]) == (3031, 0)


# -- S144-T-3088: one wrong-shape field costs that field ---------------------------------------------------------

@pytest.mark.parametrize("player", [
    {"stats": {"KILLS": {"a": 1}}},
    {"stats": {"KILLS": [1]}},
    {"stats": {}, "perks": {"perkIds": {"a": 1}}},
    {"stats": {}, "items": {"a": 1}},
    {"stats": {}, "items": [None, "x", {"a": 1}]},
    {"stats": {}, "championName": {"a": 1}},
])
def test_a_wrong_shape_field_does_not_lose_the_match(pgc, db, player):
    pgc._save_eog({"gameId": 7, "teams": [{"teamId": 100, "win": "Win", "players": [player, {"stats": {}}]}]},
                  "CLASSIC", {}, {})
    assert len(_rows(db, "SELECT kills FROM sr_player_stats WHERE kills = 0")) == 2


def test_wrong_shape_history_stats_do_not_lose_the_match(pgc, db):
    assert _collector(pgc, game=_history_game(stats="oops"))._capture_via_history("ARAM") is True
    assert len(_rows(db, "SELECT 1 FROM aram_player_stats")) == 1


def test_a_non_list_events_frame_is_skipped(pgc):
    c = object.__new__(pgc.PostgameCollector)
    c._lcu_get_status = lambda path: (200, {"frames": [{"events": 5}, {"events": []}]})
    c._try_fetch_timeline("8", "ARAM")


def test_a_blank_puuid_reads_no_tft_history(pgc):
    calls = []
    c = object.__new__(pgc.PostgameCollector)
    c._lcu_get = lambda path: calls.append(path) or {"puuid": "   "}
    assert c._tft_history_backfill() is None
    assert len(calls) == 1


def test_the_async_loop_reports_a_failed_capture_as_an_error(pgc, caplog):
    c = object.__new__(pgc.PostgameCollector)
    c._stop, c._trigger, c._game_mode_hint = threading.Event(), threading.Event(), "ARAM"
    c._trigger.set()

    def boom(_mode):
        c._stop.set()
        raise RuntimeError("synthetic")
    c._capture_after_trigger = boom
    with caplog.at_level(logging.DEBUG, logger="rc.postgame"):
        run_coro(c._run_async())
    assert [r.levelno for r in caplog.records if "synthetic" in r.getMessage()] == [logging.ERROR]
