"""S144-T-832: a post-game grade reaches the advice row the player was served.

performance_tracker.save_rating handed coaches.feedback.apply_grade the RAW
game state, whose keys (game_seconds, hp_pct, items) are not the coach-state
keys a row is cached under, so every grade inserted a feedback row and updated
no decision (measured 2026-12-19 on the live data/decisions.db, read-only:
1224 feedback rows, 0 of them matching one of the 4096 decisions).
modules.cache_engine now remembers the last state it stored or served and
save_rating grades that one.
"""
from __future__ import annotations

import sqlite3

import pytest

import modules.cache_engine as ce
import performance_tracker
from coach_integration._coach import CoachIntegration
from coach_integration._sr_prompt import WaveTracker
from coaches import experimental_builder

# calculate_rating gives this line a D or an F; the test reads which.
RAW = {
    "champion": "Jinx", "game_mode": "CLASSIC", "game_seconds": 1800,
    "game_time": "30:00", "hp_pct": 40, "mana_pct": 50, "gold": 3000,
    "items": ["Doran's Blade"], "level": 9, "cs": 60, "cs_per_min": 2.0,
    "kills": 0, "deaths": 11, "assists": 1, "kda": "0/11/1",
    "ally_comp": ["Thresh"], "enemy_comp": ["Caitlyn", "Lux"],
    "obj_timers_dict": {"dragon": 60},
}


class _Clock:
    def __init__(self):
        self.now = 10_000.0

    def monotonic(self):
        return self.now


@pytest.fixture(autouse=True)
def _env(tmp_path, monkeypatch):
    monkeypatch.setenv(ce.DECISIONS_DB_ENV, str(tmp_path / "decisions.db"))
    monkeypatch.setattr(experimental_builder, "consume_active", lambda: None)
    monkeypatch.setattr(performance_tracker, "_match_db", None)
    ce._forget_served()
    yield
    if performance_tracker._match_db is not None:
        performance_tracker._match_db.close()  # save_rating opens one and keeps it
    ce._forget_served()


@pytest.fixture
def clock(monkeypatch):
    c = _Clock()
    monkeypatch.setattr(ce, "_served_clock", c.monotonic)
    return c


def _coach_state(raw=RAW):
    coach = CoachIntegration.__new__(CoachIntegration)
    coach._wave = WaveTracker()
    coach._patch = "current"
    return coach._convert(raw)


def _engine():
    return ce.CacheEngine(ce.decisions_db_path())


def _confidence():
    con = sqlite3.connect(str(ce.decisions_db_path()))
    try:
        return con.execute("SELECT confidence FROM decisions").fetchone()[0]
    finally:
        con.close()


def _feedback_rows():
    path = ce.decisions_db_path()
    if not path.exists():
        return []
    con = sqlite3.connect(str(path))
    try:
        return con.execute("SELECT flag FROM feedback").fetchall()
    finally:
        con.close()


def _rate(tmp_path, raw=RAW):
    grade, _notes = performance_tracker.save_rating(
        tmp_path, raw["champion"], dict(raw), 20)
    return grade


EXPECTED = {"D": 0.8, "F": 0.5}


def test_save_rating_grades_the_stored_advice(tmp_path):
    _engine().set(_coach_state(), "back off")
    grade = _rate(tmp_path)
    assert grade in EXPECTED
    assert _confidence() == pytest.approx(EXPECTED[grade])


def test_save_rating_grades_advice_served_from_the_cache(tmp_path):
    eng = _engine()
    eng.set(_coach_state(), "back off")
    ce._forget_served()  # stored by an earlier game
    assert eng.get(_coach_state()) == "back off"
    grade = _rate(tmp_path)
    assert _confidence() == pytest.approx(EXPECTED[grade])


def test_final_tick_may_differ_from_the_served_one(tmp_path):
    _engine().set(_coach_state(), "back off")
    grade = _rate(tmp_path, {**RAW, "items": ["Infinity Edge"], "hp_pct": 0})
    assert _confidence() == pytest.approx(EXPECTED[grade])


def test_the_last_served_advice_is_the_graded_one(tmp_path):
    eng = _engine()
    eng.set(_coach_state({**RAW, "hp_pct": 100}), "early")
    eng.set(_coach_state(), "late")
    grade = _rate(tmp_path)
    con = sqlite3.connect(str(ce.decisions_db_path()))
    got = dict(con.execute("SELECT response, confidence FROM decisions"))
    con.close()
    assert got == {"early": 1.0, "late": pytest.approx(EXPECTED[grade])}


def test_one_game_is_graded_once(tmp_path):
    _engine().set(_coach_state(), "back off")
    grade = _rate(tmp_path)
    _rate(tmp_path)
    assert _confidence() == pytest.approx(EXPECTED[grade])


def test_no_advice_served_writes_no_orphan_feedback(tmp_path):
    _rate(tmp_path)
    assert _feedback_rows() == []


def test_another_champions_advice_is_not_graded(tmp_path):
    _engine().set(_coach_state({**RAW, "champion": "Ashe"}), "x")
    _rate(tmp_path)
    assert _confidence() == 1.0
    assert _feedback_rows() == []


@pytest.mark.parametrize(("age", "graded"), [(1799.0, True), (1801.0, False)])
def test_advice_older_than_the_game_is_not_graded(tmp_path, clock, age, graded):
    _engine().set(_coach_state(), "x")
    clock.now += age
    _rate(tmp_path)
    assert (_confidence() < 1.0) is graded


@pytest.mark.parametrize("mode", ["ARAM", "CHERRY", "URF"])
def test_other_modes_never_grade_the_sr_cache(tmp_path, mode):
    _engine().set(_coach_state(), "x")
    _rate(tmp_path, {**RAW, "game_mode": mode})
    assert _confidence() == 1.0
    assert _feedback_rows() == []


def test_advice_in_another_database_is_not_graded(tmp_path):
    ce.CacheEngine(tmp_path / "other.db").set(_coach_state(), "x")
    _rate(tmp_path)
    assert _feedback_rows() == []


def test_misses_and_refused_writes_are_not_served_advice(tmp_path):
    eng = _engine()
    assert eng.get(_coach_state()) is None
    assert eng.set(_coach_state(), "  ") is False
    assert ce.take_served_state("Jinx", 1800) is None
    blocked = tmp_path / "dir.db"
    blocked.mkdir()
    bad = ce.CacheEngine(blocked)
    assert bad.set(_coach_state(), "x") is False
    assert ce.take_served_state("Jinx", 1800, blocked) is None


def test_the_remembered_state_is_a_private_copy():
    state = _coach_state()
    _engine().set(state, "x")
    key = ce.make_cache_key(state)
    state["my_items"].append("later")
    try:
        got = ce.take_served_state("Jinx", 1800)
        assert ce.make_cache_key(got) == key
    finally:
        state["my_items"].remove("later")


@pytest.mark.parametrize("window", [None, float("nan"), float("inf"), -1, True, "9"])
def test_junk_window_takes_nothing(window):
    _engine().set(_coach_state(), "x")
    assert ce.take_served_state("Jinx", window) is None


def test_a_failing_lookup_never_costs_the_rating(tmp_path, monkeypatch):
    def _boom(*_a, **_k):
        raise RuntimeError("bug")
    monkeypatch.setattr(ce, "take_served_state", _boom)
    assert _rate(tmp_path) in EXPECTED
