"""1-PC self-heal for the vision-frame relay (vision_server/_frame.py).

Mirrors tests/test_liveclient_self_heal_1pc.py. On 1-PC (ADR-011) the
continuous screen-agent loop is retired in favor of the in-process self-grab
relay, so the global /latest-frame slot is fed on demand. get_latest_frame()
grabs ONE frame in-process (a single GDI BitBlt via PIL.ImageGrab) when the
cache is stale + League is local. This makes the RC-LiveClientRelay/screen-agent
an optimization rather than a hard dependency.

Contract:
  - a FRESH relayed upload short-circuits the self-grab (zero capture).
  - a STALE/missing cache + League local -> self-grab populates + serves.
  - a self-grab failure (PIL absent / headless / grab error) -> existing cache,
    no crash.
  - self-grabs are throttled so a no-game steady state never hammers GDI.
  - a ?source= (secondary UI-debug) request is NEVER self-grabbed.
  - a remote GAME_HOST (legacy 2-PC override) never self-grabs (the screen of
    a remote box is not capturable here; the relay agent stays primary).
"""
from __future__ import annotations

import base64
import time
import unittest

from vision_server import _frame

# A real 1x1 JPEG (Pillow-encoded) so the upload's magic-byte AND header
# checks accept the payload. The hand-made literal this replaced carried the
# JPEG magic bytes but no header Pillow could identify; it was accepted only
# through the fail-open S144-T-2585 removed.
_TINY_JPEG_B64 = (
    "/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDABALDA4MChAODQ4SERATGCgaGBYWGDEjJR0oOjM9"
    "PDkzODdASFxOQERXRTc4UG1RV19iZ2hnPk1xeXBkeFxlZ2P/2wBDARESEhgVGC8aGi9jQjhC"
    "Y2NjY2NjY2NjY2NjY2NjY2NjY2NjY2NjY2NjY2NjY2NjY2NjY2NjY2NjY2NjY2NjY2P/wAAR"
    "CAABAAEDASIAAhEBAxEB/8QAHwAAAQUBAQEBAQEAAAAAAAAAAAECAwQFBgcICQoL/8QAtRAA"
    "AgEDAwIEAwUFBAQAAAF9AQIDAAQRBRIhMUEGE1FhByJxFDKBkaEII0KxwRVS0fAkM2JyggkK"
    "FhcYGRolJicoKSo0NTY3ODk6Q0RFRkdISUpTVFVWV1hZWmNkZWZnaGlqc3R1dnd4eXqDhIWG"
    "h4iJipKTlJWWl5iZmqKjpKWmp6ipqrKztLW2t7i5usLDxMXGx8jJytLT1NXW19jZ2uHi4+Tl"
    "5ufo6erx8vP09fb3+Pn6/8QAHwEAAwEBAQEBAQEBAQAAAAAAAAECAwQFBgcICQoL/8QAtREA"
    "AgECBAQDBAcFBAQAAQJ3AAECAxEEBSExBhJBUQdhcRMiMoEIFEKRobHBCSMzUvAVYnLRChYk"
    "NOEl8RcYGRomJygpKjU2Nzg5OkNERUZHSElKU1RVVldYWVpjZGVmZ2hpanN0dXZ3eHl6goOE"
    "hYaHiImKkpOUlZaXmJmaoqOkpaanqKmqsrO0tba3uLm6wsPExcbHyMnK0tPU1dbX2Nna4uPk"
    "5ebn6Onq8vP09fb3+Pn6/9oADAMBAAIRAxEAPwDz+iiigD//2Q=="
)


