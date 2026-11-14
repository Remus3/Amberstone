"""
core/coaching_timestamps.py
Phase 3 Step 1 -- Per-mode coaching timestamp writer.

Writes ops/runtime/coaching_ts_<mode>.json after each successful coaching
payload write for a given mode.  Consumed by MetricsCache to compute the
most recent successful coaching timestamp across all modes.

Design rules:
  - One artifact per mode under ops/runtime/ so writers never contend on
    a shared file.
  - Atomic write via core.polled_json (per-writer scratch file, then rename).
  - Non-fatal: write_coaching_ts never raises and returns True only when the
    artifact was written.  A write failure logs ONE WARNING per mode (a
    persistent failure otherwise freezes MetricsCache last_coaching_ts while
    coaching keeps working, with nothing in an INFO log to say why), repeats
    log at DEBUG, and the first success after a failure logs INFO.
  - Only called on SUCCESSFUL coaching payload writes; never on
    status/error/timeout/disabled-placeholder writes.
  - No Tk.  No thread of its own (a lock guards the per-mode failure state,
    because each coach calls in from its own thread).  No GameEnvelope touch.
  - Python 3.9 compatible.

Artifact path: ops/runtime/coaching_ts_<mode>.json
Artifact shape: {"ts": "<ISO-8601 UTC>", "mode": "<mode>"}

True-audit s144 cycle 431 (S144-T-1532..1537): failure visibility and the
bool return; runtime_dir resolved inside the non-fatal contract and an empty
override refused (it used to resolve to the CWD); str subclasses normalised
through the base str methods; the mode set made immutable and pinned against
the reader's own tuple (tests/test_coaching_timestamps_true_audit_s144t1532.py).
"""
from __future__ import annotations

import json
import logging
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from core.polled_json import atomic_write_text

_log = logging.getLogger("rc.coaching_ts")

_PROJECT_DIR = Path(__file__).parent.parent
_RUNTIME_DIR = _PROJECT_DIR / "ops" / "runtime"

# Valid mode keys -- one artifact per mode.  Must equal the mode tuple in
# core.metrics_cache MetricsCache._read_last_coaching_ts, which is the only
# reader; an artifact for a mode it does not list is never published.
_VALID_MODES = frozenset({"sr", "aram", "arena", "brawl", "tft"})

# Modes whose most recent write attempt failed.  Drives the WARNING-once /
# INFO-on-recovery logging; guarded because the coaches run on their own
# threads.
_failing_modes: set = set()
_state_lock = threading.Lock()

# Longest slice of an unknown mode echoed into a DEBUG line.
_MODE_ECHO_MAX = 40


def _mode_key(mode: Any) -> Optional[str]:
    """The normalised mode key, or None when `mode` is not a valid mode.

    str.lower / str.strip are called through the BASE type, so a str subclass
    cannot route the call to an override that raises or returns a non-str
    (either used to escape the non-fatal contract), and the key is always a
    plain str.  The type test reads type(), not isinstance(): an object can
    claim `__class__ = str` and pass isinstance, then make str.lower raise.
    """
    if not issubclass(type(mode), str):
        _log.debug("coaching_ts: non-str mode of type %s -- skipped",
                   type(mode).__name__)
        return None
    key = str.strip(str.lower(mode))
    if key not in _VALID_MODES:
        _log.debug("coaching_ts: unknown mode %r -- skipped",
                   key[:_MODE_ECHO_MAX])
        return None
    return key


def _resolve_runtime_dir(runtime_dir: Any) -> Path:
    """The directory to write into; raises on an unusable override.

    The caller runs this inside its non-fatal handler.  An empty override
    (`""`, or a PathLike whose __fspath__ is empty) is refused rather than
    resolved: Path("") is Path("."), which wrote the artifact into the
    process CWD.  A non-path type raises TypeError in os.fspath, and bytes
    (which os.fspath passes through) raise TypeError in Path().
    """
    if runtime_dir is None:
        return _RUNTIME_DIR
    raw = os.fspath(runtime_dir)
    if raw == "":
        raise ValueError("runtime_dir is empty")
    return Path(raw)


def _note_failure(mode_key: str, exc: BaseException) -> None:
    with _state_lock:
        first = mode_key not in _failing_modes
        _failing_modes.add(mode_key)
    if first:
        _log.warning(
            "coaching_ts: write failed for mode %r (%s: %s); "
            "last_coaching_ts reads stale for this mode until a write "
            "succeeds", mode_key, type(exc).__name__, exc)
    else:
        _log.debug("coaching_ts: write failed for mode %r (%s: %s)",
                   mode_key, type(exc).__name__, exc)


def _note_success(mode_key: str) -> None:
    with _state_lock:
        recovered = mode_key in _failing_modes
        _failing_modes.discard(mode_key)
    if recovered:
        _log.info("coaching_ts: write for mode %r succeeded again", mode_key)


def write_coaching_ts(mode: str,
                      runtime_dir: Optional[Path] = None) -> bool:
    """
    Write a per-mode coaching timestamp artifact after a successful coaching write.

    Parameters
    ----------
    mode : str
        "sr" | "aram" | "arena" | "brawl" | "tft" (case and surrounding
        whitespace are ignored).
    runtime_dir : Path, optional
        Override for ops/runtime/ (test seam only).  A str or PathLike; an
        empty one is refused, never read as the CWD.

    Returns
    -------
    bool
        True when the artifact was written; False when the mode is not a
        valid mode or the write failed.

    Never raises.  A skipped mode logs at DEBUG.  A write failure logs one
    WARNING per mode, then DEBUG for repeats, and the first success after a
    failure logs INFO, so a persistent failure is visible once in the
    normal log without flooding it.

    """
    mode_key = _mode_key(mode)
    if mode_key is None:
        return False
    try:
        ts_file = _resolve_runtime_dir(runtime_dir) / f"coaching_ts_{mode_key}.json"
        atomic_write_text(
            ts_file,
            json.dumps({
                "ts":   datetime.now(timezone.utc).isoformat(),
                "mode": mode_key,
            }),
        )
    except Exception as exc:  # noqa: BLE001
        # Deliberately broad: callers have no other failure channel (every
        # call site wraps this in its own `except Exception: pass`), so an
        # unexpected error must be logged HERE or it is never seen.
        _note_failure(mode_key, exc)
        return False
    _note_success(mode_key)
    return True
