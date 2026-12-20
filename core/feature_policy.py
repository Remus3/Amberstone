"""
core/feature_policy.py
Phase 1 Step 7 / 7.1 / Phase 2 Step 2 - Runtime feature policy matrix with hot-reload.

Public API
----------
  is_allowed(mode, feature) -> bool
    Returns True if the feature is "allow" for the given mode.
    Hot-reload: on each call the file mtime and size are checked cheaply; if
    changed, the file is reloaded.  If the reload fails, the last-known-good matrix
    is kept active.  Safe default is True (allow) for any failure.

  write_disabled_placeholder(mode, feature=None) -> None
    Writes a neutral policy-disabled placeholder to coaching artifact files.

  get_policy_state() -> dict
    Returns a compact snapshot of the current effective policy for MetricsCache.
    Keys: policy_source_status, policy_last_reload_ts, policy_last_warning,
          effective_decisions (nested dict of mode -> feature -> decision).
    Never raises. Called from MetricsCache background thread.

Phase 2 Step 2 hot-reload design
---------------------------------
  - _PolicyCache class owns the loaded matrix, last-known-good snapshot,
    file mtime, and status/warning state.
  - is_allowed() calls _cache._check_reload() on each invocation.
  - get_policy_state() also calls _cache._check_reload() (Phase 2 Step 2.1),
    so MetricsCache/OPS UI picks up changes in idle mode without waiting
    for a coach gate call.
  - _check_reload() compares the file's mtime and size to the cached pair.
    One caller reloads at a time (the cache's lock).
    - If unchanged: no read (one os.stat call only).
    - If changed: attempt reload; validate each decision value.
      - If valid: replace active matrix + last-known-good.
      - If invalid: keep last-known-good; record warning + "invalid_reload_retained" status.
        The same bytes are not parsed again until the file changes.
  - A file that exists but cannot be opened (a writer or scanner holds it) is
    not an invalid file: the same status, but the next call tries again.
  - File disappearance after a valid load: treated as reload failure ->
    last-known-good retained. A file that comes back is always read again.
  - Scope honesty: hot-reload is "next is_allowed() call sees new decision".
    It is a lazy pull model, not a push/subscribe model.
  - Warnings are last-one-wins (single string field, not a history list).

Python 3.9 compatible: no X|Y unions, no walrus, no match.
"""
from __future__ import annotations

import json
import logging
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional

from core.polled_json import atomic_write_text

_log = logging.getLogger("rc.feature_policy")

# -- Paths -----------------------------------------------------------------

_PROJECT_DIR = Path(__file__).parent.parent
_CONFIG_PATH = _PROJECT_DIR / "config" / "feature_flags.json"
_DATA_DIR    = _PROJECT_DIR / "data"

# SR coaching artifact lives at the project root (not in data/)
# This matches app/__init__.py: DATA_FILE = SCRIPT_DIR / "coaching_data.json"
_SR_ARTIFACT  = _PROJECT_DIR / "coaching_data.json"

# -- Constants -------------------------------------------------------------

_VALID_DECISIONS = {"allow", "disabled"}

# Known modes and their known features
_KNOWN_FEATURES: Dict[str, set] = {
    "sr":    {"live_coaching", "vod_record"},
    "aram":  {"live_coaching", "vod_record"},
    "arena": {"live_coaching", "vod_record"},
    "brawl": {"live_coaching", "vod_record"},
    "tft":   {"live_coaching", "tft_vision_analysis", "vod_record"},
}

# RM-637 (ADR-016): features whose safe default is "disabled", not "allow".
# OBS match recording is opt-in: absent, malformed or unknown -> off. Every
# other feature keeps the historical allow default.
_DEFAULT_OFF_FEATURES = frozenset({"vod_record"})

# Optional top-level queue allowlist for vod_record (a "_" metadata key, so
# the matrix validator skips it). Absent -> every queue of an opted-in mode.
_VOD_RECORD_QUEUES_KEY = "_vod_record_queues"

# -- Neutral placeholder payloads ------------------------------------------

