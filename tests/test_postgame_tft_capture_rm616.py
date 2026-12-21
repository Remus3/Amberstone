"""Postgame collector: the gameflow phase route (D5) and the TFT branch (RM-616).

D5, MEASURED (s134 post-match QA, QA_REPORT.md section 1 D5, and re-measured
by a passive GET in Lobby this session): `GET /lol-gameflow/v1/phase` answers
404 "Invalid URI format"; `GET /lol-gameflow/v1/gameflow-phase` answers 200
with the phase string ("PreEndOfGame" after the TFT match, "Lobby" now). So
`PostgameCollector._get_gameflow_phase` (lcu/lcu_postgame_collector.py) never
saw EndOfGame and every capture fell through to the match-history fallback,
and `LcuPregame.get_gameflow_phase` (lcu/lcu_pregame.py) could only fail.

TFT, MEASURED: eog-stats-block and champion-mastery-updates 404 for TFT. The
TFT document is `/lol-end-of-game/v1/tft-eog-stats`, served in PreEndOfGame /
EndOfGame only (404 in Lobby, LCU_TFT_INVENTORY.md section 2); the TFT
match-history route answers in any phase. The standalone TFT client gives RC
no Live Client feed (QA D1), so the lifecycle game-end trigger may never fire
for a TFT game: the collector's idle tick watches the LCU itself.

N4 (match-2 QA, ops/runtime/tft_qa/20261025-081234/QA_REPORT.md):
`/lol-end-of-game/v1/gameclient-eog-stats-block` DOES serve TFT post-game (the
listener saw it Created at game end with statsBlock.players n=8; a live GET in
PreEndOfGame answered 200 with the game's id) - the collector asked for the
misspelled `game-client-eog-stats-block`, which 404s "Invalid URI format". Its
shape is the per-round TFTEoGStats.json document (docs/TFT_PROGRAM.md section
0 item 2: statsBlock.players[] with isInteractable = local, ffaStanding,
health, boardPieces {championName, starLevel, itemNames, price}). With the
spelling fixed, a TFT block reached through the LoL path must go to the TFT
store, never be saved as a Summoner's Rift match.

Every LCU call here is stubbed; the stubs record the paths requested, and the
tests assert GET routes only by those paths (the collector has no non-GET
code path - `_lcu_get` builds a urllib Request without a method).

ASCII-only authored content (CLAUDE.md hard rule).
"""
from __future__ import annotations

import ast
import contextlib
import json
import re
from pathlib import Path

import pytest

from tests import _repo_walk
from tft import tft_placement as tp

REPO = Path(__file__).resolve().parent.parent
FIX = REPO / "tests" / "fixtures"
EOG_DOC = json.loads((FIX / "tft_eog_stats_set18.json").read_text(encoding="utf-8"))
HIST_DOC = json.loads((FIX / "tft_match_history_set18.json").read_text(encoding="utf-8"))
LOCAL_PUUID = "11111111-1111-1111-1111-111111111111"
GID = 1000000001

SESSION_TFT = {"phase": "PreEndOfGame",
               "gameData": {"gameId": GID, "queue": {"id": 1090, "gameMode": "TFT"}},
               "map": {"gameMode": "TFT"}}


@pytest.fixture
def pgc(tmp_path, monkeypatch):
    import lcu.lcu_postgame_collector as mod
    monkeypatch.setattr(mod, "_DB_PATH", tmp_path / "pg.db")
    monkeypatch.setattr(tp, "_STORE_DIR", tmp_path / "tft_matches")
    mod._ensure_schema()
    return mod


class _Lcu:
    """Path -> body router; records every path requested."""

    def __init__(self, routes):
        self.routes = dict(routes)
        self.calls: list[str] = []

    def __call__(self, path):
        self.calls.append(path)
        for prefix, body in self.routes.items():
            if path == prefix or path.startswith(prefix):
                return body() if callable(body) else body
        return None


def _collector(mod, routes):
    c = mod.PostgameCollector.__new__(mod.PostgameCollector)
    c._trigger_at = None
    c._POLL_INTERVAL = 0.0
    c._FETCH_DELAY = 0.0
    c._lcu_get = _Lcu(routes)
    return c


def _history_route():
    return f"/lol-match-history/v1/products/tft/{LOCAL_PUUID}/matches"


# -- D5: the phase route -----------------------------------------------------

def test_collector_polls_the_measured_gameflow_phase_route(pgc):
    c = _collector(pgc, {"/lol-gameflow/v1/gameflow-phase": "PreEndOfGame"})
    assert c._get_gameflow_phase() == "PreEndOfGame"
    assert c._lcu_get.calls == ["/lol-gameflow/v1/gameflow-phase"]


def test_collector_phase_non_string_is_empty(pgc):
    c = _collector(pgc, {"/lol-gameflow/v1/gameflow-phase": {"x": 1}})
    assert c._get_gameflow_phase() == ""


_DEAD_ROUTE = re.compile(r"^/lol-gameflow/v1/phase(?![-\w])")


def _route_literals(src: str):
    """String constants (f-string segments included) that BEGIN with a
    route - a request literal, never prose in a comment or docstring."""
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            yield node.value


def test_route_literal_scan_has_a_positive_control():
    src = 'x = f"https://{h}:{p}/lol-gameflow/v1/phase"\n"""doc /lol-gameflow/v1/phase"""\n'
    hits = [v for v in _route_literals(src) if _DEAD_ROUTE.match(v)]
    assert hits == ["/lol-gameflow/v1/phase"]
    assert not _DEAD_ROUTE.match("/lol-gameflow/v1/gameflow-phase")


def test_no_python_file_requests_the_404_phase_route():
    """Sibling sweep: every request literal of the dead route, over every
    tracked Python file outside tests (the repo walk is the git index)."""
    hits, scanned = [], set()
    for path in _repo_walk.repo_files(patterns=("*.py",)):
        rel = _repo_walk.relative_posix(path)
        if rel.startswith("tests/"):
            continue
        try:
            vals = list(_route_literals(path.read_text(encoding="utf-8")))
        except (OSError, SyntaxError, UnicodeDecodeError, ValueError):
            continue
        scanned.add(rel)
        if any(_DEAD_ROUTE.match(v) for v in vals):
            hits.append(rel)
    # Anchor: an empty enumeration must not pass as clean.
    assert {"lcu/lcu_postgame_collector.py", "lcu/lcu_pregame.py"} <= scanned
    assert hits == []


# -- TFT EOG fast path ---------------------------------------------------------

