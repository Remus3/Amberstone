"""The WPA model loader and the assists parse treat a too-deep JSON record as unreadable (S144-P-1297).

core/post_game_score.py parsed two JSON inputs in a try that caught
ValueError (and OSError / TypeError) but not RecursionError:

- load_model: docstring "Returns None if missing or unparseable so callers
  can fall back gracefully". A model file nested past the recursion limit
  raised out of it instead. The five dashboard WPA routes guard their own
  call, but the core compute_*_from_db entry points (core/item_wpa.py,
  core/rune_wpa.py, core/skill_wpa.py, core/summoner_spell_wpa.py,
  core/aram_item_interaction.py, the last driven by
  tools/aram_item_interaction_precompute.py) call it bare.
- _apply_champion_kill: a CHAMPION_KILL row whose assisting_ids_json is
  too deep raised out of compute_match_wpa (and build_training_samples)
  for the whole match, though a bad assists value already reads as no
  assists for ValueError / TypeError.

The fix adds RecursionError, and only RecursionError, to both caught sets.
Measured on CPython 3.14: json.loads("[" * 200000 + "]" * 200000) raises
RecursionError. A plain RuntimeError (a programming error) still surfaces.
"""
from __future__ import annotations

import json
import logging
import sqlite3
from types import SimpleNamespace

import pytest

from core import post_game_score as pgs
from tests.test_post_game_score import _seed_synthetic_match

DEEP = "[" * 200000 + "]" * 200000


def _model_doc(**extra) -> str:
    doc = {
        "version": pgs.WPA_MODEL_VERSION,
        "n_samples": 7,
        "feature_names": list(pgs.FEATURE_NAMES),
        "weights": [0.0] * pgs.WPA_FEATURE_COUNT,
    }
    doc.update(extra)
    return json.dumps(doc)


def test_premise_deep_document_raises_recursion_error():
    with pytest.raises(RecursionError):
        json.loads(DEEP)


# ---- load_model -------------------------------------------------------------

def test_load_model_returns_none_for_a_too_deep_file(tmp_path, caplog):
    p = tmp_path / "model.json"
    p.write_bytes(DEEP.encode("ascii"))
    with caplog.at_level(logging.WARNING, logger="rc.post_game_score"):
        assert pgs.load_model(p) is None
    hits = [r for r in caplog.records if r.name == "rc.post_game_score"
            and "load_model" in r.getMessage()]
    assert len(hits) == 1, [r.getMessage() for r in hits]


def test_load_model_deep_but_legal_document_still_loads(tmp_path):
    # Positive control: nesting well inside the limit is a valid model with
    # an unused extra key, so the fix must not refuse depth as such.
    nested = json.loads("[" * 50 + "]" * 50)
    p = tmp_path / "model.json"
    p.write_text(_model_doc(extra_nested=nested), encoding="utf-8")
    model = pgs.load_model(p)
    assert isinstance(model, pgs.WpaModel)
    assert model.n_samples == 7
    assert len(model.weights) == pgs.WPA_FEATURE_COUNT


def test_item_wpa_entry_point_falls_back_on_a_too_deep_model(tmp_path):
    # A bare core caller: the from_db entry point reaches load_model before
    # it opens the DB, so a deep model file must not raise out of it.
    from core import item_wpa

    db = tmp_path / "rh.db"
    conn = sqlite3.connect(str(db))
    try:
        _seed_synthetic_match(conn, "TEST_DEEP_MODEL")
    finally:
        conn.close()
    model_path = tmp_path / "model.json"
    model_path.write_bytes(DEEP.encode("ascii"))
    # The synthetic timeline DB has no participants table, so the sweep
    # AFTER load_model fails on it. Reaching that SQLite error (and not a
    # RecursionError) proves load_model returned and the caller went on.
    with pytest.raises(sqlite3.OperationalError, match="participants"):
        item_wpa.compute_item_wpa_from_db(db, model_path=model_path)


def test_load_model_plain_runtime_error_still_surfaces(tmp_path, monkeypatch):
    def boom(*_a, **_k):
        raise RuntimeError("programming error")

    p = tmp_path / "model.json"
    p.write_text(_model_doc(), encoding="utf-8")
    monkeypatch.setattr(pgs, "json", SimpleNamespace(load=boom, loads=boom))
    with pytest.raises(RuntimeError):
        pgs.load_model(p)


# ---- _apply_champion_kill / compute_match_wpa ---------------------------------

def test_apply_champion_kill_reads_a_too_deep_assists_value_as_no_assists():
    state = pgs.MatchState()
    pgs._apply_champion_kill(state, 5, 7, DEEP)
    assert state.kills_team100 == 1
    assert state.deaths_team200 == 1
    assert state.assists_team100 == 0
    assert state.assists_team200 == 0


def test_apply_champion_kill_legal_assists_still_counted():
    # Positive control for the parse path the fix sits on.
    state = pgs.MatchState()
    pgs._apply_champion_kill(state, 5, 7, "[1, 2, 8]")
    assert state.assists_team100 == 2
    assert state.assists_team200 == 1


def test_apply_champion_kill_plain_runtime_error_still_surfaces(monkeypatch):
    def boom(*_a, **_k):
        raise RuntimeError("programming error")

    monkeypatch.setattr(pgs, "json", SimpleNamespace(load=boom, loads=boom))
    with pytest.raises(RuntimeError):
        pgs._apply_champion_kill(pgs.MatchState(), 5, 7, "[1]")


def test_compute_match_wpa_survives_a_too_deep_assists_row(tmp_path):
    db = tmp_path / "rh.db"
    conn = sqlite3.connect(str(db))
    try:
        _seed_synthetic_match(conn, "TEST_DEEP_ASSISTS")
        conn.execute(
            "UPDATE timeline_events SET assisting_ids_json = ? "
            "WHERE match_id = ? AND event_type = 'CHAMPION_KILL'",
            (DEEP, "TEST_DEEP_ASSISTS"),
        )
        conn.commit()
        out = pgs.compute_match_wpa(conn, "TEST_DEEP_ASSISTS")
    finally:
        conn.close()
    assert out["ok"] is True
    assert out["event_count"] == 3
    kill = next(e for e in out["events"] if e["type"] == "CHAMPION_KILL")
    assert kill["actor"] == 5
    assert kill["victim"] == 7
