# arch: s144 second true-audit regressions for the recording route (ADS, open-time identity, owner gate, sidecar depth / size) | section=tests | frozen=no
"""Second s144 true-audit pass of dashboard/routes_recordings.py.

First pass: tests/test_routes_recordings_hardening_s144.py (F1-F5). One
regression per finding here, each mutation-tested against the line it guards:

  G1  a sidecar path naming an NTFS alternate data stream of a NON-video
      host file ("notes.txt:x.mp4") passed every check - the extension test
      reads the stream name, realpath and stat both accept it - so the route
      served bytes hanging off a file the allow-list never named.
  G2  the path was checked and then re-opened BY NAME, so a file swapped in
      between (os.replace onto the checked name) was streamed. The opened
      handle is now held to the identity the check saw (samestat) and must
      still be a regular file.
  G3  a recording that vanished (retention, a manual delete) or was locked
      (OBS still writing, a sharing violation) between the check and the
      open answered a generic 500 and logged a traceback; it is now 404
      no_video / 503 video_unavailable, with no body bytes.
  G4  ADR-016: a sidecar path is servable only for an RC-owned recording
      (core/obs_recorder.py writes obs_output_path only when owner == "rc").
      A sidecar whose owner is anything else, or absent, was served anyway.
  G5  a deeply nested sidecar raised RecursionError: from json.loads (not
      caught by load_sidecar) or from _strict walking a nested field the
      summary passed through. Both were a 500. A non-scalar field now reads
      as null and an unparseable / oversize sidecar is 404 no_recording.

Synthetic throughout: temp dirs, temp files, a fake handler. No real
recording and no real sidecar.
"""
from __future__ import annotations

import builtins
import json
import os
import shutil
import stat
import sys
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from dashboard import routes_recordings as rr

PAYLOAD = bytes(range(256)) * 40  # 10240 bytes
OTHER = b"Z" * 10240  # a swapped-in file of the same size


class _Handler:
    def __init__(self, path: str, headers: dict | None = None):
        self.path = path
        self.headers = dict(headers or {})
        self.status: int | None = None
        self.out_headers: dict[str, str] = {}
        self.wfile = BytesIO()
        self.close_connection = False
        self.json_calls: list = []

    def send_response(self, code: int) -> None:
        self.status = code

    def send_header(self, k: str, v: str) -> None:
        self.out_headers[k] = v

    def end_headers(self) -> None:
        pass

    def _send(self, code: int, body: bytes, ctype: str, cache_control=None) -> None:
        self.json_calls.append((code, json.loads(body)))


class _Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="rc_rec_ta2_"))
        self.rec_dir = self.tmp / "recordings"
        self.rec_dir.mkdir()
        self.video = self.tmp / "game.mp4"
        self.video.write_bytes(PAYLOAD)
        p = patch.object(rr, "RECORDINGS_DIR", self.rec_dir)
        p.start()
        self.addCleanup(p.stop)
        env = patch.dict(os.environ, {"RC_DASH_TOKEN": ""})
        env.start()
        self.addCleanup(env.stop)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def sidecar_text(self, mid: str, text: str) -> None:
        (self.rec_dir / f"{mid}.json").write_bytes(text.encode("ascii"))

    def sidecar(self, mid: str, **extra) -> None:
        body = {"status": "final", "owner": "rc", "obs_output_path": str(self.video),
                "game_time_offset_s": 31.5, "death_count": 0, "bookmarks": []}
        body.update(extra)
        self.sidecar_text(mid, json.dumps(body))

    def serve(self, path: str) -> _Handler:
        h = _Handler(path)
        rr._serve_recordings(h)
        return h

    def assert_json(self, h: _Handler, code: int, error: str) -> None:
        self.assertIsNone(h.status, "no streaming status line may be sent")
        self.assertEqual(h.wfile.getvalue(), b"")
        self.assertEqual(len(h.json_calls), 1, h.json_calls)
        self.assertEqual(h.json_calls[0][0], code)
        self.assertEqual(h.json_calls[0][1].get("error"), error)


