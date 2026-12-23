"""scripts/rerate_tft_names.py: stored TFT ratings with guessed names, corrected in place.

Synthetic ids and a hand-written set file under tmp_path (S144-R-244 backfill).
"""
from __future__ import annotations

import sqlite3

import pytest

import performance_tracker as pt
from core.match_db import MatchDB
from scripts import rerate_tft_names as tool
from tests.test_tft_set_names_s144r244 import GID, _history, root  # noqa: F401 - fixture
from tft import tft_placement as tp


@pytest.fixture
def world(root, monkeypatch):  # noqa: F811
    """A root whose one rating was stored with the id-spelled trait names."""
    monkeypatch.setattr(tool, "_refusal", lambda r: "")
    dbs = {}
    monkeypatch.setattr(pt, "_get_db", lambda d: dbs.setdefault(
        str(d), MatchDB(root / "data" / "match_history.db")))
    (root / "data" / "ratings").mkdir()
    store = root / "data" / "tft_matches"
    assert tp.persist(_history(), store_dir=store)
    row = pt.plan_tft_rating(root, GID, store_dir=store)["row"]
    row.update(tft_comp="Alune Unique Trait 1", tft_traits=["Alune Unique Trait 1"])
    assert pt._tft_db_write(root, row)
    yield root
    for db in dbs.values():
        db.close()


def _row(root_dir, col="*"):
    conn = sqlite3.connect(root_dir / "data" / "match_history.db")
    try:
        rows = conn.execute(f"SELECT {col} FROM matches").fetchall()
    finally:
        conn.close()
    assert len(rows) == 1
    return rows[0]


def _files(root_dir):
    return {p: p.read_bytes() for p in root_dir.rglob("*")
            if p.is_file() and p.suffix in {".db", ".json"}}


def test_the_dry_run_reports_and_changes_nothing(world):
    before = _files(world)
    report = tool.run(world)
    assert [(c["comp"], c["new_comp"]) for c in report["change"]] == [
        ("Alune Unique Trait 1", "Ravager 2")]
    assert report["held"] == [] and "backup" not in report
    assert _files(world) == before


def test_apply_backs_up_corrects_and_is_done(world):
    grade = _row(world, "grade, tft_placement, id, timestamp")
    report = tool.run(world, apply=True)
    assert _row(world, "tft_comp")[0] == "Ravager 2"
    assert _row(world, "grade, tft_placement, id, timestamp") == grade
    kept = sqlite3.connect(report["backup"] + "/match_history.db")
    assert kept.execute("SELECT tft_comp FROM matches").fetchone()[0] == "Alune Unique Trait 1"
    kept.close()
    assert "backup" not in tool.run(world, apply=True)


def test_a_grade_that_would_change_is_left_alone(world):
    conn = sqlite3.connect(world / "data" / "match_history.db")
    conn.execute("UPDATE matches SET grade = 'Z'")
    conn.commit()
    conn.close()
    report = tool.run(world, apply=True)
    assert report["change"] == [] and len(report["held"]) == 1
    assert _row(world, "tft_comp, grade") == ("Alune Unique Trait 1", "Z")


def test_apply_refuses_beside_a_live_game(world, monkeypatch):
    monkeypatch.setattr(tool, "_refusal", lambda r: "a game is running")
    before = _files(world)
    with pytest.raises(SystemExit, match="a game is running"):
        tool.run(world, apply=True)
    assert _files(world) == before
