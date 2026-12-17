"""s144 true-audit, second pass over vision_server/_frame.py (cycle 631).

The first pass (RM-1046, test_vision_frame_true_audit_s144.py) hardened the
clocks and the upload field shapes. Findings pinned here, measured on HEAD
by calling the real functions:

1. S144-T-2585 - /upload-frame CACHED payloads that are not an image. The
   magic check decoded only the first 64 base64 characters and FAILED OPEN
   when that decode raised, and the header read failed open whenever PIL
   could not open the payload. So "x" (not base64), a valid JPEG whose
   base64 lost its padding or gained a stray character, "/9j/" (the three
   JPEG magic bytes and nothing else) and the PNG signature alone were all
   answered ok and cached as the frame every coach forwards to Sonnet - the
   exact garbage the module docstring says the check exists to stop. Now the
   whole payload is decoded once, strictly (bad base64 is refused as
   ``bad_image_b64``), the magic bytes are read from that decode, and a
   payload whose header PIL cannot read is refused as ``undecodable_image``.
   PIL ABSENT keeps the documented fail-open (the header cannot be read at
   all, so the uploader's sane claims are kept); the strict base64 and magic
   checks need no PIL and still apply.
2. S144-T-2586 - the in-process self-grab had a throttle but no single
   flight. The throttle stamp is taken before the grab, so a grab slower than
   ``_SELF_GRAB_MIN_INTERVAL_S`` (an OBS fetch waits up to its timeout) let
   the next /latest-frame request start a SECOND grab while the first was in
   flight: doubled BitBlt / encode work on the game box and an older grab
   landing after a newer one. A grab in flight now makes another caller
   serve the cache, and the in-flight mark is released however the grab
   ends.
"""
from __future__ import annotations

import base64
import io
import json
import sys
import threading

import pytest

PIL = pytest.importorskip("PIL")
from PIL import Image  # noqa: E402

from tests._timing_budget import fleet_test_guard  # noqa: E402
from vision_server import _frame  # noqa: E402