def test_tft_capture_reads_the_tft_route_and_persists_the_game(pgc):
    c = _collector(pgc, {tp.EOG_PATH: EOG_DOC,
                         "/lol-gameflow/v1/session": SESSION_TFT})
    assert c._capture("TFT") is True
    assert tp.EOG_PATH in c._lcu_get.calls
    for lol in ("/lol-end-of-game/v1/eog-stats-block",
                "/lol-match-history/v1/products/lol/"):
        assert not any(p.startswith(lol) for p in c._lcu_get.calls), lol
    rec = tp.load(GID)
    assert rec["sources"] == ["eog"]
    assert rec["local_placement"] == 1 and rec["local_hp"] == 100
    assert len(rec["players"]) == 8


def test_tft_capture_retains_the_raw_eog_document(pgc, tmp_path):
    import sqlite3

    from core import raw_documents as rd
    c = _collector(pgc, {tp.EOG_PATH: EOG_DOC,
                         "/lol-gameflow/v1/session": SESSION_TFT})
    assert c._capture("TFT") is True
    conn = sqlite3.connect(str(tmp_path / "pg.db"))
    try:
        assert rd.kinds_for(conn, str(GID)) == ["eog"]
        kept = rd.load(conn, str(GID), "eog")
    finally:
        conn.close()
    # Scrubbed: boards survive, identities do not (the db is local but the
    # store contract is "nothing identifying", s134 verifier finding).
    assert kept["players"][0]["boardPieces"][0]["championId"] == "DA_Draven18"
    _assert_no_identity(kept)


def _assert_no_identity(doc):
    def keys(o):
        if isinstance(o, dict):
            for k, v in o.items():
                yield k
                yield from keys(v)
        elif isinstance(o, list):
            for v in o:
                yield from keys(v)
    found = set(keys(doc)) & set(tp.IDENTITY_KEYS)
    assert not found, found
    blob = json.dumps(doc)
    assert "player1" not in blob and LOCAL_PUUID not in blob


def test_history_backfill_retains_a_scrubbed_match_document(pgc, tmp_path):
    import sqlite3

    from core import raw_documents as rd
    c = _collector(pgc, {"/lol-summoner/v1/current-summoner": {"puuid": LOCAL_PUUID},
                         _history_route(): HIST_DOC})
    assert c._tft_history_backfill() == 1
    conn = sqlite3.connect(str(tmp_path / "pg.db"))
    try:
        kept = rd.load(conn, str(GID), "match")
    finally:
        conn.close()
    assert kept["json"]["participants"][0]["units"]
    assert "participants" not in kept["metadata"]
    _assert_no_identity(kept)


def test_backfill_is_retried_when_the_first_read_fails(pgc):
    me = {"v": None}
    c = _collector(pgc, {"/lol-gameflow/v1/gameflow-phase": "Lobby",
                         "/lol-summoner/v1/current-summoner": lambda: me["v"],
                         _history_route(): HIST_DOC})
    c._idle_tick()                    # summoner not readable yet
    assert c._tft_state()["backfilled"] is False
    assert tp.has_record(GID) is False
    me["v"] = {"puuid": LOCAL_PUUID}
    c._tft_state()["history_next_at"] = 0.0     # the 60 s throttle elapsed
    c._idle_tick()
    assert c._tft_state()["backfilled"] is True
    assert tp.has_record(GID, tp.SOURCE_HISTORY)


def test_a_failing_store_write_warns_once_per_game(pgc, monkeypatch, caplog):
    import logging

    def boom(rec, store_dir=None):
        raise OSError("disk full")
    monkeypatch.setattr(tp, "persist", boom)
    c = _collector(pgc, {"/lol-gameflow/v1/gameflow-phase": "PreEndOfGame",
                         "/lol-gameflow/v1/session": SESSION_TFT,
                         tp.EOG_PATH: EOG_DOC})
    with caplog.at_level(logging.DEBUG, logger="rc.postgame"):
        for _ in range(3):
            c._idle_tick()
    warn = [r for r in caplog.records if r.levelno == logging.WARNING
            and "not stored" in r.getMessage()]
    assert len(warn) == 1


def test_tft_capture_refuses_a_previous_games_document(pgc):
    """The EOG document still holds the PREVIOUS game until the new one is
    ready - matched on the gameflow session gameId (QA section 4)."""
    stale = dict(SESSION_TFT, gameData={"gameId": GID + 1,
                                        "queue": {"gameMode": "TFT"}})
    c = _collector(pgc, {tp.EOG_PATH: EOG_DOC, "/lol-gameflow/v1/session": stale})
    assert c._capture_from_eog("TFT") is False
    assert tp.has_record(GID) is False


def test_tft_capture_without_eog_falls_back_to_history(pgc):
    c = _collector(pgc, {"/lol-summoner/v1/current-summoner": {"puuid": LOCAL_PUUID},
                         _history_route(): HIST_DOC,
                         "/lol-gameflow/v1/session": SESSION_TFT})
    assert c._capture("TFT") is True
    rec = tp.load(GID)
    assert rec["sources"] == ["history"]
    assert rec["players"][0]["level"] == 9


def test_lol_capture_is_unchanged_for_classic(pgc):
    """A CLASSIC capture never touches the TFT routes."""
    c = _collector(pgc, {})
    c._fetch_eog_stats_block = lambda: None
    c._capture_via_history = lambda mode: False
    assert c._capture("CLASSIC") is False
    assert not any("tft" in p for p in c._lcu_get.calls)


# -- the trigger loop ------------------------------------------------------------

def test_loop_keeps_polling_eog_in_pre_end_of_game_before_history(pgc):
    """D5 consequence: with the phase route fixed, PreEndOfGame is seen. A
    document that is not ready on the first poll must be retried, not given up
    on in favour of a history fallback that may still hold the previous game."""
    seq = iter([None, None, EOG_DOC])
    c = _collector(pgc, {"/lol-gameflow/v1/gameflow-phase": "PreEndOfGame",
                         tp.EOG_PATH: lambda: next(seq, EOG_DOC),
                         "/lol-gameflow/v1/session": SESSION_TFT})
    c._EOG_TIMEOUT_S = 30
    c._stop = __import__("threading").Event()
    hist = []
    c._capture_history_fallback = lambda mode: hist.append(mode) or False
    c._capture_after_trigger("TFT")
    assert c._lcu_get.calls.count(tp.EOG_PATH) == 3
    assert hist == []
    assert tp.has_record(GID, tp.SOURCE_EOG)


def test_loop_falls_back_to_history_at_the_deadline(pgc):
    import threading
    c = _collector(pgc, {"/lol-gameflow/v1/gameflow-phase": "InProgress"})
    c._EOG_TIMEOUT_S = 0
    c._stop = threading.Event()
    hist = []
    c._capture_history_fallback = lambda mode: hist.append(mode) or True
    c._capture_after_trigger("CLASSIC")
    assert hist == ["CLASSIC"]


