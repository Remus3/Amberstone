"""tools/gated_g714_hp_curve.py - s144 true-audit cycle 600 (S144-T-2450..2455).

The G7-14 corpus probe reads Riot Match-V5 timeline JSON out of the local
cache: bytes RC did not author. One junk row must never kill the whole probe,
never be read as a real HP reading, and never print its content (RM-906).
All data is synthetic: placeholder keys, no Riot id.
"""
from __future__ import annotations

import json
import math
import sqlite3
from pathlib import Path

import pytest

from tools import gated_g714_hp_curve as g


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


# -- S144-T-2450: a non-finite or out-of-range number is no reading --------------

@pytest.mark.parametrize(("health", "health_max"), [
    (float("nan"), 1000), (500, float("nan")), (float("inf"), 1000),
    (500, float("inf")), (10 ** 400, 1000), (500, 10 ** 400),
    (10 ** 400, 10 ** 400), (10 ** 400, 1), (1e308, 1e-300),
])
def test_hp_fraction_non_finite_or_huge_is_no_reading(health, health_max):
    # NaN read as 0.0 (a dead victim), inf as 1.0 (full), and a huge int
    # raised OverflowError out of the whole probe
    assert g.hp_fraction(_pf(health, health_max)) is None


def test_huge_int_kill_timestamp_does_not_raise():
    tl = _timeline([_frame(0, {1: 1000}), _frame(60000, {1: 500},
                                                [_kill(10 ** 400, 1)])])
    res = g.kill_window_samples(tl, [8])
    assert res["samples"] == {8.0: []}


def test_huge_int_frame_timestamp_does_not_raise():
    tl = _timeline([_frame(0, {1: 1000}), _frame(10 ** 400, {1: 500}),
                    _frame(60000, {1: 400}, [_kill(64000, 1)])])
    res = g.kill_window_samples(tl, [8])
    assert res["samples"] == {8.0: [0.4]}
    assert g.snapshot_fractions(tl) == [0.4]


def test_nan_health_is_counted_no_hp_not_dead():
    tl = _timeline([_frame(0, {1: 1000}),
                    _frame(60000, {1: float("nan")}, [_kill(64000, 1)])])
    res = g.kill_window_samples(tl, [8])
    assert res["counts"]["no_hp"] == 1
    assert res["counts"]["dead_at_frame"] == 0


# -- S144-T-2451: the frame before the kill comes from a sorted, valid grid ------

def test_a_frame_with_a_junk_timestamp_does_not_unsort_the_grid():
    # stamps were [0, 60000, -1, 180000]: bisect on that list picked the junk
    # frame (HP 0.9, gap 70 s) for a kill at 70 s instead of the 60 s frame
    tl = _timeline([_frame(0, {1: 1000}), _frame(60000, {1: 300}),
                    _frame("x", {1: 900}),
                    _frame(180000, {1: 800}, [_kill(70000, 1)])])
    res = g.kill_window_samples(tl, [10, 60])
    assert res["samples"] == {10.0: [0.3], 60.0: [0.3]}


def test_out_of_order_frames_are_read_in_time_order():
    tl = _timeline([_frame(0, {1: 1000}), _frame(120000, {1: 900}),
                    _frame(60000, {1: 300}, [_kill(65000, 1)])])
    res = g.kill_window_samples(tl, [8])
    assert res["samples"] == {8.0: [0.3]}
    # unsorted [180000, 60000, 120000]: bisect put a kill at 185 s on the
    # 120 s frame (gap 65 s, no sample) instead of the 180 s one (gap 5 s)
    tl = _timeline([_frame(0, {1: 1000}), _frame(180000, {1: 900}),
                    _frame(60000, {1: 300}), _frame(120000, {1: 500},
                                                    [_kill(185000, 1)])])
    assert g.kill_window_samples(tl, [10])["samples"] == {10.0: [0.9]}


@pytest.mark.parametrize("ts", [True, False])
def test_a_bool_frame_timestamp_is_not_a_time(ts):
    tl = _timeline([_frame(0, {1: 1000}), _frame(ts, {1: 100}, [_kill(2, 1)])])
    res = g.kill_window_samples(tl, [8])
    assert res["samples"] == {8.0: []}
    assert g.snapshot_fractions(tl) == []


def test_a_bool_kill_timestamp_is_not_a_kill():
    tl = _timeline([_frame(0, {1: 1000}), _frame(60000, {1: 500}),
                    _frame(120000, {1: 400}, [_kill(True, 1)])])
    assert g.kill_window_samples(tl, [8])["counts"]["kills"] == 0


