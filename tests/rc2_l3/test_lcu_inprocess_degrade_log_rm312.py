"""RM-312 - the in-process L3 degrade to the :8889 relay must not be SILENT.

``dashboard/_lcu_inprocess.lcu_summary_inprocess`` wraps the whole
``shape_snapshot`` assembly in ``try: ... except Exception: return None``
(the final handler of ``lcu_summary_inprocess`` in
``dashboard/_lcu_inprocess.py``, which now calls ``_log_degrade``; it moved
three times since it was filed 2026-08-31, so it is named by function, not
line). Returning ``None`` IS the contract -
``dashboard/_state_builder._read_lcu_snapshot`` falls back to the
relay ``lcu_summary()`` on it - but before RM-312
that path emitted nothing, so a real shaping fault was indistinguishable from
the ordinary, expected "League is not running" case. RC would pay the relay
hop that lever L3 exists to REMOVE, forever, with nothing in ``logs/`` saying
why.

This guard pins the SIGNAL without touching the contract:

  * a raising ``shape_snapshot`` still returns ``None`` (fail-soft intact);
  * exactly one WARNING is emitted, naming the exception TYPE and the
    innermost raising frame (never the payload - an LCU snapshot carries
    PUUIDs);
  * the ordinary not-connected path (``client._port`` falsy) logs NOTHING on
    ``rc.web_dashboard``, which is the assertion that matters most: a line on
    the expected path is worse than no line at all. Scoped to that logger on
    purpose - the frozen ``LcuClient.connect`` in ``lcu/lcu_client.py`` already
    emits its own first-miss INFO on ``rc.lcu`` when the lockfile is absent, and that is
    pre-existing, deliberate and not RM-312's to change;
  * the throttle holds - ``build_state()`` runs on the SSE/TTL cadence
    (``_timed_build_state``, ``_serve_state`` and ``_serve_state_stream`` in
    ``dashboard/routes_state.py``), so a persistent fault
    must not flood the log. Cadence is ``RC_STATE_CADENCE_SEC``, default 0.5 s
    with a 0.1 floor (``_state_cadence_s`` in ``dashboard/routes_state.py``),
    i.e. about 2 Hz - NOT the 1.0 s an older TTL comment there stated, which
    was stale prose this test deliberately does not repeat. At 2 Hz an unthrottled persistent fault
    is on the order of 7000 WARNING lines an hour.
    Note the call itself is DARK today: ``_read_lcu_snapshot`` in ``dashboard/_state_builder.py`` gates it
    on ``RC_LCU_INPROCESS == "1"`` and that variable is unset, so this is the
    cadence the path assumes WHEN FLIPPED, not traffic it carries now.

ANTI-VACUITY (CLAUDE.md "Testing Discipline"): an empty or no-op run would
PASS a bare ``assertNoLogs``, so the not-connected arm carries a POSITIVE
CONTROL - the same capture context, same logger, is shown to catch a record
when the fault path IS driven. The frame-attribution arm raises from a
uniquely named module-level helper and asserts that name reaches the log
line, so a hardcoded or constant message cannot pass.

Spies here are RECORDING, never raising: an ``AssertionError`` IS an
``Exception`` and would be swallowed by the very ``except`` under test
(``reference_raise_based_spy_is_vacuous_under_fail_soft``).

API surface, named by symbol. This block was re-derived by line number three
times (after the RM-312 edit, under RM-405, and under s144 true-audit cycle 70)
and went stale each time a neighbouring slice moved a line, so S144-P-1008
replaced every position with the function name; the names are pinned against
the AST of the real sources by tests/test_lcu_inprocess_degrade_log_cites_s144p1008.py:
  * ``lcu_summary_inprocess``        dashboard/_lcu_inprocess.py (module-level def)
  * ``_log_degrade``                 dashboard/_lcu_inprocess.py (module-level def)
  * ``_get_client``                  dashboard/_lcu_inprocess.py (module-level def)
  * ``shape_snapshot`` (module ref)  dashboard/_lcu_inprocess.py (module-level import)
  * ``_read_relay_snapshot``         dashboard/_lcu_inprocess.py (module-level def)
  * ``_reset_client_for_tests``      dashboard/_lcu_inprocess.py (module-level def)
  * ``_expire_degrade_log_for_tests`` dashboard/_lcu_inprocess.py (module-level def)
  * ``client._port`` read            dashboard/_lcu_inprocess.py (``_get_client``
                                     and ``lcu_summary_inprocess``)
  * logger name "rc.web_dashboard"   dashboard/_lcu_inprocess.py (module-level ``log``),
                                     dashboard/_state_builder.py (module-level ``log``)

All authored content here is 7-bit ASCII.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest import mock

_PROJECT_ROOT = Path(__file__).parent.parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

import dashboard._lcu_inprocess as inp  # noqa: E402

_LOGGER_NAME = "rc.web_dashboard"
_THIS_FILE = Path(__file__).name


def _raise_from_named_helper(*_args, **_kwargs):
    """Raise from a uniquely named frame so the log line can be anchored."""
    raise RuntimeError("shape blew up")


class _StubClient:
    """Stand-in LcuClient exposing only what the reader touches.

    Mirrors ``_StubClient`` in tests/rc2_l3/test_lcu_inprocess_l3.py. These are ordinary
    instance methods, not class-accessed stubs, so no @staticmethod wrapping
    applies here.
    """

    def __init__(self, port):
        self._port = port
        self.connect_calls = 0

    def connect(self):
        self.connect_calls += 1
        return bool(self._port)

    def _refresh_conn_if_changed(self):
        pass

    def _request(self, method, endpoint, data=None, _retry=True):
        return None


class TestDegradeIsNotSilent(unittest.TestCase):
    """RM-312: the except-and-return-None path must leave a trace."""

    def setUp(self):
        inp._reset_client_for_tests()

    def tearDown(self):
        inp._reset_client_for_tests()

    def _drive_fault(self, side_effect):
        """Run lcu_summary_inprocess with a connected client and a raising
        shape_snapshot. The relay read is stubbed so the suite never touches
        the live :8889."""
        client = _StubClient(port=1234)
        with mock.patch.object(inp, "_get_client", return_value=client), \
                mock.patch.object(inp, "_read_relay_snapshot",
                                  return_value={}), \
                mock.patch.object(inp, "shape_snapshot",
                                  side_effect=side_effect):
            return inp.lcu_summary_inprocess()

    # --- contract preserved -------------------------------------------------

    def test_raising_shape_snapshot_still_returns_none(self):
        with self.assertLogs(_LOGGER_NAME, level="WARNING"):
            out = self._drive_fault(_raise_from_named_helper)
        self.assertIsNone(out)

    # --- the signal ---------------------------------------------------------

    def test_fault_emits_exactly_one_warning_naming_the_exception_type(self):
        with self.assertLogs(_LOGGER_NAME, level="WARNING") as cap:
            self._drive_fault(_raise_from_named_helper)
        self.assertEqual(len(cap.records), 1, cap.output)
        rec = cap.records[0]
        self.assertEqual(rec.levelname, "WARNING")
        self.assertIn("RuntimeError", rec.getMessage())

    def test_warning_names_the_innermost_raising_frame(self):
        # Anchors the message to REAL traceback data: a constant string or a
        # message built only from the except-clause frame cannot contain the
        # helper's name or this file's basename.
        with self.assertLogs(_LOGGER_NAME, level="WARNING") as cap:
            self._drive_fault(_raise_from_named_helper)
        msg = cap.records[0].getMessage()
        self.assertIn("_raise_from_named_helper", msg)
        self.assertIn(_THIS_FILE, msg)

    def test_warning_does_not_leak_the_exception_payload_text(self):
        # An LCU payload carries PUUIDs, so the line is built from the
        # exception TYPE plus frame coordinates only - never str(exc).
        def _raise_with_secret(*_a, **_k):
            raise RuntimeError("puuid=SECRET-PUUID-VALUE")

        with self.assertLogs(_LOGGER_NAME, level="WARNING") as cap:
            self._drive_fault(_raise_with_secret)
        self.assertNotIn("SECRET-PUUID-VALUE", cap.records[0].getMessage())

    # --- the assertion that matters most ------------------------------------

    def test_ordinary_not_connected_path_logs_nothing(self):
        client = _StubClient(port=None)
        spy = mock.Mock(name="shape_snapshot_must_not_run")
        with self.assertNoLogs(_LOGGER_NAME, level="DEBUG"):
            with mock.patch.object(inp, "_get_client", return_value=client), \
                    mock.patch.object(inp, "shape_snapshot", spy):
                out = inp.lcu_summary_inprocess()
        # Anchors: the code path really ran and really short-circuited.
        self.assertIsNone(out)
        self.assertFalse(spy.called, "not-connected must not reach the shape")

        # POSITIVE CONTROL - the same logger and the same capture style DO
        # catch a record when the fault path is driven, so the assertNoLogs
        # above is a real negative, not a vacuous one.
        with self.assertLogs(_LOGGER_NAME, level="WARNING") as cap:
            self._drive_fault(_raise_from_named_helper)
        self.assertEqual(len(cap.records), 1, cap.output)

    # --- the throttle (1 Hz build_state cadence) ----------------------------

    def test_identical_repeated_fault_logs_once_not_per_call(self):
        with self.assertLogs(_LOGGER_NAME, level="WARNING") as cap:
            for _ in range(5):
                self.assertIsNone(self._drive_fault(_raise_from_named_helper))
        self.assertEqual(len(cap.records), 1, cap.output)

    def test_a_different_fault_signature_logs_again(self):
        def _raise_value_error(*_a, **_k):
            raise ValueError("different fault")

        with self.assertLogs(_LOGGER_NAME, level="WARNING") as cap:
            self._drive_fault(_raise_from_named_helper)
            self._drive_fault(_raise_value_error)
        self.assertEqual(len(cap.records), 2, cap.output)
        joined = " ".join(r.getMessage() for r in cap.records)
        self.assertIn("RuntimeError", joined)
        self.assertIn("ValueError", joined)

    def test_throttle_expiry_re_logs_the_same_fault(self):
        with self.assertLogs(_LOGGER_NAME, level="WARNING") as cap:
            self._drive_fault(_raise_from_named_helper)
            inp._expire_degrade_log_for_tests()
            self._drive_fault(_raise_from_named_helper)
        self.assertEqual(len(cap.records), 2, cap.output)

    def test_reset_helper_clears_the_degrade_log_state(self):
        # _reset_client_for_tests must also forget the throttle, or an
        # earlier test in the same process would suppress a later one.
        self._drive_fault(_raise_from_named_helper)
        inp._reset_client_for_tests()
        with self.assertLogs(_LOGGER_NAME, level="WARNING") as cap:
            self._drive_fault(_raise_from_named_helper)
        self.assertEqual(len(cap.records), 1, cap.output)


if __name__ == "__main__":
    unittest.main()