# -- the idle tick (no lifecycle trigger: standalone TFT client, QA D1) ---------

def test_idle_tick_captures_a_tft_post_game_without_a_trigger(pgc):
    c = _collector(pgc, {"/lol-gameflow/v1/gameflow-phase": "PreEndOfGame",
                         "/lol-gameflow/v1/session": SESSION_TFT,
                         tp.EOG_PATH: EOG_DOC})
    c._idle_tick()
    assert tp.has_record(GID, tp.SOURCE_EOG)
    calls = list(c._lcu_get.calls)
    c._idle_tick()                    # already stored: no second EOG read
    assert c._lcu_get.calls[len(calls):].count(tp.EOG_PATH) == 0


def test_idle_tick_ignores_a_lol_post_game(pgc):
    lol = {"phase": "EndOfGame", "gameData": {"gameId": 77, "queue": {"gameMode": "CLASSIC"}},
           "map": {"gameMode": "CLASSIC"}}
    c = _collector(pgc, {"/lol-gameflow/v1/gameflow-phase": "EndOfGame",
                         "/lol-gameflow/v1/session": lol, tp.EOG_PATH: EOG_DOC})
    c._idle_tick()
    assert tp.EOG_PATH not in c._lcu_get.calls
    assert tp.has_record(GID) is False
    n = len(c._lcu_get.calls)
    c._idle_tick()                    # same post-game screen: phase read only
    assert c._lcu_get.calls[n:] == ["/lol-gameflow/v1/gameflow-phase"]


def test_idle_tick_with_the_lcu_down_makes_one_call(pgc):
    c = _collector(pgc, {})
    c._idle_tick()
    assert c._lcu_get.calls == ["/lol-gameflow/v1/gameflow-phase"]


def test_idle_tick_backfills_history_once_outside_post_game(pgc):
    c = _collector(pgc, {"/lol-gameflow/v1/gameflow-phase": "Lobby",
                         "/lol-summoner/v1/current-summoner": {"puuid": LOCAL_PUUID},
                         _history_route(): HIST_DOC})
    c._idle_tick()
    assert tp.has_record(GID, tp.SOURCE_HISTORY)
    n = len(c._lcu_get.calls)
    c._idle_tick()                    # nothing awaited: no second history read
    assert not any(p.startswith(_history_route()) for p in c._lcu_get.calls[n:])


def test_eog_capture_arms_a_history_merge_after_post_game(pgc):
    phase = {"v": "PreEndOfGame"}
    c = _collector(pgc, {"/lol-gameflow/v1/gameflow-phase": lambda: phase["v"],
                         "/lol-gameflow/v1/session": SESSION_TFT,
                         tp.EOG_PATH: EOG_DOC,
                         "/lol-summoner/v1/current-summoner": {"puuid": LOCAL_PUUID},
                         _history_route(): HIST_DOC})
    c._idle_tick()                    # post-game: EOG fast path
    assert tp.load(GID)["sources"] == ["eog"]
    phase["v"] = "Lobby"
    c._idle_tick()                    # back in Lobby: the durable route merges in
    rec = tp.load(GID)
    assert rec["sources"] == ["eog", "history"]
    assert rec["players"][0]["level"] == 9 and rec["local_hp"] == 100


def test_idle_tick_never_raises(pgc):
    c = _collector(pgc, {})

    def boom(path):
        raise RuntimeError("lcu exploded")
    c._lcu_get = boom
    c._idle_tick_guarded()            # must not raise


# -- N4: the gameclient EOG block ----------------------------------------------

def gameclient_block(game_id=GID):
    """SYNTHETIC, keyed exactly as measured: the listener's shape of the
    gameclient-eog-stats-block Create event at the match-2 end (top level
    gameId / gameMode / isRanked / queueId / queueType / statsBlock;
    statsBlock customAugmentContainer / gameLengthSeconds / players /
    setCoreName; player keys incl. PUUID, playerId, riotIdGameName,
    riotIdTagLine, summonerName, summonerIconID, companion*), with the
    boardPieces keys from docs/TFT_PROGRAM.md section 0 item 2."""
    def player(standing, local, pieces):
        return {"PUUID": LOCAL_PUUID if local else "00000000-0000-0000-0000-000000000000",
                "augments": [], "boardPieces": pieces,
                "companionContentId": "c", "companionName": "pet", "companionSkinId": 1,
                "eventPVEData": [], "eventSkillDeltas": [], "ffaStanding": standing,
                "health": 96 if local else 0, "isInteractable": local,
                "partnerGroupId": 0, "playbookItemId": 0, "playerId": 12345 + standing,
                "riotIdGameName": f"player{standing - 1}", "riotIdTagLine": "TAG",
                "summonerIconID": 7, "summonerName": f"player{standing - 1}"}
    me = [{"championName": "DA_Draven18", "starLevel": 2, "price": 5,
           "itemNames": ["DA_ThiefsGloves", "DA_18_EmblemFloraFatalis"]},
          {"championName": "DA_18_Yorick", "starLevel": 2, "price": 1, "itemNames": []}]
    other = [{"championName": "DA_18_Rakan", "starLevel": 1, "price": 2, "itemNames": []}]
    return {"gameId": game_id, "gameMode": "TFT", "isRanked": False, "queueId": 1090,
            "queueType": "NORMAL_TFT",
            "statsBlock": {"customAugmentContainer": "", "gameLengthSeconds": 2050,
                           "setCoreName": "TFTSet18",
                           "players": [player(2, False, other), player(1, True, me)]}}


def test_eog_block_route_is_spelled_as_the_live_client_serves_it(pgc):
    c = _collector(pgc, {})
    assert c._fetch_eog_stats_block() is None
    assert "/lol-end-of-game/v1/gameclient-eog-stats-block" in c._lcu_get.calls
    assert not any("game-client-eog" in p for p in c._lcu_get.calls)


def test_no_python_file_requests_the_misspelled_eog_route():
    hits = []
    for path in _repo_walk.repo_files(patterns=("*.py",)):
        rel = _repo_walk.relative_posix(path)
        if rel.startswith("tests/"):
            continue
        try:
            vals = list(_route_literals(path.read_text(encoding="utf-8")))
        except (OSError, SyntaxError, UnicodeDecodeError, ValueError):
            continue
        if any("game-client-eog-stats-block" in v for v in vals):
            hits.append(rel)
    assert hits == []


