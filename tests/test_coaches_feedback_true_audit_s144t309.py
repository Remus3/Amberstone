"""True-audit (lane 8, s144 cycle 309) of coaches/feedback.py.

apply_grade(grade, last_state) is called by performance_tracker.save_rating
after every graded League match. The module header promises "Non-fatal: any
error is ... swallowed. Never crashes the rating-save path" and the log line
"flag_bad applied" / "confidence x N applied" claims a landed write.

Findings pinned here (S144-T-827..831):
- a non-text grade raised AttributeError out of apply_grade (S144-T-827);
- a refused flag_bad / bump_confidence (the cache reports False) still
  logged "applied" and returned True (S144-T-828);
- a B grade (the documented no-op) built a CacheEngine first, creating the
  decisions DB file and schema just to skip the write (S144-T-829);
- an unexpected error (cache init or update) was logged at DEBUG only, so a
  broken feedback loop was invisible in the live log (S144-T-830);
- an unknown grade was logged with an uncapped repr (S144-T-831).
"""
from __future__ import annotations

import logging
import sqlite3

import pytest

from coaches import feedback

STATE = {"champion": "Ahri", "game_time_s": 900, "patch_version": "x"}
LOGGER = "rc.coaches.feedback"


class FakeCache:
    def __init__(self, flag_ret=True, bump_ret=None, raise_exc=None):
        self.calls: list = []
        self.flag_ret = flag_ret
        self.bump_ret = bump_ret
        self.raise_exc = raise_exc

    def flag_bad(self, state):
        self.calls.append(("flag_bad", state))
        if self.raise_exc is not None:
            raise self.raise_exc
        return self.flag_ret

    def bump_confidence(self, state, mult, *, flag="graded"):
        self.calls.append(("bump", state, mult, flag))
        if self.raise_exc is not None:
            raise self.raise_exc
        return self.bump_ret


# -- characterization (unchanged behaviour) ---------------------------------

@pytest.mark.parametrize("grade,mult", [("S", 1.5), ("A", 1.2), ("C", 0.95),
                                        ("D", 0.8)])
def test_graded_bump_passes_documented_multiplier(grade, mult):
    cache = FakeCache()
    assert feedback.apply_grade(grade, STATE, cache=cache) is True
    assert cache.calls == [("bump", STATE, mult, f"grade_{grade}")]


def test_grade_f_calls_flag_bad():
    cache = FakeCache()
    assert feedback.apply_grade("F", STATE, cache=cache) is True
    assert cache.calls == [("flag_bad", STATE)]


@pytest.mark.parametrize("grade", [" a ", "a", "A\n"])
def test_grade_is_case_and_space_insensitive(grade):
    cache = FakeCache()
    assert feedback.apply_grade(grade, STATE, cache=cache) is True
    assert cache.calls == [("bump", STATE, 1.2, "grade_A")]


@pytest.mark.parametrize("state", [None, {}, [], "x", 5])
def test_missing_state_skips(state):
    cache = FakeCache()
    assert feedback.apply_grade("A", state, cache=cache) is False
    assert cache.calls == []


@pytest.mark.parametrize("grade", ["", "Z", "S+", None, "  "])
def test_unknown_grade_skips(grade):
    cache = FakeCache()
    assert feedback.apply_grade(grade, STATE, cache=cache) is False
    assert cache.calls == []


def test_grade_b_is_a_true_no_op_with_a_cache():
    cache = FakeCache()
    assert feedback.apply_grade("B", STATE, cache=cache) is True
    assert cache.calls == []


def test_real_cache_round_trip(tmp_path):
    """The docstring's calibration claims, measured on a real CacheEngine."""
    from modules.cache_engine import CacheEngine

    db = tmp_path / "decisions.db"
    cache = CacheEngine(str(db))
    assert cache.set(STATE, "advice") is True

    def conf():
        con = sqlite3.connect(str(db))
        try:
            return con.execute("SELECT confidence FROM decisions").fetchone()[0]
        finally:
            con.close()

    for _ in range(3):
        assert feedback.apply_grade("D", STATE, cache=cache) is True
    assert conf() == pytest.approx(0.512)
    assert feedback.apply_grade("S", STATE, cache=cache) is True
    assert conf() == pytest.approx(0.768)
    for _ in range(3):
        feedback.apply_grade("S", STATE, cache=cache)
    assert conf() == pytest.approx(1.0)
    assert feedback.apply_grade("F", STATE, cache=cache) is True
    assert conf() == pytest.approx(0.5)


def test_db_path_builds_a_cache_at_that_path(tmp_path):
    db = tmp_path / "sub" / "d.db"
    assert feedback.apply_grade("A", STATE, db_path=str(db)) is True
    assert db.is_file()


