"""S144-R-32 (a1): one team-context fan-out per roster, even under a
start race.

`dashboard/routes_team_context.py` `_default_dispatch_fanout` publishes
the new worker as `_WORKER` under `_LOCK` and skips a second dispatch
only while `_WORKER.is_alive()`. A thread that is created but not yet
started is NOT alive, so with `t.start()` outside the lock a second POST
landing between the publish and the start saw a dead `_WORKER` and
spawned a second fan-out (twice the Riot API calls for one roster).

The test holds the FIRST fan-out thread's `start()` on an Event, runs a
second dispatch from another thread meanwhile, then lets the start go.
Exactly one `_fanout_worker` call may follow. The worker is stubbed so
no network work runs; the stub stays alive until the test releases it,
so the second dispatch sees a live, unsettled worker once it gets the
lock.
"""
from __future__ import annotations

import sys
import threading
import unittest
from pathlib import Path
from unittest import mock

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from core import riot_api as RA  # noqa: E402
from dashboard import routes_team_context as RTC  # noqa: E402
from tests._timing_budget import fleet_test_guard  # noqa: E402

_FANOUT_NAME = "rc-team-context-fanout"
_WAIT_S = 5.0


class FanoutStartRaceTest(unittest.TestCase):
    def setUp(self):
        RTC._clear()
        self.addCleanup(RTC._clear)

    def _run_race(self):
        """Return how many times the stubbed worker ran."""
        calls = []
        calls_lock = threading.Lock()
        worker_release = threading.Event()
        in_first_start = threading.Event()
        start_gate = threading.Event()
        gated = []
        real_start = threading.Thread.start
        fanout_threads = []

        def fake_worker(allies, enemies, queue_id):
            with calls_lock:
                calls.append((tuple(allies), tuple(enemies), queue_id))
            worker_release.wait(_WAIT_S)

        def gated_start(thread_self):
            if thread_self.name == _FANOUT_NAME:
                fanout_threads.append(thread_self)
                if not gated:
                    gated.append(thread_self)
                    in_first_start.set()
                    start_gate.wait(_WAIT_S)
            return real_start(thread_self)

        second_done = threading.Event()

        def second_dispatch():
            try:
                RTC._default_dispatch_fanout(["b"], ["y"], 420)
            finally:
                second_done.set()

        with mock.patch.object(RA, "is_configured", return_value=True), \
                mock.patch.object(RTC, "_fanout_worker", fake_worker), \
                mock.patch.object(threading.Thread, "start", gated_start):
            first = threading.Thread(
                target=RTC._default_dispatch_fanout,
                args=(["a"], ["x"], 420),
                name="s144r32a1-first",
                daemon=True,
            )
            first.start()
            self.assertTrue(in_first_start.wait(fleet_test_guard.budget(_WAIT_S)),
                            "first dispatch never reached start()")
            second = threading.Thread(
                target=second_dispatch, name="s144r32a1-second", daemon=True,
            )
            second.start()
            # Either the second dispatch finishes on its own (the race is
            # open) or it is held on _LOCK by the first start (fixed); give
            # it a bounded window, then let the first start go.
            second_done.wait(0.5)
            start_gate.set()
            first.join(fleet_test_guard.budget(_WAIT_S))
            second.join(fleet_test_guard.budget(_WAIT_S))
            self.assertFalse(first.is_alive())
            self.assertFalse(second.is_alive())
            worker_release.set()
            for t in fanout_threads:
                t.join(fleet_test_guard.budget(_WAIT_S))
                self.assertFalse(t.is_alive())
        return calls, fanout_threads

    def test_second_dispatch_during_start_does_not_spawn_twice(self):
        calls, threads = self._run_race()
        self.assertEqual(len(threads), 1,
                         f"two fan-out threads started: {threads!r}")
        self.assertEqual(len(calls), 1, f"fan-out ran {len(calls)} times")
        self.assertEqual(calls[0], (("a",), ("x",), 420))

    def test_dispatch_after_worker_exits_spawns_again(self):
        """Positive control: a finished worker does not block the next
        roster's fan-out."""
        calls = []
        with mock.patch.object(RA, "is_configured", return_value=True), \
                mock.patch.object(RTC, "_fanout_worker",
                                  lambda a, e, q: calls.append(q)):
            RTC._default_dispatch_fanout(["a"], ["x"], 420)
            RTC._WORKER.join(_WAIT_S)
            RTC._default_dispatch_fanout(["b"], ["y"], 440)
            RTC._WORKER.join(_WAIT_S)
        self.assertEqual(calls, [420, 440])

    def test_unconfigured_api_spawns_nothing(self):
        """Positive control: the configured gate still short-circuits."""
        with mock.patch.object(RA, "is_configured", return_value=False), \
                mock.patch.object(RTC, "_fanout_worker",
                                  side_effect=AssertionError("ran")):
            RTC._default_dispatch_fanout(["a"], ["x"], 420)
        self.assertIsNone(RTC._WORKER)


if __name__ == "__main__":
    unittest.main()