def test_a_tft_block_on_the_lol_path_goes_to_the_tft_store_not_sr(pgc, tmp_path):
    """The standalone client gives no game state, so the trigger hint can be
    CLASSIC for a TFT game. The fixed route then answers with TFT data."""
    import sqlite3
    block = gameclient_block()
    c = _collector(pgc, {"/lol-end-of-game/v1/gameclient-eog-stats-block": block,
                         "/lol-gameflow/v1/session": SESSION_TFT})
    pins = []
    c._publish_game_end_pin = lambda *a, **k: pins.append(a)
    assert c._capture_from_eog("CLASSIC") is True
    assert pins == [], "a TFT game must not pin the LoL rewind writer"
    conn = sqlite3.connect(str(tmp_path / "pg.db"))
    try:
        n = conn.execute("SELECT COUNT(*) FROM sr_matches").fetchone()[0]
    finally:
        conn.close()
    assert n == 0, "a TFT game was saved as a Summoner's Rift match"
    rec = tp.load(GID)
    assert rec["local_placement"] == 1 and rec["local_hp"] == 96


def test_a_lol_game_client_block_is_not_taken_for_the_eog_document(pgc, tmp_path):
    """Verifier risk on 0f833bddd: with the spelling fixed, route 2 answers
    for a LoL game too. Its statsBlock shape has no teams / players list, so
    _save_eog would save nothing while the capture reported success and the
    wrong document became the game's raw EOG copy. It must be skipped, so the
    loop keeps polling for the real block (or falls to history)."""
    import sqlite3

    from core import raw_documents as rd
    lol_client_block = {"gameId": 4242, "gameMode": "CLASSIC", "queueId": 420,
                        "queueType": "RANKED_SOLO_5x5",
                        "statsBlock": {"gameLengthSeconds": 1500, "players": [{}]}}
    real = {"gameId": 4242, "gameMode": "CLASSIC", "gameLength": 1500,
            "teams": [{"teamId": 100, "win": "Win", "players": [
                {"championName": "Ashe", "stats": {}}]}]}
    ready = {"v": False}
    c = _collector(pgc, {"/lol-end-of-game/v1/eog-stats-block":
                         lambda: real if ready["v"] else None,
                         "/lol-end-of-game/v1/gameclient-eog-stats-block": lol_client_block})
    c._publish_game_end_pin = lambda *a, **k: None
    c._attach_moment_marks = lambda *a, **k: None
    c._try_fetch_timeline = lambda *a, **k: None
    assert c._fetch_eog_stats_block() is None
    assert c._capture_from_eog("CLASSIC") is False
    ready["v"] = True
    assert c._capture_from_eog("CLASSIC") is True
    conn = sqlite3.connect(str(tmp_path / "pg.db"))
    try:
        assert conn.execute("SELECT COUNT(*) FROM sr_matches").fetchone()[0] == 1
        assert rd.load(conn, "4242", "eog") == real
    finally:
        conn.close()


def test_tft_capture_falls_back_to_the_gameclient_block(pgc, tmp_path):
    import sqlite3

    from core import raw_documents as rd
    c = _collector(pgc, {"/lol-end-of-game/v1/gameclient-eog-stats-block": gameclient_block(),
                         "/lol-gameflow/v1/session": SESSION_TFT})
    assert c._capture_tft_eog() is True
    calls = c._lcu_get.calls
    assert calls.index(tp.EOG_PATH) < calls.index(
        "/lol-end-of-game/v1/gameclient-eog-stats-block")
    rec = tp.load(GID)
    assert rec["players"][0]["board"][0]["name"] == "Draven"
    assert rec["source_route"] == tp.GAMECLIENT_EOG_PATH
    conn = sqlite3.connect(str(tmp_path / "pg.db"))
    try:
        kept = rd.load(conn, str(GID), "eog")
    finally:
        conn.close()
    _assert_no_identity(kept)


def test_run_loop_idle_wait_is_short():
    import lcu.lcu_postgame_collector as mod
    assert 0 < mod.PostgameCollector._IDLE_WAIT_S <= 10


# -- S144-R-21: the Riot-Client launch (League idle, phase "None") ---------------
#
# Measured live 2026-11-08 (S7, tests/test_tft_standalone_client_log_s156.py):
# the Riot Client launches the TFT client directly and the League client
# idles in gameflow phase "None" with no session for the whole match. Neither
# EOG path above ever sees a post-game phase, so before S144-R-21 no `eog`
# record was written and no 900 s history window opened for that match. The
# game's own record is the client's per-round file (TFTEoGStats.json); the
# game it belongs to is the one TFT.log names (tft_standalone.client_log_state,
# the one tail S7 already reads). A record is stored only from a file that is
# POSITIVELY that game's (S136 T10) and records a FINISHED game for the local
# player (tft_final_board.per_round_is_final): a mid-game standing is never a
# placement.

PER_ROUND_DOC = json.loads(
    (FIX / "tft_eog_round_human_lobby_n13.json").read_text(encoding="utf-8"))
LOCAL_PLAYER_ID = 900004         # the fixture's local entry (its _fixture_note)
_PHASE = "/lol-gameflow/v1/gameflow-phase"
_ME = "/lol-summoner/v1/current-summoner"


def _per_round_doc(game_id=GID, final=True):
    """The synthetic human-lobby per-round fixture as game `game_id` (None =
    no gameId key). As captured it is a MID-GAME standing: the local entry
    (standing 2, health 73) and the 1st-place entry are both alive. `final`
    eliminates the local player, so standing 2 is its finished result."""
    doc = json.loads(json.dumps(PER_ROUND_DOC))
    doc.pop("_fixture_note", None)
    if game_id is None:
        doc.pop("gameId", None)
    else:
        doc["gameId"] = game_id
    if final:
        for p in doc["statsBlock"]["players"]:
            if p["playerId"] == LOCAL_PLAYER_ID:
                p["health"] = -5
    return doc


@pytest.fixture
def riot_client_tft(tmp_path, monkeypatch):
    """TFT.log says game GID ended (EndOfGameSummary, read to its end, local
    player id from the gsm credentials); the per-round file lives at a tmp
    path the test writes. tests/conftest.py already pins the relay LCU
    snapshot to None and the process table to empty."""
    from types import SimpleNamespace

    from tft import tft_standalone as ts
    path = tmp_path / "TFTEoGStats.json"
    monkeypatch.setattr(ts, "eog_stats_path", lambda: path)
    client = {"verdict": False, "lobby_state": "EndOfGameSummary",
              "game_id": str(GID), "summoner_id": LOCAL_PLAYER_ID,
              "caught_up": True, "fresh": True}
    monkeypatch.setattr(ts, "client_log_state",
                        lambda now=None, force=False: dict(client))

    def write(doc):
        path.write_text(json.dumps(doc), encoding="utf-8")
    return SimpleNamespace(path=path, client=client, write=write)


def _riot_client_routes(**extra):
    routes = {_PHASE: "None", _ME: {"puuid": LOCAL_PUUID}}
    routes.update(extra)
    return routes


