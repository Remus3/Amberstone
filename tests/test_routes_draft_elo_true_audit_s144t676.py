"""S144-T-2712..2716 - dashboard/routes_draft_elo.py true-audit (s144 cycle 676).

GET /api/draft-elo is the Active Match draft chip's source. Measured before
this slice:

  - S144-T-2712 (closes S144-T-557): ids went through bare ``int()``, so
    "+64", "6_4" and full-width digits read as champion 64, "-5" / "0" were
    accepted as champions and a 30-digit id reached the DB layer; every one
    answered 200 with a neutral rating instead of a 400.
  - S144-T-2713: ``queue=420,420`` and ``queue=420`` were two cache entries
    and the payload echoed the duplicate queue id.
  - S144-T-2714: the 5-minute cache aged entries on the WALL clock, so a
    clock stepped back served a stale answer for as long as the step.
  - S144-T-2715: ANY exception out of the compute step answered 503
    "rewind history unavailable", so a programming error read as a DB
    outage; only a database / OS error is that 503 now.
  - S144-T-2716 (route half of S144-T-1152): ``breakdown`` was trimmed
    with ``str.strip()``, so a non-ASCII padded "<U+3000>true" read as on.
"""
from __future__ import annotations

import json
import sqlite3
import unittest
from unittest.mock import patch
from urllib.parse import quote

from dashboard import routes_draft_elo

_ALLY = "22,64,55,89,12"
_ENEMY = "42,67,69,33,99"


class _Harness:
    def __init__(self, qs: str):
        self.path = f"/api/draft-elo?{qs}"
        self.sent_status = None
        self.sent_body = None

    def _send(self, status, body, content_type):
        self.sent_status = status
        self.sent_body = body

    @property
    def payload(self):
        return json.loads(self.sent_body)


def _fake_payload(ally, enemy, queues):
    return {
        "ok": True,
        "ally": {"champs": list(ally)},
        "enemy": {"champs": list(enemy)},
        "queue_ids": list(queues) if queues else [400],
        "top_contributions": [],
    }


class _FakeClock:
    """Stands in for the module's ``time``: wall and monotonic move apart."""

    def __init__(self, wall: float, mono: float):
        self.wall = wall
        self.mono = mono

    def time(self) -> float:
        return self.wall

    def monotonic(self) -> float:
        return self.mono

    def perf_counter(self) -> float:
        return self.mono


def _serve(qs: str) -> _Harness:
    h = _Harness(qs)
    routes_draft_elo._serve_draft_elo(h)
    return h


class IdTokenTests(unittest.TestCase):
    """S144-T-2712: an id is 1-6 ASCII digits; a champion id is >= 1."""

    def setUp(self):
        routes_draft_elo._reset_caches()

    def _assert_refused(self, qs: str, side: str, token: str) -> None:
        with patch.object(routes_draft_elo, "_compute",
                          side_effect=_fake_payload) as comp:
            h = _serve(qs)
        self.assertEqual(h.sent_status, 400, msg=qs)
        self.assertFalse(comp.called, msg=qs)
        err = h.payload["error"]
        self.assertTrue(err.startswith(f"{side}: "), msg=err)
        self.assertNotIn(token, err)

    def test_bad_champion_tokens_are_400(self):
        for token in ("+64", "6_4", "\uff16\uff14", "-5", "0", "00",
                      "1234567", "9" * 30, "6.4", "0x40"):
            qs = (f"ally=22,{quote(token)},55,89,12&enemy={_ENEMY}")
            self._assert_refused(qs, "ally", token)
            qs = (f"ally={_ALLY}&enemy=42,67,{quote(token)},33,99")
            self._assert_refused(qs, "enemy", token)

    def test_bad_queue_tokens_are_400(self):
        for token in ("+420", "4_20", "-420", "\uff14\uff12\uff10",
                      "1234567", "4.2"):
            qs = f"ally={_ALLY}&enemy={_ENEMY}&queue={quote(token)}"
            self._assert_refused(qs, "queue", token)

    def test_plain_ids_still_accepted(self):
        with patch.object(routes_draft_elo, "_compute",
                          side_effect=_fake_payload) as comp:
            h = _serve(f"ally= 22 ,64,55,89,999999&enemy={_ENEMY}&queue=0,420")
        self.assertEqual(h.sent_status, 200)
        ally, enemy, queues = comp.call_args.args
        self.assertEqual(ally, [22, 64, 55, 89, 999999])
        self.assertEqual(enemy, [42, 67, 69, 33, 99])
        self.assertEqual(queues, (0, 420))

    def test_repeated_champion_still_accepted(self):
        # One for All repeats a champion within and across teams; the DB
        # layer answers those queries, so the route does not refuse them.
        with patch.object(routes_draft_elo, "_compute",
                          side_effect=_fake_payload):
            h = _serve("ally=22,22,22,22,22&enemy=22,22,22,22,22&queue=1020")
        self.assertEqual(h.sent_status, 200)


class QueueDuplicateTests(unittest.TestCase):
    """S144-T-2713: duplicate queue ids collapse to one cache entry."""

    def setUp(self):
        routes_draft_elo._reset_caches()

    def test_duplicate_queue_ids_collapse(self):
        with patch.object(routes_draft_elo, "_compute",
                          side_effect=_fake_payload) as comp:
            h1 = _serve(f"ally={_ALLY}&enemy={_ENEMY}&queue=420,420,440")
            h2 = _serve(f"ally={_ALLY}&enemy={_ENEMY}&queue=420,440")
        self.assertEqual(h1.sent_status, 200)
        self.assertEqual(comp.call_count, 1)
        self.assertEqual(comp.call_args.args[2], (420, 440))
        self.assertTrue(h2.payload["cached"])

    def test_too_many_distinct_queue_ids_still_400(self):
        qs = ",".join(str(400 + i) for i in range(17))
        with patch.object(routes_draft_elo, "_compute",
                          side_effect=_fake_payload):
            h = _serve(f"ally={_ALLY}&enemy={_ENEMY}&queue={qs}")
        self.assertEqual(h.sent_status, 400)


