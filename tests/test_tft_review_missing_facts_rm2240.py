"""RM-2240: the TFT review says why values are missing, and counts traits itself.

A game captured from the standalone client's file has no level, gold left, last
round or traits. The review names the reason (Riot refusing the key, or the
file), and shows traits counted from the final board with the set's own names.
"""
from __future__ import annotations

import copy
import json

import pytest

import dashboard.builders_last_match as blm
from core import live_game_gate
from tests.test_tft_match_v1_history_s144r245 import _Ident, _Riot
from tests.test_tft_set_names_s144r244 import SET19, _history, _standalone
from tft import tft_final_board as fb
from tft import tft_match_v1_history as mh
from tft import tft_placement as tp


@pytest.fixture
def app(tmp_path, monkeypatch):
    path = tmp_path / "data" / "meta" / "tft_set19_cdragon.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(SET19), encoding="utf-8")
    monkeypatch.setattr(blm, "_APP_DIR", tmp_path)
    monkeypatch.setenv("RC_STATE_ROOT", str(tmp_path))
    real, gap = fb.traits_on_board, fb.traits_gap
    monkeypatch.setattr(fb, "traits_on_board", lambda rec: real(rec, tmp_path))
    monkeypatch.setattr(fb, "traits_gap", lambda rec: gap(rec, tmp_path))
    return tmp_path


def _status(app_dir, status, **more):
    path = mh.status_path(app_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"status": status, **more}), encoding="ascii")


def _set19(app_dir, **change):
    doc = {**copy.deepcopy(SET19), **change}
    (app_dir / "data" / "meta" / "tft_set19_cdragon.json").write_text(
        json.dumps(doc), encoding="utf-8")


def _units(flag, champion="DA_Kaisa19"):
    return [{**u, "apiName": champion if u["name"] == "Kai'Sa" else u["apiName"],
             **({} if flag is None else {"traits_complete": flag})} for u in SET19["units"]]


def _match(rec):
    return blm._build_tft_last_match(rec)["match"]


def test_a_game_with_every_value_has_no_note(app):
    _status(app, "refused")
    got = _match(tp.merge(None, _history()))
    assert got["missing_note"] == "" and got["traits_from_board"] is False
    assert [t["units"] for t in got["traits"]] == [2, 1]
    assert got["traits_note"] == ""


_UNCLEAR = "Riot refused the key. Check that it is still valid and that it has TFT access."


@pytest.mark.parametrize(("status", "words"), [
    ("refused", "Riot refused the key"), ("ok", "does not hold them"), (None, "does not hold")])
def test_a_missing_value_names_its_reason(app, status, words):
    if status:
        _status(app, status)
    got = _match(tp.merge(_standalone(), None))
    assert (got["level"], got["last_round"]) == (None, None)
    assert words in got["missing_note"]
    if status == "refused":
        assert _UNCLEAR in got["missing_note"]


def test_the_run_writes_the_state_root_and_the_review_reads_it_there(tmp_path, monkeypatch):
    """The packaged app keeps its data outside the install folder (WA9)."""
    install, state = tmp_path / "install", tmp_path / "state"
    monkeypatch.setenv("RC_STATE_ROOT", str(state))
    monkeypatch.setattr(mh, "ROOT", install)
    monkeypatch.setattr(blm, "_APP_DIR", install)
    monkeypatch.setattr(live_game_gate, "HEALTH_PATH", tmp_path / "health.json")
    assert tp.persist(_standalone(), store_dir=install.joinpath(*mh.STORE_DIR))
    out = mh.fill(riot=_Riot(fail_at="account"), identity=_Ident(), rate=lambda *_a, **_k: None)
    assert out["status"] == "refused"
    assert state.joinpath(*mh.STATUS_FILE).is_file()
    assert not install.joinpath(*mh.STATUS_FILE).exists()
    note = _match(tp.merge(_standalone(), None))["missing_note"]
    assert "check that the key is still valid" in note


def test_the_status_file_stays_in_the_checkout_without_a_state_root(monkeypatch):
    monkeypatch.delenv("RC_STATE_ROOT", raising=False)
    assert mh.status_path() == mh.ROOT.joinpath(*mh.STATUS_FILE)


