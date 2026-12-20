"""s144 true-audit cycle 867: a synthetic match id names ONE game.

The synthetic id ended in a counter that restarts at 1 with every process, so
the first Sona ARAM after each RC start was ``sess_ARAM_Sona_1`` again. The id
is the only match key those rows carry, and scripts/build_champion_benchmarks.py
keeps one sample per (match id, metric), so games from different RC runs
collapsed into one.

The same store also took rows from the test suite: tests/conftest.py did not
redirect ``core.match_metrics.DB_PATH``, so a coach test in a checkout with
capture enabled appended fixture rows to the live data/match_metrics.db.
"""
from __future__ import annotations

import importlib.util
import re
import sqlite3
from pathlib import Path

from core import live_metrics, match_metrics

_ROOT = Path(__file__).resolve().parent.parent


class _Holder:
    """Stand-in for a coach instance."""


def _fresh_module():
    """core/live_metrics.py executed again, as a new process would."""
    spec = importlib.util.spec_from_file_location(
        "live_metrics_fresh_copy", _ROOT / "core" / "live_metrics.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _mint(mod, clock=30):
    return mod.match_key(
        _Holder(), {"champion": "Sona", "game_time_s": clock}, {}, "ARAM")


def test_first_id_of_two_processes_differs():
    ids = {_mint(_fresh_module()) for _ in range(5)}
    assert len(ids) == 5, ids


def test_ids_within_one_process_differ():
    mod = _fresh_module()
    ids = [_mint(mod) for _ in range(5)]
    assert len(set(ids)) == 5, ids


def test_id_shape_and_stability_within_a_game():
    mod = _fresh_module()
    holder = _Holder()
    keys = {mod.match_key(holder, {"champion": "Sona", "game_time_s": t}, {}, "ARAM")
            for t in (30, 90, 600)}
    assert len(keys) == 1
    assert re.fullmatch(r"sess_ARAM_Sona_[0-9a-f]{12}-1", keys.pop())


def test_the_suite_never_points_the_recorder_at_the_live_store():
    live = _ROOT / "data" / "match_metrics.db"
    assert Path(match_metrics.DB_PATH).resolve() != live.resolve()


def test_an_enabled_stream_writes_to_the_redirected_store(monkeypatch):
    monkeypatch.setattr(live_metrics, "_ENV_ENABLED", True)
    holder = _Holder()
    rows = live_metrics.stream(
        holder, {"champion": "Sona", "game_time_s": 30, "level": 3, "cs": 4},
        {}, "ARAM")
    assert rows > 0
    conn = sqlite3.connect(match_metrics.DB_PATH)
    try:
        stored = conn.execute(
            "SELECT COUNT(*) FROM match_metrics WHERE match_id = ?",
            (holder._streamer.match_id,)).fetchone()[0]
    finally:
        conn.close()
    assert stored == rows
