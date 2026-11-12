# arch: vision server stats + log ring | section=vision | frozen=no
"""Stats tracking for vision/coach/ocr/upload calls.

Split out of moon_vision_server.py during Phase 2.4. Owns:
- ``_stats`` dict (per-kind call/error/latency/byte counters).
- ``_log_ring`` (rolling 80-entry request log).
- ``_latency_ring`` (rolling 60-entry latency series for sparkline).
- ``_record(kind, ms, ok, tokens)`` - the single mutator.
- ``get_stats()`` - snapshot for the /stats endpoint.
- ``_capture_skips`` + ``_record_capture_skip(reason)`` - Y-03 (external
  reference K) fail-closed capture counters. ``CAPTURE_SKIP_REASONS`` is the
  ONE reason vocabulary (locked | not_foreground | blank) the frame path uses;
  a liveness/capability field can reuse it rather than mint a second one.
- ``_obs_lane`` + ``_record_obs_lane_failure(reason)`` - RM-1054: why the OBS
  frame lane yielded no frame (undecodable | error), plus RM-1214's fetch
  reasons from core.obs_frame_source (ws_error | auth | timeout) and
  RM-1215's GetSourceScreenshot reasons (no_reply | source_missing |
  request_failed | bad_payload).
  A SEPARATE block, not more capture-skip reasons: those are the Y-03
  REFUSAL vocabulary shared with tools/screen_agent.py, and an OBS failure
  refuses nothing (the GDI grab still runs).
- ``_gdi_lane`` + ``_record_gdi_lane_failure(reason)`` - RM-1214: why the
  GDI self-grab yielded no frame although it was due and not refused
  (unavailable = PIL.ImageGrab will not import | error = grab or encode
  raised). Separate from ``capture_skip`` for the same reason.

Sibling modules (``_frame``, ``_relay``) directly mutate ``_stats[kind]["bytes"]``
under ``_stats_lock`` to record upload byte totals. Keep that contract - moving
those mutations behind setters would just create indirection.
"""
from __future__ import annotations

import collections
import math
import sys
import threading
import time

from ._config import COACH_MODEL, VISION_MODEL, _START_TIME, api_key_present, log

_stats_lock = threading.Lock()
_stats: dict = {
    "vision":            {"calls": 0, "errors": 0, "total_ms": 0, "tokens_est": 0},
    "coach":             {"calls": 0, "errors": 0, "total_ms": 0, "tokens_est": 0},
    "ocr":               {"calls": 0, "errors": 0, "total_ms": 0},
    "frame_upload":      {"calls": 0, "errors": 0, "total_ms": 0, "bytes": 0},
    "liveclient_upload": {"calls": 0, "errors": 0, "total_ms": 0, "bytes": 0},
    "lcu_upload":        {"calls": 0, "errors": 0, "total_ms": 0},
}
# Y-03: why a capture was refused. Kept OUT of ``_stats`` (whose entries all
# share the calls/errors/total_ms shape) and exposed as its own top-level key.
CAPTURE_SKIP_REASONS = ("locked", "not_foreground", "blank")
_capture_skips: dict = dict.fromkeys(CAPTURE_SKIP_REASONS, 0)
_capture_skips.update({"last_reason": None, "last_ts": 0.0})
# RM-1054: OBS bytes Pillow could not decode ("undecodable") or any other
# failure inside the OBS lane, the JPEG re-encode included ("error").
# RM-1214: the fetch itself failing, as reported by
# core.obs_frame_source.get_obs_frame's on_failure callback - a websocket
# error ("ws_error"), a failed identify ("auth") or an overrun one-shot
# worker ("timeout"); its unexpected-exception reason maps to "error".
# RM-1215: an OBS reply that carried no frame names why - no op:7 reply
# ("no_reply"), the source name not found ("source_missing", for example a
# wrong frame_source_name), any other refused request ("request_failed") or
# a success with no usable imageData ("bad_payload"). All zero while frames
# serve as ``self_grab`` means the OBS lane never ran (flag off) or never
# failed; it no longer hides an OBS reply that carried no frame.
OBS_LANE_FAILURES = ("undecodable", "error", "ws_error", "auth", "timeout",
                     "no_reply", "source_missing", "request_failed",
                     "bad_payload")