class _OpenHook:
    """Run ``action(path)`` just before the route opens a .mp4.

    Patches both entry points a recording open can take - the builtin
    ``open`` looked up from rr's globals and ``os.open`` - so the hook fires
    whichever one the production code uses.
    """

    def __init__(self, action):
        self.action = action
        self._patches = []

    def _fire(self, file) -> None:
        if str(file).lower().endswith(".mp4"):
            self.action(file)

    def __enter__(self):
        real_open, real_os_open = builtins.open, os.open

        def hooked_open(file, mode="r", *a, **kw):
            if mode == "rb":
                self._fire(file)
            return real_open(file, mode, *a, **kw)

        def hooked_os_open(path, flags, *a, **kw):
            self._fire(path)
            return real_os_open(path, flags, *a, **kw)

        self._patches = [patch.object(rr, "open", hooked_open, create=True),
                         patch.object(os, "open", hooked_os_open)]
        for p in self._patches:
            p.start()
        return self

    def __exit__(self, *exc):
        for p in reversed(self._patches):
            p.stop()
        return False


# ---------------------------------------------------------------- G1
@unittest.skipUnless(sys.platform == "win32", "NTFS alternate data streams")
class AlternateDataStreamTests(_Base):
    def setUp(self):
        super().setUp()
        self.host = self.tmp / "notes.txt"
        self.host.write_bytes(b"NOT A VIDEO")
        self.ads = str(self.host) + ":x.mp4"
        with open(self.ads, "wb") as f:  # noqa: PTH123 - an ADS path, not a Path
            f.write(PAYLOAD)

    def test_stream_path_is_not_servable(self):
        self.assertIsNone(rr.resolve_recording_path(self.ads))

    def test_route_refuses_the_stream(self):
        self.sidecar("123", obs_output_path=self.ads)
        h = self.serve("/api/recordings/123/video")
        self.assert_json(h, 404, "no_video")
        s = self.serve("/api/recordings/123")
        self.assertIs(s.json_calls[0][1]["has_video"], False)

    def test_the_drive_colon_is_still_fine(self):
        self.assertEqual(os.path.normcase(rr.resolve_recording_path(str(self.video))),
                         os.path.normcase(os.path.realpath(self.video)))


# ---------------------------------------------------------------- G2
class OpenIdentityTests(_Base):
    def test_file_swapped_after_the_check_is_not_streamed(self):
        other = self.tmp / "other.bin"
        other.write_bytes(OTHER)

        def swap(_path):
            other.replace(self.video)

        self.sidecar("123")
        with _OpenHook(swap):
            h = self.serve("/api/recordings/123/video")
        self.assertNotIn(b"Z" * 64, h.wfile.getvalue())
        self.assert_json(h, 404, "no_video")

    def test_non_regular_handle_is_refused(self):
        # A POSIX open of a FIFO or directory succeeds; Windows refuses it at
        # the open. Pin the fstat-side guard by making the handle's mode a dir.
        real_fstat = os.fstat

        class _Dir:
            def __init__(self, st):
                self._st = st
                self.st_mode = stat.S_IFDIR | 0o755

            def __getattr__(self, name):
                return getattr(self._st, name)

        self.sidecar("123")
        with patch.object(rr.os, "fstat", lambda fd: _Dir(real_fstat(fd))):
            h = self.serve("/api/recordings/123/video")
        self.assert_json(h, 404, "no_video")

    def test_unswapped_file_still_streams(self):
        self.sidecar("123")
        with _OpenHook(lambda _p: None):
            h = self.serve("/api/recordings/123/video")
        self.assertEqual(h.status, 200)
        self.assertEqual(h.wfile.getvalue(), PAYLOAD)


# ---------------------------------------------------------------- G3
class OpenFailureTests(_Base):
    def test_vanished_file_is_404_no_video(self):
        self.sidecar("123")
        with _OpenHook(lambda p: Path(p).unlink()), \
                self.assertNoLogs("rc.web_dashboard", level="WARNING"):
            h = self.serve("/api/recordings/123/video")
        self.assert_json(h, 404, "no_video")

    def test_locked_file_is_503_video_unavailable(self):
        def busy(_p):
            raise PermissionError(13, "sharing violation")

        self.sidecar("123")
        with _OpenHook(busy):
            h = self.serve("/api/recordings/123/video")
        self.assert_json(h, 503, "video_unavailable")
        self.assertNotIn(str(self.tmp), json.dumps(h.json_calls))


