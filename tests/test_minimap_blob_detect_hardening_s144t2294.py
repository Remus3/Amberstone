"""s144 true-audit of core/minimap_blob_detect.py (S144-T-2294..2298).

Every test here was RED on the pre-audit module:

- S144-T-2294: the :8889 frame fetch used the process-default urllib opener,
  so an HTTP_PROXY (or the registry proxy) received the 127.0.0.1 request
  WITH the X-RC-Token header, a redirect from :8889 was followed carrying the
  token, and the body was read unbounded.
- S144-T-2295: a Thread.start() that raised left _refreshing True for the
  life of the process, so the background refresh never ran again and the
  last dots were served forever; the RuntimeError also escaped the caller.
- S144-T-2296: every failure in the compute / identity / worker path was
  swallowed with no log line, so a deterministic bug read as "grab failed"
  forever. Each is now one WARNING per failure streak.
- S144-T-2297: crop_minimap raised on a NaN / infinite rect (documented
  "None on bad input") and took a bool as a pixel; detect_team_dots raised
  on a non-numeric array and accepted junk knobs; the size helpers raised
  OverflowError on an infinite width.
- S144-T-2298: the cache handed its own list to every caller, so a caller
  mutating the result changed what the next poll was served.

ASCII only (repo hard rule).
"""
from __future__ import annotations

import base64
import io
import json
import logging
import threading
import time
import types
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

np = pytest.importorskip("numpy")

import core.minimap_blob_detect as mbd  # noqa: E402
from tests._timing_budget import fleet_test_guard  # noqa: E402

_LOGGER = "core.minimap_blob_detect"
_FULL_RECT = {"x": 0, "y": 0, "w": 1920, "h": 1080}
_DOT = {"team": "red", "x_frac": 0.5, "y_frac": 0.5, "px": 60, "confidence": 1.0}


@pytest.fixture(autouse=True)
def _isolate_module_state():
    saved = dict(mbd._dots_cache)
    mbd._dots_cache.update(wall=0.0, rect=None, dots=[], good_wall=0.0)
    with mbd._refresh_lock:
        mbd._refreshing = False
    getattr(mbd, "_fail_streaks", {}).clear()
    yield
    mbd._dots_cache.clear()
    mbd._dots_cache.update(saved)
    with mbd._refresh_lock:
        mbd._refreshing = False
    getattr(mbd, "_fail_streaks", {}).clear()


def _wait_until(pred, timeout=3.0, step=0.02):
    deadline = time.time() + fleet_test_guard.budget(timeout)
    while time.time() < deadline:
        if pred():
            return True
        time.sleep(step)
    return bool(pred())


# ---------------------------------------------------------------- servers ---

def _png_b64() -> str:
    image_mod = pytest.importorskip("PIL.Image")
    buf = io.BytesIO()
    image_mod.new("RGB", (64, 64), (10, 10, 10)).save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


class _Recorder:
    def __init__(self):
        self.hits: list[dict] = []


def _serve(handler_factory):
    rec = _Recorder()
    handler = handler_factory(rec)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    th = threading.Thread(target=srv.serve_forever, name="t2294-srv", daemon=True)
    th.start()
    return srv, rec


def _frame_handler(body: bytes, status: int = 200, location: str | None = None):
    def factory(rec):
        class H(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802 - stdlib hook name
                rec.hits.append({"path": self.path,
                                 "token": self.headers.get("X-RC-Token")})
                self.send_response(status)
                if location:
                    self.send_header("Location", location)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_a):
                return None
        return H
    return factory


@pytest.fixture
def servers():
    started = []

    def start(factory):
        srv, rec = _serve(factory)
        started.append(srv)
        return srv, rec
    yield start
    for srv in started:
        srv.shutdown()
        srv.server_close()


@pytest.fixture
def proxied_env(monkeypatch, servers):
    """An HTTP_PROXY pointing at a recording server, and a fresh default
    opener so urllib re-reads the environment."""
    import urllib.request

    proxy, proxy_rec = servers(_frame_handler(b"{}", status=502))
    for name in ("NO_PROXY", "no_proxy"):
        monkeypatch.delenv(name, raising=False)
    url = f"http://127.0.0.1:{proxy.server_address[1]}"
    monkeypatch.setenv("HTTP_PROXY", url)
    monkeypatch.setenv("http_proxy", url)
    monkeypatch.setattr(urllib.request, "_opener", None)
    monkeypatch.setattr("core.vision_token.get_vision_token", lambda: "tok-s144t2294")
    return proxy_rec


