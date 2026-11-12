"""True-audit regressions for GET /api/snowball-elasticity (S144-T-1037..1041).

dashboard/routes_snowball_elasticity.py is a GET route on :8888 (a LAN peer
reaches it) whose live client is web/js/panels/snowball_elasticity.js (the
Build Insights panel polls it). Each class pins one finding of the s144
true-audit cycle 345 against the route module, plus a characterization of
the shipped contract. core.snowball_elasticity.compute_snowball_elasticity
is patched, so nothing here opens the rewind db (clean-checkout safe).
"""
from __future__ import annotations

import json
import logging
import types
import unittest
from unittest import mock

from core import snowball_elasticity as core_se
from dashboard import routes_snowball_elasticity as rt

_FIXED_500 = {"ok": False, "error": "internal error - see logs"}
_URL = "/api/snowball-elasticity"


def _strict_loads(raw: bytes):
    """json.loads that refuses NaN / Infinity, as the browser's JSON.parse."""
    def _refuse(token):
        raise ValueError(f"non-finite token {token}")
    return json.loads(raw.decode("utf-8"), parse_constant=_refuse)


class _Harness:
    def __init__(self, path: str = _URL,
                 fail_send: BaseException | None = None):
        self.path = path
        self.status = None
        self.body = None
        self.ctype = None
        self.sends = 0
        self.lock_held_at_send = None
        self._fail = fail_send

    def _send(self, status, body, content_type):
        self.sends += 1
        self.lock_held_at_send = rt._CACHE_LOCK.locked()
        if self._fail is not None:
            raise self._fail
        self.status = status
        self.body = body
        self.ctype = content_type

    def json(self):
        return _strict_loads(self.body)


def _payload(**extra):
    out = {
        "ok": True,
        "mode": "sr",
        "min_bucket_n": 5,
        "checkpoints": [{
            "key": "10min", "target_ms": 600_000, "n": 7,
            "buckets": [{"label": "even", "lo": -800, "hi": 800, "wins": 4,
                         "games": 7, "winrate": 57.1,
                         "winrate_smoothed": 55.6}],
        }],
    }
    out.update(extra)
    return out


class _FakeClock:
    """A stand-in for the route module's ``time`` global (module-scoped,
    never the process-wide stdlib module)."""

    def __init__(self, wall: float = 5000.0, mono: float = 1000.0,
                 perf: float = 50.0):
        self.wall = wall
        self.mono = mono
        self.perf = perf

    def view(self):
        return types.SimpleNamespace(time=lambda: self.wall,
                                     monotonic=lambda: self.mono,
                                     perf_counter=lambda: self.perf)


class _Base(unittest.TestCase):
    def setUp(self):
        rt._reset_caches()
        self.addCleanup(rt._reset_caches)
        self.result = _payload()
        self._p = mock.patch.object(
            core_se, "compute_snowball_elasticity",
            side_effect=lambda *a, **k: json.loads(json.dumps(self.result)))
        self.compute = self._p.start()
        self.addCleanup(self._p.stop)

    def get(self, path: str = _URL, **kw):
        h = _Harness(path, **kw)
        rt._serve_snowball_elasticity(h)
        return h

    def clock(self, **kw):
        fake = _FakeClock(**kw)
        p = mock.patch.object(rt, "time", fake.view())
        p.start()
        self.addCleanup(p.stop)
        return fake


class CharacterizationTests(_Base):
    """The shipped contract every fix below keeps."""

    def test_route_is_registered_on_the_exact_path(self):
        (matcher, handler), = rt.GET_ROUTES
        self.assertIs(handler, rt._serve_snowball_elasticity)
        self.assertTrue(matcher(_URL))
        self.assertFalse(matcher(_URL + "x"))

    def test_miss_returns_the_compute_payload_plus_cached_and_elapsed(self):
        h = self.get()
        self.assertEqual(h.status, 200)
        self.assertEqual(h.ctype, "application/json")
        body = h.json()
        self.assertIs(body.pop("cached"), False)
        self.assertIsInstance(body.pop("elapsed_ms"), int)
        self.assertEqual(body, _payload())
        self.assertEqual(self.compute.call_count, 1)

    def test_hit_is_served_from_cache_without_a_recompute(self):
        self.get()
        h = self.get()
        body = h.json()
        self.assertIs(body.pop("cached"), True)
        body.pop("elapsed_ms")
        self.assertEqual(body, _payload())
        self.assertEqual(self.compute.call_count, 1)

    def test_mode_query_is_inert(self):
        self.get(_URL + "?mode=ARAM")
        h = self.get(_URL + "?mode=junk")
        self.assertTrue(h.json()["cached"])
        self.assertEqual(self.compute.call_count, 1)
        self.compute.assert_called_once_with()

    def test_compute_fault_is_the_fixed_500_and_is_not_cached(self):
        self.compute.side_effect = RuntimeError("secret-cause-text boom")
        h = self.get()
        self.assertEqual(h.status, 500)
        self.assertEqual(h.json(), _FIXED_500)
        self.assertNotIn(b"secret", h.body)
        self.assertEqual(rt._CACHE, {})

    def test_reset_caches_drops_the_entry(self):
        self.get()
        rt._reset_caches()
        self.get()
        self.assertEqual(self.compute.call_count, 2)


