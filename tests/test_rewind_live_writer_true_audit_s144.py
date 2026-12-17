"""s144 true-audit of ``lib/rewind_live_writer.py`` (S144-T-2422..2426).

Every Riot call here is a fake and every id is synthetic. Findings pinned:

* S144-T-2422 - the legacy (unpinned) path broke the module's "never raises"
  contract: a Timer-fired legacy retry ran ``_legacy_fetch_and_insert`` with
  no guard, so any unexpected exception (a Riot helper raising, a write
  helper raising) escaped into the Timer thread. The staged path's guard
  logged the unexpected exception at DEBUG only, so a real bug was a silent
  degradation; both now log at WARNING with the traceback.
* S144-T-2423 - a Match-V5 detail body that is not a dict, or whose ``info``
  is not a dict, raised AttributeError (legacy: out of the Timer; staged: a
  generic "unexpected" error). A bool ``gameDuration`` read as 1 second. Now
  ``no_detail`` with cause ``malformed`` (terminal: the staged path no longer
  reads it as "not indexed yet").
* S144-T-2424 - the legacy path took ``ids[0]`` unvalidated, so ``[None]`` or
  ``[""]`` sent a detail request for "None" / "". Now ``no_id``.
* S144-T-2425 - ``_resolve_latest_puuid`` is documented to return None on a
  malformed state file but raised UnicodeDecodeError on non-UTF-8 bytes and
  RecursionError on a deeply nested document; a BOM-prefixed file read as
  malformed; a whitespace-only puuid was returned as a real one.
* S144-T-2426 - ``_read_game_end_pin`` accepted a pin dated in the future
  (any finite ``written_at``), which then matched every later chain until a
  new pin replaced it: a later game whose pin write failed resolved to the
  OLD target and ended ``already_present`` - the Y-01 false-success class.
  A deeply nested pin raised RecursionError out of the reader.
"""

from __future__ import annotations

import json
import logging
import sqlite3
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from lib import rewind_live_writer as rlw  # noqa: E402

_DEEP = "[" * 100000 + "]" * 100000