@pytest.fixture
def direct_env(monkeypatch):
    """No proxy anywhere in the environment and a fresh default opener, so a
    redirect is judged on its own (not masked by a proxy refusal)."""
    import urllib.request

    for name in ("HTTP_PROXY", "http_proxy", "HTTPS_PROXY", "https_proxy",
                 "ALL_PROXY", "all_proxy", "NO_PROXY", "no_proxy"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(urllib.request, "_opener", None)
    monkeypatch.setattr("core.vision_token.get_vision_token", lambda: "tok-s144t2294")


# ------------------------------------------------------- S144-T-2294 fetch ---

def test_frame_fetch_never_goes_through_an_env_proxy(monkeypatch, servers, proxied_env):
    body = json.dumps({"b64": _png_b64()}).encode("ascii")
    vision, vision_rec = servers(_frame_handler(body))
    monkeypatch.setattr(mbd, "_VISION_URL",
                        f"http://127.0.0.1:{vision.server_address[1]}/latest-frame")
    crop = mbd._grab_frame_minimap(_FULL_RECT)
    assert proxied_env.hits == [], "the vision token reached the proxy"
    assert len(vision_rec.hits) == 1
    assert vision_rec.hits[0]["token"] == "tok-s144t2294"
    assert crop is not None and crop.shape[:2] == (64, 64)


def test_frame_fetch_does_not_follow_a_redirect(monkeypatch, servers, direct_env):
    body = json.dumps({"b64": _png_b64()}).encode("ascii")
    other, other_rec = servers(_frame_handler(body))
    target = f"http://127.0.0.1:{other.server_address[1]}/elsewhere"
    vision, _vision_rec = servers(_frame_handler(b"", status=302, location=target))
    monkeypatch.setattr(mbd, "_VISION_URL",
                        f"http://127.0.0.1:{vision.server_address[1]}/latest-frame")
    assert mbd._grab_frame_minimap(_FULL_RECT) is None
    assert other_rec.hits == [], "the token followed a redirect off :8889"


def test_frame_fetch_body_is_bounded(monkeypatch, servers, proxied_env):
    body = json.dumps({"b64": _png_b64()}).encode("ascii")
    assert len(body) > 200
    vision, vision_rec = servers(_frame_handler(body))
    monkeypatch.setattr(mbd, "_VISION_URL",
                        f"http://127.0.0.1:{vision.server_address[1]}/latest-frame")
    monkeypatch.setattr(mbd, "_FRAME_MAX_BYTES", 200, raising=False)
    assert mbd._grab_frame_minimap(_FULL_RECT) is None
    assert len(vision_rec.hits) == 1


def test_frame_fetch_reads_a_body_at_the_cap(monkeypatch, servers, proxied_env):
    body = json.dumps({"b64": _png_b64()}).encode("ascii")
    vision, _rec = servers(_frame_handler(body))
    monkeypatch.setattr(mbd, "_VISION_URL",
                        f"http://127.0.0.1:{vision.server_address[1]}/latest-frame")
    monkeypatch.setattr(mbd, "_FRAME_MAX_BYTES", len(body), raising=False)
    assert mbd._grab_frame_minimap(_FULL_RECT) is not None


# ------------------------------------------- S144-T-2295 refresh wedging ---

class _NoThread:
    def __init__(self, *a, **k):
        pass

    def start(self):
        raise RuntimeError("can't start new thread")


def test_thread_start_failure_does_not_wedge_the_refresh(monkeypatch, caplog):
    monkeypatch.setattr(mbd, "threading",
                        types.SimpleNamespace(Thread=_NoThread, Lock=threading.Lock))
    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        out = mbd.current_minimap_dots(_FULL_RECT, background=True)
    assert out == []
    assert mbd._refreshing is False, "a failed start left the refresh wedged"
    assert any("RuntimeError" in r.getMessage() for r in caplog.records)

    # The next stale poll spawns a real refresh again.
    monkeypatch.setattr(mbd, "threading", threading)
    ran = threading.Event()

    def _compute(rect, roster):
        ran.set()
        return []
    monkeypatch.setattr(mbd, "_compute_and_cache_dots", _compute)
    mbd.current_minimap_dots(_FULL_RECT, background=True)
    assert ran.wait(fleet_test_guard.budget(3.0))
    assert _wait_until(lambda: mbd._refreshing is False)


# ------------------------------------------- S144-T-2296 silent catches ---

def _warnings(caplog):
    return [r for r in caplog.records
            if r.name == _LOGGER and r.levelno >= logging.WARNING]


def test_detect_failure_is_warned_once_per_streak(monkeypatch, caplog):
    crop = np.zeros((20, 20, 3), dtype=np.uint8)
    monkeypatch.setattr(mbd, "_grab_native_minimap", lambda r: crop)
    state = {"fail": True}

    def _detect(*a, **k):
        if state["fail"]:
            raise TypeError("detector bug")
        return [dict(_DOT)]
    monkeypatch.setattr(mbd, "detect_team_dots", _detect)
    monkeypatch.setattr(mbd, "_identity_enabled", lambda: False)
    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        for _ in range(3):
            assert mbd._compute_and_cache_dots(_FULL_RECT, None) == []
        assert len(_warnings(caplog)) == 1
        assert "TypeError" in _warnings(caplog)[0].getMessage()
        state["fail"] = False
        assert mbd._compute_and_cache_dots(_FULL_RECT, None) == [_DOT]
        state["fail"] = True
        mbd._dots_cache.update(good_wall=0.0)
        mbd._compute_and_cache_dots(_FULL_RECT, None)
    assert len(_warnings(caplog)) == 2, "a new streak after a success warns again"


def test_identity_failure_keeps_presence_and_is_warned(monkeypatch, caplog):
    crop = np.zeros((20, 20, 3), dtype=np.uint8)
    monkeypatch.setattr(mbd, "_grab_native_minimap", lambda r: crop)
    monkeypatch.setattr(mbd, "detect_team_dots", lambda *a, **k: [dict(_DOT)])
    monkeypatch.setattr(mbd, "_identity_enabled", lambda: True)

    def _boom(*a, **k):
        raise ValueError("identity bug")
    monkeypatch.setattr("core.minimap_identity.identify_dots", _boom)
    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        out1 = mbd._compute_and_cache_dots(_FULL_RECT, ["Ashe"])
        out2 = mbd._compute_and_cache_dots(_FULL_RECT, ["Ashe"])
    assert out1 == [_DOT] and out2 == [_DOT]
    w = _warnings(caplog)
    assert len(w) == 1 and "ValueError" in w[0].getMessage()


def test_worker_failure_is_warned_and_releases_the_flag(monkeypatch, caplog):
    def _boom(rect, roster):
        raise KeyError("worker bug")
    monkeypatch.setattr(mbd, "_compute_and_cache_dots", _boom)
    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        mbd.current_minimap_dots(_FULL_RECT, background=True)
        assert _wait_until(lambda: mbd._refreshing is False)
        assert _wait_until(lambda: bool(_warnings(caplog)))
    assert "KeyError" in _warnings(caplog)[0].getMessage()


def test_failure_warning_never_carries_the_exception_text(monkeypatch, caplog):
    crop = np.zeros((20, 20, 3), dtype=np.uint8)
    monkeypatch.setattr(mbd, "_grab_native_minimap", lambda r: crop)

    def _detect(*a, **k):
        raise TypeError("SECRET-TEXT-s144t2296")
    monkeypatch.setattr(mbd, "detect_team_dots", _detect)
    with caplog.at_level(logging.DEBUG, logger=_LOGGER):
        mbd._compute_and_cache_dots(_FULL_RECT, None)
    assert _warnings(caplog)
    for r in caplog.records:
        assert "SECRET-TEXT-s144t2296" not in r.getMessage()


# ------------------------------------------ S144-T-2297 input validation ---

@pytest.mark.parametrize("bad", [float("nan"), float("inf"), -float("inf")])
@pytest.mark.parametrize("key", ["x", "y", "w", "h"])
def test_crop_minimap_non_finite_rect_is_none(key, bad):
    frame = np.zeros((720, 1280, 3), dtype=np.uint8)
    rect = {"x": 1600, "y": 760, "w": 300, "h": 300}
    rect[key] = bad
    assert mbd.crop_minimap(frame, rect) is None


@pytest.mark.parametrize("bad", [True, "100", None, [1]])
def test_crop_minimap_non_number_rect_is_none(bad):
    frame = np.zeros((720, 1280, 3), dtype=np.uint8)
    assert mbd.crop_minimap(frame, {"x": bad, "y": 0, "w": 1920, "h": 1080}) is None


@pytest.mark.parametrize("dw", [float("nan"), float("inf"), 0, -1920, True])
def test_crop_minimap_bad_design_size_is_none(dw):
    frame = np.zeros((720, 1280, 3), dtype=np.uint8)
    assert mbd.crop_minimap(frame, dict(_FULL_RECT), design_w=dw) is None


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), True, np.bool_(True), "1", None])
def test_finite_real_refuses_non_finite_and_non_numbers(bad):
    assert mbd._finite_real(bad) is None