_SR_DISABLED_PAYLOAD = {
    "mode": "game",
    "action": "COACHING DISABLED",
    "immediate": "Live coaching is currently disabled by policy.",
    "next": "", "wave": "", "objective": "", "fight_rule": "",
    "reset_item": "", "risk": "", "map": "", "log": [], "pregame": "",
    "win_pct": None,
}


def _disabled_payload_for(mode: str) -> dict:
    """The neutral disabled placeholder for an SR-family artifact, carrying
    THAT artifact's ``mode`` discriminator (RM-292a).

    ``core.coaching_payload.validate_coaching_payload`` dispatches on
    ``mode``: the SR payload's "game" routed a disabled aram / arena / brawl
    artifact to SrPayload. A fresh dict per call, so no write can mutate the
    shared SR constant."""
    return {**_SR_DISABLED_PAYLOAD, "mode": mode}


def _tft_coaching_disabled_payload() -> dict:
    """The disabled data/tft_coaching_data.json placeholder.

    RM-292 (d): derived from the shape authority
    (core.coaching_payload ``tft_advice_payload``: mode, action and the
    advice strings), not hand-copied. LANE 8 CYCLE 30 found the literal
    that lived here spelling ``god_pick`` as "carousel" - the third
    disagreeing spelling of one field. Imported lazily so ``is_allowed``
    never depends on pydantic: every policy caller treats an import failure
    here as "policy unavailable - allow". This payload is written every
    poll while TFT coaching is disabled, mid-game, so it carries no numeric
    key that could render as 0 over a live value."""
    from core.coaching_payload import tft_advice_payload
    return tft_advice_payload(action="COACHING DISABLED")

_TFT_LIVE_DISABLED_PAYLOAD = {
    "mode": "tft_live",
    "comp": "", "build": "", "buy": "", "sell": "", "keep": "",
    "augment_play": "", "loss": "", "unit_placement": "", "unit_swap": "",
    "augment_select": False, "stage_round": "", "level": 0, "hp": 0,
    "board_units": [], "bench_units": [], "shop_units": [],
    "traits_active": [], "augments": [],
}

# -- Policy status values ---------------------------------------------------

_STATUS_DEFAULT              = "default"           # no file; all-allow defaults
_STATUS_LOADED               = "loaded"            # file parsed and valid
_STATUS_LAST_KNOWN_GOOD      = "last_known_good"   # reloaded from previously good snapshot
_STATUS_INVALID_RELOAD       = "invalid_reload_retained"  # bad reload; prior good kept
_STATUS_MISSING              = "missing"           # file absent at startup


# -- _PolicyCache ----------------------------------------------------------

