"""True-audit regressions for GET /api/op-score-curve (S144-T-1164..1169).

dashboard/routes_op_score.py is a GET route on :8888 (a LAN peer reaches
it with any query) whose live client is web/js/panels/op_score.js. Each
class pins one finding of the s144 true-audit cycle 367 against the route
module; compute is patched, so nothing here reads data/ (clean-checkout
safe, like tests/test_routes_op_score.py). The findings mirror the ones the
sibling duration-winrate route was hardened against in cycle 366
(S144-T-1158..1163), measured again on this module.
"""
from __future__ import annotations

import json
import logging
import unittest
from unittest.mock import patch

from dashboard import routes_op_score as ros

_COMPUTE = "dashboard.routes_op_score.op_score_curve.compute_op_score_curve"
_FIXED_500 = {"ok": False, "error": "internal error - see logs"}
_CHAMP_400 = {"ok": False, "error": "champion must be an integer"}


def _strict_loads(raw: bytes):
    """json.loads that refuses NaN / Infinity, as the browser's JSON.parse."""
    def _refuse(token):
        raise ValueError(f"non-finite token {token}")
    return json.loads(raw.decode("utf-8"), parse_constant=_refuse)


class _Harness:
    def __init__(self, qs: str = "", fail_send: BaseException | None = None):
        self.path = "/api/op-score-curve" + (f"?{qs}" if qs else "")
        self.status = None
        self.body = None
        self.sends = 0
        self.lock_held_at_send = None
        self._fail = fail_send

    def _send(self, status, body, content_type):
        self.sends += 1
        self.lock_held_at_send = ros._CACHE_LOCK.locked()
        if self._fail is not None:
            raise self._fail
        self.status = status
        self.body = body

    def json(self):
        return _strict_loads(self.body)


def _stub(**kw):
    return {
        "ok": True,
        "mode": kw.get("mode"),
        "metric": "opscore",
        "champion": kw.get("champion"),
        "n_games": 10,
        "min_games_n": 5,
        "weights": {"gold": 0.35, "xp": 0.2, "cs": 0.2, "combat": 0.25},
        "minutes": [{"minute": 1, "win_avg": 80.0, "win_n": 6,
                     "loss_avg": 60.0, "loss_n": 4}],
    }


class _Base(unittest.TestCase):
    def setUp(self):
        ros._reset_caches()
        self.addCleanup(ros._reset_caches)
        self._c = patch(_COMPUTE, side_effect=_stub)
        self.compute = self._c.start()
        self.addCleanup(self._c.stop)

    def get(self, qs="", **kw):
        h = _Harness(qs, **kw)
        ros._serve_op_score(h)
        return h


class MonotonicCacheClockTests(_Base):
    """S144-T-1164: the 5 min TTL ran on time.time, so a wall clock stepped
    back kept an entry fresh for the whole step (an entry stamped in the
    future was served), and elapsed_ms could go negative."""

    def test_entry_expires_on_the_monotonic_clock_whatever_the_wall_clock(self):
        mono = [1000.0]
        with patch.object(ros.time, "monotonic", lambda: mono[0]), \
                patch.object(ros.time, "time", lambda: 5000.0):
            self.get("mode=sr")
            mono[0] += ros._CACHE_TTL_S + 1.0
            second = self.get("mode=sr")
        self.assertEqual(self.compute.call_count, 2)
        self.assertFalse(second.json()["cached"])

    def test_an_entry_stamped_in_the_future_is_never_served(self):
        mono = [1000.0]
        with patch.object(ros.time, "monotonic", lambda: mono[0]):
            self.get("mode=sr")
            mono[0] = 500.0
            second = self.get("mode=sr")
        self.assertEqual(self.compute.call_count, 2)
        self.assertFalse(second.json()["cached"])

    def test_a_fresh_entry_is_still_served_from_cache(self):
        mono = [1000.0]
        with patch.object(ros.time, "monotonic", lambda: mono[0]):
            self.get("mode=sr")
            mono[0] += ros._CACHE_TTL_S - 1.0
            second = self.get("mode=sr")
        self.assertEqual(self.compute.call_count, 1)
        self.assertTrue(second.json()["cached"])

    def test_an_entry_exactly_ttl_old_is_stale(self):
        mono = [1000.0]
        with patch.object(ros.time, "monotonic", lambda: mono[0]):
            self.get()
            mono[0] += ros._CACHE_TTL_S
            second = self.get()
        self.assertEqual(self.compute.call_count, 2)
        self.assertFalse(second.json()["cached"])

    def test_elapsed_ms_is_never_negative_when_the_wall_clock_steps_back(self):
        wall = iter([10_000.0, 9_000.0, 8_000.0, 7_000.0, 6_000.0, 5_000.0])
        with patch.object(ros.time, "time", lambda: next(wall)):
            body = self.get().json()
        self.assertGreaterEqual(body["elapsed_ms"], 0)

    def test_elapsed_ms_on_a_hit_is_never_negative_either(self):
        self.get()
        wall = iter([10_000.0, 9_000.0, 8_000.0, 7_000.0, 6_000.0, 5_000.0])
        with patch.object(ros.time, "time", lambda: next(wall)):
            body = self.get().json()
        self.assertTrue(body["cached"])
        self.assertGreaterEqual(body["elapsed_ms"], 0)