class CacheClockTests(unittest.TestCase):
    """S144-T-2714: the cache ages entries on the monotonic clock."""

    def setUp(self):
        routes_draft_elo._reset_caches()

    def tearDown(self):
        routes_draft_elo._reset_caches()

    def test_wall_clock_step_back_does_not_keep_entry_fresh(self):
        clock = _FakeClock(wall=10_000.0, mono=50.0)
        with patch.object(routes_draft_elo, "time", clock), \
             patch.object(routes_draft_elo, "_compute",
                          side_effect=_fake_payload) as comp:
            _serve(f"ally={_ALLY}&enemy={_ENEMY}")
            clock.wall = 6_000.0          # wall clock stepped back 4000 s
            clock.mono = 50.0 + 400.0     # 400 s really passed (> 300 TTL)
            h2 = _serve(f"ally={_ALLY}&enemy={_ENEMY}")
        self.assertEqual(comp.call_count, 2)
        self.assertFalse(h2.payload["cached"])

    def test_wall_clock_step_forward_keeps_fresh_entry(self):
        clock = _FakeClock(wall=10_000.0, mono=50.0)
        with patch.object(routes_draft_elo, "time", clock), \
             patch.object(routes_draft_elo, "_compute",
                          side_effect=_fake_payload) as comp:
            _serve(f"ally={_ALLY}&enemy={_ENEMY}")
            clock.wall = 20_000.0         # wall clock jumped forward
            clock.mono = 60.0             # 10 s really passed
            h2 = _serve(f"ally={_ALLY}&enemy={_ENEMY}")
        self.assertEqual(comp.call_count, 1)
        self.assertTrue(h2.payload["cached"])


class _FakeConn:
    def __init__(self):
        self.closed = False

    def close(self):
        self.closed = True


class ComputeFailureTests(unittest.TestCase):
    """S144-T-2715: only a DB / OS error is the 503; a bug is a 500."""

    def setUp(self):
        routes_draft_elo._reset_caches()

    def test_db_error_is_503(self):
        conn = _FakeConn()
        with patch.object(routes_draft_elo.draft_elo_db, "open_ro",
                          return_value=conn), \
             patch.object(routes_draft_elo.draft_elo_db, "solo_winrate",
                          side_effect=sqlite3.OperationalError("locked")):
            h = _serve(f"ally={_ALLY}&enemy={_ENEMY}")
        self.assertEqual(h.sent_status, 503)
        self.assertEqual(h.payload["error"], "rewind history unavailable")
        self.assertTrue(conn.closed)

    def test_open_failure_is_503(self):
        for exc in (sqlite3.OperationalError("unable to open"),
                    OSError("disk gone")):
            routes_draft_elo._reset_caches()
            with patch.object(routes_draft_elo.draft_elo_db, "open_ro",
                              side_effect=exc):
                h = _serve(f"ally={_ALLY}&enemy={_ENEMY}")
            self.assertEqual(h.sent_status, 503, msg=repr(exc))

    def test_programming_error_is_500_not_503(self):
        conn = _FakeConn()
        with patch.object(routes_draft_elo.draft_elo_db, "open_ro",
                          return_value=conn), \
             patch.object(routes_draft_elo.draft_elo_db, "solo_winrate",
                          side_effect=TypeError("secret detail")):
            with self.assertLogs("rc.web_dashboard", level="WARNING") as logs:
                h = _serve(f"ally={_ALLY}&enemy={_ENEMY}")
        self.assertEqual(h.sent_status, 500)
        self.assertNotIn("secret detail", h.sent_body.decode("utf-8"))
        self.assertIn("secret detail", "\n".join(logs.output))
        self.assertTrue(conn.closed)
        # A failed compute is never cached.
        self.assertEqual(routes_draft_elo._CACHE, {})


class BreakdownFlagTests(unittest.TestCase):
    """S144-T-2716: ``breakdown`` trims ASCII whitespace only."""

    def setUp(self):
        routes_draft_elo._reset_caches()

    def _has_breakdown(self, raw: str) -> bool:
        routes_draft_elo._reset_caches()
        with patch.object(routes_draft_elo, "_compute",
                          side_effect=_fake_payload):
            h = _serve(f"ally={_ALLY}&enemy={_ENEMY}&breakdown={quote(raw)}")
        self.assertEqual(h.sent_status, 200)
        return "top_contributions" in h.payload

    def test_non_ascii_padding_reads_off(self):
        for raw in ("\u3000true", "\u00a01", "true\u2028", "\u3000on\u3000"):
            self.assertFalse(self._has_breakdown(raw), msg=repr(raw))

    def test_ascii_padding_still_reads_on(self):
        for raw in (" 1 ", "\ttrue", "YES\n", "On"):
            self.assertTrue(self._has_breakdown(raw), msg=repr(raw))

    def test_off_values(self):
        for raw in ("", "0", "false", "no", "off", "2", "\uff11"):
            self.assertFalse(self._has_breakdown(raw), msg=repr(raw))


if __name__ == "__main__":
    unittest.main()