def test_finite_real_accepts_numpy_and_python_numbers():
    assert mbd._finite_real(np.int64(3)) == 3.0
    assert mbd._finite_real(np.float32(2.5)) == 2.5
    assert mbd._finite_real(7) == 7.0


def test_crop_minimap_rect_too_large_to_scale_is_none():
    # Finite, but x * frame width overflows to inf inside round().
    frame = np.zeros((720, 1280, 3), dtype=np.uint8)
    rect = {"x": 1.5e308, "y": 0, "w": 1, "h": 1080}
    assert mbd.crop_minimap(frame, rect, design_w=1) is None


def test_crop_minimap_good_rect_unchanged():
    frame = np.zeros((720, 1280, 3), dtype=np.uint8)
    crop = mbd.crop_minimap(frame, {"x": 1600, "y": 760, "w": 300, "h": 300})
    assert crop is not None and crop.shape == (200, 200, 3)
    crop_f = mbd.crop_minimap(frame, {"x": 1600.0, "y": 760.0, "w": 300.0, "h": 300.0})
    assert crop_f.shape == crop.shape


@pytest.mark.parametrize("make", [
    lambda: np.full((20, 20, 3), "a", dtype=object),
    lambda: np.full((20, 20, 3), "a"),
    lambda: np.full((20, 20, 3), b"a"),
])
def test_detect_non_numeric_frame_is_empty(make):
    assert mbd.detect_team_dots(make()) == []


