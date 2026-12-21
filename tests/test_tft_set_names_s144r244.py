"""S144-R-244: a stored TFT game shows the game's own names.

A record built from match history or from the standalone client's file names
units, items and traits by a spelling rule over their ids. The set's own file
holds the real name for those ids; it replaces a name only where that rule is
what gave it, so a name the client sent always stays. Synthetic ids only.
"""
from __future__ import annotations

import copy
import json
import os

import pytest

from core import live_game_gate
from dashboard import builders_last_match as blm
from dashboard import routes_tft as rt
from tests.test_routes_tft import _get
from tft import tft_final_board as fb
from tft import tft_placement as tp
from tft import tft_set

GID = 1000000001
SID = 4242
ME = "11111111-1111-1111-1111-111111111111"
SET19 = {
    "units": [{"apiName": "DA_Kaisa19", "name": "Kai'Sa", "cost": 5, "traits": ["K/DA"]},
              {"apiName": "DA_Alune19", "name": "Alune", "cost": 5, "traits": ["Attuned"]}],
    "unit_traits": {"Kai'Sa": ["K/DA"], "Alune": ["Attuned"]},
    "traits": [{"apiName": "DA_AluneUniqueTrait19", "name": "Attuned", "breakpoints": [1]},
               {"apiName": "DA_Slayer19", "name": "Ravager", "breakpoints": [2, 4, 6]},
               {"apiName": "DA_KDA19", "name": "K/DA", "breakpoints": [5, 7]}],
    "items": [{"apiName": "DA_Component_GiantsBelt", "name": "Giant's Belt"},
              {"apiName": "DA_Artifact_GamblersBlade", "name": "Gambler's Blade"}],
    "augments": [],
}


@pytest.fixture
def root(tmp_path):
    path = tmp_path / "data" / "meta" / "tft_set19_cdragon.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(SET19), encoding="utf-8")
    return tmp_path


def _history(set_number=19):
    game = {"json": {"game_id": GID, "queue_id": 1100, "tft_set_number": set_number,
                     "tft_set_core_name": f"TFTSet{set_number}", "game_length": 1800.0,
                     "game_datetime": 1_790_000_000_000,
                     "participants": [{
                         "puuid": ME, "placement": 2, "level": 9, "last_round": 33,
                         "gold_left": 1,
                         "units": [{"character_id": "DA_Kaisa19", "tier": 2, "rarity": 4,
                                    "itemNames": ["DA_Component_GiantsBelt"]}],
                         "traits": [{"name": "DA_AluneUniqueTrait19", "num_units": 1,
                                     "tier_current": 1},
                                    {"name": "DA_Slayer19", "num_units": 2,
                                     "tier_current": 1}]}]}}
    rec = tp.parse_history_game(game, ME, now=1_790_002_000.0)
    assert rec
    return rec


def _standalone(champion="DA_Kaisa19"):
    doc = {"gameId": GID, "queueId": 1100, "queueType": "RANKED_TFT",
           "statsBlock": {"setCoreName": "TFTSet19", "gameLengthSeconds": 1800, "players": [
               {"playerId": SID, "ffaStanding": 1, "health": 10, "boardPieces": [
                   {"championName": champion, "starLevel": 2, "price": 5,
                    "itemNames": ["DA_Component_GiantsBelt", "DA_Artifact_GamblersBlade"]}]}]}}
    rec = tp.parse_gameclient_eog(doc, now=1_790_002_000.0, local_summoner_id=SID)
    assert rec
    return rec


def _local(rec):
    return next(p for p in rec["players"] if p.get("is_local"))


def test_a_history_record_takes_the_sets_trait_names(root):
    fin = fb.final_from_record(tp.merge(None, _history()), root=root)
    assert fin["traits"] == ["Ravager 2", "Attuned 1"]
    named = _local(fb.with_set_names(tp.merge(None, _history()), root))
    assert [(t["name"], t["units"]) for t in named["traits"]] == [("Ravager", 2), ("Attuned", 1)]
    assert fb.classify_traits(named["traits"], fb.trait_breakpoints(19, root))[0]["tiers"] == 3