def test_riot_client_launch_final_per_round_file_stores_the_eog_record(pgc, riot_client_tft):
    """(a) League phase "None", no session, a final per-round file that is
    positively game G: one idle tick stores G's eog record and arms its
    history window."""
    riot_client_tft.write(_per_round_doc())
    c = _collector(pgc, _riot_client_routes())
    c._idle_tick()
    assert tp.has_record(GID, tp.SOURCE_EOG)
    rec = tp.load(GID)
    assert rec["local_placement"] == 2
    # provenance: the client's own file, never an LCU route
    assert rec["source_route"] == pgc.PostgameCollector._PER_ROUND_ROUTE
    assert rec["source_route"] not in (tp.EOG_PATH, tp.GAMECLIENT_EOG_PATH)
    assert GID in c._tft_state()["awaiting"]


def test_riot_client_launch_local_entry_from_the_lcu_summoner_when_the_log_has_none(pgc, riot_client_tft):
    """TFT.log carried no player id: the local entry is matched by the LCU
    current-summoner id (S135 N13); without either, a human lobby (every
    entry isInteractable) has no known local player, so nothing is final."""
    riot_client_tft.client["summoner_id"] = None
    riot_client_tft.write(_per_round_doc())
    c = _collector(pgc, _riot_client_routes())       # current-summoner: puuid only
    c._idle_tick()
    assert tp.has_record(GID) is False
    c = _collector(pgc, _riot_client_routes(**{
        _ME: {"summonerId": LOCAL_PLAYER_ID, "puuid": LOCAL_PUUID}}))
    c._idle_tick()
    assert tp.has_record(GID, tp.SOURCE_EOG)
    assert tp.load(GID)["local_placement"] == 2


def test_riot_client_launch_retains_a_scrubbed_per_round_document(pgc, riot_client_tft, tmp_path):
    import sqlite3

    from core import raw_documents as rd
    riot_client_tft.write(_per_round_doc())
    c = _collector(pgc, _riot_client_routes())
    c._idle_tick()
    conn = sqlite3.connect(str(tmp_path / "pg.db"))
    try:
        kept = rd.load(conn, str(GID), "eog")
    finally:
        conn.close()
    assert kept["statsBlock"]["players"]
    assert "_mtime" not in kept                      # read_eog's stamp, not the client's
    _assert_no_identity(kept)
    assert "TestPlayer" not in json.dumps(kept)


def test_riot_client_launch_mid_game_standing_is_never_a_placement(pgc, riot_client_tft):
    """(b) A per-round write where the local player and another are alive is
    a standing: nothing stored, nothing armed."""
    riot_client_tft.write(_per_round_doc(final=False))
    c = _collector(pgc, _riot_client_routes())
    c._idle_tick()
    assert tp.has_record(GID) is False
    assert c._tft_state()["awaiting"] == {}


@pytest.mark.parametrize("game_id", [GID + 1, None], ids=["another_game", "no_game_id"])
def test_riot_client_launch_file_not_positively_the_game_is_ignored(pgc, riot_client_tft, game_id):
    """(c) The T10 rule: another game's file, or one with no game id."""
    riot_client_tft.write(_per_round_doc(game_id=game_id))
    c = _collector(pgc, _riot_client_routes())
    c._idle_tick()
    assert not tp.has_record(GID) and not tp.has_record(GID + 1)
    assert c._tft_state()["awaiting"] == {}


def test_riot_client_launch_file_older_than_the_tft_process_is_ignored(pgc, riot_client_tft, monkeypatch):
    """(c) The whole T10 gate (tft_standalone.eog_for_game), not just the id
    compare: a file of game G written before the running TFT client started
    is not positively this run's."""
    from tft import tft_standalone as ts
    riot_client_tft.write(_per_round_doc())
    mtime = riot_client_tft.path.stat().st_mtime
    monkeypatch.setattr(ts, "_game_create_time", lambda: mtime + 10.0)
    c = _collector(pgc, _riot_client_routes())
    c._idle_tick()
    assert tp.has_record(GID) is False


def test_riot_client_launch_with_no_named_game_stores_nothing(pgc, riot_client_tft):
    """(c) TFT.log names no game and nothing else does (conftest: no relay
    LCU snapshot, no live game served): a final file of game G is not used."""
    riot_client_tft.client["game_id"] = ""
    riot_client_tft.write(_per_round_doc())
    c = _collector(pgc, _riot_client_routes())
    c._idle_tick()
    assert tp.has_record(GID) is False


def test_riot_client_launch_client_log_not_read_to_its_end_names_no_game(pgc, riot_client_tft):
    """A TFT.log not yet read to its end is half a file: its game id is not
    proof of the last match (the client_log_state caught_up contract)."""
    riot_client_tft.client["caught_up"] = False
    riot_client_tft.write(_per_round_doc())
    c = _collector(pgc, _riot_client_routes())
    c._idle_tick()
    assert tp.has_record(GID) is False


class _Clock:
    """A fake `time` for the collector module only (the per-round file's
    own freshness check in tft_standalone keeps the real clock)."""

    def __init__(self):
        import time as _t
        self._t = _t
        self.now = _t.time()

    def time(self):
        return self.now

    def __getattr__(self, name):
        return getattr(self._t, name)


def test_riot_client_launch_history_merge_retried_inside_the_window(pgc, riot_client_tft, monkeypatch):
    """(d) History does not list G on the first read but does 60 s later:
    G gets its history record inside the 900 s window, and nothing is read
    after the merge."""
    clock = _Clock()
    monkeypatch.setattr(pgc, "time", clock)
    listed = {"v": False}
    riot_client_tft.write(_per_round_doc())
    c = _collector(pgc, _riot_client_routes(**{
        _history_route(): lambda: HIST_DOC if listed["v"] else {"games": []}}))

    def history_reads():
        return sum(p.startswith(_history_route()) for p in c._lcu_get.calls)
    c._idle_tick()
    assert tp.has_record(GID, tp.SOURCE_EOG) and not tp.has_record(GID, tp.SOURCE_HISTORY)
    assert history_reads() == 1
    clock.now += 30
    c._idle_tick()
    assert history_reads() == 1                     # throttled: 60 s retry
    listed["v"] = True
    clock.now += 30
    c._idle_tick()
    assert history_reads() == 2
    assert tp.load(GID)["sources"] == ["eog", "history"]
    assert c._tft_state()["awaiting"] == {}
    for _ in range(20):
        clock.now += 60
        c._idle_tick()
    assert history_reads() == 2                     # merged: never read again


