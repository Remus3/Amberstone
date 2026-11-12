"""True-audit regressions for GET /api/spike-markers (S144-T-1010..1016).

dashboard/routes_spike_markers.py is a GET route on :8888 (a LAN peer reaches
it with any query) whose live client is web/js/panels/spike_markers.js
(champion, level, items, item_count, mode). Each class pins one finding of
the s144 true-audit cycle 341 against the route module; ``_compute`` is
patched, so nothing here loads the DS snapshot (clean-checkout safe).
"""
from __future__ import annotations

import json
import logging
import unittest
from unittest import mock

from dashboard import routes_spike_markers as rt

_FIXED_500 = {"ok": False, "error": "spike-markers failed - see logs"}
_URL = "/api/spike-markers?champion=Jinx&level=8"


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

    def json(self):
        return _strict_loads(self.body)


def _stub(champion, level, items, mode, item_count, minor, dps=210.5):
    marker = {"kind": "level", "threshold": 6, "label": "R unlock",
              "crossed": level >= 6, "next": False, "dps_at": dps}
    nxt = {"kind": "level", "threshold": 11, "label": "R rank 2",
           "crossed": False, "next": True, "dps_at": dps}
    return {"ok": True, "champion": champion, "level": level,
            "item_count_done": 0 if item_count is None else item_count,
            "markers": [marker, nxt], "next": dict(nxt), "count": 2}


class _Base(unittest.TestCase):
    def setUp(self):
        rt._reset_caches()
        self.addCleanup(rt._reset_caches)
        self._p = mock.patch.object(rt, "_compute", side_effect=_stub)
        self.compute = self._p.start()
        self.addCleanup(self._p.stop)
        # The display-name bridge reads ddragon_champions.json; pin it to
        # the identity so these tests never touch data/.
        self._c = mock.patch("core.archetype_picks.canonical_champion_id",
                             side_effect=lambda name: name)
        self._c.start()
        self.addCleanup(self._c.stop)

    def get(self, path: str = _URL, **kw):
        h = _Harness(path, **kw)
        rt._serve_spike_markers(h)
        return h


class MonotonicCacheClockTests(_Base):
    """S144-T-1010: the 5 min TTL ran on time.time, so a wall clock stepped
    back kept an entry fresh for the whole step (an entry stamped in the
    future was served), and elapsed_ms could go negative."""

    def test_entry_expires_on_the_monotonic_clock_whatever_the_wall_clock(self):
        mono = [1000.0]
        with mock.patch.object(rt.time, "monotonic", lambda: mono[0]), \
                mock.patch.object(rt.time, "time", lambda: 5000.0):
            self.get()
            mono[0] += rt._CACHE_TTL_S + 1.0
            second = self.get()
        self.assertEqual(self.compute.call_count, 2)
        self.assertFalse(second.json()["cached"])

    def test_an_entry_stamped_in_the_future_is_never_served(self):
        mono = [1000.0]
        with mock.patch.object(rt.time, "monotonic", lambda: mono[0]), \
                mock.patch.object(rt.time, "time", lambda: 1000.0):
            self.get()
            mono[0] = 500.0
            second = self.get()
        self.assertEqual(self.compute.call_count, 2)
        self.assertFalse(second.json()["cached"])

    def test_a_future_stamped_entry_is_dropped_on_write(self):
        rt._CACHE[("Future-sentinel",)] = (10.0 ** 12, {"ok": True})
        self.get()
        self.assertNotIn(("Future-sentinel",), rt._CACHE)

    def test_a_fresh_entry_is_still_served_from_cache(self):
        mono = [1000.0]
        with mock.patch.object(rt.time, "monotonic", lambda: mono[0]):
            self.get()
            mono[0] += rt._CACHE_TTL_S - 1.0
            second = self.get()
        self.assertEqual(self.compute.call_count, 1)
        self.assertTrue(second.json()["cached"])

    def test_elapsed_ms_is_never_negative_when_the_wall_clock_steps_back(self):
        for warm in (False, True):
            with self.subTest(hit=warm):
                if warm:
                    self.get()
                wall = iter(float(10_000 - 1_000 * i) for i in range(50))
                with mock.patch.object(rt.time, "time",
                                       side_effect=wall.__next__):
                    body = self.get().json()
                self.assertIs(body["cached"], warm)
                self.assertGreaterEqual(body["elapsed_ms"], 0)


