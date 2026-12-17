"""Lane 8 true-audit (s144 cycle 540): core/metrics_cache.py re-audit.

core/metrics_cache.py runs in the RC process (main.py starts it) and
tail-reads ops/runtime/incident_log.jsonl plus the supervisor's status,
monitor and health files every 5 s. Each test below is red on the
pre-audit module (S144-T-2122..2126):

- S144-T-2122: a crash can leave a run of NUL bytes before an entry on its
  line (measured in the live log, S144-T-2116). str.strip() does not strip
  NUL, so json.loads failed and the reader dropped that real incident.
- S144-T-2123: the tail read swallowed EVERY error (`except Exception:
  return []`), so a PermissionError on the log produced an empty incident
  list with refresh_error None - the module's own rule says a tolerated
  fault is still named on refresh_error. A file that vanishes between the
  exists() check and the read stays a quiet empty list.
- S144-T-2124: the read ran to EOF (`fh.read()`), not to the size the stat
  measured, so bytes appended between the two were read too: the
  documented ~8 KB per-cycle bound held only while nobody wrote.
- S144-T-2125: incident fields were passed through untyped. A null ts or
  severity reached callers as None (get_summary documents five string
  fields), a null detail rendered as the text "None", and a nested object
  in trigger was shared by reference with every snapshot.
- S144-T-2126: status.json / monitor_state.json booleans went through
  bool(), so the string "false" read as True - and process_running=True
  is the gate that lets current_mode through for a dead process. String
  fields went through str(), so a dict became "{'a': 1}". A wrong-typed
  field now reads None and is named on refresh_error.
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any, Dict
from unittest import mock

_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_ROOT))

import core.feature_policy as fp  # noqa: E402
import core.metrics_cache as mcmod  # noqa: E402
from core.metrics_cache import INCIDENT_TAIL_BYTES, MetricsCache  # noqa: E402

GOOD_INCIDENT: Dict[str, Any] = {
    "ts": "2026-12-03T10:00:00+00:00",
    "severity": "warn",
    "subsystem": "supervisor",
    "trigger": "probe",
    "detail": "d",
}


class _Base(unittest.TestCase):

    def setUp(self) -> None:
        self._td_obj = tempfile.TemporaryDirectory()
        self._td = Path(self._td_obj.name)
        self._log = self._td / "incident_log.jsonl"

    def tearDown(self) -> None:
        fp._reload()
        self._td_obj.cleanup()

    def _write_json(self, name: str, payload: Any) -> None:
        (self._td / name).write_text(json.dumps(payload), encoding="utf-8")

    def _refresh(self):
        mc = MetricsCache(self._td, refresh_interval_s=9999)
        mc._refresh()
        return mc.get_summary()

    @staticmethod
    def _line(**over: Any) -> bytes:
        return (json.dumps(dict(GOOD_INCIDENT, **over)) + "\n").encode("ascii")


class TestNulPaddedLine(_Base):
    """S144-T-2122."""

    def test_nul_run_before_an_entry_does_not_drop_it(self) -> None:
        self._log.write_bytes(b"\x00" * 600 + self._line(detail="AFTER_NUL"))
        got = self._refresh().last_5_incidents
        self.assertEqual([e["detail"] for e in got], ["AFTER_NUL"])

    def test_nul_on_both_edges_and_between_entries(self) -> None:
        payload = (
            self._line(detail="A")
            + b"\x00" * 32 + self._line(detail="B").rstrip(b"\n")
            + b"\x00" * 8 + b"\n"
            + self._line(detail="C")
        )
        self._log.write_bytes(payload)
        got = [e["detail"] for e in self._refresh().last_5_incidents]
        self.assertEqual(got, ["A", "B", "C"])

    def test_nul_run_spanning_the_tail_window(self) -> None:
        # The live shape, with a NUL run longer than the window, so the
        # window starts INSIDE the run. The byte before the window is then
        # NUL padding, not part of a record, so the entry after the run is
        # complete and must survive instead of being dropped as "partial".
        head = self._line(detail="OLD") * 3
        payload = head + b"\x00" * (INCIDENT_TAIL_BYTES * 2) + self._line(detail="NEW")
        self._log.write_bytes(payload)
        got = [e["detail"] for e in self._refresh().last_5_incidents]
        self.assertEqual(got, ["NEW"])
        self._log.write_bytes(payload + self._line(detail="NEXT"))
        got = [e["detail"] for e in self._refresh().last_5_incidents]
        self.assertEqual(got, ["NEW", "NEXT"])

    def test_window_starting_mid_record_still_drops_the_fragment(self) -> None:
        # Control for the NUL rule: a byte before the window that is record
        # text (not NUL, not LF) still marks the first line partial.
        big = self._line(detail="x" * 300)
        payload = big * 60 + self._line(detail="LAST")
        self.assertNotIn(
            payload[len(payload) - INCIDENT_TAIL_BYTES - 1:][:1], (b"\n", b"\x00"),
        )
        self._log.write_bytes(payload)
        s = self._refresh()
        for e in s.last_5_incidents:
            self.assertTrue(e["ts"], "a fragment was read as an entry")
        self.assertEqual(s.last_5_incidents[-1]["detail"], "LAST")

    def test_nul_only_line_is_skipped_quietly(self) -> None:
        self._log.write_bytes(self._line(detail="KEEP") + b"\x00" * 50)
        s = self._refresh()
        self.assertEqual([e["detail"] for e in s.last_5_incidents], ["KEEP"])
        self.assertIsNone(s.refresh_error)


class TestTailErrorsAreNamed(_Base):
    """S144-T-2123."""

    def test_permission_error_is_named_on_refresh_error(self) -> None:
        self._log.write_bytes(self._line())
        real_open = Path.open
        log = self._log

        def _deny(self_path: Path, *a: Any, **k: Any):
            if self_path == log:
                raise PermissionError(13, "denied by test")
            return real_open(self_path, *a, **k)

        Path.open = _deny  # type: ignore[method-assign]
        try:
            s = self._refresh()
        finally:
            Path.open = real_open  # type: ignore[method-assign]
        self.assertEqual(s.last_5_incidents, [])
        self.assertIsNotNone(s.refresh_error)
        self.assertIn("incident_log.jsonl", s.refresh_error)
        self.assertIn("PermissionError", s.refresh_error)

    def test_file_vanishing_mid_read_is_a_quiet_empty_list(self) -> None:
        self._log.write_bytes(self._line())
        real_stat = Path.stat
        log = self._log

        def _gone(self_path: Path, *a: Any, **k: Any):
            if self_path == log:
                raise FileNotFoundError(2, "gone")
            return real_stat(self_path, *a, **k)

        mc = MetricsCache(self._td, refresh_interval_s=9999)
        Path.stat = _gone  # type: ignore[method-assign]
        try:
            # exists() goes through stat() too on some versions, so call
            # the reader directly with exists() forced true.
            real_exists = Path.exists
            Path.exists = lambda self_path, *a, **k: (  # type: ignore[method-assign]
                True if self_path == log else real_exists(self_path, *a, **k)
            )
            try:
                got = mc._read_incident_tail()
            finally:
                Path.exists = real_exists  # type: ignore[method-assign]
        finally:
            Path.stat = real_stat  # type: ignore[method-assign]
        self.assertEqual(got, [])

    def test_recursion_error_line_is_skipped_not_fatal(self) -> None:
        # json.loads raises RecursionError (not ValueError) on nesting deeper
        # than the interpreter allows. On 3.14 that depth does not fit in the
        # 8 KB window (measured: 4096 balanced pairs parse), but on 3.9 - the
        # module's floor - the C scanner honours the ~1000 recursion limit.
        # So the per-line catch is pinned with a stand-in that raises it.
        self._log.write_bytes(b"[[[DEEP]]]\n" + self._line(detail="KEEP"))
        real_loads = mcmod.json.loads

        def _loads(text: str, *a: Any, **k: Any) -> Any:
            if "DEEP" in text:
                raise RecursionError("maximum recursion depth exceeded")
            return real_loads(text, *a, **k)

        with mock.patch.object(mcmod.json, "loads", _loads):
            s = self._refresh()
        self.assertEqual([e["detail"] for e in s.last_5_incidents], ["KEEP"])
        self.assertIsNone(s.refresh_error)


class TestBoundedRead(_Base):
    """S144-T-2124."""

    def test_bytes_appended_after_stat_are_not_read(self) -> None:
        self._log.write_bytes(b"".join(self._line(ts=f"old{i}") for i in range(3)))
        real_open = Path.open
        log = self._log
        extra = b"".join(self._line(ts=f"new{i}") for i in range(400))

        def _open_then_grow(self_path: Path, *a: Any, **k: Any):
            fh = real_open(self_path, *a, **k)
            if self_path == log:
                with real_open(self_path, "ab") as w:
                    w.write(extra)
            return fh

        mc = MetricsCache(self._td, refresh_interval_s=9999)
        Path.open = _open_then_grow  # type: ignore[method-assign]
        try:
            got = [e["ts"] for e in mc._read_incident_tail()]
        finally:
            Path.open = real_open  # type: ignore[method-assign]
        self.assertGreater(self._log.stat().st_size, INCIDENT_TAIL_BYTES * 4)
        self.assertEqual(got, ["old0", "old1", "old2"])


class TestIncidentFieldsAreStrings(_Base):
    """S144-T-2125."""

    def test_null_and_non_string_fields_become_strings(self) -> None:
        self._log.write_bytes(self._line(
            ts=None, severity=3, subsystem=True, trigger={"k": [1]}, detail=None,
        ))
        e = self._refresh().last_5_incidents[0]
        for key in ("ts", "severity", "subsystem", "trigger", "detail"):
            self.assertIsInstance(e[key], str, key)
        self.assertEqual(e["ts"], "")
        self.assertEqual(e["detail"], "", "null detail rendered as 'None'")
        self.assertEqual(e["severity"], "3")

    def test_missing_fields_become_empty_strings(self) -> None:
        self._log.write_bytes(b'{"ts": "t"}\n')
        e = self._refresh().last_5_incidents[0]
        self.assertEqual(e, {
            "ts": "t", "severity": "", "subsystem": "", "trigger": "", "detail": "",
        })

    def test_nested_trigger_is_not_shared_with_snapshots(self) -> None:
        self._log.write_bytes(self._line(trigger={"k": [1]}))
        mc = MetricsCache(self._td, refresh_interval_s=9999)
        mc._refresh()
        snap = mc.get_summary()
        self.assertIsInstance(snap.last_5_incidents[0]["trigger"], str)
        self.assertIsInstance(snap.to_dict()["last_5_incidents"][0]["trigger"], str)
        with mc._lock:
            self.assertIsInstance(mc._summary.last_5_incidents[0]["trigger"], str)

    def test_long_string_fields_are_capped(self) -> None:
        self._log.write_bytes(self._line(
            ts="t" * 500, severity="s" * 500, subsystem="u" * 500,
            trigger="g" * 500, detail="d" * 500,
        ))
        e = self._refresh().last_5_incidents[0]
        for key in ("ts", "severity", "subsystem", "trigger", "detail"):
            self.assertLessEqual(len(e[key]), mcmod.INCIDENT_FIELD_CAP, key)

    def test_non_object_lines_are_still_skipped(self) -> None:
        self._log.write_bytes(b'[1, 2]\n"x"\n5\nnull\n' + self._line(detail="KEEP"))
        s = self._refresh()
        self.assertEqual([e["detail"] for e in s.last_5_incidents], ["KEEP"])


class TestWrongTypedSupervisorFields(_Base):
    """S144-T-2126."""

    def test_string_false_process_running_is_not_true(self) -> None:
        self._write_json("status.json", {"process_running": "false"})
        self._write_json("health.json", {"mode": "aram"})
        s = self._refresh()
        self.assertIsNone(s.process_running)
        self.assertIsNone(s.current_mode, "a dead process surfaced a stale mode")
        self.assertIn("status.json:process_running", s.refresh_error or "")

    def test_string_awaiting_first_heartbeat_is_none_and_named(self) -> None:
        self._write_json("status.json", {
            "process_running": True, "awaiting_first_heartbeat": "no",
        })
        s = self._refresh()
        self.assertTrue(s.process_running)
        self.assertIsNone(s.awaiting_first_heartbeat)
        self.assertIn("status.json:awaiting_first_heartbeat", s.refresh_error or "")

    def test_string_tripped_is_none_and_named(self) -> None:
        self._write_json("monitor_state.json", {
            "consecutive_fails": 1, "circuit_breaker": {"tripped": "false"},
        })
        s = self._refresh()
        self.assertEqual(s.consecutive_fails, 1)
        self.assertIsNone(s.circuit_breaker_tripped)
        self.assertIn("monitor_state.json:circuit_breaker.tripped", s.refresh_error or "")

    def test_real_booleans_still_read(self) -> None:
        self._write_json("status.json", {
            "process_running": True, "awaiting_first_heartbeat": False,
            "supervisor_state": "healthy_ready",
        })
        self._write_json("monitor_state.json", {"circuit_breaker": {"tripped": True}})
        self._write_json("health.json", {"mode": "aram"})
        s = self._refresh()
        self.assertIs(s.process_running, True)
        self.assertIs(s.awaiting_first_heartbeat, False)
        self.assertIs(s.circuit_breaker_tripped, True)
        self.assertEqual(s.current_mode, "aram")
        self.assertEqual(s.supervisor_state, "healthy_ready")
        self.assertIsNone(s.refresh_error)

    def test_non_string_supervisor_state_is_none_and_named(self) -> None:
        self._write_json("status.json", {"supervisor_state": {"a": 1}})
        s = self._refresh()
        self.assertIsNone(s.supervisor_state)
        self.assertIn("status.json:supervisor_state", s.refresh_error or "")

    def test_non_string_mode_is_none_and_named(self) -> None:
        self._write_json("status.json", {"process_running": True})
        self._write_json("health.json", {"mode": ["aram"]})
        s = self._refresh()
        self.assertIsNone(s.current_mode)
        self.assertIn("health.json:mode", s.refresh_error or "")


if __name__ == "__main__":
    unittest.main()