def test_riot_client_launch_history_window_closes_after_900_s(pgc, riot_client_tft, monkeypatch):
    """(d) A game history never lists: retried every 60 s, then nothing is
    read once the 900 s window has passed."""
    clock = _Clock()
    monkeypatch.setattr(pgc, "time", clock)
    riot_client_tft.write(_per_round_doc())
    c = _collector(pgc, _riot_client_routes(**{_history_route(): {"games": []}}))

    def history_reads():
        return sum(p.startswith(_history_route()) for p in c._lcu_get.calls)
    c._idle_tick()
    for _ in range(16):
        clock.now += 60
        c._idle_tick()
    inside = history_reads()
    assert inside >= 15
    assert c._tft_state()["awaiting"] == {}
    for _ in range(10):
        clock.now += 60
        c._idle_tick()
    assert history_reads() == inside
    assert not tp.has_record(GID, tp.SOURCE_HISTORY)


def test_riot_client_launch_trigger_with_a_classic_hint_stores_tft_not_sr(pgc, riot_client_tft, monkeypatch):
    """(e) on_game_end's default "CLASSIC" hint, League phase "None", a
    final per-round file of G: the trigger cycle stores G's TFT eog record
    and arms its window, and never saves an SR match (the N4 rule)."""
    import threading
    riot_client_tft.write(_per_round_doc())
    c = _collector(pgc, _riot_client_routes())
    c._EOG_TIMEOUT_S = 0
    c._stop = threading.Event()
    lol = []
    c._capture_via_history = lambda mode: lol.append(mode) or True
    monkeypatch.setattr(pgc, "_save_eog", lambda *a, **k: lol.append("save_eog"))
    c._capture_after_trigger("CLASSIC")
    assert lol == []
    assert tp.has_record(GID, tp.SOURCE_EOG)
    assert GID in c._tft_state()["awaiting"]


def test_riot_client_launch_trigger_after_the_idle_tick_stored_it_takes_no_lol_route(pgc, riot_client_tft):
    """(e) The idle tick stored G first (the local player was eliminated
    before the game-end trigger): the trigger cycle still reads the ended
    game as G's, not as an SR match to fetch from LoL history."""
    import threading
    riot_client_tft.write(_per_round_doc())
    c = _collector(pgc, _riot_client_routes())
    c._idle_tick()
    assert tp.has_record(GID, tp.SOURCE_EOG)
    c._EOG_TIMEOUT_S = 0
    c._stop = threading.Event()
    lol = []
    c._capture_via_history = lambda mode: lol.append(mode) or True
    c._capture_after_trigger("CLASSIC")
    assert lol == []


def test_trigger_with_a_mid_game_per_round_file_keeps_the_lol_fallback(pgc, riot_client_tft):
    """A per-round write that is not a finished result says nothing about
    which game ended: the CLASSIC trigger keeps its LoL history fallback."""
    import threading
    riot_client_tft.write(_per_round_doc(final=False))
    c = _collector(pgc, _riot_client_routes())
    c._EOG_TIMEOUT_S = 0
    c._stop = threading.Event()
    lol = []
    c._capture_history_fallback = lambda mode: lol.append(mode) or True
    c._capture_after_trigger("CLASSIC")
    assert lol == ["CLASSIC"]
    assert tp.has_record(GID) is False


@pytest.mark.parametrize("phase", ["GameStart", "InProgress", "Reconnect", "WaitingForStats"])
def test_old_launch_knocked_out_player_per_round_file_waits_for_the_lcu(pgc, riot_client_tft, phase):
    """(f) League-client launch, the local player knocked out while the
    League phase is still a game phase: the final per-round file is NOT
    stored, so it cannot pre-empt the LCU EOG record at post-game (the store
    is append-only)."""
    riot_client_tft.write(_per_round_doc())
    c = _collector(pgc, _riot_client_routes(**{_PHASE: phase}))
    c._idle_tick()
    assert tp.has_record(GID) is False


def test_old_launch_lcu_eog_wins_and_the_per_round_path_does_not_run(pgc, riot_client_tft, monkeypatch):
    """(f) League-client launch (phase PreEndOfGame): the LCU EOG path stores
    the record, and once it has, the per-round file is never read."""
    from tft import tft_standalone as ts
    riot_client_tft.write(_per_round_doc())
    reads = []
    real = ts.read_eog
    monkeypatch.setattr(ts, "read_eog", lambda *a, **k: reads.append(1) or real(*a, **k))
    phase = {"v": "PreEndOfGame"}
    c = _collector(pgc, {_PHASE: lambda: phase["v"],
                         "/lol-gameflow/v1/session": SESSION_TFT,
                         tp.EOG_PATH: EOG_DOC, _ME: {"puuid": LOCAL_PUUID},
                         _history_route(): HIST_DOC})
    c._idle_tick()
    assert tp.load(GID)["source_route"] == tp.EOG_PATH
    assert reads == []
    phase["v"] = "Lobby"
    c._idle_tick()
    c._idle_tick()
    assert reads == []
    assert tp.load(GID)["sources"] == ["eog", "history"]


# -- S144-Q-259: the trigger deadline reads only a per-round file of THIS end --
#
# At the trigger deadline (_EOG_TIMEOUT_S 120 s) read_eog still serves a
# per-round file up to EOG_MAX_AGE_S 300 s old, so before S144-Q-259 a final
# file written up to ~180 s BEFORE the trigger (a TFT match that ended, then a
# short SR / practice game) claimed the SR game's end and skipped its LoL
# history fallback. The deadline path now counts the file only when it was
# written no earlier than the trigger time minus _PER_ROUND_TRIGGER_SLACK_S.
# The idle tick has no trigger and keeps its own freshness rule.

def _trigger_cycle(pgc, trigger_at):
    """A collector whose trigger fired at `trigger_at` (wall clock), with the
    EOG wait already over and both history fallbacks recorded, not run."""
    import threading
    c = _collector(pgc, _riot_client_routes())
    c._trigger_at = trigger_at
    c._EOG_TIMEOUT_S = 0
    c._stop = threading.Event()
    fallback = []
    c._capture_history_fallback = lambda mode: fallback.append(mode) or True
    return c, fallback


def _write_aged(riot_client_tft, mtime, **doc_kw):
    import os
    riot_client_tft.write(_per_round_doc(**doc_kw))
    os.utime(riot_client_tft.path, (mtime, mtime))


def test_trigger_slack_is_named_and_tighter_than_the_file_freshness():
    """The slack is a named collector constant, positive, and tighter than
    the window read_eog serves at the deadline (EOG_MAX_AGE_S minus the EOG
    wait), or it would bound nothing."""
    import lcu.lcu_postgame_collector as mod
    from tft import tft_standalone as ts
    slack = mod.PostgameCollector._PER_ROUND_TRIGGER_SLACK_S
    assert slack == 90.0
    assert 0 < slack < ts.EOG_MAX_AGE_S - mod.PostgameCollector._EOG_TIMEOUT_S