class _PolicyCache:
    """
    Holds the effective policy matrix and manages hot-reload.

    Hot-reload semantics (pull model):
      - _check_reload() is called from is_allowed() on each invocation.
      - mtime and size of config/feature_flags.json are compared to the cached pair.
      - If unchanged: no read.
      - If changed or file disappeared: attempt reload.
        - Valid reload: replaces _matrix, _lkg_matrix, updates status.
        - Invalid reload: keeps _lkg_matrix active, sets warning + invalid status.
        - Unreadable file: the same, and the next call tries again.
      - "last warning" is last-one-wins (single string, not a history list).
    """

    __slots__ = (
        "_last_warning",
        "_lkg_matrix",
        "_lock",
        "_matrix",
        "_mtime",
        "_path",
        "_reload_ts",
        "_size",
        "_status",
    )

    def __init__(self, path: Path) -> None:
        self._path         = path
        self._matrix:      Dict[str, Any] = {}
        self._lkg_matrix:  Dict[str, Any] = {}   # last-known-good
        self._lock         = threading.Lock()
        self._mtime:       float = -1.0   # -1.0: nothing read, so always reload
        self._size:        int   = -1
        self._status:      str   = _STATUS_DEFAULT
        self._reload_ts:   Optional[str] = None
        self._last_warning: Optional[str] = None
        self._initial_load()

    # -- Initial load ------------------------------------------------------

    def _initial_load(self) -> None:
        # Signature before read: an edit landing in between is then seen as a
        # change by the next call instead of being recorded as loaded.
        try:
            signature = self._signature()
            data, err = self._try_load()
        except (FileNotFoundError, NotADirectoryError):
            self._status = _STATUS_MISSING
            _log.info("feature_policy: %s not found - using safe defaults", self._path)
            return
        except OSError as exc:
            self._note_unreadable(exc)
            return
        self._mtime, self._size = signature
        if data is not None:
            self._matrix     = data
            self._lkg_matrix = data
            self._status     = _STATUS_LOADED
            self._reload_ts  = _utc_now()
            _log.info("feature_policy: loaded from %s", self._path)
        else:
            self._status      = _STATUS_INVALID_RELOAD
            self._last_warning = f"Initial load failed: {err}"
            _log.error("feature_policy: initial load failed: %s - using safe defaults", err)

    # -- Hot-reload --------------------------------------------------------

    def _check_reload(self) -> None:
        """Reload if the file changed. One stat call when it did not."""
        with self._lock:
            try:
                signature = self._signature()
                if signature == (self._mtime, self._size):
                    return  # unchanged
                data, err = self._try_load()
            except (FileNotFoundError, NotADirectoryError):
                self._note_missing()
                return
            except OSError as exc:
                self._note_unreadable(exc)
                return

            # Recorded for an invalid file too: the same bytes would fail again.
            self._matrix = self._lkg_matrix if data is None else data
            self._mtime, self._size = signature
            if data is not None:
                self._lkg_matrix   = data
                self._status       = _STATUS_LOADED
                self._reload_ts    = _utc_now()
                self._last_warning = None
                _log.info("feature_policy: hot-reloaded from %s", self._path)
            else:
                self._status       = _STATUS_INVALID_RELOAD
                self._last_warning = f"Hot-reload failed: {err} - retaining last-known-good"
                _log.warning("feature_policy: %s", self._last_warning)

    # -- Helpers -----------------------------------------------------------

    def _signature(self) -> tuple[float, int]:
        stat = self._path.stat()
        return stat.st_mtime, stat.st_size

    def _forget_signature(self) -> None:
        """Make the next call read the file, even if it returns unchanged."""
        self._mtime, self._size = -1.0, -1

    def _note_missing(self) -> None:
        """Keep the last valid policy, else the safe defaults, with no file."""
        self._forget_signature()
        if self._reload_ts is None:  # nothing valid was ever loaded
            self._status       = _STATUS_MISSING
            self._last_warning = None
        elif self._status != _STATUS_LAST_KNOWN_GOOD:
            self._status       = _STATUS_LAST_KNOWN_GOOD
            self._last_warning = "config/feature_flags.json missing at reload; retaining last-known-good"
            _log.warning("feature_policy: %s", self._last_warning)

    def _note_unreadable(self, exc: OSError) -> None:
        """Keep the policy and retry: the file is there but cannot be opened."""
        self._forget_signature()
        warning = (
            f"config/feature_flags.json unreadable ({type(exc).__name__});"
            " keeping the current policy and retrying"
        )
        self._status = _STATUS_INVALID_RELOAD
        if warning != self._last_warning:  # once per streak, not per call
            self._last_warning = warning
            _log.warning("feature_policy: %s", warning)

    def _try_load(self):
        """
        Parse and validate feature_flags.json.
        Returns (data_dict, None) on success, (None, error_str) on failure.
        Raises OSError when the file cannot be read: that says nothing about
        its content, so the caller must not treat it as invalid.
        """
        try:
            # utf-8-sig: PowerShell 5.1 -Encoding UTF8 writes a BOM, and the
            # boot validator (core/config_validator.py) accepts one.
            raw = json.loads(self._path.read_text(encoding="utf-8-sig"))
        except (ValueError, RecursionError) as exc:
            return None, f"JSON parse error: {exc}"

        if not isinstance(raw, dict):
            return None, "top-level value is not a JSON object"

        # Validate all present mode/feature/decision values
        for key, block in raw.items():
            if key.startswith("_"):
                continue  # metadata keys
            if key not in _KNOWN_FEATURES:
                # Unknown mode - warn but still accept (forward-compatible)
                _log.warning("feature_policy: unknown mode %r in config", key)
                continue
            if not isinstance(block, dict):
                return None, f"mode '{key}' block is not an object"
            for feat, dec in block.items():
                if feat not in _KNOWN_FEATURES.get(key, set()):
                    _log.warning("feature_policy: unknown feature %r in mode %r", feat, key)
                    continue
                # str check first: a JSON list / object is unhashable, and the
                # TypeError would escape _try_load (S144-P-1245).
                if not isinstance(dec, str) or dec not in _VALID_DECISIONS:
                    return None, (
                        f"invalid decision {dec!r} for {key}.{feat}"
                        f" (expected 'allow' or 'disabled')"
                    )
        return raw, None

    # -- Policy state snapshot ---------------------------------------------

    def get_policy_state(self) -> Dict[str, Any]:
        """
        Return a compact snapshot of effective policy for MetricsCache.
        Never raises. Called from MetricsCache background thread.

        Keys:
          policy_source_status  : str - one of the _STATUS_* values
          policy_last_reload_ts : str | None - ISO-8601 UTC of last successful load
          policy_last_warning   : str | None - last warning text (last-one-wins)
          effective_decisions   : dict - {mode: {feature: "allow"|"disabled"}}
        """
        try:
            decisions: Dict[str, Dict[str, str]] = {}
            for mode, features in _KNOWN_FEATURES.items():
                decisions[mode] = {}
                block = self._matrix.get(mode)
                for feat in sorted(features):
                    default = "disabled" if feat in _DEFAULT_OFF_FEATURES else "allow"
                    if isinstance(block, dict):
                        dec = block.get(feat)
                        if dec in _VALID_DECISIONS:
                            decisions[mode][feat] = dec
                        else:
                            decisions[mode][feat] = default  # safe default
                    else:
                        decisions[mode][feat] = default  # safe default

            return {
                "policy_source_status":  self._status,
                "policy_last_reload_ts": self._reload_ts,
                "policy_last_warning":   self._last_warning,
                "effective_decisions":   decisions,
            }
        except Exception as exc:  # noqa: BLE001
            return {
                "policy_source_status":  "error",
                "policy_last_reload_ts": None,
                "policy_last_warning":   str(exc),
                "effective_decisions":   {},
            }


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


