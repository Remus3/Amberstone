"""s144 true-audit cycle 611 of core/liveclient_cache.py (S144-T-2516..2519).

Filed by cycle 125 as S144-T-243 (that id was reused by cycle 126 for an
unrelated fix, so this row is S144-T-2516). Each RED test below failed at the
pre-fix HEAD; the characterization tests pin behaviour that must not move.

1. S144-T-2516: `_coerce_ts` called float() on a relay `ts` with no guard, so an
   integer literal past double range in the relay envelope (json.loads gives a
   Python int) raised OverflowError out of `_fetch_once`. The poll loop
   swallowed it at DEBUG, `_snapshot` was never republished and no listener saw
   the fetch: a silent stale freeze for every consumer. It is now an unusable
   ts (None), so the data is delivered with a fail-closed age.
2. S144-T-2517: the unusable-ts warning echoed the raw value by %r, so a relay
   that sent a 100 KB string wrote a 100 KB log line. The value is now
   described in at most a short ASCII token (containers by type name).
3. S144-T-2518: start(poll_s) took any value. A NaN, zero or negative poll made
   Event.wait() return at once (a busy loop hammering the relay), an infinite
   one raised inside the poller thread, and a bool or a string was accepted.
   start() now refuses them before anything is spawned.
4. S144-T-2519: the poll loops (thread and async) logged an unexpected raise
   at DEBUG on every tick - the exact path that hid S144-T-2516. The first
   failure of a streak is now a WARNING (type name plus a bounded message);
   repeats stay at DEBUG until a poll succeeds.
"""
from __future__ import annotations

import asyncio
import io
import json
import logging
import math
import threading
import time

import pytest

from core import liveclient_cache as lc
from tests._asyncio_isolation import run_coro
from tests._timing_budget import fleet_test_guard

_LOGGER = "rc.liveclient_cache"
_HUGE = 10 ** 400  # an int past double range; json.loads yields it from a literal


class _Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


@pytest.fixture(autouse=True)
def _isolate():
    lc.clear_listeners()
    lc._reset_log_streaks_for_tests()
    saved = (lc._snapshot, lc._thread, lc._task)
    yield
    lc.stop()
    lc._snapshot, lc._thread, lc._task = saved
    lc._stop.clear()
    lc.clear_listeners()
    lc._reset_log_streaks_for_tests()


def _warnings(caplog):
    return [r for r in caplog.records
            if r.name == _LOGGER and r.levelno >= logging.WARNING]


def _serve(monkeypatch, body: bytes) -> None:
    monkeypatch.setattr(lc, "urlopen", lambda req, timeout=None: _Resp(body))
    monkeypatch.setattr(lc, "_auth_headers", dict)


def _no_app_loop(monkeypatch):
    import app._loop as loop_mod
    monkeypatch.setattr(loop_mod, "get_loop", lambda: None)
    monkeypatch.setattr(lc, "_install_optional_taps", lambda: None)


def _huge_ts_body() -> bytes:
    return b'{"data": {"gameData": {"gameTime": 1.0}}, "ts": 1' + b"0" * 400 + b"}"


# Characterization: valid and already-refused ts values -----------------------

@pytest.mark.parametrize("raw", [1.5, 1_700_000_000, 1_700_000_000.25, 10 ** 300],
                         ids=["small", "int_now", "float_now", "e300"])
def test_coerce_ts_keeps_a_positive_finite_number(raw):
    assert lc._coerce_ts(raw) == float(raw)


@pytest.mark.parametrize("raw", [None, True, False, "1700000000", [1], {"a": 1},
                                 0, 0.0, -5, math.nan, math.inf, -math.inf])
def test_coerce_ts_refuses_what_it_always_refused(raw):
    assert lc._coerce_ts(raw) is None


def test_valid_envelope_is_fresh_and_quiet(monkeypatch, caplog):
    caplog.set_level(logging.DEBUG, logger=_LOGGER)
    _serve(monkeypatch, json.dumps(
        {"data": {"gameData": {}}, "ts": time.time()}).encode())
    snap = lc._fetch_once()
    assert snap.data == {"gameData": {}}
    assert snap.failure == ""
    assert snap.age_s < 5.0
    assert _warnings(caplog) == []


def test_default_and_small_poll_intervals_are_accepted(monkeypatch):
    _no_app_loop(monkeypatch)
    monkeypatch.setattr(lc, "_fetch_once", lambda: lc.Snapshot(failure="transport"))
    lc.start(poll_s=0.01)
    assert lc._thread is not None and lc._thread.is_alive()
    lc.stop()
    lc.start()
    assert lc._thread is not None and lc._thread.is_alive()
    lc.stop()
    lc.start(poll_s=60.0)  # the documented upper bound
    assert lc._thread is not None and lc._thread.is_alive()


