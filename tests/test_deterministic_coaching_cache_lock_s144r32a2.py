"""S144-R-32 (a2): the deterministic-coaching result cache is written under one module lock.

``dashboard/_deterministic_coaching.py`` ``_store_result`` writes ``_CACHE`` and ``_LAST_GOOD`` from
/api/state handler threads (the cold path of ``compute_deterministic``) and from the ``_spawn_refresh``
background thread. Before the fix nothing serialised those writes, and ``_evict_if_full`` ran
``min(_CACHE, key=...)`` over the live dict, so a concurrent insert raised ``RuntimeError: dictionary
changed size during iteration`` (swallowed by the callers: a lost refresh or an empty result for one
tick), and two evictors could pick and pop the same oldest key, leaving the cache past ``_CACHE_MAX``.

The deterministic test swaps ``_CACHE`` for a dict whose ``__getitem__`` (the ``min`` key lambda reads
``_CACHE[k]``) yields the GIL, so another writer's insert lands mid-iteration on the unlocked base. The
lock test pins that ``_compute_uncached`` (the ~690 ms DS matchup call) never runs under the lock.
"""
from __future__ import annotations

import threading
import time

import pytest

import dashboard._deterministic_coaching as dc

_THREADS = 8
_PER_THREAD = 24  # 8 x 24 = 192 distinct sigs, three times _CACHE_MAX


class _YieldingDict(dict):
    """A dict whose item read sleeps, so iteration over it lets other threads run."""

    def __getitem__(self, key):
        time.sleep(0.0002)
        return super().__getitem__(key)


@pytest.fixture(autouse=True)
def _hermetic():
    dc._reset_caches_for_tests()
    yield
    dc._reset_caches_for_tests()


def _hammer() -> list[BaseException]:
    errors: list[BaseException] = []
    start = threading.Barrier(_THREADS)

    def _writer(tid: int) -> None:
        try:
            start.wait()
            for i in range(_PER_THREAD):
                dc._store_result(("sig", tid, i), (f"champ{tid}-{i}", "sr"), {"choices": [], "n": i})
        except BaseException as exc:  # noqa: BLE001 - the assertion reports it
            errors.append(exc)

    threads = [threading.Thread(target=_writer, args=(t,), name=f"s144r32a2-{t}") for t in range(_THREADS)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)
    assert not any(t.is_alive() for t in threads), "a writer thread did not finish"
    return errors


def test_concurrent_store_result_with_a_yielding_cache_raises_nothing(monkeypatch) -> None:
    monkeypatch.setattr(dc, "_CACHE", _YieldingDict())
    errors = _hammer()
    assert errors == [], f"{len(errors)} writer(s) raised, first: {errors[0]!r}"
    assert len(dc._CACHE) <= dc._CACHE_MAX
    assert len(dc._LAST_GOOD) <= dc._CACHE_MAX


def test_concurrent_store_result_keeps_both_bounds() -> None:
    errors = _hammer()
    assert errors == []
    assert len(dc._CACHE) == dc._CACHE_MAX, "past the cap the cache holds exactly _CACHE_MAX entries"
    assert len(dc._LAST_GOOD) == dc._CACHE_MAX


def test_the_compute_never_runs_under_the_cache_lock(monkeypatch) -> None:
    lock = getattr(dc, "_CACHE_LOCK", None)
    assert lock is not None, "dashboard._deterministic_coaching has no _CACHE_LOCK"
    seen: list[bool] = []

    def _fake_compute(gs, mode_key, zoi=None):
        seen.append(lock.locked())
        return {"choices": [], "callouts": [], "lead_projection": {}}

    monkeypatch.setattr(dc, "_compute_uncached", _fake_compute)
    monkeypatch.setattr(dc, "_stamp_vision_summary", lambda gs: None)
    dc.compute_deterministic({"champion": "Aatrox"}, {"enemy_team": ["Garen"]}, "sr")
    assert seen == [False], "the cold-path compute ran while _CACHE_LOCK was held (or never ran)"
    assert not lock.locked()


def test_store_result_releases_the_lock_and_evicts_the_oldest() -> None:
    lock = getattr(dc, "_CACHE_LOCK", None)
    assert lock is not None
    for i in range(dc._CACHE_MAX + 1):
        dc._store_result(("s", i), ("c", str(i)), {"n": i})
    assert not lock.locked()
    assert ("s", 0) not in dc._CACHE, "the oldest entry is the one evicted"
    assert ("s", dc._CACHE_MAX) in dc._CACHE