def test_stored_tft_file_written_before_the_trigger_slack_keeps_the_classic_fallback(pgc, riot_client_tft):
    """S144-Q-259 acceptance: G was stored from its per-round file (the idle
    tick), then a short League game ended. The file is still fresh to
    read_eog, but it was written before trigger - slack, so it does not name
    the ended game: the CLASSIC trigger runs its LoL history fallback."""
    import time as _t
    now = _t.time()
    _write_aged(riot_client_tft, now - 200)
    c, fallback = _trigger_cycle(pgc, now - 100)     # file 100 s before the trigger
    c._idle_tick()
    assert tp.has_record(GID, tp.SOURCE_EOG)          # stored, as before
    c._capture_after_trigger("CLASSIC")
    assert fallback == ["CLASSIC"]


def test_unstored_tft_file_before_the_trigger_slack_is_not_claimed_by_the_trigger(pgc, riot_client_tft):
    """Same old file, not yet stored: the trigger path neither stores it nor
    skips the fallback (the idle tick, which has no trigger, stores it)."""
    import time as _t
    now = _t.time()
    _write_aged(riot_client_tft, now - 200)
    c, fallback = _trigger_cycle(pgc, now - 100)
    c._capture_after_trigger("CLASSIC")
    assert fallback == ["CLASSIC"]
    assert tp.has_record(GID) is False
    c._idle_tick()
    assert tp.has_record(GID, tp.SOURCE_EOG)


@pytest.mark.parametrize("stored", [False, True])
def test_tft_file_inside_the_trigger_slack_still_takes_no_lol_route(pgc, riot_client_tft, stored):
    """The S144-R-21 case is kept: a final file written within the slack
    before the trigger (the player left the end screen, then the feed's
    game-end debounce) is the ended game - no fallback."""
    import time as _t
    now = _t.time()
    _write_aged(riot_client_tft, now - 150)
    c, fallback = _trigger_cycle(pgc, now - 150 + 89)  # file 89 s before
    if stored:
        c._idle_tick()
        assert tp.has_record(GID, tp.SOURCE_EOG)
    c._capture_after_trigger("CLASSIC")
    assert fallback == []
    assert tp.has_record(GID, tp.SOURCE_EOG)


def test_trigger_slack_boundary(pgc, riot_client_tft):
    """A file written exactly trigger - slack counts; one second earlier
    does not."""
    import time as _t
    slack = pgc.PostgameCollector._PER_ROUND_TRIGGER_SLACK_S
    now = float(int(_t.time()))
    _write_aged(riot_client_tft, now - 200)
    c, fallback = _trigger_cycle(pgc, now - 200 + slack)
    c._capture_after_trigger("CLASSIC")
    assert fallback == []
    tp_dir = tp._STORE_DIR
    for p in tp_dir.glob("*"):
        p.unlink()
    c, fallback = _trigger_cycle(pgc, now - 200 + slack + 1)
    c._capture_after_trigger("CLASSIC")
    assert fallback == ["CLASSIC"]


def test_no_trigger_time_bounds_the_file_by_the_cycle_start(pgc, riot_client_tft):
    """A cycle with no trigger time (the collector-without-__init__ idiom)
    bounds the file by the cycle's own start: a file written 100 s earlier
    is not this end."""
    import time as _t
    _write_aged(riot_client_tft, _t.time() - 100)
    c, fallback = _trigger_cycle(pgc, None)
    c._capture_after_trigger("CLASSIC")
    assert fallback == ["CLASSIC"]
    assert tp.has_record(GID) is False


@pytest.mark.parametrize("mtime", [None, "x", float("nan"), True])
def test_per_round_file_with_no_usable_write_time_never_names_the_trigger_game(pgc, riot_client_tft, monkeypatch, mtime):
    """read_eog always stamps _mtime; a document without a usable one fails
    CLOSED on the trigger path (the fallback runs) and stays readable to the
    idle tick, which has no trigger bound."""
    from tft import tft_standalone as ts
    import time as _t
    doc = _per_round_doc()
    doc["_mtime"] = mtime
    monkeypatch.setattr(ts, "read_eog", lambda *a, **k: dict(doc))
    c, fallback = _trigger_cycle(pgc, _t.time())
    c._capture_after_trigger("CLASSIC")
    assert fallback == ["CLASSIC"]
    assert tp.has_record(GID) is False
    c._idle_tick()
    assert tp.has_record(GID, tp.SOURCE_EOG)


# -- S144-Q-260: the per-round path with the League client fully closed -------
#
# The Riot Client launches TFT as its own product (LEDGER 2093: the
# product-launcher route takes `teamfighttactics` beside
# `league_of_legends`), so a match can run with the League client closed.
# RC's LCU client then holds no credentials (lcu/lcu_client.py clears
# _port / _auth when the lockfile goes and has none before the first
# connect), the phase reads "", and the idle tick used to return before the
# per-round path. The record needs no LCU when TFT.log carries the player id.
# A transient LCU read failure while League runs keeps its credentials and
# keeps the early return: the LCU EOG path owns a League-launched game.


class _LcuCreds:
    """The two attributes the collector reads off RC's LCU client."""

    def __init__(self, port=None, auth=None):
        self._port = port
        self._auth = auth


def _closed_league_collector(pgc, routes=None, lcu=None):
    c = _collector(pgc, routes or {})                # no phase route: reads ""
    c._lcu = _LcuCreds() if lcu is None else lcu
    return c


@pytest.mark.parametrize("lcu", [None, _LcuCreds(), _LcuCreds(port=50000),
                                 _LcuCreds(auth="cmlvdDp4")],
                         ids=["no_client", "no_creds", "port_only", "auth_only"])
def test_league_client_closed_reads_the_lcu_credentials(pgc, lcu):
    c = _collector(pgc, {})
    c._lcu = lcu
    assert c._league_client_closed() is True
    c._lcu = _LcuCreds(port=50000, auth="cmlvdDp4")
    assert c._league_client_closed() is False


def test_league_client_closed_without_an_lcu_attribute_is_closed(pgc):
    """The collector-without-__init__ idiom has no _lcu at all."""
    c = _collector(pgc, {})
    assert "_lcu" not in c.__dict__
    assert c._league_client_closed() is True