class MonotonicCacheClockTests(_Base):
    """S144-T-1037: the 5 min TTL ran on time.time, so a wall clock stepped
    back kept an entry fresh for the whole step (an entry stamped in the
    future was served), a wall clock stepped forward expired it early, and
    elapsed_ms went negative when the wall clock stepped back mid-request."""

    def test_entry_expires_on_the_monotonic_clock_whatever_the_wall_clock(self):
        fake = self.clock()
        self.get()
        fake.mono += rt._CACHE_TTL_S + 1.0
        second = self.get()
        self.assertEqual(self.compute.call_count, 2)
        self.assertFalse(second.json()["cached"])

    def test_wall_clock_stepped_back_does_not_keep_an_entry_fresh(self):
        fake = self.clock()
        self.get()
        fake.mono += rt._CACHE_TTL_S + 1.0
        fake.wall -= 3600.0
        self.get()
        self.assertEqual(self.compute.call_count, 2)

    def test_wall_clock_stepped_forward_does_not_expire_a_fresh_entry(self):
        fake = self.clock()
        self.get()
        fake.mono += 1.0
        fake.wall += 3600.0
        second = self.get()
        self.assertEqual(self.compute.call_count, 1)
        self.assertTrue(second.json()["cached"])

    def test_an_entry_stamped_in_the_future_is_never_served(self):
        fake = self.clock()
        self.get()
        fake.mono -= 500.0
        second = self.get()
        self.assertEqual(self.compute.call_count, 2)
        self.assertFalse(second.json()["cached"])

    def test_a_fresh_entry_is_served_up_to_the_ttl(self):
        fake = self.clock()
        self.get()
        fake.mono += rt._CACHE_TTL_S - 1.0
        self.assertTrue(self.get().json()["cached"])
        fake.mono += 1.0
        self.assertFalse(self.get().json()["cached"])

    def test_elapsed_ms_is_never_negative_when_the_clock_steps_back(self):
        for warm in (False, True):
            with self.subTest(hit=warm):
                rt._reset_caches()
                if warm:
                    with mock.patch.object(rt, "time",
                                           _FakeClock(mono=1000.0).view()):
                        self.get()
                stamps = iter(float(10_000 - 1_000 * i) for i in range(50))
                view = types.SimpleNamespace(
                    time=stamps.__next__, perf_counter=stamps.__next__,
                    monotonic=lambda: 1000.0)
                with mock.patch.object(rt, "time", view):
                    body = self.get().json()
                self.assertIs(body["cached"], warm)
                self.assertGreaterEqual(body["elapsed_ms"], 0)

    def test_elapsed_ms_reads_the_perf_counter(self):
        self.clock()
        # The view is this test's own namespace (patched in for the route
        # module only), so rebinding its perf_counter reaches nothing else.
        calls = iter((10.0, 10.25, 10.25, 10.25))
        rt.time.perf_counter = calls.__next__
        body = self.get().json()
        self.assertEqual(body["elapsed_ms"], 250)


class SendOutsideTheLockTests(_Base):
    """S144-T-1038: a cache hit was written to the socket while _CACHE_LOCK
    was held, so a client that stops reading held every other request (and
    every cache store) behind the lock."""

    def test_a_miss_is_sent_without_the_lock(self):
        h = self.get()
        self.assertEqual(h.status, 200)
        self.assertFalse(h.lock_held_at_send)

    def test_a_hit_is_sent_without_the_lock(self):
        self.get()
        h = self.get()
        self.assertTrue(h.json()["cached"])
        self.assertFalse(h.lock_held_at_send)

    def test_an_error_is_sent_without_the_lock(self):
        self.compute.side_effect = RuntimeError("x")
        h = self.get()
        self.assertEqual(h.status, 500)
        self.assertFalse(h.lock_held_at_send)