# -- S144-T-2452: a deeply nested cache row is one bad row, not a traceback ------

def test_deeply_nested_row_is_bad_json(tmp_path, capsys):
    tl = _timeline([_frame(0, {1: 1000}), _frame(60000, {1: 600}, [_kill(64000, 1)])])
    deep = "[" * 200000 + "]" * 200000
    _cache(tmp_path, [("match:v5:timeline:SYN_A", json.dumps(tl)),
                      ("match:v5:timeline:SYN_B", deep)])
    rc = g.main(["--data-root", str(tmp_path), "--fight-length", "5", "--json"])
    rep = json.loads(capsys.readouterr().out)
    assert rc == 1
    assert rep["cache_rows"] == {"rows": 2, "bad_json": 1}
    assert rep["counts"]["timelines"] == 1


# -- S144-T-2453: frameInterval is reported by value only when it is a sane int --

@pytest.mark.parametrize(("interval", "label"), [
    (60000, "60000"), (30000, "30000"), (None, "None"), ("60000", "<str>"),
    (60000.0, "<number>"), (True, "<bool>"), ({"x": "SYN_NAME"}, "<object>"),
    (["SYN_NAME"], "<list>"), ("HUGE", "<number>"), (-5, "<number>"), (0, "<number>"),
])
def test_frame_interval_label(interval, label):
    # "HUGE" stands for an int past str()'s 4300-digit limit (a pytest id
    # cannot hold it): str() raised ValueError on it
    value = 10 ** 5000 if interval == "HUGE" else interval
    assert g._interval_label(value) == label


def test_a_string_interval_is_not_uniform():
    tl = _timeline([_frame(0, {1: 1000}), _frame(60000, {1: 500}, [_kill(65000, 1)])],
                   interval="60000")
    rep = g.build_report([tl], g.DEFAULT_WINDOWS, fight_length=8)
    assert rep["uniform_phase"] is False
    assert rep["ready"] == "INCOMPLETE"


def test_a_junk_interval_never_prints_its_content(tmp_path, capsys):
    # a dict interval printed its strings; a 4000-digit int printed 4000 digits
    rows = [("match:v5:timeline:SYN_A",
             json.dumps(_timeline([_frame(0, {1: 1000})], interval={"n": "SYN_NAME"}))),
            ("match:v5:timeline:SYN_C",
             '{"info": {"frameInterval": ' + "9" * 4000 + ', "frames": []}}')]
    _cache(tmp_path, rows)
    assert g.main(["--data-root", str(tmp_path)]) == 1
    out = capsys.readouterr().out
    assert "SYN_NAME" not in out
    assert "<object>" in out and "<number>" in out


# -- S144-T-2454: --fight-length is a finite positive number, refusals exit 3 ----

@pytest.mark.parametrize("bad", ["nan", "inf", "-inf", "0", "-5", "1e400"])
def test_bad_fight_length_is_refused_before_any_read(tmp_path, capsys, bad):
    db = _cache(tmp_path, [])
    before = db.read_bytes()
    assert g.main(["--data-root", str(tmp_path), f"--fight-length={bad}"]) == g.EXIT_REFUSED
    err = capsys.readouterr().err
    assert "REFUSED" in err
    assert db.read_bytes() == before


def test_usage_error_exits_refused_not_the_cache_absent_code(capsys):
    assert g.main(["--no-such-flag"]) == g.EXIT_REFUSED
    assert g.main(["--fight-length", "abc"]) == g.EXIT_REFUSED
    assert g.EXIT_REFUSED not in (0, 1, 2)
    capsys.readouterr()


def test_help_still_exits_0(capsys):
    assert g.main(["--help"]) == 0
    assert "G7-14" in capsys.readouterr().out


def test_report_json_is_strict(tmp_path, capsys):
    tl = _timeline([_frame(0, {1: 1000}), _frame(60000, {1: 600}, [_kill(64000, 1)])])
    _cache(tmp_path, [("match:v5:timeline:SYN_A", json.dumps(tl))])
    g.main(["--data-root", str(tmp_path), "--fight-length", "8", "--json"])
    out = capsys.readouterr().out
    json.loads(out, parse_constant=lambda c: pytest.fail(f"non-strict token {c}"))
    assert all(math.isfinite(r["window_s"]) for r in json.loads(out)["curve"])


# -- S144-T-2455: the parser builds under python -OO (no docstring) -------------

def test_parser_builds_without_a_module_docstring(monkeypatch, capsys):
    monkeypatch.setattr(g, "__doc__", None)
    assert g.main(["--help"]) == 0
    capsys.readouterr()