def test_a_standalone_record_takes_the_sets_unit_and_item_names(root):
    fin = fb.final_from_record(tp.merge(_standalone(), None), root=root)
    assert fin["board"][0]["name"] == "Kai'Sa"
    assert fin["board"][0]["items"] == ["Giant's Belt", "Gambler's Blade"]
    assert fin["units"] == ["Kai'Sa 2-star"]


def test_a_name_the_client_sent_stays(root):
    rec = tp.merge(_standalone(), None)
    unit = _local(rec)["board"][0]
    unit["name"], unit["items"][0]["name"] = "Kai Sa the Sent", "Sent Belt"
    named = _local(fb.with_set_names(rec, root))["board"][0]
    assert named["name"] == "Kai Sa the Sent"
    assert [i["name"] for i in named["items"]] == ["Sent Belt", "Gambler's Blade"]


def test_an_id_or_a_set_with_no_file_entry_keeps_todays_name(root):
    named = _local(fb.with_set_names(tp.merge(_standalone("DA_MechaZed19"), None), root))
    assert named["board"][0]["name"] == "Mecha Zed"
    rec = tp.merge(None, _history(97))
    assert fb.with_set_names(rec, root) == rec


@pytest.mark.parametrize("junk", [None, [], "x", {}, {"set_core_name": "TFTSet19", "players": 4},
                                  {"set_core_name": "TFTSet19", "players": [
                                      None, {"board": [3, {"character_id": 5, "name": None}],
                                             "traits": "x"}]}],
                         ids=["none", "list", "text", "empty", "players", "rows"])
def test_a_malformed_record_comes_back_as_it_was(root, junk):
    before = copy.deepcopy(junk)
    assert fb.with_set_names(junk, root) == before


def test_the_callers_record_and_the_store_are_not_changed(root):
    store = root / "store"
    assert tp.persist(_standalone(), store_dir=store)
    raw = {p.name: p.read_bytes() for p in store.iterdir()}
    rec = tp.load(GID, store_dir=store)
    before = copy.deepcopy(rec)
    assert fb.with_set_names(rec, root) != before
    assert rec == before
    assert {p.name: p.read_bytes() for p in store.iterdir()} == raw


def test_a_rewritten_set_file_is_read_on_the_next_call(root):
    rec = tp.merge(_standalone(), None)
    assert _local(fb.with_set_names(rec, root))["board"][0]["name"] == "Kai'Sa"
    path = root / "data" / "meta" / "tft_set19_cdragon.json"
    doc = copy.deepcopy(SET19)
    doc["units"][0]["name"] = "Kai'Ta"          # the same size: the mtime tells
    path.write_text(json.dumps(doc), encoding="utf-8")
    at = path.stat().st_mtime + 5
    os.utime(path, (at, at))
    assert _local(fb.with_set_names(rec, root))["board"][0]["name"] == "Kai'Ta"


def test_the_review_and_the_match_route_show_the_names(root, monkeypatch):
    monkeypatch.setattr(tft_set, "ROOT", root)
    monkeypatch.setattr(tp, "_STORE_DIR", root / "tft_matches")
    monkeypatch.setattr(blm, "_APP_DIR", root)
    monkeypatch.setattr(rt, "ROUNDS_DB_PATH", root / "absent.db")
    monkeypatch.setattr(live_game_gate, "HEALTH_PATH", root / "health.json")
    rt._reset_for_tests()
    assert tp.persist(_standalone())
    newest = blm._build_last_match()["match"]["board"][0]
    assert newest["name"] == "Kai'Sa"
    got = _get(f"/api/tft/match/{GID}").json()
    assert got["review"]["board"][0]["name"] == "Kai'Sa"
    assert _local(got["postgame"])["board"][0]["items"][0]["name"] == "Giant's Belt"
    assert _get("/api/tft/matches").json()["matches"][0]["board"][0]["name"] == "Kai'Sa"
    rt._reset_for_tests()