_obs_lane: dict = dict.fromkeys(OBS_LANE_FAILURES, 0)
_obs_lane.update({"last_reason": None, "last_ts": 0.0})
# RM-1214: the GDI self-grab could not import PIL.ImageGrab
# ("unavailable"), or the grab / downscale / JPEG encode raised ("error").
# A refused grab (locked, not_foreground, blank) stays a capture_skip.
GDI_LANE_FAILURES = ("unavailable", "error")
_gdi_lane: dict = dict.fromkeys(GDI_LANE_FAILURES, 0)
_gdi_lane.update({"last_reason": None, "last_ts": 0.0})
_log_ring = collections.deque(maxlen=80)
_latency_ring = collections.deque(maxlen=60)


def _count(value: object) -> int:
    """A duration or a token count as a non-negative int, else 0.

    s144 true-audit (S144-T-1123 / S144-T-1124): only an int or a finite
    float is a count, never a bool, and a negative one is 0. The relay and
    inference callers time with the WALL clock, so a clock step back during a
    request handed in a negative duration that was subtracted from the
    lifetime total; nan / inf poisoned the total for the life of the process
    and made every later /stats body invalid JSON (NaN / Infinity); None or a
    str raised TypeError out of a recorder that runs on error paths.
    """
    if isinstance(value, bool):
        return 0
    if isinstance(value, int):
        return value if value > 0 else 0
    if isinstance(value, float) and math.isfinite(value) and value > 0:
        return int(value)
    return 0


def _record(kind: str, ms: int, ok: bool = True, tokens: int = 0) -> None:
    ts = time.strftime("%H:%M:%S")
    ms = _count(ms)
    tokens = _count(tokens)
    # S144-T-1125: the log carries the same bool the error counter reads.
    ok = bool(ok)
    with _stats_lock:
        s = _stats.setdefault(kind, {"calls": 0, "errors": 0, "total_ms": 0})
        s["calls"] += 1
        s["total_ms"] += ms
        if not ok:
            s["errors"] += 1
        if tokens:
            s["tokens_est"] = s.get("tokens_est", 0) + tokens
        _log_ring.append({"ts": ts, "kind": kind, "ms": ms, "ok": ok})
        _latency_ring.append({"kind": kind, "ms": ms, "ts": time.time()})


def _record_capture_skip(reason: str) -> None:
    """Count one refused capture. ``reason`` must be in CAPTURE_SKIP_REASONS."""
    if reason not in CAPTURE_SKIP_REASONS:
        raise ValueError(f"unknown capture skip reason: {reason!r}")
    with _stats_lock:
        _capture_skips[reason] += 1
        _capture_skips["last_reason"] = reason
        _capture_skips["last_ts"] = time.time()


def _record_obs_lane_failure(reason: str) -> None:
    """Count one OBS-lane failure. ``reason`` must be in OBS_LANE_FAILURES."""
    if reason not in OBS_LANE_FAILURES:
        raise ValueError(f"unknown obs lane failure: {reason!r}")
    with _stats_lock:
        _obs_lane[reason] += 1
        _obs_lane["last_reason"] = reason
        _obs_lane["last_ts"] = time.time()


def _reset_obs_lane() -> None:
    """Test helper: zero the RM-1054 OBS-lane counters."""
    with _stats_lock:
        for r in OBS_LANE_FAILURES:
            _obs_lane[r] = 0
        _obs_lane["last_reason"] = None
        _obs_lane["last_ts"] = 0.0


