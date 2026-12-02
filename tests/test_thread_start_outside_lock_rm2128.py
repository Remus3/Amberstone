"""RM-2128: a background thread is started OUTSIDE the state lock its readers
take, never inside it.

The s177 whole suite (-n 4 --dist loadfile) hung ~45 min with one thread
parked in `Thread.start()` at dashboard/routes_tft.py `_post_store_newest`
while it held `_CTX_LOCK`, and a /api/state build blocked on the same lock in
`tft_context`. `Thread.start()` only waits for the child's bootstrap (it sets
`_started` before the target runs), so with a real Thread there is no lock
cycle - but holding the lock across `start()` hands every reader of that lock
the full, unbounded latency of OS thread creation and of the child getting
scheduled and taking the GIL. Under xdist load that latency is what the
reader paid. The fix claims the thread under the lock and starts it after the
lock is released; a claimed-but-not-yet-started thread (ident None) counts as
busy, so a second caller cannot start a duplicate in that gap.

Each site gets the same three checks, with a Thread stand-in whose `start()`
is held open on an Event (bounded, so a regression goes RED, never hangs):
  * `start()` runs with the lock FREE;
  * a second reader of the lock finishes while `start()` is still held;
  * the second caller in that gap starts no duplicate thread.

Sites: routes_tft `_post_store_newest` (`_CTX_LOCK`, target
`_post_store_refresh` re-takes it), routes_tft `engine_model` (`_ENGINE_LOCK`,
target `_engine_refresh` re-takes it), core/focus_board_live `_engine`
(`_ENGINE_LOCK`, target `_warm` re-takes it).

The stand-in is installed on the module's own `threading` name (a namespace),
never on the real `threading.Thread`, so no other thread in the worker sees it.
"""
from __future__ import annotations

import itertools
import threading
import types

import pytest

from core import focus_board_live as fbl
from dashboard import routes_tft as rt
from tests._timing_budget import fleet_test_guard
from tft import tft_placement as tp

T = 1_800_000_000.0


def _gated_thread_cls(lock):
    """A real Thread subclass whose start() records whether `lock` is held,
    then waits on a gate (bounded) before really starting."""
    rec = types.SimpleNamespace(seen_locked=[], created=0,
                                entered=threading.Event(), gate=threading.Event())

    class _GatedThread(threading.Thread):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            rec.created += 1

        def start(self):
            rec.seen_locked.append(lock.locked())
            rec.entered.set()
            rec.gate.wait(fleet_test_guard.budget(3))
            super().start()

    return _GatedThread, rec


def _patch_threading(monkeypatch, module, thread_cls):
    ns = types.SimpleNamespace(Thread=thread_cls, Lock=threading.Lock,
                               RLock=threading.RLock, Event=threading.Event,
                               Condition=threading.Condition)
    monkeypatch.setattr(module, "threading", ns)


def _run(fn):
    out = {}

    def body():
        out["value"] = fn()
    t = threading.Thread(target=body, daemon=True, name="rm2128-driver")
    t.start()
    return t, out


def _held_start_scenario(rec, first, second):
    """Run `first` (it reaches the gated start()), then `second` while that
    start() is held; return whether `second` finished in the gap."""
    a, _ = _run(first)
    b = None
    try:
        assert rec.entered.wait(fleet_test_guard.budget(3)), "start() never reached"
        b, _ = _run(second)
        b.join(fleet_test_guard.budget(1))
        return not b.is_alive()
    finally:
        rec.gate.set()
        a.join(fleet_test_guard.budget(5))
        if b is not None:
            b.join(fleet_test_guard.budget(5))


# ------------------------------------------------------------ routes_tft ctx

@pytest.fixture
def ctx_site(tmp_path, monkeypatch):
    monkeypatch.setattr(tp, "_STORE_DIR", tmp_path / "tft_matches")
    rt._reset_for_tests()
    markers = itertools.count()
    monkeypatch.setattr(rt, "_rm616", lambda: types.SimpleNamespace(
        store_marker=lambda: next(markers)))
    cls, rec = _gated_thread_cls(rt._CTX_LOCK)
    _patch_threading(monkeypatch, rt, cls)
    yield rec
    rec.gate.set()
    rt._reset_for_tests()


def test_post_store_thread_starts_with_ctx_lock_free(ctx_site):
    ctx_site.gate.set()
    rt._post_store_newest(T)
    assert ctx_site.seen_locked == [False]