# 1. S144-T-2516: ts past double range -----------------------------------------

@pytest.mark.parametrize("raw", [_HUGE, -_HUGE], ids=["huge", "neg_huge"])
def test_coerce_ts_out_of_double_range_is_unusable_not_a_raise(raw):
    assert lc._coerce_ts(raw) is None


def test_fetch_once_survives_a_ts_past_double_range(monkeypatch):
    _serve(monkeypatch, _huge_ts_body())
    snap = lc._fetch_once()
    assert snap.data == {"gameData": {"gameTime": 1.0}}
    assert snap.ts == 0.0
    assert snap.age_s == lc._UNKNOWN_AGE_S
    assert not snap.is_fresh(12.0)


def test_poller_still_publishes_when_the_ts_is_past_double_range(monkeypatch):
    _no_app_loop(monkeypatch)
    _serve(monkeypatch, _huge_ts_body())
    got = threading.Event()
    seen = []

    def listener(snap):
        seen.append(snap)
        got.set()

    lc.add_listener(listener)
    lc.start(poll_s=0.01)
    assert got.wait(fleet_test_guard.budget(3)), "the poller never published"
    assert seen[0].data == {"gameData": {"gameTime": 1.0}}
    assert lc._snapshot.age_s == lc._UNKNOWN_AGE_S


# 2. S144-T-2517: the unusable-ts warning is bounded --------------------------

def test_unusable_ts_warning_does_not_echo_a_huge_string(monkeypatch, caplog):
    caplog.set_level(logging.DEBUG, logger=_LOGGER)
    marker = "Q" * 100_000
    _serve(monkeypatch, json.dumps({"data": {}, "ts": marker}).encode())
    lc._fetch_once()
    lc._fetch_once()  # the repeat goes to DEBUG and must be bounded too
    msgs = [r.getMessage() for r in caplog.records if r.name == _LOGGER]
    assert len(_warnings(caplog)) == 1
    assert msgs
    for msg in msgs:
        assert len(msg) < 400, len(msg)
        assert "Q" * 200 not in msg


def test_unusable_ts_warning_names_a_container_by_type(monkeypatch, caplog):
    caplog.set_level(logging.DEBUG, logger=_LOGGER)
    _serve(monkeypatch, json.dumps(
        {"data": {}, "ts": {"secret-ish": "x" * 50}}).encode())
    lc._fetch_once()
    (rec,) = _warnings(caplog)
    msg = rec.getMessage()
    assert "<dict>" in msg
    assert "secret-ish" not in msg


def test_unusable_ts_warning_is_ascii_for_a_non_ascii_string(monkeypatch, caplog):
    caplog.set_level(logging.DEBUG, logger=_LOGGER)
    ts = chr(0xE9) + chr(0x4E2D) + "12"
    _serve(monkeypatch, json.dumps({"data": {}, "ts": ts}).encode())
    lc._fetch_once()
    (rec,) = _warnings(caplog)
    assert rec.getMessage().isascii()


@pytest.mark.parametrize("value", [
    chr(0x1F600) * 1000, "\\" * 1000, (chr(0) + chr(1)) * 500, 10 ** 17, -(10 ** 17),
    10 ** 18, 1.5e308, None, [1, 2], ("t",), b"bytes", {"k": "v"},
], ids=["astral", "backslashes", "controls", "int_ok", "neg_int_ok",
        "int_big", "float_big", "none", "list", "tuple", "bytes", "dict"])
def test_brief_is_short_ascii_and_never_raises(value):
    text = lc._brief(value)
    assert text.isascii()
    assert len(text) <= lc._BRIEF_CHARS + 5
    assert not any(ord(c) < 32 or ord(c) == 127 for c in text)


def test_brief_keeps_small_ints_and_floats_legible():
    assert lc._brief(17) == "17"
    assert lc._brief(1.25) == "1.25"
    assert lc._brief(True) == "True"
    assert lc._brief(10 ** 18) == "<int out of range>"
    assert lc._brief(-(10 ** 18)) == "<int out of range>"
    assert lc._brief("a" * 41).endswith("...")
    assert not lc._brief("a" * 40).endswith("...")