# ---------------------------------------------------------------- G4
class OwnerGateTests(_Base):
    def test_operator_owned_path_is_not_served(self):
        self.sidecar("123", owner="operator")
        self.assert_json(self.serve("/api/recordings/123/video"), 404, "no_video")
        s = self.serve("/api/recordings/123")
        self.assertIs(s.json_calls[0][1]["has_video"], False)
        self.assertIsNone(s.json_calls[0][1]["video_url"])

    def test_missing_or_odd_owner_is_not_served(self):
        for owner in (None, "", "RC", "rc ", ["rc"], True):
            with self.subTest(owner=owner):
                self.sidecar("123", owner=owner)
                self.assert_json(self.serve("/api/recordings/123/video"), 404, "no_video")
        self.sidecar_text("124", json.dumps({"obs_output_path": str(self.video)}))
        self.assert_json(self.serve("/api/recordings/124/video"), 404, "no_video")

    def test_rc_owned_still_served(self):
        self.sidecar("123")
        h = self.serve("/api/recordings/123/video")
        self.assertEqual(h.status, 200)
        self.assertEqual(h.wfile.getvalue(), PAYLOAD)


# ---------------------------------------------------------------- G5
class SidecarDepthAndSizeTests(_Base):
    def test_unparseably_deep_sidecar_is_404(self):
        n = 100000
        self.sidecar_text("123", '{"a": ' + "[" * n + "]" * n + "}")
        self.assert_json(self.serve("/api/recordings/123"), 404, "no_recording")
        self.assert_json(self.serve("/api/recordings/123/video"), 404, "no_recording")

    def test_deep_field_reads_as_null_not_500(self):
        n = 2000
        deep = json.loads("[" * n + "]" * n)
        self.sidecar("123", status=deep, bookmarks=[{"name": deep, "game_time": 1.0}])
        h = self.serve("/api/recordings/123")
        self.assertEqual(h.json_calls[0][0], 200)
        body = h.json_calls[0][1]
        self.assertIsNone(body["status"])
        self.assertEqual(body["bookmarks"], [{"name": None, "game_time": 1.0}])

    def test_container_fields_never_pass_through(self):
        self.sidecar("123", owner="rc", status={"path": str(self.video)},
                     death_count=[1], game_time_offset_s={"x": 1})
        body = self.serve("/api/recordings/123").json_calls[0][1]
        self.assertIsNone(body["status"])
        self.assertIsNone(body["death_count"])
        self.assertIsNone(body["game_time_offset_s"])
        self.assertNotIn(str(self.tmp), json.dumps(body))

    def test_scalars_survive(self):
        self.sidecar("123", status="final", death_count=3, game_time_offset_s=31.5,
                     bookmarks=[{"event_id": 7, "name": "ChampionKill", "game_time": 300.0,
                                 "video_time": 331.5, "provisional": False, "own_death": True}])
        body = self.serve("/api/recordings/123").json_calls[0][1]
        self.assertEqual((body["status"], body["owner"], body["death_count"],
                          body["game_time_offset_s"]), ("final", "rc", 3, 31.5))
        self.assertEqual(body["bookmarks"][0]["own_death"], True)
        self.assertEqual(body["bookmarks"][0]["event_id"], 7)

    def test_oversize_sidecar_is_404(self):
        # Valid JSON followed by whitespace past the cap: a read truncated at
        # the cap still parses, so only the explicit size check refuses it.
        body = json.dumps({"status": "final", "owner": "rc",
                           "obs_output_path": str(self.video), "bookmarks": []})
        self.sidecar_text("123", body + " " * rr.MAX_SIDECAR_BYTES)
        self.assert_json(self.serve("/api/recordings/123"), 404, "no_recording")

    def test_sidecar_at_the_cap_is_read(self):
        body = json.dumps({"status": "final", "owner": "rc",
                           "obs_output_path": str(self.video), "bookmarks": []})
        self.sidecar_text("123", body + " " * (rr.MAX_SIDECAR_BYTES - len(body)))
        h = self.serve("/api/recordings/123")
        self.assertEqual(h.json_calls[0][0], 200)
        self.assertIs(h.json_calls[0][1]["has_video"], True)


if __name__ == "__main__":
    unittest.main()
