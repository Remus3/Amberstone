"""tools/gated_g714_hp_curve.py - the G7-14 corpus probe (s144 lane gated cycle 160).

Read-only plumbing; nothing here ticks a row or proposes a constant. Source pins
first (the cache key, the cache file name and the 0.5 design value the tool
restates), then the estimator on synthetic timelines, then the read-only CLI.
All data is synthetic: the match keys are placeholders and no Riot id appears.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path

import pytest

from core.ds_archetype_hp_pct import archetype_target_current_hp_pct
from tests._module_view import bind_module_view
from tools import gated_g714_hp_curve as g

ROOT = Path(__file__).resolve().parent.parent


def _pf(health, health_max=1000):
    return {"championStats": {"health": health, "healthMax": health_max}}


def _frame(ts, hp_by_pid, events=()):
    return {"timestamp": ts,
            "participantFrames": {str(pid): _pf(h) for pid, h in hp_by_pid.items()},
            "events": list(events)}


def _kill(ts, victim):
    return {"type": "CHAMPION_KILL", "timestamp": ts, "victimId": victim, "killerId": 9}


def _timeline(frames, interval=60000):
    return {"info": {"frameInterval": interval, "frames": frames}}


# -- source pins ------------------------------------------------------------

def test_cache_key_prefix_matches_riot_api_timeline_key():
    src = (ROOT / "core" / "riot_api.py").read_text(encoding="utf-8")
    assert 'cache_key = f"match:v5:timeline:{match_id}"' in src
    assert g.TIMELINE_KEY_PREFIX == "match:v5:timeline:"


def test_cache_file_matches_riot_api_cache_default():
    src = (ROOT / "core" / "riot_api_cache.py").read_text(encoding="utf-8")
    assert '_DEFAULT_DB_PATH = _PROJECT_ROOT / "data" / "riot_api_cache.db"' in src
    assert g.CACHE_REL.as_posix() == "data/riot_api_cache.db"


def test_design_value_matches_the_sustained_default():
    assert archetype_target_current_hp_pct("carry") == g.DESIGN_VALUE
    assert archetype_target_current_hp_pct("bruiser") == g.DESIGN_VALUE


# -- estimator ---------------------------------------------------------------

def test_hp_fraction_shapes():
    assert g.hp_fraction(_pf(500)) == 0.5
    assert g.hp_fraction(_pf(1500)) == 1.0
    assert g.hp_fraction(_pf(500, 0)) is None
    assert g.hp_fraction(_pf(None)) is None
    assert g.hp_fraction(_pf(True)) is None
    assert g.hp_fraction({}) is None
    assert g.hp_fraction("x") is None


def test_kill_sample_bucketed_by_gap_to_the_prior_frame():
    tl = _timeline([
        _frame(0, {1: 1000}),
        _frame(60000, {1: 400}, [_kill(68000, 1)]),
        _frame(120000, {1: 1000}),
    ])
    res = g.kill_window_samples(tl, [5, 8, 10])
    assert res["samples"][5.0] == []
    assert res["samples"][8.0] == [0.4]  # gap exactly 8 s is inside W = 8
    assert res["samples"][10.0] == [0.4]
    assert res["counts"]["kills"] == 1


def test_kill_uses_the_frame_before_the_kill_not_the_one_after():
    tl = _timeline([
        _frame(0, {1: 1000}),
        _frame(60000, {1: 700}),
        _frame(120000, {1: 100}, [_kill(119000, 1)]),
    ])
    res = g.kill_window_samples(tl, [60])
    assert res["samples"][60.0] == [0.7]


def test_skips_dead_victim_missing_hp_and_frame_zero():
    tl = _timeline([
        _frame(0, {1: 1000, 2: 1000}, [_kill(30000, 1)]),
        _frame(60000, {1: 0, 3: 800}, [_kill(61000, 1), _kill(62000, 2), _kill(63000, 3)]),
    ])
    res = g.kill_window_samples(tl, [10])
    c = res["counts"]
    assert c == {"kills": 4, "no_prior_frame": 1, "no_hp": 1, "dead_at_frame": 1}
    assert res["samples"][10.0] == [0.8]


def test_malformed_events_are_ignored():
    tl = _timeline([
        _frame(0, {1: 1000}),
        _frame(60000, {1: 500}, [{"type": "CHAMPION_KILL", "timestamp": "x", "victimId": 1},
                                 {"type": "CHAMPION_KILL", "timestamp": 61000, "victimId": True},
                                 {"type": "WARD_PLACED", "timestamp": 61000}, "junk"]),
    ])
    assert g.kill_window_samples(tl, [10])["counts"]["kills"] == 0
    assert g.kill_window_samples({"info": "x"}, [10])["counts"]["kills"] == 0


def test_baseline_skips_frame_zero():
    tl = _timeline([_frame(0, {1: 1000}), _frame(60000, {1: 250, 2: 1000})])
    assert sorted(g.snapshot_fractions(tl)) == [0.25, 1.0]


def test_report_grades_ready_thin_and_incomplete(monkeypatch):
    tl = _timeline([_frame(0, {1: 1000}), _frame(60000, {1: 500}, [_kill(65000, 1)])])
    monkeypatch.setattr(g, "MIN_SAMPLES", 1)
    rep = g.build_report([tl], g.DEFAULT_WINDOWS, fight_length=8)
    assert rep["ready"] == "READY"
    assert rep["at_fight_length"] == {"window_s": 8.0, "n": 1, "mean": 0.5,
                                      "p25": 0.5, "p50": 0.5, "p75": 0.5}
    monkeypatch.setattr(g, "MIN_SAMPLES", 2)
    assert g.build_report([tl], g.DEFAULT_WINDOWS, fight_length=8)["ready"] == "THIN"
    odd = _timeline(tl["info"]["frames"], interval=30000)
    assert g.build_report([tl, odd], g.DEFAULT_WINDOWS, fight_length=8)["ready"] == "INCOMPLETE"
    assert g.build_report([], g.DEFAULT_WINDOWS, fight_length=8)["ready"] == "INCOMPLETE"
    assert g.build_report([tl], g.DEFAULT_WINDOWS)["ready"] == "INCOMPLETE"


# -- read-only CLI -------------------------------------------------------------

def _cache(tmp_path: Path, rows) -> Path:
    db = tmp_path / "data" / "riot_api_cache.db"
    db.parent.mkdir(parents=True)
    conn = sqlite3.connect(str(db))
    conn.execute("CREATE TABLE cache_immutable (key TEXT PRIMARY KEY, "
                 "response_json TEXT NOT NULL, fetched_at INTEGER NOT NULL)")
    conn.executemany("INSERT INTO cache_immutable VALUES (?, ?, 0)", rows)
    conn.commit()
    conn.close()
    return db


def test_cli_reads_only_timeline_rows_and_prints_no_key(tmp_path, capsys):
    tl = _timeline([_frame(0, {1: 1000}), _frame(60000, {1: 600}, [_kill(64000, 1)])])
    db = _cache(tmp_path, [
        ("match:v5:timeline:SYN_MATCH_1", json.dumps(tl)),
        ("match:v5:timeline:SYN_MATCH_2", "{not json"),
        ("match:v5:SYN_MATCH_1", json.dumps({"info": {"frameInterval": 60000}})),
    ])
    before = hashlib.sha256(db.read_bytes()).hexdigest()
    rc = g.main(["--data-root", str(tmp_path), "--fight-length", "5", "--json"])
    out = capsys.readouterr().out
    rep = json.loads(out)
    assert rc == 1  # one sample < MIN_SAMPLES -> THIN
    assert rep["ready"] == "THIN"
    assert rep["cache_rows"] == {"rows": 2, "bad_json": 1}
    assert rep["counts"]["timelines"] == 1
    assert rep["at_fight_length"]["mean"] == 0.6
    assert "SYN_MATCH" not in out
    assert hashlib.sha256(db.read_bytes()).hexdigest() == before


def test_cli_text_mode_and_absent_cache(tmp_path, capsys):
    assert g.main(["--data-root", str(tmp_path)]) == 2
    _cache(tmp_path, [])
    assert g.main(["--data-root", str(tmp_path)]) == 1
    assert "design value 0.5" in capsys.readouterr().out


@pytest.mark.parametrize("bad", ["", "CREATE TABLE other (x INTEGER)"])
def test_cli_unreadable_cache_exits_2(tmp_path, bad):
    db = tmp_path / "data" / "riot_api_cache.db"
    db.parent.mkdir(parents=True)
    if bad:
        conn = sqlite3.connect(str(db))
        conn.execute(bad)
        conn.commit()
        conn.close()
    else:
        db.write_bytes(b"not a sqlite file at all, padded" * 4)
    assert g.main(["--data-root", str(tmp_path)]) == 2


def _refusing_connect_spy(refused):
    """A sqlite3.connect stand-in that tries one write on the real connection.

    S144-G-159: proves the connection the probe opens CANNOT write (behaviour,
    not a text pin of the URI). Bound with bind_module_view, so only the probe
    module's own ``sqlite3`` name sees it (RM-801 scoped form)."""
    def connect(*args, **kwargs):
        conn = sqlite3.connect(*args, **kwargs)
        try:
            conn.execute("CREATE TABLE s144_g159_probe (x INTEGER)")
        except sqlite3.OperationalError as exc:
            refused.append(str(exc))
        else:
            refused.append(None)
        return conn
    return connect


def test_cache_connection_refuses_writes(tmp_path, monkeypatch):
    tl = _timeline([_frame(0, {1: 1000}), _frame(60000, {1: 600}, [_kill(64000, 1)])])
    db = _cache(tmp_path, [("match:v5:timeline:SYN_MATCH_1", json.dumps(tl))])
    before = db.read_bytes()
    refused: list = []
    bind_module_view(monkeypatch, g, "sqlite3", connect=_refusing_connect_spy(refused))
    stats = {"rows": 0, "bad_json": 0}
    docs = list(g.iter_cached_timelines(db, stats))
    assert len(docs) == 1 and stats["rows"] == 1
    assert len(refused) == 1
    assert refused[0] is not None and "readonly" in refused[0]
    assert db.read_bytes() == before
