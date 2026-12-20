"""The WPA model loader reads a wrong-shaped model file as unusable (S144-P-1298).

core/post_game_score.load_model's docstring promises None "if missing or
unparseable ... so callers can fall back gracefully", and it already caught
from_json_dict's TypeError / ValueError. Two shapes still raised out of it:

- a JSON document whose top level is not an object (a list, string, number,
  bool or null): from_json_dict calls data.get, so AttributeError;
- an overflowing integer field (n_samples or version 1e999 reads back as
  float inf): int(inf) raises OverflowError.

The five dashboard WPA routes guarded their own call with a wide tuple, but
the bare core callers (core/item_wpa.py, core/rune_wpa.py,
core/skill_wpa.py, core/summoner_spell_wpa.py,
core/aram_item_interaction.py) did not. The fix refuses a non-object top
level by name and adds OverflowError, and only OverflowError, to the shape
catch; a plain RuntimeError still surfaces.

Related (same row): _apply_champion_kill counted a non-list assists value
by iterating it, so "5" raised TypeError and a list of strings raised on the
int comparison, aborting the whole match. Assists are now read through a
vetted shape: a list, counting only int (non-bool) entries.
"""
from __future__ import annotations

import json
import logging
import sqlite3

import pytest

from core import post_game_score as pgs
from tests.test_post_game_score import _seed_synthetic_match


def _model_doc(**over) -> str:
    doc = {
        "version": pgs.WPA_MODEL_VERSION,
        "n_samples": 7,
        "feature_names": list(pgs.FEATURE_NAMES),
        "weights": [0.0] * pgs.WPA_FEATURE_COUNT,
    }
    doc.update(over)
    return json.dumps(doc)


def _load_logged(path, caplog):
    with caplog.at_level(logging.WARNING, logger="rc.post_game_score"):
        model = pgs.load_model(path)
    hits = [r for r in caplog.records if r.name == "rc.post_game_score"
            and "load_model" in r.getMessage()]
    return model, hits


# ---- non-object top level -----------------------------------------------------

@pytest.mark.parametrize("text", ["[1]", "[]", '"model"', "5", "1.5",
                                  "true", "null"])
def test_non_object_top_level_reads_as_none(tmp_path, caplog, text):
    p = tmp_path / "model.json"
    p.write_bytes(text.encode("ascii"))
    model, hits = _load_logged(p, caplog)
    assert model is None
    assert len(hits) == 1, [r.getMessage() for r in hits]


def test_non_object_warning_names_the_shape(tmp_path, caplog):
    p = tmp_path / "model.json"
    p.write_bytes(b"[1]")
    _model, hits = _load_logged(p, caplog)
    assert "list" in hits[0].getMessage()


# ---- overflowing integer fields -----------------------------------------------

@pytest.mark.parametrize("field", ["n_samples", "version"])
def test_overflowing_int_field_reads_as_none(tmp_path, caplog, field):
    p = tmp_path / "model.json"
    # json.dumps cannot write 1e999 as a number, so splice the token in.
    p.write_text(_model_doc(**{field: "__BIG__"}).replace('"__BIG__"', "1e999"),
                 encoding="utf-8")
    assert json.loads(p.read_text(encoding="utf-8"))[field] == float("inf")
    model, hits = _load_logged(p, caplog)
    assert model is None
    assert len(hits) == 1, [r.getMessage() for r in hits]


# ---- positive control and surfacing ---------------------------------------------

def test_valid_model_still_loads(tmp_path):
    p = tmp_path / "model.json"
    p.write_text(_model_doc(), encoding="utf-8")
    model = pgs.load_model(p)
    assert isinstance(model, pgs.WpaModel)
    assert model.n_samples == 7
    assert len(model.weights) == pgs.WPA_FEATURE_COUNT


def test_plain_runtime_error_in_from_json_dict_still_surfaces(tmp_path,
                                                             monkeypatch):
    def boom(_data):
        raise RuntimeError("programming error")

    p = tmp_path / "model.json"
    p.write_text(_model_doc(), encoding="utf-8")
    monkeypatch.setattr(pgs.WpaModel, "from_json_dict", staticmethod(boom))
    with pytest.raises(RuntimeError):
        pgs.load_model(p)


@pytest.mark.parametrize("text", ["[1]", _model_doc(n_samples="__BIG__")
                                  .replace('"__BIG__"', "1e999")])
def test_item_wpa_entry_point_falls_back_on_a_wrong_shaped_model(tmp_path,
                                                                 text):
    # A bare core caller: compute_item_wpa_from_db reaches load_model
    # before it opens the DB. The synthetic timeline DB has no participants
    # table, so the sweep AFTER load_model fails on it; reaching that SQLite
    # error (not AttributeError / OverflowError) proves load_model returned.
    from core import item_wpa

    db = tmp_path / "rh.db"
    conn = sqlite3.connect(str(db))
    try:
        _seed_synthetic_match(conn, "TEST_SHAPE_MODEL")
    finally:
        conn.close()
    model_path = tmp_path / "model.json"
    model_path.write_text(text, encoding="utf-8")
    with pytest.raises(sqlite3.OperationalError, match="participants"):
        item_wpa.compute_item_wpa_from_db(db, model_path=model_path)


# ---- _apply_champion_kill assists shape ---------------------------------------

@pytest.mark.parametrize("assists", ["5", '"ab"', '["x"]', "[[1]]",
                                     '{"a": 1}', "null"])
def test_wrong_shaped_assists_read_as_no_assists(assists):
    s = pgs.MatchState()
    pgs._apply_champion_kill(s, 1, 6, assists)
    assert (s.kills_team100, s.deaths_team200) == (1, 1)
    assert (s.assists_team100, s.assists_team200) == (0, 0)


def test_assists_count_only_int_entries():
    s = pgs.MatchState()
    pgs._apply_champion_kill(s, 1, 6, '[2, 3, 7, "4", true, 1.5, null]')
    assert (s.assists_team100, s.assists_team200) == (2, 1)