def test_tft_context_reader_is_not_blocked_by_a_held_post_store_start(ctx_site):
    finished = _held_start_scenario(
        ctx_site,
        lambda: rt._post_store_newest(T),
        lambda: rt.tft_context("tft", False, {"phase": "InProgress",
                                              "game_queue_id": 1100}, now=T),
    )
    assert finished, "tft_context blocked on _CTX_LOCK while start() was held"


def test_no_duplicate_post_store_thread_in_the_start_gap(ctx_site):
    later = T + rt.POST_STORE_CHECK_S * 2      # due again, new store marker
    finished = _held_start_scenario(ctx_site, lambda: rt._post_store_newest(T),
                                    lambda: rt._post_store_newest(later))
    # Both halves bite: the second caller must RETURN while the first start()
    # is still gated (not queue behind the lock and run after it opens), and
    # in that gap it must see the claim as busy and create no second thread.
    assert finished, "second _post_store_newest blocked while start() was held"
    assert ctx_site.created == 1


def test_a_failed_post_store_start_releases_its_claim(ctx_site, monkeypatch):
    class _Refused(threading.Thread):
        def start(self):
            raise RuntimeError("can't start new thread")
    _patch_threading(monkeypatch, rt, _Refused)
    with pytest.raises(RuntimeError):
        rt._post_store_newest(T)
    assert rt._POST_STORE["thread"] is None
    assert not rt._CTX_LOCK.locked()


# ------------------------------------------------------------ routes_tft engine

@pytest.fixture
def engine_site(monkeypatch):
    rt._reset_for_tests()
    monkeypatch.setattr(rt, "_engine_refresh", lambda n: None)
    cls, rec = _gated_thread_cls(rt._ENGINE_LOCK)
    _patch_threading(monkeypatch, rt, cls)
    yield rec
    rec.gate.set()
    rt._reset_for_tests()


def test_engine_thread_starts_with_engine_lock_free(engine_site):
    engine_site.gate.set()
    rt.engine_model(16, now=T)
    assert engine_site.seen_locked == [False]


def test_engine_reader_is_not_blocked_by_a_held_engine_start(engine_site):
    finished = _held_start_scenario(engine_site, lambda: rt.engine_model(16, now=T),
                                    lambda: rt.engine_model(16, now=T))
    assert finished, "engine_model blocked on _ENGINE_LOCK while start() was held"
    assert engine_site.created == 1


def test_a_failed_engine_start_releases_its_claim(engine_site, monkeypatch):
    class _Refused(threading.Thread):
        def start(self):
            raise RuntimeError("can't start new thread")
    _patch_threading(monkeypatch, rt, _Refused)
    with pytest.raises(RuntimeError):
        rt.engine_model(16, now=T)
    assert 16 not in rt._ENGINE_THREADS
    assert not rt._ENGINE_LOCK.locked()


# ------------------------------------------------------------ focus_board_live

@pytest.fixture
def warm_site(monkeypatch):
    monkeypatch.delenv(fbl.KILL_SWITCH_ENV, raising=False)
    fbl.reset_for_tests()
    monkeypatch.setattr(fbl, "_load_engine", lambda: ("snapshot", "compute"))
    cls, rec = _gated_thread_cls(fbl._ENGINE_LOCK)
    _patch_threading(monkeypatch, fbl, cls)
    yield rec
    rec.gate.set()
    fbl.reset_for_tests()


def test_warm_thread_starts_with_engine_lock_free(warm_site):
    warm_site.gate.set()
    assert fbl._engine(False) == (None, fbl.STATUS_WARMING)
    assert warm_site.seen_locked == [False]


def test_engine_reader_is_not_blocked_by_a_held_warm_start(warm_site):
    finished = _held_start_scenario(warm_site, lambda: fbl._engine(False),
                                    lambda: fbl._engine(False))
    assert finished, "focus_board _engine blocked on _ENGINE_LOCK while start() was held"
    assert warm_site.created == 1


def test_a_failed_warm_start_releases_its_claim(warm_site, monkeypatch):
    class _Refused(threading.Thread):
        def start(self):
            raise RuntimeError("can't start new thread")
    _patch_threading(monkeypatch, fbl, _Refused)
    with pytest.raises(RuntimeError):
        fbl._engine(False)
    assert fbl._WARM_THREAD is None
    assert not fbl._ENGINE_LOCK.locked()