def _jpeg_b64(w=4, h=4) -> str:
    buf = io.BytesIO()
    Image.new("RGB", (w, h), (10, 20, 30)).save(buf, format="JPEG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


def _png_b64(w=2, h=3) -> str:
    buf = io.BytesIO()
    Image.new("RGB", (w, h), (10, 20, 30)).save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


_JPEG = _jpeg_b64()
_PNG = _png_b64()


def _upload(**fields) -> dict:
    return _frame.handle_upload_frame(json.dumps(fields).encode())


def _nothing_cached() -> bool:
    return _frame._latest_frame["b64"] is None and not _frame._frames_by_source


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    _frame._reset_self_read_state()
    monkeypatch.setattr(_frame, "GAME_HOST", "127.0.0.1")
    monkeypatch.setattr(_frame, "_input_desktop_locked", lambda: False)
    yield
    _frame._reset_self_read_state()


@pytest.fixture
def records(monkeypatch):
    seen = []
    monkeypatch.setattr(_frame, "_record",
                        lambda name, ms, ok=True: seen.append(ok))
    return seen


@pytest.fixture
def no_pil(monkeypatch):
    """PIL absent: ``from PIL import Image`` raises ImportError."""
    monkeypatch.setitem(sys.modules, "PIL", None)
    monkeypatch.setitem(sys.modules, "PIL.Image", None)


# -- characterization (green at HEAD) -----------------------------------------

class TestRealFramesStillAccepted:
    def test_jpeg_cached_with_header_dims(self, records):
        out = _upload(image_b64=_JPEG, source="league")
        assert out["ok"] is True
        f = _frame._latest_frame
        assert (f["b64"], f["width"], f["height"], f["format"]) == (
            _JPEG, 4, 4, "jpeg")
        assert records == [True]

    def test_png_cached_with_header_dims(self):
        out = _upload(image_b64=_PNG, source="ui", primary=False)
        assert out["ok"] is True
        f = _frame._frames_by_source["ui"]
        assert (f["width"], f["height"], f["format"]) == (2, 3, "png")

    def test_non_image_bytes_still_refused_as_not_an_image(self, records):
        img = base64.b64encode(b"GIF89a" + b"\x00" * 40).decode("ascii")
        out = _upload(image_b64=img, source="league")
        assert out["error"] == "not_an_image"
        assert _nothing_cached()
        assert records == [False]

    def test_bomb_header_still_out_of_range(self, monkeypatch):
        bomb = Image.DecompressionBombError

        def _open(*_a, **_k):
            raise bomb("too many pixels")
        monkeypatch.setattr(Image, "open", _open)
        out = _upload(image_b64=_JPEG, source="league")
        assert out["error"] == "frame_dimensions_out_of_range"
        assert _nothing_cached()


# -- 1. S144-T-2585: a payload that is not an image is never cached -----------

_BAD_BASE64 = {
    "one_char": "x",
    "jpeg_lost_padding": _JPEG.rstrip("=")[:-1],
    "jpeg_extra_char": _JPEG + "A",
    "jpeg_inner_space": _JPEG[:8] + " " + _JPEG[8:],
    "jpeg_inner_bang": _JPEG[:20] + "!" + _JPEG[20:],
    "jpeg_newline": _JPEG[:64] + "\n" + _JPEG[64:],
}

_UNDECODABLE = {
    "jpeg_magic_only": "/9j/",
    "jpeg_magic_then_zeros": "/9j/" + "A" * 100,
    "png_signature_only": base64.b64encode(b"\x89PNG\r\n\x1a\n").decode("ascii"),
    "png_signature_bad_ihdr": base64.b64encode(
        b"\x89PNG\r\n\x1a\n" + b"\x00" * 40).decode("ascii"),
    "jpeg_head_only": base64.b64encode(
        base64.b64decode(_JPEG)[:12]).decode("ascii"),
}


class TestUploadRefusesWhatIsNotAnImage:
    @pytest.mark.parametrize("img", list(_BAD_BASE64.values()),
                             ids=list(_BAD_BASE64))
    def test_malformed_base64_refused(self, img, records):
        out = _upload(image_b64=img, source="league")
        assert out == {"error": "bad_image_b64"}
        assert _nothing_cached()
        assert records == [False]

    @pytest.mark.parametrize("img", list(_UNDECODABLE.values()),
                             ids=list(_UNDECODABLE))
    def test_magic_without_a_readable_header_refused(self, img, records):
        out = _upload(image_b64=img, source="league")
        assert out == {"error": "undecodable_image", "size": len(img)}
        assert _nothing_cached()
        assert records == [False]

    def test_refusal_leaves_the_previous_frame_in_place(self):
        assert _upload(image_b64=_JPEG, source="league")["ok"] is True
        assert _upload(image_b64="/9j/", source="league")["error"] == (
            "undecodable_image")
        assert _upload(image_b64="x", source="league")["error"] == (
            "bad_image_b64")
        assert _frame._latest_frame["b64"] == _JPEG
        assert _frame._frames_by_source["league"]["b64"] == _JPEG

    def test_secondary_stream_refused_too(self):
        out = _upload(image_b64="/9j/", source="ui", primary=False)
        assert out["error"] == "undecodable_image"
        assert "ui" not in _frame._frames_by_source


class TestPilAbsentKeepsTheDocumentedFailOpen:
    def test_real_jpeg_accepted_with_sane_claims(self, no_pil):
        out = _upload(image_b64=_JPEG, source="league", width=1920,
                      height=1080, format="png")
        assert out["ok"] is True
        f = _frame._latest_frame
        # magic decides the format; the header is unreadable without PIL,
        # so the sane claims are kept.
        assert (f["width"], f["height"], f["format"]) == (1920, 1080, "jpeg")

    def test_header_unreadable_without_pil_is_not_refused(self, no_pil):
        assert _upload(image_b64="/9j/", source="league")["ok"] is True

    @pytest.mark.parametrize("img", list(_BAD_BASE64.values()),
                             ids=list(_BAD_BASE64))
    def test_bad_base64_refused_without_pil(self, img, no_pil):
        assert _upload(image_b64=img, source="league") == {
            "error": "bad_image_b64"}
        assert _nothing_cached()

    def test_magic_still_enforced_without_pil(self, no_pil):
        img = base64.b64encode(b"GIF89a" + b"\x00" * 40).decode("ascii")
        assert _upload(image_b64=img, source="league")["error"] == (
            "not_an_image")


# -- 2. S144-T-2586: one self-grab in flight at a time ------------------------

def _payload() -> dict:
    return {"b64": _JPEG, "size": len(_JPEG), "width": 4, "height": 4,
            "format": "jpeg", "source": "self_grab"}


class TestSelfGrabSingleFlight:
    def test_second_caller_serves_cache_while_a_grab_is_in_flight(
            self, monkeypatch):
        monkeypatch.setattr(_frame, "_SELF_GRAB_MIN_INTERVAL_S", 0.0)
        entered, release = threading.Event(), threading.Event()
        calls = []

        def _slow():
            calls.append(1)
            entered.set()
            release.wait(10)
            return _payload()
        monkeypatch.setattr(_frame, "_fetch_frame_direct", _slow)
        results = []
        t = threading.Thread(target=lambda: results.append(
            _frame._maybe_self_grab()))
        t.start()
        try:
            assert entered.wait(fleet_test_guard.budget(10))
            assert _frame._maybe_self_grab() is None
            assert len(calls) == 1
        finally:
            release.set()
            t.join(10)
        assert results and results[0]["b64"] == _JPEG
        # the in-flight mark is gone once the grab returns
        monkeypatch.setattr(_frame, "_fetch_frame_direct", _payload)
        assert _frame._maybe_self_grab()["b64"] == _JPEG

    def test_concurrent_latest_frame_requests_start_one_grab(
            self, monkeypatch):
        monkeypatch.setattr(_frame, "_SELF_GRAB_MIN_INTERVAL_S", 0.0)
        entered, release = threading.Event(), threading.Event()
        calls = []

        def _slow():
            calls.append(1)
            entered.set()
            release.wait(10)
            return _payload()
        monkeypatch.setattr(_frame, "_fetch_frame_direct", _slow)
        t = threading.Thread(target=_frame.get_latest_frame)
        t.start()
        try:
            assert entered.wait(fleet_test_guard.budget(10))
            for _ in range(5):
                assert _frame.get_latest_frame().get("b64") is None
        finally:
            release.set()
            t.join(10)
        assert len(calls) == 1

    def test_a_raising_grab_releases_the_in_flight_mark(self, monkeypatch):
        monkeypatch.setattr(_frame, "_SELF_GRAB_MIN_INTERVAL_S", 0.0)

        def _boom():
            raise RuntimeError("grab blew up")
        monkeypatch.setattr(_frame, "_fetch_frame_direct", _boom)
        with pytest.raises(RuntimeError):
            _frame._maybe_self_grab()
        monkeypatch.setattr(_frame, "_fetch_frame_direct", _payload)
        assert _frame._maybe_self_grab()["b64"] == _JPEG

    def test_a_raising_lock_probe_releases_the_in_flight_mark(
            self, monkeypatch):
        monkeypatch.setattr(_frame, "_SELF_GRAB_MIN_INTERVAL_S", 0.0)

        def _boom():
            raise RuntimeError("probe blew up")
        monkeypatch.setattr(_frame, "_input_desktop_locked", _boom)
        with pytest.raises(RuntimeError):
            _frame._maybe_self_grab()
        monkeypatch.setattr(_frame, "_input_desktop_locked", lambda: False)
        monkeypatch.setattr(_frame, "_fetch_frame_direct", _payload)
        assert _frame._maybe_self_grab()["b64"] == _JPEG

    def test_throttle_still_applies_after_a_grab(self, monkeypatch):
        monkeypatch.setattr(_frame, "_SELF_GRAB_MIN_INTERVAL_S", 3600.0)
        calls = []

        def _fetch():
            calls.append(1)
            return _payload()
        monkeypatch.setattr(_frame, "_fetch_frame_direct", _fetch)
        assert _frame._maybe_self_grab()["b64"] == _JPEG
        assert _frame._maybe_self_grab() is None
        assert len(calls) == 1