def test_unusable_ts_warning_still_shows_a_short_string(monkeypatch, caplog):
    """A string-typed ts is the likeliest relay contract change: keep it legible."""
    caplog.set_level(logging.DEBUG, logger=_LOGGER)
    _serve(monkeypatch, json.dumps({"data": {}, "ts": "1700000000.5"}).encode())
    lc._fetch_once()
    (rec,) = _warnings(caplog)
    assert "'1700000000.5'" in rec.getMessage()


def test_unusable_ts_warning_describes_a_huge_int_without_its_digits(
        monkeypatch, caplog):
    caplog.set_level(logging.DEBUG, logger=_LOGGER)
    _serve(monkeypatch, _huge_ts_body())
    lc._fetch_once()
    (rec,) = _warnings(caplog)
    msg = rec.getMessage()
    assert "0" * 50 not in msg
    assert "<int out of range>" in msg


# 3. S144-T-2518: start() refuses an unusable poll interval -------------------

@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf, 0, 0.0, -1.0,
                                 60.5, 1e9])
def test_start_refuses_a_non_finite_or_out_of_range_poll(monkeypatch, bad):
    _no_app_loop(monkeypatch)
    calls = []
    monkeypatch.setattr(lc, "_fetch_once", lambda: calls.append(1) or lc.Snapshot())
    with pytest.raises(ValueError, match="poll_s"):
        lc.start(poll_s=bad)
    assert lc._thread is None or not lc._thread.is_alive()
    assert calls == []


@pytest.mark.parametrize("bad", [True, False, "0.5", None, [0.5]])
def test_start_refuses_a_non_number_poll(monkeypatch, bad):
    _no_app_loop(monkeypatch)
    with pytest.raises(TypeError, match="poll_s"):
        lc.start(poll_s=bad)
    assert lc._thread is None or not lc._thread.is_alive()


def test_refused_poll_does_not_bump_the_generation(monkeypatch):
    _no_app_loop(monkeypatch)
    before = lc._gen
    with pytest.raises(ValueError, match="poll_s"):
        lc.start(poll_s=math.nan)
    assert lc._gen == before


# 4. S144-T-2519: an unexpected poll failure is visible -----------------------

def _scripted_fetch(script):
    """Return a fake _fetch_once: 'x' raises, 'ok' returns, 'stop' raises and
    sets _stop so the loop under test ends."""
    it = iter(script)

    def fake():
        step = next(it)
        if step == "ok":
            return lc.Snapshot(failure="transport")
        if step == "stop":
            lc._stop.set()
        raise RuntimeError("boom " + "z" * 5000)

    return fake


_SCRIPT = ["x", "x", "x", "ok", "x", "stop"]


def _check_streak_warnings(caplog):
    warns = _warnings(caplog)
    assert len(warns) == 2, [w.getMessage()[:80] for w in warns]
    for w in warns:
        msg = w.getMessage()
        assert "RuntimeError" in msg
        assert len(msg) < 400
    debugs = [r for r in caplog.records
              if r.name == _LOGGER and r.levelno == logging.DEBUG]
    assert len(debugs) == 3
    for r in debugs:
        assert len(r.getMessage()) < 400


def test_thread_loop_warns_once_per_failure_streak(monkeypatch, caplog):
    caplog.set_level(logging.DEBUG, logger=_LOGGER)
    monkeypatch.setattr(lc, "_fetch_once", _scripted_fetch(_SCRIPT))
    lc._loop(0.001, lc._gen)
    _check_streak_warnings(caplog)


def test_async_loop_warns_once_per_failure_streak(monkeypatch, caplog):
    caplog.set_level(logging.DEBUG, logger=_LOGGER)
    monkeypatch.setattr(lc, "_fetch_once", _scripted_fetch(_SCRIPT))
    # Off the main thread (tests/_asyncio_isolation.py).
    run_coro(asyncio.wait_for(lc._loop_async(0.001, lc._gen),
                              fleet_test_guard.budget(5)))
    _check_streak_warnings(caplog)


def test_reset_helper_re_arms_the_poll_failure_streak(monkeypatch, caplog):
    caplog.set_level(logging.DEBUG, logger=_LOGGER)
    monkeypatch.setattr(lc, "_fetch_once", _scripted_fetch(["stop"]))
    lc._loop(0.001, lc._gen)
    lc._stop.clear()
    lc._reset_log_streaks_for_tests()
    monkeypatch.setattr(lc, "_fetch_once", _scripted_fetch(["stop"]))
    lc._loop(0.001, lc._gen)
    assert len(_warnings(caplog)) == 2