class SendOutsideTheLockTests(_Base):
    """S144-T-1165: a cache hit was written to the socket while _CACHE_LOCK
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

    def test_a_400_is_sent_without_the_lock(self):
        h = self.get("mode=urf")
        self.assertEqual(h.status, 400)
        self.assertFalse(h.lock_held_at_send)


class AsciiQueryShapeTests(_Base):
    """S144-T-1166: int() read "6_4", non-ASCII digits and a value padded
    with Unicode blanks (str.strip() eats U+3000 / U+00A0) as a champion
    id, so a junk spelling was served (and cached) as a real champion's
    curve; mode took the same Unicode padding."""

    def _assert_400(self, qs, expected):
        h = self.get(qs)
        self.assertEqual(h.status, 400, qs)
        self.assertEqual(h.json(), expected, qs)
        self.compute.assert_not_called()

    def test_underscore_digits_are_not_an_integer(self):
        self._assert_400("champion=6_4", _CHAMP_400)

    def test_fullwidth_digits_are_not_an_integer(self):
        # U+FF16 U+FF14 ("64" in fullwidth digits), UTF-8 percent-encoded.
        self._assert_400("champion=%EF%BC%96%EF%BC%94", _CHAMP_400)

    def test_arabic_indic_digits_are_not_an_integer(self):
        # U+0666 U+0664 ("64" in Arabic-Indic digits).
        self._assert_400("champion=%D9%A6%D9%A4", _CHAMP_400)

    def test_ideographic_space_padding_is_not_stripped(self):
        self._assert_400("champion=64%E3%80%80", _CHAMP_400)

    def test_mode_with_unicode_padding_is_refused(self):
        h = self.get("mode=sr%C2%A0")
        self.assertEqual(h.status, 400)
        self.assertIn("mode must be one of", h.json()["error"])
        self.compute.assert_not_called()

    def test_ascii_padding_sign_and_leading_zero_still_parse(self):
        h = self.get("mode=%20sr%09&champion=%20%2B064%20")
        self.assertEqual(h.status, 200)
        self.compute.assert_called_once_with(mode="sr", champion=64)

    def test_negative_and_zero_ids_still_reach_compute(self):
        # compute owns the "no row can match" answer (zero games); the
        # route only refuses what is not an integer.
        self.get("champion=-5")
        self.get("champion=0")
        champs = [c.kwargs["champion"] for c in self.compute.call_args_list]
        self.assertEqual(champs, [-5, 0])

    def test_a_digit_run_past_the_int_limit_is_still_a_400(self):
        self._assert_400("champion=" + "9" * 5000, _CHAMP_400)

    def test_a_lone_sign_is_not_an_integer(self):
        self._assert_400("champion=-", _CHAMP_400)

    def test_an_inner_blank_is_not_an_integer(self):
        self._assert_400("champion=6%204", _CHAMP_400)


class SingleAnswerTests(_Base):
    """S144-T-1167: the 200 send sat inside the try, so a client gone
    mid-response (an OSError from the header flush) fell into the 500 arm:
    a WARNING for a non-error and a SECOND status line written onto the
    same dead connection."""

    def test_a_failed_miss_send_is_not_answered_again(self):
        h = _Harness(fail_send=ConnectionResetError(10054, "reset"))
        with self.assertNoLogs("rc.web_dashboard", level=logging.WARNING):
            ros._serve_op_score(h)
        self.assertEqual(h.sends, 1)

    def test_a_failed_hit_send_is_not_answered_again(self):
        self.get()
        h = _Harness(fail_send=BrokenPipeError(32, "pipe"))
        with self.assertNoLogs("rc.web_dashboard", level=logging.WARNING):
            ros._serve_op_score(h)
        self.assertEqual(h.sends, 1)
        self.assertEqual(self.compute.call_count, 1)

    def test_a_failed_400_send_is_not_answered_again(self):
        h = _Harness("mode=urf", fail_send=ConnectionAbortedError(10053, "x"))
        ros._serve_op_score(h)
        self.assertEqual(h.sends, 1)

    def test_a_miss_whose_send_failed_is_still_cached(self):
        # The body was built and is valid; only the socket went away.
        h = _Harness(fail_send=ConnectionResetError(10054, "reset"))
        ros._serve_op_score(h)
        second = self.get()
        self.assertTrue(second.json()["cached"])
        self.assertEqual(self.compute.call_count, 1)


class LastResortTests(_Base):
    """S144-T-1168: the last-resort arm logged only the raw exception text
    (no type name, no traceback, unscrubbed) and swallowed every failure of
    the error send with a bare except."""

    def test_the_log_line_names_the_exception_type(self):
        self.compute.side_effect = KeyError("zzkey")
        with self.assertLogs(level=logging.WARNING) as cm:
            h = self.get()
        self.assertEqual(h.status, 500)
        self.assertEqual(h.json(), _FIXED_500)
        self.assertTrue(any("KeyError" in line for line in cm.output),
                        cm.output)

    def test_the_raw_text_never_reaches_the_body(self):
        self.compute.side_effect = RuntimeError("secret rewind.db exploded")
        with self.assertLogs(level=logging.WARNING):
            h = self.get()
        self.assertEqual(h.json(), _FIXED_500)
        self.assertNotIn(b"secret", h.body)

    def test_an_exception_whose_str_raises_still_gets_the_fixed_500(self):
        class Nasty(Exception):
            def __str__(self):
                raise RuntimeError("no str")
        self.compute.side_effect = Nasty()
        with self.assertLogs(level=logging.WARNING):
            h = self.get()
        self.assertEqual(h.status, 500)
        self.assertEqual(h.json(), _FIXED_500)

    def test_a_failure_is_not_cached(self):
        self.compute.side_effect = [RuntimeError("once"),
                                    _stub(mode="aram", champion=None)]
        with self.assertLogs(level=logging.WARNING):
            self.get()
        h = self.get()
        self.assertEqual(h.status, 200)
        self.assertFalse(h.json()["cached"])
        self.assertEqual(self.compute.call_count, 2)

    def test_a_gone_client_on_the_500_is_not_answered_again(self):
        self.compute.side_effect = RuntimeError("boom")
        h = _Harness(fail_send=ConnectionResetError(10054, "reset"))
        with self.assertLogs(level=logging.WARNING):
            ros._serve_op_score(h)
        self.assertEqual(h.sends, 1)


class StrictBodyBeforeCacheTests(_Base):
    """S144-T-1169: the payload was cached BEFORE it was encoded, with the
    default allow_nan. A non-finite value went out as a bare NaN token the
    browser's JSON.parse rejects (the whole card fails), and a value json
    cannot encode was stored, so every hit for the next 5 min was a 500
    without compute ever running again."""

    def test_a_non_finite_value_is_the_fixed_500_and_not_cached(self):
        bad = _stub(mode="aram", champion=None)
        bad["minutes"][0]["win_avg"] = float("nan")
        self.compute.side_effect = [bad, _stub(mode="aram", champion=None)]
        with self.assertLogs(level=logging.WARNING):
            first = self.get()
        self.assertEqual(first.status, 500)
        self.assertEqual(first.json(), _FIXED_500)
        second = self.get()
        self.assertEqual(second.status, 200)
        self.assertFalse(second.json()["cached"])
        self.assertEqual(self.compute.call_count, 2)

    def test_an_unencodable_value_does_not_poison_the_cache(self):
        bad = _stub(mode="aram", champion=None)
        bad["minutes"] = {1, 2}
        self.compute.side_effect = [bad, _stub(mode="aram", champion=None)]
        with self.assertLogs(level=logging.WARNING):
            first = self.get()
        self.assertEqual(first.status, 500)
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
        self.assertEqual(first, _stub(mode="aram", champion=None))

    def test_the_cached_entry_is_not_the_object_compute_returned(self):
        # Adding cached / elapsed_ms must never reach the stored entry.
        returned = _stub(mode="aram", champion=None)
        self.compute.side_effect = [returned]
        self.get()
        stored = next(iter(ros._CACHE.values()))[1]
        self.assertNotIn("cached", stored)
        self.assertNotIn("elapsed_ms", stored)


if __name__ == "__main__":
    unittest.main()
