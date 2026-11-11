"""core/log_retention.py - knob bounds and a silent listing failure (S144-T-946..949).

The cycle-9 audit (LEDGER 1200 weakness 3) rejected `<= 0` knobs, but the
checks still let through values that run the destructive sweep or kill the
sweep worker:

- S144-T-946: the ValueError text says "must be >= 1" while the check is
  `> 0`, so `max_age_days=0.01` (a 14.4-minute cutoff) or `max_total_mb=0.001`
  (a ~1 KB cap) passed and erased nearly the whole log corpus.
- S144-T-947: NaN passed (every NaN comparison is False), silently switching
  the age pass and the hard cap off - with no over-cap WARNING either; inf
  did the same to the cap; a bool `true` from a config was taken as 1; a str
  raised a bare comparison TypeError; an int too big for a float passed and
  then raised OverflowError out of every hourly sweep.
- S144-T-948: `interval_s=nan` made `Event.wait(nan)` return at once, so the
  thread worker swept in a hot loop; `inf` or anything above
  threading.TIMEOUT_MAX made `Event.wait` raise OverflowError, killing the
  thread after its first sweep with no log line under pythonw; `True` was a
  1-second sweep.
- S144-T-949: an unreadable log dir made `_candidates` return [] silently, so
  a sweep that could not list its dir looked like a clean one.

Valid input is unchanged: main.py calls `start(APP_DIR / "logs")` with the
defaults (14 d, 100 MB, 3600 s), which every check below accepts.
"""
import logging
import math
import os
import sys
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core import log_retention


def _write(path: Path, size: int, age_days: float) -> Path:
    path.write_bytes(b"x" * size)
    t = time.time() - age_days * 86400
    os.utime(path, (t, t))
    return path


@pytest.fixture(autouse=True)
def _reset_module_state():
    log_retention.stop()
    yield
    log_retention.stop()


# -- S144-T-946: the documented floor of 1 is the enforced floor -----------

@pytest.mark.parametrize("bad", [0.01, 0.5, 0.999])
def test_fractional_max_age_days_below_one_is_rejected(tmp_path, bad):
    """max_age_days=0.01 is a 14.4-minute cutoff: every log older than that
    was deleted, which is the corpus-erasing typo weakness 3 meant to stop."""
    f = _write(tmp_path / "a.log", 10, age_days=0.5)
    with pytest.raises(ValueError, match=">= 1"):
        log_retention.prune(tmp_path, max_age_days=bad)
    assert f.exists()


@pytest.mark.parametrize("bad", [0.001, 0.5])
def test_fractional_max_total_mb_below_one_is_rejected(tmp_path, bad):
    """max_total_mb=0.001 is a ~1 KB cap: the size pass deleted every
    deletable log in the dir."""
    f = _write(tmp_path / "a.log", 4096, age_days=1)
    with pytest.raises(ValueError, match=">= 1"):
        log_retention.prune(tmp_path, max_age_days=14, max_total_mb=bad)
    assert f.exists()


def test_floor_values_and_the_defaults_are_accepted(tmp_path):
    """The bound is inclusive and the live call shape is unchanged."""
    _write(tmp_path / "a.log", 10, age_days=0.1)
    assert log_retention.prune(tmp_path, max_age_days=1, max_total_mb=1) == (0, 0)
    assert log_retention.prune(tmp_path, max_age_days=1.5, max_total_mb=2.5) == (0, 0)
    assert log_retention.prune(tmp_path) == (0, 0)
    assert (tmp_path / "a.log").exists()


# -- S144-T-947: non-finite, bool and non-number knobs ---------------------

@pytest.mark.parametrize("knob", ["max_age_days", "max_total_mb"])
@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf])
def test_non_finite_policy_knob_is_rejected(tmp_path, knob, bad):
    """NaN made every comparison False: the age pass and the hard cap both
    switched off and the over-cap WARNING never fired. inf on the cap did the
    same; a 'hard cap' that can be configured away is not a cap."""
    _write(tmp_path / "a.log", 10, age_days=1)
    with pytest.raises(ValueError, match="finite"):
        log_retention.prune(tmp_path, **{knob: bad})


def test_nan_cap_no_longer_hides_an_over_cap_dir(tmp_path, caplog):
    """The concrete failure: with max_total_mb=nan an over-cap dir was neither
    trimmed nor reported. Now the call refuses before touching anything."""
    for i in range(3):
        _write(tmp_path / f"t{i}.log", 600 * 1024, age_days=1 + i)
    with (
        caplog.at_level(logging.WARNING, logger="rc.log_retention"),
        pytest.raises(ValueError, match="finite"),
    ):
        log_retention.prune(tmp_path, max_age_days=14, max_total_mb=math.nan)
    assert len(list(tmp_path.glob("*.log"))) == 3