# -- Module-level cache singleton ------------------------------------------

_cache = _PolicyCache(_CONFIG_PATH)


def _reload(path: Optional[Path] = None) -> None:
    """
    Force-replace the module-level cache. For testing only.
    In production, hot-reload happens automatically on file change.
    """
    global _cache
    _cache = _PolicyCache(path or _CONFIG_PATH)


# -- Public API ------------------------------------------------------------

def is_allowed(mode: str, feature: str) -> bool:
    """
    Return True if the feature is "allow" for the given mode.

    Hot-reload: checks file mtime and size on each call; reloads if changed.
    Safe default: True (allow) for unknown mode/feature/malformed value or any error.

    Parameters
    ----------
    mode : str
        "sr" | "aram" | "arena" | "brawl" | "tft".
    feature : str
        "live_coaching" | "tft_vision_analysis" | "vod_record"
        (vod_record is default-OFF: see _DEFAULT_OFF_FEATURES).

    """
    try:
        _cache._check_reload()
    except Exception:  # noqa: BLE001
        pass  # reload errors are non-fatal; proceed with cached matrix

    default = feature not in _DEFAULT_OFF_FEATURES
    mode_key = str(mode or "").lower().strip()

    if mode_key not in _KNOWN_FEATURES:
        if not default:
            return False
        _log.warning("feature_policy: unknown mode %r - defaulting to allow", mode_key)
        return True

    if feature not in _KNOWN_FEATURES[mode_key]:
        _log.warning(
            "feature_policy: unknown feature %r for mode %r - defaulting to allow",
            feature, mode_key,
        )
        return True

    mode_block = _cache._matrix.get(mode_key)
    if not isinstance(mode_block, dict):
        return default

    decision = mode_block.get(feature)
    if decision is None:
        return default

    if decision not in _VALID_DECISIONS:
        _log.warning(
            "feature_policy: malformed decision %r for %s.%s - defaulting to %s",
            decision, mode_key, feature, "allow" if default else "disabled",
        )
        return default

    return decision == "allow"