def test_league_closed_final_per_round_file_stores_the_eog_record(pgc, riot_client_tft):
    """League client fully closed (phase "", no LCU credentials), TFT.log
    names game G with the local player id, a final per-round file of G:
    one idle tick stores G's eog record from the client's file and arms its
    history window, with no LCU read beyond the phase."""
    riot_client_tft.write(_per_round_doc())
    c = _closed_league_collector(pgc)
    c._idle_tick()
    assert tp.has_record(GID, tp.SOURCE_EOG)
    rec = tp.load(GID)
    assert rec["local_placement"] == 2
    assert rec["source_route"] == pgc.PostgameCollector._PER_ROUND_ROUTE
    assert GID in c._tft_state()["awaiting"]
    assert c._lcu_get.calls == [_PHASE]              # no history read: no LCU
    n = len(c._lcu_get.calls)
    c._idle_tick()                                   # stored: not re-stored
    assert c._lcu_get.calls[n:] == [_PHASE]
    assert tp.load(GID)["sources"] == ["eog"]


def test_league_closed_mid_game_standing_is_never_a_placement(pgc, riot_client_tft):
    riot_client_tft.write(_per_round_doc(final=False))
    c = _closed_league_collector(pgc)
    c._idle_tick()
    assert tp.has_record(GID) is False
    assert c._tft_state()["awaiting"] == {}


def test_league_closed_log_without_a_player_id_stores_nothing(pgc, riot_client_tft):
    """No player id in TFT.log and no LCU to ask: a human lobby (every entry
    isInteractable) has no known local player, so nothing is final."""
    riot_client_tft.client["summoner_id"] = None
    riot_client_tft.write(_per_round_doc())
    c = _closed_league_collector(pgc)
    c._idle_tick()
    assert tp.has_record(GID) is False


def test_lcu_read_failure_while_league_runs_keeps_the_early_return(pgc, riot_client_tft):
    """League runs (credentials held) but the phase read failed this tick:
    the per-round path does not run, so a knocked-out player's per-round
    record can never pre-empt a League-launched game's LCU EOG record."""
    riot_client_tft.write(_per_round_doc())
    c = _closed_league_collector(pgc, lcu=_LcuCreds(port=50000, auth="cmlvdDp4"))
    c._idle_tick()
    assert tp.has_record(GID) is False
    assert c._lcu_get.calls == [_PHASE]


def test_league_closed_record_merges_history_once_the_league_client_is_back(pgc, riot_client_tft, monkeypatch):
    """Stored while League was closed; League opens inside the 900 s window
    (phase "None"): the next tick reads history and merges G's record."""
    clock = _Clock()
    monkeypatch.setattr(pgc, "time", clock)
    riot_client_tft.write(_per_round_doc())
    routes = {}
    c = _closed_league_collector(pgc, routes)
    c._idle_tick()
    assert tp.has_record(GID, tp.SOURCE_EOG) and not tp.has_record(GID, tp.SOURCE_HISTORY)
    clock.now += 120
    c._lcu = _LcuCreds(port=50000, auth="cmlvdDp4")
    c._lcu_get.routes.update(_riot_client_routes(**{_history_route(): HIST_DOC}))
    c._idle_tick()
    assert tp.load(GID)["sources"] == ["eog", "history"]
    assert c._tft_state()["awaiting"] == {}


# -- S144-R-89: a backlog stored while the League client was closed --------------------

def _backlog(pgc, riot_client_tft, monkeypatch, games):
    """`games` standalone games captured 2400 s apart with League closed.
    Returns (collector, clock, their ids oldest first, open_league)."""
    clock = _Clock()
    monkeypatch.setattr(pgc, "time", clock)
    c = _closed_league_collector(pgc)
    ids = [GID + i for i in range(games)]
    for i, gid in enumerate(ids):
        clock.now += 2400 if i else 0
        riot_client_tft.client["game_id"] = str(gid)
        riot_client_tft.write(_per_round_doc(gid))
        c._idle_tick()
        assert tp.has_record(gid, tp.SOURCE_EOG), gid

    def newest_first(path):
        asked = int(path.rsplit("count=", 1)[1])
        out = []
        for gid in reversed(ids[-asked:]):
            game = json.loads(json.dumps(HIST_DOC["games"][0]))
            game["json"]["game_id"] = gid
            out.append(game)
        return {"games": out}

    def open_league(after_s):
        for _ in range(int(after_s // 600)):    # the tick goes on while League is closed
            clock.now += 600
            c._idle_tick()
        c._lcu = _LcuCreds(port=50000, auth="cmlvdDp4")
        routes = _riot_client_routes()
        real = c._lcu_get

        def get(path):
            if path.startswith(_history_route()):
                real.calls.append(path)
                return newest_first(path)
            real.routes = routes
            return real(path)
        get.calls = real.calls
        c._lcu_get = get
        for _ in range(3):
            c._idle_tick()
            clock.now += 61
    return c, clock, ids, open_league


def _history_counts(c):
    return [int(p.rsplit("count=", 1)[1]) for p in c._lcu_get.calls
            if p.startswith(_history_route())]


@pytest.mark.parametrize("read_before", [False, True], ids=["first_read", "read_before"])
def test_a_backlog_from_a_closed_league_all_gets_history(pgc, riot_client_tft, monkeypatch, read_before):
    c, _clock, ids, open_league = _backlog(pgc, riot_client_tft, monkeypatch, 8)
    c._tft_state()["backfilled"] = read_before
    open_league(3600)
    assert [g for g in ids if not tp.has_record(g, tp.SOURCE_HISTORY)] == []
    assert _history_counts(c) == [8]
    assert c._tft_state()["awaiting"] == {}


def test_one_game_merges_when_league_opens_an_hour_later(pgc, riot_client_tft, monkeypatch):
    c, _clock, ids, open_league = _backlog(pgc, riot_client_tft, monkeypatch, 1)
    c._tft_state()["backfilled"] = True
    open_league(3600)
    assert tp.load(ids[0])["sources"] == ["eog", "history"]


def test_the_history_read_stops_at_the_routes_ceiling(pgc, riot_client_tft, monkeypatch):
    c, clock, _ids, open_league = _backlog(pgc, riot_client_tft, monkeypatch, 1)
    for extra in range(24):
        c._tft_state()["awaiting"][GID + 100 + extra] = clock.now + 900
    open_league(0)
    assert _history_counts(c)[0] == 20


def test_a_recovered_game_is_rated_with_its_level_and_stage(pgc, riot_client_tft, monkeypatch, tmp_path):
    import sqlite3
    monkeypatch.setattr(pgc, "_RATING_ROOT", tmp_path)
    (tmp_path / "data").mkdir(exist_ok=True)

    def stored():
        with contextlib.closing(sqlite3.connect(tmp_path / "data" / "match_history.db")) as con:
            return con.execute("SELECT tft_level, tft_stage FROM matches WHERE mode='TFT'").fetchall()
    c, _clock, _ids, open_league = _backlog(pgc, riot_client_tft, monkeypatch, 1)
    assert stored() == [(0, 0)]
    open_league(3600)
    level, stage = stored()[0]
    assert level > 0 and stage > 0
    assert len(stored()) == 1