@pytest.mark.parametrize("knob", ["max_age_days", "max_total_mb"])
@pytest.mark.parametrize("bad", [True, False])
def test_bool_policy_knob_is_rejected(tmp_path, knob, bad):
    """A config `true` was read as 1 day: 13 days of logs gone."""
    f = _write(tmp_path / "a.log", 10, age_days=2)
    with pytest.raises(TypeError, match="bool"):
        log_retention.prune(tmp_path, **{knob: bad})
    assert f.exists()


@pytest.mark.parametrize("knob", ["max_age_days", "max_total_mb"])
@pytest.mark.parametrize("bad", ["14", None, [14], b"14"])
def test_non_number_policy_knob_is_a_named_type_error(tmp_path, knob, bad):
    with pytest.raises(TypeError, match=knob):
        log_retention.prune(tmp_path, **{knob: bad})


@pytest.mark.parametrize("knob", ["max_age_days", "max_total_mb"])
def test_int_too_big_for_a_float_is_rejected_up_front(tmp_path, knob):
    """10**400 passed `> 0` and then raised OverflowError out of prune on
    every hourly sweep (time.time() - 10**400 * 86400)."""
    _write(tmp_path / "a.log", 10, age_days=1)
    with pytest.raises(ValueError, match="finite"):
        log_retention.prune(tmp_path, **{knob: 10 ** 400})


def test_start_validates_the_policy_knobs_too(tmp_path):
    with pytest.raises(ValueError):
        log_retention.start(tmp_path, max_age_days=0.5)
    with pytest.raises(TypeError):
        log_retention.start(tmp_path, max_total_mb=True)
    assert not log_retention.is_running()


# -- S144-T-948: the sweep interval ----------------------------------------

def test_nan_interval_is_rejected_not_a_hot_loop(tmp_path, monkeypatch):
    """Event.wait(nan) returns at once, so the thread worker swept without
    pause. Measured here: with the old check the worker ran prune many times
    within a fraction of a second."""
    calls = []
    monkeypatch.setattr(log_retention, "prune", lambda *a, **k: calls.append(1) or (0, 0))
    monkeypatch.setattr(log_retention, "_use_app_loop", lambda: None)
    try:
        with pytest.raises(ValueError, match="interval_s"):
            log_retention.start(tmp_path, interval_s=math.nan)
    finally:
        log_retention.stop()
    time.sleep(0.2)
    assert len(calls) <= 1, f"hot sweep loop: prune ran {len(calls)} times"


@pytest.mark.parametrize(
    "bad", [math.inf, threading.TIMEOUT_MAX * 2, 1e300],
)
def test_interval_past_timeout_max_is_rejected_not_a_dead_thread(tmp_path, monkeypatch, bad):
    """Event.wait(inf) and any wait above threading.TIMEOUT_MAX raise
    OverflowError, which killed the sweep thread right after its first sweep;
    under pythonw the traceback went nowhere and retention was silently off."""
    monkeypatch.setattr(log_retention, "prune", lambda *a, **k: (0, 0))
    monkeypatch.setattr(log_retention, "_use_app_loop", lambda: None)
    with pytest.raises(ValueError, match="interval_s"):
        log_retention.start(tmp_path, interval_s=bad)
    assert not log_retention.is_running()


def test_interval_at_timeout_max_is_accepted(tmp_path, monkeypatch):
    monkeypatch.setattr(log_retention, "prune", lambda *a, **k: (0, 0))
    monkeypatch.setattr(log_retention, "_use_app_loop", lambda: None)
    log_retention.start(tmp_path, interval_s=threading.TIMEOUT_MAX)
    time.sleep(0.1)
    assert log_retention.is_running(), "a valid long interval killed the worker"


@pytest.mark.parametrize("bad", [True, False])
def test_bool_interval_is_rejected(tmp_path, bad):
    """True was a 1-second sweep."""
    with pytest.raises(TypeError, match="bool"):
        log_retention.start(tmp_path, interval_s=bad)
    assert not log_retention.is_running()


@pytest.mark.parametrize("bad", ["3600", None])
def test_non_number_interval_is_a_named_type_error(tmp_path, bad):
    with pytest.raises(TypeError, match="interval_s"):
        log_retention.start(tmp_path, interval_s=bad)
    assert not log_retention.is_running()


# -- S144-T-949: an unreadable dir is reported -----------------------------

def test_unlistable_log_dir_is_reported_not_silent(tmp_path, monkeypatch, caplog):
    """`_candidates` turned an OSError from the directory scan into [] with no
    log line, so a sweep that could not see a single file read as healthy."""
    _write(tmp_path / "a.log", 10, age_days=30)

    def _boom(self, pattern):
        raise PermissionError(13, "Access is denied")

    monkeypatch.setattr(type(tmp_path), "glob", _boom)
    with caplog.at_level(logging.WARNING, logger="rc.log_retention"):
        assert log_retention.prune(tmp_path) == (0, 0)
    msgs = [r.getMessage() for r in caplog.records if r.levelno >= logging.WARNING]
    assert any("could not list" in m for m in msgs), msgs