class VisionFrameSelfHealTests(unittest.TestCase):
    def setUp(self):
        _frame._reset_self_read_state()
        self._orig_fetch = _frame._fetch_frame_direct
        self._orig_host = _frame.GAME_HOST
        # Y-03: hermetic - these tests are about the cache, not the locked
        # gate, so a locked box running the suite must not flip them.
        self._orig_locked = _frame._input_desktop_locked
        _frame._input_desktop_locked = lambda: False
        self.calls = []

    def tearDown(self):
        _frame._input_desktop_locked = self._orig_locked
        _frame._fetch_frame_direct = self._orig_fetch
        _frame.GAME_HOST = self._orig_host
        _frame._reset_self_read_state()

    def _stub_fetch(self, ret):
        def _f():
            self.calls.append(time.time())
            return ret
        _frame._fetch_frame_direct = _f

    def _grab_payload(self):
        return {
            "b64": _TINY_JPEG_B64,
            "size": len(_TINY_JPEG_B64),
            "width": 1, "height": 1, "format": "jpeg",
            "source": "self_grab",
        }

    def test_fresh_upload_short_circuits_self_grab(self):
        self._stub_fetch(self._grab_payload())
        _frame.handle_upload_frame(
            (f'{{"image_b64": "{_TINY_JPEG_B64}", "source": "league"}}').encode()
        )
        out = _frame.get_latest_frame()
        self.assertEqual(out.get("source"), "league")
        self.assertEqual(self.calls, [])  # fresh upload -> no in-process grab

    def test_stale_cache_self_grabs(self):
        self._stub_fetch(self._grab_payload())
        out = _frame.get_latest_frame()  # cache empty -> self-grab
        self.assertEqual(out.get("source"), "self_grab")
        self.assertEqual(out.get("b64"), _TINY_JPEG_B64)
        self.assertEqual(out.get("format"), "jpeg")
        self.assertEqual(len(self.calls), 1)

    def test_self_grab_failure_returns_empty(self):
        self._stub_fetch(None)  # PIL absent / headless / grab error
        out = _frame.get_latest_frame()
        self.assertIsNone(out.get("b64"))
        self.assertEqual(len(self.calls), 1)

    def test_self_grab_failure_empty_dict_returns_empty(self):
        # A grab that returns a dict with no b64 must NOT populate the cache.
        self._stub_fetch({"width": 0, "height": 0})
        out = _frame.get_latest_frame()
        self.assertIsNone(out.get("b64"))
        self.assertEqual(len(self.calls), 1)

    def test_self_grab_throttled(self):
        self._stub_fetch(None)
        _frame.get_latest_frame()
        _frame.get_latest_frame()  # within throttle window
        self.assertEqual(len(self.calls), 1)

    def test_source_request_never_self_grabs(self):
        # The secondary UI-debug channel must reflect exactly what it pushed;
        # a self-grab here would clobber its meaning. Empty -> empty dict.
        self._stub_fetch(self._grab_payload())
        out = _frame.get_latest_frame(source="ui_debug")
        self.assertIsNone(out.get("b64"))
        self.assertEqual(self.calls, [])

    def test_remote_host_no_self_grab(self):
        _frame.GAME_HOST = "10.1.2.3"
        self._stub_fetch(self._grab_payload())
        out = _frame.get_latest_frame()
        self.assertIsNone(out.get("b64"))
        self.assertEqual(self.calls, [])  # remote -> agent stays primary

    def test_self_grabbed_b64_is_valid_base64(self):
        self._stub_fetch(self._grab_payload())
        out = _frame.get_latest_frame()
        raw = base64.b64decode(out["b64"], validate=True)
        self.assertEqual(raw[:3], b"\xff\xd8\xff")  # JPEG magic bytes

    def test_no_banned_codepoints(self):
        # Hard-rule ban: em/en-dashes + smart quotes. Pre-existing U+2500
        # box-drawing dividers are operator-gated retro-sweep, not this slice.
        text = (
            __import__("pathlib").Path(_frame.__file__).read_text(encoding="utf-8")
        )
        banned = {
            0x2014: "em-dash", 0x2013: "en-dash",
            0x2018: "lsquo", 0x2019: "rsquo",
            0x201C: "ldquo", 0x201D: "rdquo",
        }
        hits = [name for cp, name in banned.items() if chr(cp) in text]
        self.assertFalse(hits, f"_frame.py has banned codepoints: {hits}")


if __name__ == "__main__":
    unittest.main()
