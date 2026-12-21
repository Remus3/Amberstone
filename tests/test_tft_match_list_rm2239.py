"""RM-2239: the TFT match list and one review per stored game.

GET /api/tft/matches carries each game's final board, and
GET /api/tft/match/<id> carries `review`, the same payload the Post Game Review
card reads for the newest game (dashboard/builders_last_match.py
_build_tft_last_match), so an older game opens the same card. Synthetic ids
over the sanitised tracked fixtures; no network, no live store.
"""
from __future__ import annotations

import copy
import json

import pytest

from core import live_game_gate
from dashboard import builders_last_match as blm
from dashboard import routes_tft as rt
from tests.test_routes_tft import EOG_DOC, FIXTURE_GAME_ID, HIST_DOC, LOCAL_PUUID, _get, _store
from tft import tft_placement as tp

T0 = 1_792_900_000.0


@pytest.fixture
def env(tmp_path, monkeypatch):
    """Every store the routes read, redirected under tmp_path."""
    monkeypatch.setattr(rt, "ROUNDS_DB_PATH", tmp_path / "tft" / "tft_rounds.db")
    monkeypatch.setattr(rt, "EXPORTS_DIR", tmp_path / "exports")
    monkeypatch.setattr(tp, "_STORE_DIR", tmp_path / "tft_matches")
    monkeypatch.setattr(live_game_gate, "HEALTH_PATH", tmp_path / "health.json")
    monkeypatch.setattr(blm, "_APP_DIR", tmp_path)
    rt._reset_for_tests()
    yield tmp_path
    rt._reset_for_tests()


def _put(game_id, now, placement=None):
    doc = copy.deepcopy(EOG_DOC)
    doc["gameId"] = game_id
    rec = tp.parse_eog(doc, now=now)
    if placement is not None:
        rec["local_placement"] = placement
    assert tp.persist(rec)


def _matches(query=""):
    h = _get("/api/tft/matches" + query)
    assert h.status == 200, h.body
    return h.json()


def test_every_stored_game_is_listed_newest_first_with_its_final_board(env):
    for i in range(3):
        _put(2_000_000_001 + i, T0 + 3600 * i, placement=i + 1)
    got = _matches("?limit=200")
    assert [m["game_id"] for m in got["matches"]] == [2_000_000_003, 2_000_000_002, 2_000_000_001]
    assert [m["placement"] for m in got["matches"]] == [3, 2, 1]
    for m in got["matches"]:
        assert m["set_id"] == 18 and m["queue_kind"] == "normal" and m["ended_at"]
        assert len(m["board"]) == 9
        assert set(m["board"][0]) == {"name", "star", "cost"}
    # The strongest units lead: star, then cost, then the record's order.
    ranks = [(u["star"], u["cost"]) for u in got["matches"][0]["board"]]
    assert ranks == sorted(ranks, reverse=True)


def test_a_store_row_takes_its_board_from_the_postgame_record(env):
    _store(env)
    rec = tp.parse_eog(EOG_DOC, now=T0)
    assert tp.persist(rec)
    by_game = {m["game_id"]: m for m in _matches()["matches"]}
    assert len(by_game[FIXTURE_GAME_ID]["board"]) == 9
    others = [m for g, m in by_game.items() if g != FIXTURE_GAME_ID]
    assert others and all(m["board"] == [] for m in others)


def test_a_match_carries_the_review_the_newest_game_gets(env):
    _put(2_000_000_001, T0, placement=5)
    _put(2_000_000_002, T0 + 3600, placement=2)
    older = _get("/api/tft/match/2000000001").json()
    newest = _get("/api/tft/match/2000000002").json()
    assert older["review"]["placement"] == 5
    assert older["review"]["game_id"] == 2_000_000_001
    live = blm._build_last_match()
    assert live["kind"] == "tft"
    assert newest["review"] == json.loads(json.dumps(live["match"]))


def test_a_merged_record_reviews_with_level_gold_and_last_round(env):
    assert tp.persist(tp.parse_eog(EOG_DOC, now=T0))
    for rec in tp.parse_history(HIST_DOC, LOCAL_PUUID, now=T0):
        tp.persist(rec)
    review = _get(f"/api/tft/match/{FIXTURE_GAME_ID}").json()["review"]
    assert review["level"] and review["last_round"] and review["traits"]


def test_a_match_with_no_postgame_record_has_no_review(env):
    _store(env)
    row = next(m for m in _matches()["matches"] if not m["open"])
    got = _get(f"/api/tft/match/{row['id']}").json()
    assert got["found"] is True and got["postgame"] is None and got["review"] is None


def test_an_empty_store_lists_nothing(env):
    got = _matches()
    assert got["ok"] is True and got["count"] == 0 and got["matches"] == []


def test_only_a_game_being_played_now_reads_in_progress(monkeypatch):
    monkeypatch.setattr(rt.time, "time", lambda: T0)
    row = {"match_id": "m1", "game_id": 7, "started_at": T0 - 600, "ended_at": None}
    assert rt._summary_from_store(row)["in_progress"] is True
    for over in ({"started_at": T0 - 86400}, {"started_at": None}, {"ended_at": T0 - 1}):
        assert rt._summary_from_store({**row, **over})["in_progress"] is False


def test_a_post_game_record_means_the_game_is_over(env):
    _put(2_000_000_009, T0, placement=4)
    rec = tp.load(2_000_000_009)
    open_row = {"id": "m9", "ended_at": None, "open": True, "in_progress": True, "placement": None,
                "set_id": None, "queue_id": None, "queue_kind": None, "sources": []}
    assert rt._merge_summary(open_row, rec)["in_progress"] is False
    assert _matches()["matches"][0]["in_progress"] is False