class SendOutsideTheLockTests(_Base):
    """S144-T-1011: a cache hit was written to the socket while _CACHE_LOCK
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


class AsciiQueryShapeTests(_Base):
    """S144-T-1012: int() read "1_0" and non-ASCII digits as a level or an
    item count, str.strip() ate Unicode padding (U+3000, U+00A0), and
    str.upper() mapped U+017F LATIN SMALL LETTER LONG S to "S", so
    "%C5%BFr" passed the RM-1330 mode gate as SR. A junk spelling was
    computed and cached as a real request."""

    def _call(self):
        return self.compute.call_args.args

    def test_underscore_level_is_junk_and_falls_to_the_default(self):
        self.get("/api/spike-markers?champion=Jinx&level=1_0")
        self.assertEqual(self._call()[1], 1)

    def test_fullwidth_level_is_junk(self):
        # U+FF11 U+FF10 ("10" in fullwidth digits), UTF-8 percent-encoded.
        self.get("/api/spike-markers?champion=Jinx&level=%EF%BC%91%EF%BC%90")
        self.assertEqual(self._call()[1], 1)

    def test_arabic_indic_item_count_is_absent(self):
        # U+0662 ("2" in Arabic-Indic digits).
        self.get("/api/spike-markers?champion=Jinx&item_count=%D9%A2")
        self.assertIsNone(self._call()[4])

    def test_underscore_item_count_is_absent(self):
        self.get("/api/spike-markers?champion=Jinx&item_count=0_2")
        self.assertIsNone(self._call()[4])

    def test_unicode_padded_level_is_junk(self):
        self.get("/api/spike-markers?champion=Jinx&level=8%E3%80%80")
        self.assertEqual(self._call()[1], 1)

    def test_long_s_is_not_an_sr_spelling(self):
        h = self.get("/api/spike-markers?champion=Jinx&mode=%C5%BFr")
        self.assertEqual(h.status, 400)
        self.assertEqual(h.json()["error"], "unsupported mode")
        self.compute.assert_not_called()

    def test_unicode_padded_mode_is_refused(self):
        h = self.get("/api/spike-markers?champion=Jinx&mode=sr%C2%A0")
        self.assertEqual(h.status, 400)
        self.compute.assert_not_called()

    def test_ascii_forms_still_parse(self):
        self.get("/api/spike-markers?champion=Jinx&level=%20%2B08%09"
                 "&item_count=%20-1%20&mode=%20aram%20&minor=%201%20")
        self.assertEqual(self._call(),
                         ("Jinx", 8, [], "ARAM", -1, True))

    def test_a_digit_run_past_the_int_limit_is_junk(self):
        self.get("/api/spike-markers?champion=Jinx&level=" + "9" * 5000
                 + "&item_count=" + "9" * 5000)
        self.assertEqual(self._call()[1], 1)
        self.assertIsNone(self._call()[4])


class ChampionShapeTests(_Base):
    """S144-T-1013: the champion value had no length bound and no control
    character check: a query-line-sized champion (up to the 64 KiB request
    line) went through the display-name bridge, into the engine, into a cache
    key held for 5 min (256 of them) and back out in the body."""

    def _assert_invalid(self, value):
        h = self.get("/api/spike-markers?champion=" + value)
        self.assertEqual(h.status, 400, value)
        self.assertEqual(h.json(), {"ok": False,
                                    "error": "champion param invalid"})
        self.compute.assert_not_called()
        self.assertEqual(len(rt._CACHE), 0)

    def test_an_overlong_champion_is_refused(self):
        self._assert_invalid("A" * (rt._CHAMPION_MAX + 1))

    def test_a_control_character_is_refused(self):
        self._assert_invalid("Ji%00nx")
        self._assert_invalid("Ji%1Bnx")
        self._assert_invalid("Ji%7Fnx")

    def test_the_value_is_never_echoed(self):
        h = self.get("/api/spike-markers?champion=" + "Q" * 5000)
        self.assertNotIn(b"QQQQ", h.body)

    def test_real_names_still_pass(self):
        # Display names (spaces, apostrophe, ampersand, dot) and a
        # localized client's non-ASCII name are legitimate.
        for value, name in (("Tahm%20Kench", "Tahm Kench"),
                            ("Kai%27Sa", "Kai'Sa"),
                            ("Nunu%20%26%20Willump", "Nunu & Willump"),
                            ("Dr.%20Mundo", "Dr. Mundo"),
                            ("%EC%A7%95%ED%81%AC%EC%8A%A4", "\uc9d5\ud06c\uc2a4"),
                            ("A" * rt._CHAMPION_MAX, "A" * rt._CHAMPION_MAX)):
            with self.subTest(name=name):
                h = self.get("/api/spike-markers?champion=" + value)
                self.assertEqual(h.status, 200)
                self.assertEqual(self.compute.call_args.args[0], name)

    def test_missing_and_blank_keep_their_message(self):
        for path in ("/api/spike-markers", "/api/spike-markers?champion=",
                     "/api/spike-markers?champion=%20%20"):
            with self.subTest(path=path):
                h = self.get(path)
                self.assertEqual(h.status, 400)
                self.assertEqual(h.json()["error"], "champion param required")


class SingleAnswerTests(_Base):
    """S144-T-1014: every send sat inside the try, so a client gone
    mid-response (an OSError from the socket) fell into the last-resort
    arm and was answered a SECOND time on the same dead connection."""

    def test_a_failed_miss_send_is_not_answered_again(self):
        h = _Harness(fail_send=ConnectionResetError(10054, "reset"))
        with self.assertNoLogs("rc.web_dashboard", level=logging.WARNING):
            rt._serve_spike_markers(h)
        self.assertEqual(h.sends, 1)

    def test_a_failed_hit_send_is_not_answered_again(self):
        self.get()
        h = _Harness(fail_send=BrokenPipeError(32, "pipe"))
        with self.assertNoLogs("rc.web_dashboard", level=logging.WARNING):
            rt._serve_spike_markers(h)
        self.assertEqual(h.sends, 1)
        self.assertEqual(self.compute.call_count, 1)

    def test_a_failed_400_send_is_not_answered_again(self):
        h = _Harness("/api/spike-markers",
                     fail_send=ConnectionAbortedError(10053, "x"))
        rt._serve_spike_markers(h)
        self.assertEqual(h.sends, 1)

    def test_a_failed_503_send_is_not_answered_again(self):
        self.compute.side_effect = RuntimeError("engine down")
        h = _Harness(fail_send=ConnectionResetError(10054, "reset"))
        with self.assertLogs("rc.web_dashboard", level=logging.WARNING):
            rt._serve_spike_markers(h)
        self.assertEqual(h.sends, 1)


class FailureLoggingTests(_Base):
    """S144-T-1015: the compute and import arms logged only the raw
    exception text (no type name, no traceback), the display-name bridge
    swallowed every failure without a trace, and the last-resort arm
    swallowed any failure of its own error send with a bare except."""

    def test_the_compute_log_names_the_type_and_the_body_is_fixed(self):
        self.compute.side_effect = KeyError("zzkey")
        with self.assertLogs("rc.web_dashboard", level=logging.WARNING) as cm:
            h = self.get()
        self.assertEqual(h.status, 503)
        self.assertEqual(h.json(), {"ok": False,
                                    "error": "DS engine compute failed"})
        # The message itself names the type (the traceback alone would
        # also carry it, so read getMessage(), not cm.output).
        self.assertTrue(any("KeyError" in r.getMessage()
                            for r in cm.records), cm.output)

    def test_the_import_log_names_the_type(self):
        self.compute.side_effect = ModuleNotFoundError("no ds")
        with self.assertLogs("rc.web_dashboard", level=logging.WARNING) as cm:
            h = self.get()
        self.assertEqual(h.status, 503)
        self.assertEqual(h.json()["error"], "DS engine unavailable")
        self.assertTrue(any("ModuleNotFoundError" in r.getMessage()
                            for r in cm.records), cm.output)

    def test_a_bridge_failure_is_logged_by_type_and_the_name_passes(self):
        self._c.stop()
        with mock.patch("core.archetype_picks.canonical_champion_id",
                        side_effect=OSError("disk")), \
                self.assertLogs("rc.web_dashboard", level=logging.DEBUG) as cm:
            h = self.get()
        self._c.start()
        self.assertEqual(h.status, 200)
        self.assertEqual(self.compute.call_args.args[0], "Jinx")
        self.assertTrue(any("OSError" in line for line in cm.output),
                        cm.output)

    def test_an_error_send_that_fails_falls_back_to_a_fixed_500(self):
        with mock.patch.object(rt, "_build",
                               side_effect=RuntimeError("boom")), \
                mock.patch.object(rt, "send_error",
                                  side_effect=TypeError("envelope")), \
                self.assertLogs("rc.web_dashboard", level=logging.WARNING):
            h = self.get()
        self.assertEqual(h.status, 500)
        self.assertEqual(h.json(), _FIXED_500)

    def test_an_unexpected_fault_is_the_fixed_500(self):
        with mock.patch.object(rt, "_build",
                               side_effect=RuntimeError("secret text")), \
                self.assertLogs(level=logging.WARNING) as cm:
            h = self.get()
        self.assertEqual(h.status, 500)
        self.assertEqual(h.json(), _FIXED_500)
        self.assertNotIn(b"secret", h.body)
        self.assertTrue(any("RuntimeError" in line for line in cm.output))


class StrictBodyBeforeCacheTests(_Base):
    """S144-T-1016: the payload was cached BEFORE it was encoded, with the
    default allow_nan. A non-finite dps_at (the DS curve's float, taken as
    is by the engine) went out as a bare NaN / Infinity token the browser's
    JSON.parse rejects, so the whole strip failed for 5 min; a value json
    cannot encode was stored and made every hit a 500 for 5 min without
    compute running again."""

    def test_a_non_finite_dps_at_reads_as_null_and_the_body_is_strict(self):
        for bad in (float("nan"), float("inf"), float("-inf")):
            with self.subTest(dps=bad):
                rt._reset_caches()
                self.compute.side_effect = (
                    lambda *a, _b=bad: _stub(*a, dps=_b))
                body = self.get().json()
                self.assertIsNone(body["markers"][0]["dps_at"])
                self.assertIsNone(body["next"]["dps_at"])
                hit = self.get().json()
                self.assertTrue(hit["cached"])
                self.assertIsNone(hit["markers"][1]["dps_at"])

    def test_an_unencodable_payload_is_the_fixed_500_and_not_cached(self):
        good = _stub("Jinx", 8, [], "SR", None, False)
        bad = dict(good, markers=[{"kind": "level", "threshold": {1, 2}}])
        self.compute.side_effect = [bad, good]
        with self.assertLogs(level=logging.WARNING):
            first = self.get()
        self.assertEqual(first.status, 500)
        self.assertEqual(first.json(), _FIXED_500)
        self.assertEqual(len(rt._CACHE), 0)
        second = self.get()
        self.assertEqual(second.status, 200)
        self.assertFalse(second.json()["cached"])
        self.assertEqual(self.compute.call_count, 2)

    def test_a_non_finite_value_outside_dps_at_is_the_fixed_500(self):
        good = _stub("Jinx", 8, [], "SR", None, False)
        bad = dict(good, count=float("nan"))
        self.compute.side_effect = [bad, good]
        with self.assertLogs(level=logging.WARNING):
            first = self.get()
        self.assertEqual(first.status, 500)
        self.assertEqual(first.json(), _FIXED_500)
        self.assertEqual(len(rt._CACHE), 0)
        second = self.get()
        self.assertEqual(second.status, 200)
        self.assertEqual(self.compute.call_count, 2)

    def test_a_finite_payload_is_unchanged_and_cached(self):
        first = self.get().json()
        second = self.get().json()
        for body in (first, second):
            body.pop("elapsed_ms")
        self.assertFalse(first.pop("cached"))
        self.assertTrue(second.pop("cached"))
        self.assertEqual(first, second)
        self.assertEqual(first, _stub("Jinx", 8, [], "SR", None, False))


if __name__ == "__main__":
    unittest.main()