@pytest.mark.parametrize(("endpoint", "account", "match", "words"), [
    ("account_v1", "refused", None, "check that the key is still valid"),
    ("tft_match_v1_detail", "ok", "refused", "add TFT access to that key"),
    ("tft_match_v1_detail", "from_cache", "refused", _UNCLEAR),
    ("tft_match_v1_detail", "ok", "some_ok", _UNCLEAR),
    ("tft_match_v1_detail", "ok", None, _UNCLEAR),
    ("tft_match_v1_detail", None, None, _UNCLEAR), (7, ["ok"], {}, _UNCLEAR)])
def test_the_note_claims_only_what_the_last_run_showed(app, endpoint, account, match, words):
    more = {"refused_endpoint": endpoint, "account_lookup": account, "match_lookup": match}
    _status(app, "refused", **{k: v for k, v in more.items() if v is not None})
    note = _match(tp.merge(_standalone(), None))["missing_note"]
    assert words in note and ("add TFT access" in note) is ("add TFT access" in words)


def test_a_full_set_file_counts_without_a_note(app):
    for complete in ({}, {"_complete": True}):
        _set19(app, **complete)
        got = _match(tp.merge(_standalone(), None))
        assert got["traits_from_board"] is True and got["traits_note"] == ""


@pytest.mark.parametrize(("change", "words"), [
    ({"_complete": False, "_trait_coverage": "origins+revealed-uniques only; classes unrevealed",
      "units": _units(False)}, "lists each unit's origin but not its class yet"),
    ({"_complete": False, "units": _units(False)}, "does not list every unit's traits yet"),
    ({"_complete": False, "units": _units(None)}, "does not list every unit's traits yet"),
], ids=["origins", "unit_flag", "no_flag"])
def test_partial_set_data_says_the_count_is_partial(app, change, words):
    _set19(app, **change)
    got = _match(tp.merge(_standalone(), None))
    assert got["traits_from_board"] is True
    assert got["traits_note"].startswith("Partial count, so real numbers can be higher.")
    assert words in got["traits_note"] and "RC has no traits for" not in got["traits_note"]


@pytest.mark.parametrize("change", [
    {"_complete": False, "units": _units(True)},
    {"_complete": True, "units": _units(False), "_trait_coverage": "origins only"},
], ids=["every_unit_done", "file_done"])
def test_the_note_goes_away_once_the_data_is_complete(app, change):
    _set19(app, **change)
    assert _match(tp.merge(_standalone(), None))["traits_note"] == ""


def test_a_unit_the_set_file_lacks_is_named(app):
    _set19(app, units=_units(None, champion="DA_Other19"))
    got = _match(tp.merge(_standalone(), None))
    assert got["traits"] == [] and got["traits_from_board"] is False
    assert "RC has no traits for Kaisa." in got["traits_note"]
    assert "yet" not in got["traits_note"]


def test_a_unit_with_no_traits_is_unknown_only_in_unfinished_data(app):
    bare = [{**u, "traits": []} for u in SET19["units"]]
    _set19(app, units=bare)
    assert _match(tp.merge(_standalone(), None))["traits_note"] == ""
    _set19(app, units=bare, _complete=False)
    assert "RC has no traits for Kai'Sa." in _match(tp.merge(_standalone(), None))["traits_note"]


def test_traits_are_counted_from_the_board_when_none_are_recorded(app):
    got = _match(tp.merge(_standalone(), None))
    assert got["traits_from_board"] is True
    assert [(t["name"], t["units"], t["active"]) for t in got["traits"]] == [("K/DA", 1, False)]


def test_a_set_without_a_file_counts_nothing(app):
    (app / "data" / "meta" / "tft_set19_cdragon.json").unlink()
    got = _match(tp.merge(_standalone(), None))
    assert got["traits"] == [] and got["traits_from_board"] is False
    assert got["traits_note"].startswith("Traits cannot be counted: RC has no data")


@pytest.mark.parametrize("junk", [None, [], {}, {"players": 3}, {"players": [{"is_local": True}]}])
def test_a_malformed_record_counts_nothing(junk):
    assert fb.traits_on_board(junk) == []
    assert fb.traits_gap(junk) == {}