def vod_record_allowed(mode: Any, queue_id: Any) -> bool:
    """RM-637 (ADR-016): True only when ``mode`` explicitly allows
    ``vod_record`` AND, if the top-level ``_vod_record_queues`` list is
    present, ``queue_id`` is in it. Default OFF; never raises."""
    try:
        if not is_allowed(str(mode or ""), "vod_record"):
            return False
        queues = _cache._matrix.get(_VOD_RECORD_QUEUES_KEY)
        if queues is None:
            return True
        if not isinstance(queues, list):
            return False
        if queue_id is None or isinstance(queue_id, bool):
            return False
        try:
            q = int(queue_id)
        except (TypeError, ValueError):
            return False
        return any(isinstance(x, int) and not isinstance(x, bool) and x == q
                   for x in queues)
    except Exception:  # noqa: BLE001
        return False


def get_policy_state() -> Dict[str, Any]:
    """
    Return compact effective policy snapshot for MetricsCache.
    Never raises. Safe to call from any thread.

    Phase 2 Step 2.1: also calls _check_reload() so that MetricsCache/OPS
    policy visibility picks up file changes without requiring any worker or
    coach gate path (is_allowed) to fire first.  This makes policy state
    current in idle/client mode.
    """
    try:
        _cache._check_reload()
    except Exception:  # noqa: BLE001
        pass  # non-fatal; proceed with cached state
    try:
        return _cache.get_policy_state()
    except Exception as exc:  # noqa: BLE001
        return {
            "policy_source_status":  "error",
            "policy_last_reload_ts": None,
            "policy_last_warning":   str(exc),
            "effective_decisions":   {},
        }


def write_disabled_placeholder(mode: str, feature: Optional[str] = None,
                               artifact_root: Optional[Path] = None) -> None:
    """
    Write a neutral policy-disabled placeholder to coaching artifact files.

    artifact_root: optional test-only override for the output root directories.
      When None (default): writes to the real production paths (_PROJECT_DIR
      and _DATA_DIR) - production behavior is fully preserved.
      When set: sr artifact -> artifact_root/coaching_data.json;
                data/* artifacts -> artifact_root/data/<name>.
      Tests should always pass artifact_root pointing to a temp directory.
      No runtime code path sets this parameter.

    Feature-specific for TFT:
      mode="tft", feature="live_coaching"       -> tft_coaching_data.json only
      mode="tft", feature="tft_vision_analysis" -> tft_live_data.json only
      mode="tft", feature=None                  -> both TFT artifacts

    Non-fatal. Does not affect GameEnvelope or worker state authority.
    """
    mode_key = str(mode or "").lower().strip()
    # Resolve output paths: use override root for tests, live paths for production.
    if artifact_root is not None:
        _sr   = Path(artifact_root) / "coaching_data.json"
        _data = Path(artifact_root) / "data"
    else:
        _sr   = _SR_ARTIFACT
        _data = _DATA_DIR
    try:
        if mode_key == "sr":
            _write_json(_sr, _SR_DISABLED_PAYLOAD)
        elif mode_key == "aram":
            _write_json(_data / "aram_coaching_data.json", _disabled_payload_for("aram"))
        elif mode_key == "arena":
            _write_json(_data / "arena_coaching_data.json", _disabled_payload_for("arena"))
        elif mode_key == "brawl":
            _write_json(_data / "brawl_coaching_data.json", _disabled_payload_for("brawl"))
        elif mode_key == "tft":
            if feature is None or feature == "live_coaching":
                _write_json(_data / "tft_coaching_data.json",
                            _tft_coaching_disabled_payload())
            if feature is None or feature == "tft_vision_analysis":
                _write_json(_data / "tft_live_data.json",
                            _TFT_LIVE_DISABLED_PAYLOAD)
        else:
            _log.warning("feature_policy: write_disabled_placeholder: unknown mode %r", mode_key)
    except Exception as exc:  # noqa: BLE001
        _log.error(
            "feature_policy: write_disabled_placeholder(%r, %r) failed: %s",
            mode_key, feature, exc,
        )


def _write_json(path: Path, data: dict) -> None:
    """Atomically write a JSON file. Parent dir is created if absent."""
    try:
        atomic_write_text(path, json.dumps(data, indent=2))
    except Exception as exc:  # noqa: BLE001
        _log.error("feature_policy: _write_json(%s) failed: %s", path, exc)