def _red_blob_frame(dtype):
    im = np.zeros((40, 40, 3), dtype=dtype)
    im[10:16, 10:16] = (220, 30, 30)
    return im


def test_detect_float_frame_with_a_real_blob_is_detected():
    out = mbd.detect_team_dots(_red_blob_frame(np.float64))
    assert [d["team"] for d in out] == ["red"]


@pytest.mark.parametrize("bad", [float("nan"), float("inf")])
def test_detect_non_finite_float_frame_is_empty(bad):
    im = _red_blob_frame(np.float64)
    im[30, 30, 1] = bad
    assert mbd.detect_team_dots(im) == []


def test_detect_wide_int_frame_clips_instead_of_wrapping():
    im = _red_blob_frame(np.int32)
    im[10:16, 10:16, 0] = 65536 + 10  # an int16 cast wraps this to 10, not red
    out = mbd.detect_team_dots(im)
    assert [d["team"] for d in out] == ["red"]
    assert out == mbd.detect_team_dots(_red_blob_frame(np.uint8))


@pytest.mark.parametrize("kw", [
    {"min_px": True}, {"max_px": 2.5}, {"champ_min_px": "20"},
    {"max_per_team": True}, {"min_px": None},
])
def test_detect_junk_knob_is_type_error(kw):
    with pytest.raises(TypeError):
        mbd.detect_team_dots(np.zeros((20, 20, 3), dtype=np.uint8), **kw)


@pytest.mark.parametrize("kw", [
    {"min_px": -1}, {"max_px": -1}, {"champ_min_px": -5}, {"max_per_team": -1},
])
def test_detect_negative_knob_is_value_error(kw):
    with pytest.raises(ValueError, match="must be >= 0, got -"):
        mbd.detect_team_dots(np.zeros((20, 20, 3), dtype=np.uint8), **kw)


def test_detect_numpy_int_knobs_accepted():
    im = np.zeros((20, 20, 3), dtype=np.uint8)
    assert mbd.detect_team_dots(im, min_px=np.int64(5), max_per_team=np.int64(2)) == []


@pytest.mark.parametrize("w", [float("inf"), -float("inf"), float("nan")])
def test_size_helpers_non_finite_width_is_baseline(w):
    assert mbd._scaled_size_bounds(w) == (mbd._MIN_PX, mbd._MAX_PX)
    assert mbd._champ_floor_px(w) == mbd._CHAMP_MIN_PX


# --------------------------------------------- S144-T-2298 cache aliasing ---

def test_caller_mutation_never_reaches_the_cache(monkeypatch):
    crop = np.zeros((20, 20, 3), dtype=np.uint8)
    monkeypatch.setattr(mbd, "_grab_native_minimap", lambda r: crop)
    monkeypatch.setattr(mbd, "detect_team_dots", lambda *a, **k: [dict(_DOT)])
    monkeypatch.setattr(mbd, "_identity_enabled", lambda: False)
    out1 = mbd.current_minimap_dots(_FULL_RECT, ttl_s=60.0)
    out1[0]["team"] = "mutated"
    out1.append({"junk": True})
    out2 = mbd.current_minimap_dots(_FULL_RECT, ttl_s=60.0)
    assert out2 == [_DOT]
    out2[0]["px"] = -1
    out3 = mbd.current_minimap_dots(_FULL_RECT, ttl_s=60.0, background=True)
    assert out3 == [_DOT]


def test_identity_default_on_matches_the_docstring(monkeypatch):
    monkeypatch.delenv("RC_ZOI_IDENTITY", raising=False)
    assert mbd._identity_enabled() is True
    doc = mbd.current_minimap_dots.__doc__ or ""
    assert "DEFAULT OFF" not in doc
    assert "DEFAULT ON" in doc
