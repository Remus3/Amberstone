"""RM-2240: the TFT review says why values are missing, and counts traits itself.

A game captured from the standalone client's file has no level, gold left, last
round or traits. The review names the reason (Riot refusing the key, or the
file), and shows traits counted from the final board with the set's own names.
"""
from __future__ import annotations

import json

import pytest

import dashboard.builders_last_match as blm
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
    real = fb.traits_on_board
    monkeypatch.setattr(fb, "traits_on_board", lambda rec: real(rec, tmp_path))
    return tmp_path


def _status(app_dir, status):
    path = mh.status_path(app_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"status": status}), encoding="ascii")


def _match(rec):
    return blm._build_tft_last_match(rec)["match"]


def test_a_game_with_every_value_has_no_note(app):
    _status(app, "refused")
    got = _match(tp.merge(None, _history()))
    assert got["missing_note"] == "" and got["traits_from_board"] is False
    assert [t["units"] for t in got["traits"]] == [2, 1]


@pytest.mark.parametrize(("status", "words"), [
    ("refused", "Riot refused RC's API key"), ("ok", "does not hold them"), (None, "does not hold")])
def test_a_missing_value_names_its_reason(app, status, words):
    if status:
        _status(app, status)
    got = _match(tp.merge(_standalone(), None))
    assert (got["level"], got["last_round"]) == (None, None)
    assert words in got["missing_note"]
    if status == "refused":
        assert "add TFT access to that key" in got["missing_note"]


def test_traits_are_counted_from_the_board_when_none_are_recorded(app):
    got = _match(tp.merge(_standalone(), None))
    assert got["traits_from_board"] is True
    assert [(t["name"], t["units"], t["active"]) for t in got["traits"]] == [("K/DA", 1, False)]


def test_a_set_without_a_file_counts_nothing(app):
    (app / "data" / "meta" / "tft_set19_cdragon.json").unlink()
    got = _match(tp.merge(_standalone(), None))
    assert got["traits"] == [] and got["traits_from_board"] is False


@pytest.mark.parametrize("junk", [None, [], {}, {"players": 3}, {"players": [{"is_local": True}]}])
def test_a_malformed_record_counts_nothing(junk):
    assert fb.traits_on_board(junk) == []