class GoneClientTests(_Base):
    """S144-T-1039: the send sat inside the try, so a client gone
    mid-response (an OSError from the socket) logged a WARNING and was
    answered a SECOND time (a 500) on the same dead connection."""

    def test_a_miss_to_a_gone_client_is_sent_once(self):
        h = self.get(fail_send=ConnectionResetError(10054, "reset"))
        self.assertEqual(h.sends, 1)

    def test_a_hit_to_a_gone_client_is_sent_once(self):
        self.get()
        h = self.get(fail_send=BrokenPipeError(32, "pipe"))
        self.assertEqual(h.sends, 1)

    def test_a_gone_client_is_logged_at_debug_not_warning(self):
        with self.assertLogs("rc.web_dashboard", level=logging.DEBUG) as cm:
            self.get(fail_send=ConnectionAbortedError(10053, "aborted"))
        levels = {r.levelno for r in cm.records}
        self.assertEqual(levels, {logging.DEBUG})
        self.assertIn("ConnectionAbortedError", cm.output[0])

    def test_a_gone_client_still_caches_the_computed_payload(self):
        self.get(fail_send=ConnectionResetError(10054, "reset"))
        self.assertTrue(self.get().json()["cached"])
        self.assertEqual(self.compute.call_count, 1)

    def test_a_gone_client_on_the_error_path_is_sent_once(self):
        self.compute.side_effect = RuntimeError("x")
        h = self.get(fail_send=ConnectionResetError(10054, "reset"))
        self.assertEqual(h.sends, 1)


class FailureLogTests(_Base):
    """S144-T-1040: the one failure log was ``"%s", exc`` - no type name and
    no traceback, so a KeyError('') or a bare RuntimeError() logged an empty
    cause, and the raw text went out unscrubbed and uncapped."""

    def test_the_log_names_the_type_and_carries_the_traceback(self):
        self.compute.side_effect = RuntimeError()
        with self.assertLogs("rc.web_dashboard", level=logging.WARNING) as cm:
            self.get()
        record = cm.records[-1]
        self.assertIn("RuntimeError", record.getMessage())
        self.assertIsNotNone(record.exc_info)

    def test_a_long_cause_is_capped_in_the_log_line(self):
        self.compute.side_effect = ValueError("x" * 5000)
        with self.assertLogs("rc.web_dashboard", level=logging.WARNING) as cm:
            self.get()
        self.assertLess(len(cm.records[-1].getMessage()), 1000)

    def test_a_failing_error_envelope_still_answers_the_fixed_500(self):
        self.compute.side_effect = RuntimeError("x")
        with mock.patch.object(rt, "send_error",
                               side_effect=TypeError("broken")):
            h = self.get()
        self.assertEqual(h.status, 500)
        self.assertEqual(h.json(), _FIXED_500)
        self.assertEqual(h.sends, 1)


class StrictEncodeBeforeCacheTests(_Base):
    """S144-T-1041: the payload was cached BEFORE it was encoded, with the
    default allow_nan, so a non-finite float went out as a bare NaN /
    Infinity token the browser's JSON.parse rejects, and a value json cannot
    encode was stored and made every hit a 500 for the whole 5 min TTL."""

    def test_a_non_finite_value_is_the_fixed_500_never_a_nan_token(self):
        for bad in (float("nan"), float("inf"), float("-inf")):
            with self.subTest(bad=bad):
                rt._reset_caches()
                self.compute.side_effect = lambda *a, b=bad, **k: _payload(
                    extra=b)
                h = self.get()
                self.assertEqual(h.status, 500)
                self.assertEqual(h.json(), _FIXED_500)
                self.assertEqual(rt._CACHE, {})

    def test_an_unencodable_payload_is_never_cached(self):
        self.compute.side_effect = lambda *a, **k: _payload(extra=object())
        first = self.get()
        self.assertEqual(first.status, 500)
        self.assertEqual(rt._CACHE, {})
        self.compute.side_effect = lambda *a, **k: _payload()
        second = self.get()
        self.assertEqual(second.status, 200)
        self.assertFalse(second.json()["cached"])
        self.assertEqual(self.compute.call_count, 2)

    def test_a_non_dict_payload_is_the_fixed_500_and_not_cached(self):
        self.compute.side_effect = lambda *a, **k: None
        h = self.get()
        self.assertEqual(h.status, 500)
        self.assertEqual(h.json(), _FIXED_500)
        self.assertEqual(rt._CACHE, {})

    def test_the_cached_entry_never_carries_per_request_fields(self):
        self.get()
        (_stamp, entry), = rt._CACHE.values()
        self.assertNotIn("cached", entry)
        self.assertNotIn("elapsed_ms", entry)


if __name__ == "__main__":
    unittest.main()