class _TmpPaths(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="rlw_ta_"))
        self.addCleanup(self._rm)
        for name, value in (("DB_PATH", self.tmp / "rewind_history.db"),
                            ("STATE_PATH", self.tmp / "state.json"),
                            ("PIN_PATH", self.tmp / "last_game_end.json")):
            p = mock.patch.object(rlw, name, value)
            p.start()
            self.addCleanup(p.stop)
        rlw._reset_staging_for_tests()
        self.addCleanup(rlw._reset_staging_for_tests)

    def _rm(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _seed_schema(self):
        conn = sqlite3.connect(str(rlw.DB_PATH))
        try:
            conn.execute("CREATE TABLE IF NOT EXISTS matches ("
                         "match_id TEXT PRIMARY KEY)")
            conn.commit()
        finally:
            conn.close()


# ---------------------------------------------------------------------------
# S144-T-2422 legacy path never raises; unexpected errors are logged loudly
# ---------------------------------------------------------------------------

class LegacyNeverRaisesTests(_TmpPaths):

    def test_legacy_ids_call_raising_returns_error(self):
        with mock.patch.object(rlw, "_resolve_latest_puuid", return_value="p"), \
                mock.patch("core.riot_api.is_configured", return_value=True), \
                mock.patch("core.riot_api.get_recent_matches",
                           side_effect=RuntimeError("boom")):
            result = rlw._do_live_fetch_and_insert()
        self.assertEqual(result["status"], "error")
        self.assertEqual(result["cause"], "unexpected")

    def test_legacy_retry_timer_kwargs_never_raise(self):
        """The exact kwargs a legacy rate-limit retry Timer fires with."""
        with mock.patch.object(rlw, "_resolve_latest_puuid", return_value="p"), \
                mock.patch("core.riot_api.is_configured",
                           side_effect=RuntimeError("boom")):
            result = rlw._do_live_fetch_and_insert(
                is_retry=True, retry_after_s=60.0, rate_limit_attempt=1)
        self.assertEqual(result["status"], "error")

    def test_legacy_unexpected_error_logged_at_warning(self):
        with mock.patch.object(rlw, "_resolve_latest_puuid", return_value="p"), \
                mock.patch("core.riot_api.is_configured", return_value=True), \
                mock.patch("core.riot_api.get_recent_matches",
                           side_effect=RuntimeError("boom-legacy")):
            with self.assertLogs("rc.lib.rewind_live_writer",
                                 level=logging.WARNING) as cm:
                rlw._do_live_fetch_and_insert()
        self.assertTrue(any("boom-legacy" in line for line in cm.output))

    def test_staged_unexpected_error_logged_at_warning(self):
        with mock.patch.object(rlw, "_staged_attempt",
                               side_effect=RuntimeError("boom-staged")):
            with self.assertLogs("rc.lib.rewind_live_writer",
                                 level=logging.WARNING) as cm:
                result = rlw._do_live_fetch_and_insert(
                    scheduled_at=time.time(), chain="c-1", attempt=4)
        self.assertEqual(result["status"], "error")
        self.assertTrue(any("boom-staged" in line for line in cm.output))


# ---------------------------------------------------------------------------
# S144-T-2423 malformed Match-V5 detail
# ---------------------------------------------------------------------------

class MalformedDetailTests(_TmpPaths):

    def _legacy(self, detail):
        with mock.patch.object(rlw, "_resolve_latest_puuid", return_value="p"), \
                mock.patch("core.riot_api.is_configured", return_value=True), \
                mock.patch("core.riot_api.get_recent_matches",
                           return_value=["NA1_7000000001"]), \
                mock.patch("core.riot_api.get_match", return_value=detail), \
                mock.patch("core.riot_api.get_match_timeline",
                           return_value=None) as tl:
            result = rlw._do_live_fetch_and_insert()
        return result, tl

    def test_list_detail_is_malformed_no_detail(self):
        result, tl = self._legacy([1, 2, 3])
        self.assertEqual(result["status"], "no_detail")
        self.assertEqual(result["cause"], "malformed")
        tl.assert_not_called()

    def test_non_dict_info_is_malformed_no_detail(self):
        result, tl = self._legacy({"info": ["not", "a", "dict"]})
        self.assertEqual(result["status"], "no_detail")
        self.assertEqual(result["cause"], "malformed")
        tl.assert_not_called()

    def test_bool_duration_is_not_one_second(self):
        result, _tl = self._legacy({"info": {"gameDuration": True}})
        self.assertEqual(result["status"], "short_game")
        self.assertEqual(result["duration_s"], 0)

    def test_staged_malformed_detail_is_terminal_not_retry(self):
        """A malformed body is not 'not indexed yet': no staged retry."""
        self._seed_schema()
        pin = {"target_id": "NA1_7000000002", "queue_id": 450,
               "game_mode": "ARAM", "riot_id": None}
        with mock.patch.object(rlw, "_resolve_puuid_for", return_value="p"), \
                mock.patch("core.riot_api.is_configured", return_value=True), \
                mock.patch("core.riot_api.get_recent_matches",
                           return_value=["NA1_7000000002"]), \
                mock.patch("core.riot_api.get_match", return_value=[1]), \
                mock.patch.object(rlw, "_accept_timer",
                                  return_value=True) as acc, \
                mock.patch.object(rlw, "_write_receipt"):
            result = rlw._do_live_fetch_and_insert(
                scheduled_at=time.time(), chain="c-2", attempt=0, pin=pin)
        self.assertEqual(result["status"], "no_detail")
        self.assertEqual(result["cause"], "malformed")
        acc.assert_not_called()


# ---------------------------------------------------------------------------
# S144-T-2424 legacy ids[0] validation
# ---------------------------------------------------------------------------

class LegacyIdValidationTests(_TmpPaths):

    def _run(self, ids):
        with mock.patch.object(rlw, "_resolve_latest_puuid", return_value="p"), \
                mock.patch("core.riot_api.is_configured", return_value=True), \
                mock.patch("core.riot_api.get_recent_matches",
                           return_value=ids), \
                mock.patch("core.riot_api.get_match") as gm:
            result = rlw._do_live_fetch_and_insert(is_retry=True)
        return result, gm

    def test_none_first_id_is_no_id(self):
        result, gm = self._run([None])
        self.assertEqual(result["status"], "no_id")
        gm.assert_not_called()

    def test_empty_string_first_id_is_no_id(self):
        result, gm = self._run(["  "])
        self.assertEqual(result["status"], "no_id")
        gm.assert_not_called()

    def test_non_list_ids_is_no_id(self):
        result, gm = self._run("NA1_7000000003")
        self.assertEqual(result["status"], "no_id")
        gm.assert_not_called()

    def test_valid_first_id_still_fetched(self):
        result, gm = self._run(["NA1_7000000004"])
        gm.assert_called_once()
        self.assertEqual(result["match_id"], "NA1_7000000004")


# ---------------------------------------------------------------------------
# S144-T-2425 state PUUID reader
# ---------------------------------------------------------------------------

class StatePuuidTests(_TmpPaths):

    def test_non_utf8_state_returns_none(self):
        rlw.STATE_PATH.write_bytes(b'{"puuid": "\xff\xfe"}')
        self.assertIsNone(rlw._resolve_latest_puuid())

    def test_deeply_nested_state_returns_none(self):
        rlw.STATE_PATH.write_bytes(_DEEP.encode("ascii"))
        self.assertIsNone(rlw._resolve_latest_puuid())

    def test_bom_state_is_read(self):
        rlw.STATE_PATH.write_bytes(
            b"\xef\xbb\xbf" + json.dumps({"puuid": "p-bom"}).encode("ascii"))
        self.assertEqual(rlw._resolve_latest_puuid(), "p-bom")

    def test_whitespace_puuid_returns_none(self):
        rlw.STATE_PATH.write_text(json.dumps({"puuid": "   "}),
                                  encoding="utf-8")
        self.assertIsNone(rlw._resolve_latest_puuid())

    def test_padded_puuid_is_stripped(self):
        rlw.STATE_PATH.write_text(json.dumps({"puuid": " p-pad \n"}),
                                  encoding="utf-8")
        self.assertEqual(rlw._resolve_latest_puuid(), "p-pad")

    def test_staged_non_utf8_state_falls_through_to_no_puuid(self):
        rlw.STATE_PATH.write_bytes(b'{"puuid": "\xff"}')
        riot = mock.MagicMock()
        self.assertIsNone(rlw._resolve_puuid_for({"riot_id": None}, riot))


# ---------------------------------------------------------------------------
# S144-T-2426 pin reader
# ---------------------------------------------------------------------------

class PinReaderTests(_TmpPaths):

    def _write_pin(self, written_at):
        rlw.PIN_PATH.write_text(json.dumps({
            "game_id": "7000000005", "queue_id": 450, "game_mode": "ARAM",
            "game_name": "", "tag_line": "", "written_at": written_at}),
            encoding="utf-8")

    def test_far_future_pin_is_rejected(self):
        now = time.time()
        self._write_pin(now + 86400.0)
        self.assertIsNone(rlw._read_game_end_pin(now))

    def test_huge_finite_pin_is_rejected(self):
        self._write_pin(1e300)
        self.assertIsNone(rlw._read_game_end_pin(time.time()))

    def test_fresh_pin_within_slack_still_read(self):
        now = time.time()
        self._write_pin(now + 5.0)
        pin = rlw._read_game_end_pin(now)
        self.assertIsNotNone(pin)
        self.assertTrue(pin["target_id"].endswith("_7000000005"))

    def test_deeply_nested_pin_returns_none(self):
        rlw.PIN_PATH.write_bytes(_DEEP.encode("ascii"))
        self.assertIsNone(rlw._read_game_end_pin(time.time()))


if __name__ == "__main__":
    unittest.main()