# -- S144-T-827: a non-text grade never raises ------------------------------

@pytest.mark.parametrize("grade", [5, 3.0, True, b"S", ["S"], object()])
def test_non_text_grade_is_skipped_not_raised(grade):
    cache = FakeCache()
    assert feedback.apply_grade(grade, STATE, cache=cache) is False
    assert cache.calls == []


# -- S144-T-828: a refused write is not reported as applied ------------------

def test_flag_bad_refusal_returns_false_and_logs_no_applied(caplog):
    cache = FakeCache(flag_ret=False)
    with caplog.at_level(logging.DEBUG, logger=LOGGER):
        assert feedback.apply_grade("F", STATE, cache=cache) is False
    assert cache.calls == [("flag_bad", STATE)]
    assert not [r for r in caplog.records if "applied" in r.getMessage()
                and "not applied" not in r.getMessage()]


def test_bump_refusal_returns_false_and_logs_no_applied(caplog):
    cache = FakeCache(bump_ret=False)
    with caplog.at_level(logging.DEBUG, logger=LOGGER):
        assert feedback.apply_grade("D", STATE, cache=cache) is False
    assert not [r for r in caplog.records if "applied" in r.getMessage()
                and "not applied" not in r.getMessage()]


def test_bump_none_is_still_success():
    """The real bump_confidence returns None on every path (fail-soft)."""
    assert feedback.apply_grade("D", STATE, cache=FakeCache(bump_ret=None)) is True


def test_real_flag_bad_refusal_on_unopenable_db(tmp_path):
    """A real CacheEngine whose DB path is a directory refuses flag_bad."""
    from modules.cache_engine import CacheEngine

    bad = tmp_path / "is_a_dir.db"
    bad.mkdir()
    cache = CacheEngine(str(bad))
    assert feedback.apply_grade("F", STATE, cache=cache) is False


# -- S144-T-829: grade B never opens or creates the cache DB -----------------

def test_grade_b_builds_no_cache(monkeypatch, tmp_path):
    import modules.cache_engine as ce

    built: list = []

    def _spy(*a, **k):
        built.append(a)
        raise AssertionError("CacheEngine built for a B grade")

    monkeypatch.setattr(ce, "CacheEngine", _spy)
    db = tmp_path / "never.db"
    assert feedback.apply_grade("B", STATE, db_path=str(db)) is True
    assert built == []
    assert not db.exists()


def test_grade_b_with_missing_state_still_skips():
    assert feedback.apply_grade("B", None) is False


# -- S144-T-830: unexpected errors are visible (WARNING), never raised -------

def test_unexpected_update_error_is_a_warning(caplog):
    cache = FakeCache(raise_exc=RuntimeError("boom\nforged line"))
    with caplog.at_level(logging.DEBUG, logger=LOGGER):
        assert feedback.apply_grade("A", STATE, cache=cache) is False
    warns = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warns) == 1
    msg = warns[0].getMessage()
    assert "RuntimeError" in msg
    assert "\n" not in msg


def test_cache_init_error_is_a_warning(monkeypatch, caplog):
    import modules.cache_engine as ce

    def _boom(*a, **k):
        raise OSError("disk gone")

    monkeypatch.setattr(ce, "CacheEngine", _boom)
    with caplog.at_level(logging.DEBUG, logger=LOGGER):
        assert feedback.apply_grade("A", STATE, db_path="unused.db") is False
    warns = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warns) == 1
    assert "OSError" in warns[0].getMessage()


def test_unprintable_exception_never_raises(caplog):
    class Bad(Exception):
        def __str__(self):
            raise ValueError("no str")

    cache = FakeCache(raise_exc=Bad())
    with caplog.at_level(logging.DEBUG, logger=LOGGER):
        assert feedback.apply_grade("A", STATE, cache=cache) is False
    assert any("Bad" in r.getMessage() for r in caplog.records
               if r.levelno == logging.WARNING)


def test_huge_exception_text_is_capped(caplog):
    cache = FakeCache(raise_exc=RuntimeError("x" * 100000))
    with caplog.at_level(logging.DEBUG, logger=LOGGER):
        assert feedback.apply_grade("A", STATE, cache=cache) is False
    assert all(len(r.getMessage()) < 1000 for r in caplog.records)


# -- S144-T-831: an unknown grade's log line is bounded ----------------------

def test_unknown_grade_log_is_capped(caplog):
    with caplog.at_level(logging.DEBUG, logger=LOGGER):
        assert feedback.apply_grade("Z" * 100000, STATE,
                                    cache=FakeCache()) is False
    assert caplog.records
    assert all(len(r.getMessage()) < 300 for r in caplog.records)