def _record_gdi_lane_failure(reason: str) -> None:
    """Count one GDI self-grab failure. ``reason`` must be in GDI_LANE_FAILURES."""
    if reason not in GDI_LANE_FAILURES:
        raise ValueError(f"unknown gdi lane failure: {reason!r}")
    with _stats_lock:
        _gdi_lane[reason] += 1
        _gdi_lane["last_reason"] = reason
        _gdi_lane["last_ts"] = time.time()


def _reset_gdi_lane() -> None:
    """Test helper: zero the RM-1214 GDI-lane counters."""
    with _stats_lock:
        for r in GDI_LANE_FAILURES:
            _gdi_lane[r] = 0
        _gdi_lane["last_reason"] = None
        _gdi_lane["last_ts"] = 0.0


def _reset_capture_skips() -> None:
    """Test helper: zero the Y-03 counters."""
    with _stats_lock:
        for r in CAPTURE_SKIP_REASONS:
            _capture_skips[r] = 0
        _capture_skips["last_reason"] = None
        _capture_skips["last_ts"] = 0.0


# RM-272: a missing OCR stack is a static machine fact, not a per-call event.
# Recording it through ``_record`` would flood both rings with a permanent
# condition (and make error-count assertions pass for the wrong reason on a
# stack-less runner), so it is surfaced as a CAPABILITY field on /stats plus
# one latched WARNING in logs/.
_ocr_stack_error: str = ""


def note_ocr_stack_missing(exc: BaseException) -> None:
    """Latch the OCR-stack import failure; log it exactly once per process."""
    global _ocr_stack_error
    with _stats_lock:
        first = not _ocr_stack_error
        _ocr_stack_error = f"{type(exc).__name__}: {exc}"[:200] or "ImportError"
    if first:
        log.warning(
            "OCR stack unavailable (pytesseract/PIL import failed: %s) - "
            "/ocr returns an error until it is installed; /stats "
            "ocr_stack_ok=false", exc,
        )


_MISSING = object()


def _module_present(name: str) -> bool:
    """True when ``name`` is imported or can be found on the import path.

    s144 true-audit (S144-T-1126): ``importlib.util.find_spec`` raises
    ValueError for a module already in sys.modules whose ``__spec__`` is None,
    which took /stats down. An imported module is present, a None entry (an
    import that is blocked) is absent, and a finder error reads as absent.
    """
    import importlib.util
    mod = sys.modules.get(name, _MISSING)
    if mod is None:
        return False
    if mod is not _MISSING:
        return True
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError, OSError):
        return False


def ocr_stack_ok() -> bool:
    """True when pytesseract and PIL are importable and no import has failed."""
    if _ocr_stack_error:
        return False
    return all(_module_present(m) for m in ("pytesseract", "PIL"))


def get_stats() -> dict:
    # S144-T-1126: the capability reads (a sys.path scan in ocr_stack_ok) run
    # BEFORE the lock, so no recorder on a request thread waits on them.
    key_ok = api_key_present()
    ocr_ok = ocr_stack_ok()
    with _stats_lock:
        stats_copy = {k: dict(v) for k, v in _stats.items()}
        skip_copy = dict(_capture_skips)
        obs_copy = dict(_obs_lane)
        gdi_copy = dict(_gdi_lane)
        log_copy = [dict(x) for x in list(_log_ring)[-30:]]
        lat_copy = [dict(x) for x in list(_latency_ring)]
        return {
            "uptime_s":     int(time.monotonic() - _START_TIME),
            "stats":        stats_copy,
            "capture_skip": skip_copy,
            "obs_lane":     obs_copy,
            "gdi_lane":     gdi_copy,
            "log":          log_copy,
            "latency_60":   lat_copy,
            "python":       sys.version.split()[0],
            "vision_model": VISION_MODEL,
            "coach_model":  COACH_MODEL,
            "api_key_ok":   key_ok,
            "ocr_stack_ok": ocr_ok,
        }
