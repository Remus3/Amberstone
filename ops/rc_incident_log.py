"""Structured incident logging for the self-monitor.

ops/rc_incident_log.py

Structured incident logging for the Amberstone self-monitor.
Writes newline-delimited JSON to ops/runtime/incident_log.jsonl.
Maintains a rolling summary file readable by Claude at session start.

Log entry schema:
  ts          ISO-8601 UTC timestamp
  severity    DEBUG | INFO | WARN | ERROR | CRITICAL
  subsystem   app | supervisor | monitor | validator | deploy | coach | tft | lcu
  trigger     what caused this entry (heartbeat_stale, api_timeout, etc.)
  action      what the monitor did (none, thread_restart, hot_reload, app_restart, etc.)
  result      ok | failed | skipped | pending
  duration_ms how long the action took (-1 if not applicable)
  detail      optional human-readable note
  run_id      optional: run_id of the app process that triggered this entry

Phase 0.3 changes:
  [5] threading.Lock added - all mutations to _recent, _append_line, write_summary,
      and purge_old are serialized. IncidentLog is now safe for concurrent calls from
      the SelfMonitor-Main and SelfMonitor-Cmd threads, and from the supervisor thread.
  [4] run_id added to every log entry when supplied via IncidentLog(run_id=...) or
      via record(run_id=...) override.
"""
from __future__ import annotations

import json
import logging
import threading
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any, Dict, Optional

from core.log_rotation import DEFAULT_MAX_BYTES
from core.polled_json import atomic_write_bytes, atomic_write_json

_log = logging.getLogger(__name__)

# -- Constants ----------------------------------------------------------------

SEVERITIES = ("DEBUG", "INFO", "WARN", "ERROR", "CRITICAL")
SUBSYSTEMS  = ("app", "supervisor", "monitor", "validator", "deploy", "coach", "tft", "lcu")
ACTIONS     = ("none", "health_check", "thread_restart", "panel_rebuild",
               "hot_reload", "app_restart", "rollback", "monitor_on",
               "monitor_off", "monitor_pause", "monitor_resume")
RESULTS     = ("ok", "failed", "skipped", "pending")


TRIGGER_MAX_CHARS = 200  # S144-T-2119: `trigger` is caller text, now capped
DETAIL_MAX_CHARS = 300

# S144-T-2116: a crash can leave a run of NUL bytes where an append was due
# (the file grew before the data landed); the next append then follows the
# NULs on the same line. These are stripped from a line's edges before it is
# parsed, and a line of nothing but these is blank.
_LINE_PAD = b"\x00 \t\r\n\x0b\x0c"


def _utc() -> str:
    return datetime.now(timezone.utc).isoformat()


def _require_int(name: str, value: object) -> None:
    """S144-T-2121: refuse a knob that is not an int (a bool is refused too).

    Raises:
        TypeError: `value` is a bool or not an int.

    """
    if isinstance(value, bool) or not isinstance(value, int):
        msg = f"{name} must be an int, got {type(value).__name__} {value!r}"
        raise TypeError(msg)


def _as_duration_ms(value: object) -> int:
    """S144-T-2119: an int duration, or -1 for a value int() refuses.

    None, a non-numeric str, NaN and inf raised out of record() before; the
    entry is still worth keeping, so the duration reads "not applicable".
    """
    try:
        return int(value)  # type: ignore[call-overload]
    except (TypeError, ValueError, OverflowError):
        return -1


def _parse_line(raw: bytes) -> tuple[bytes, dict[str, Any] | None]:
    """Split one stored line into (clean bytes, entry or None).

    S144-T-2116 / S144-T-2118: works on bytes, so one byte that is not UTF-8
    makes only ITS line malformed instead of failing the whole read; NUL
    padding and whitespace are stripped from the edges. The entry is None for
    anything that is not a JSON object (RecursionError: a line of deeply
    nested brackets).
    """
    clean = raw.strip(_LINE_PAD)
    if not clean:
        return clean, None
    try:
        entry = json.loads(clean.decode("utf-8"))
    except (ValueError, RecursionError):  # UnicodeDecodeError is a ValueError
        return clean, None
    return clean, entry if isinstance(entry, dict) else None


def _atomic_write(path: Path, data: Any) -> None:
    # RM-261: per-writer scratch, fsync, WinError 5 retry, scratch cleanup.
    # Importable here: rc_supervisor puts the repo root on sys.path before it
    # imports this module, and core.polled_json is stdlib-only.
    atomic_write_json(path, data, indent=2)


def read_summary(runtime_dir: Path) -> Dict[str, Any]:
    """Read the summary `IncidentLog.write_summary` produces (RM-193).

    The file had a writer and no reader; GET /api/incidents/summary serves
    this. Absent or unreadable -> {"available": False}, never an exception.
    """
    path = Path(runtime_dir) / "incident_summary.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"available": False}
    if not isinstance(data, dict):
        return {"available": False}
    return {"available": True, **data}


class IncidentLog:
    """
    Thread-safe structured incident logger.

    Thread safety (Phase 0.3):
      A single threading.Lock serialises all state mutations:
        - _recent list append / trim
        - _append_line (file write)
        - write_summary (file write + reads)
        - purge_old (file rewrite)

      The lock is non-reentrant but all public methods acquire it independently
      and do not call each other while holding it, so there is no deadlock risk.

      Callers from different threads (SelfMonitor-Main, SelfMonitor-Cmd, supervisor
      main loop) may call record() concurrently - they will serialise at the lock.

    run_id context (Phase 0.3):
      - Set at construction time via run_id= parameter (populated by supervisor from
        the adopted/owned app run_id).
      - Can be overridden per-call via record(run_id=...).
      - Written to every entry where it is non-empty.
    """

    def __init__(
        self,
        runtime_dir:    Path,
        retention_days: int          = 7,
        run_id:         Optional[str] = None,
        max_bytes:      int          = DEFAULT_MAX_BYTES,
    ) -> None:
        # RM-161. `_purge_old_locked` keeps only entries newer than
        # `now - timedelta(days=retention_days)`, so a non-positive window is
        # empty or inverted and the purge erases the whole incident log
        # instead of bounding it. The value is not code: `rc_supervisor.py`
        # reads it out of `config/self_monitor_profile.json`, so a typo in a
        # config file reaches here. Reject it BEFORE any state or directory
        # is created; the frozen caller wraps this construction in a
        # non-fatal handler, so the cost is an unstarted monitor plus a log
        # line, never a crash and never a wiped log.
        # S144-T-2121: an int, never a bool / float / str. NaN and inf passed
        # the `<= 0` test: NaN retention made every purge raise inside a
        # catch-all (no purge, ever), NaN max_bytes rewrote the whole file on
        # every append. Both checked before any side effect.
        _require_int("retention_days", retention_days)
        _require_int("max_bytes", max_bytes)
        if retention_days <= 0:
            raise ValueError(
                f"retention_days must be > 0, got {retention_days!r} - a "
                "window at or before now matches no entry, so the purge "
                "would delete the entire incident log instead of trimming it"
            )
        # S144-Q-123: the byte cap `_enforce_size_cap_locked` applies on
        # every append. Same reject-before-side-effect rule as above.
        if max_bytes <= 0:
            raise ValueError(
                f"max_bytes must be > 0, got {max_bytes!r} - a cap at or "
                "below zero would trim the incident log on every append"
            )
        self.runtime_dir    = Path(runtime_dir)
        self.log_file       = self.runtime_dir / "incident_log.jsonl"
        self.summary_file   = self.runtime_dir / "incident_summary.json"
        self.retention_days = retention_days
        self.max_bytes      = max_bytes
        self._run_id        = run_id or ""         # context run_id for all entries
        self._session_id    = ""                   # populated by set_process_identity
        self._recent: list[Dict[str, Any]] = []    # in-memory last 50 entries
        self._lock          = threading.Lock()     # serialises ALL state mutations
        self.runtime_dir.mkdir(parents=True, exist_ok=True)
        # S144-Q-123: the only other `purge_old` caller is the self-monitor
        # tick, which returns early while its profile says enabled=false - so
        # with the monitor off the age retention never ran (live log measured
        # 2026-11-08: 3.8 MB, 2026-04-13 onward, under a 7-day window). The
        # supervisor builds this object on every start, so purge here too.
        with self._lock:
            self._purge_old_locked()

    def set_run_id(self, run_id: str) -> None:
        """Update the context run_id. Kept for backward compat; prefer set_process_identity."""
        with self._lock:
            self._run_id = run_id or ""

    def set_process_identity(self, run_id: str, session_id: str = "") -> None:
        """
        Set both run_id and session_id from the adopted/owned process identity.
        Called by supervisor after the first healthy heartbeat establishes owned identity.
        All subsequent entries include run_id and session_id when non-empty.
        """
        with self._lock:
            self._run_id     = run_id     or ""
            self._session_id = session_id or ""

    # -- Public API ------------------------------------------------------------

    def record(
        self,
        severity:    str,
        subsystem:   str,
        trigger:     str,
        action:      str           = "none",
        result:      str           = "ok",
        duration_ms: int           = -1,
        detail:      str           = "",
        run_id:      Optional[str] = None,   # per-call override; falls back to self._run_id
    ) -> Dict[str, Any]:
        """Append one structured entry. Returns the entry dict. Thread-safe.

        Never raises for a bad field: `trigger` / `detail` become capped
        text, a `duration_ms` int() refuses becomes -1 (S144-T-2119).
        """
        entry: Dict[str, Any] = {
            "ts":          _utc(),
            "severity":    severity  if severity  in SEVERITIES else "INFO",
            "subsystem":   subsystem if subsystem in SUBSYSTEMS  else "app",
            "trigger":     str(trigger)[:TRIGGER_MAX_CHARS],
            "action":      action    if action    in ACTIONS     else "none",
            "result":      result    if result    in RESULTS     else "ok",
            "duration_ms": _as_duration_ms(duration_ms),
            "detail":      str(detail)[:DETAIL_MAX_CHARS],
        }

        with self._lock:
            # S144-T-2120: run_id and session_id are read under ONE acquire, so
            # a concurrent set_process_identity cannot pair one identity's
            # run_id with the other's session_id. Then append and trim.
            effective_run_id = run_id if run_id is not None else self._run_id
            if effective_run_id:
                entry["run_id"] = str(effective_run_id)
            if self._session_id:
                entry["session_id"] = str(self._session_id)
            self._append_line_locked(entry)
            self._recent.append(entry)
            if len(self._recent) > 50:
                self._recent = self._recent[-50:]
        return entry

    def write_summary(self, monitor_state: Optional[Dict[str, Any]] = None) -> None:
        """Rewrite the summary file. Thread-safe."""
        with self._lock:
            all_entries = self._load_recent_entries_locked(hours=24)
            recent_copy = list(self._recent[-20:])

        recent_errors = [e for e in all_entries if e.get("severity") in ("WARN", "ERROR", "CRITICAL")]
        counts: Dict[str, int] = {}
        for e in all_entries:
            k = f"{e.get('subsystem','?')}.{e.get('trigger','?')}"
            counts[k] = counts.get(k, 0) + 1

        summary: Dict[str, Any] = {
            "generated_at":    _utc(),
            "last_24h_count":  len(all_entries),
            "error_count_24h": len(recent_errors),
            "top_triggers":    sorted(counts.items(), key=lambda x: -x[1])[:10],
            "last_errors":     recent_errors[-10:],
            "last_50_entries": recent_copy,
        }
        if monitor_state:
            summary["monitor_state"] = monitor_state

        try:
            _atomic_write(self.summary_file, summary)
        except Exception as exc:  # noqa: BLE001
            # RM-193: was `pass`, so a failed write left no trace anywhere.
            _log.warning("incident summary write failed: %s", exc)

    def purge_old(self) -> int:
        """Delete log entries older than retention_days. Thread-safe. Returns lines removed."""
        with self._lock:
            return self._purge_old_locked()

    # -- Internal (call only while holding self._lock) --------------------------

    def _append_line_locked(self, entry: Dict[str, Any]) -> None:
        """Append one JSON line to the log file. Caller must hold self._lock.

        S144-T-2119: ensure_ascii, so a lone surrogate in `detail` is escaped
        instead of raising UnicodeEncodeError (the entry used to vanish) and
        the file stays 7-bit; a failed write is logged, never raised. Binary
        append writes LF on every OS (RM-481). S144-T-2117: when the file
        does not end in LF (a torn append, or NUL padding from a crash) the
        new entry starts its own line instead of turning that one malformed.
        """
        line = (json.dumps(entry, ensure_ascii=True) + "\n").encode("ascii")
        try:
            self.log_file.parent.mkdir(parents=True, exist_ok=True)
            with self.log_file.open("a+b") as f:
                if f.seek(0, 2) > 0:
                    f.seek(-1, 2)
                    if f.read(1) != b"\n":
                        line = b"\n" + line
                f.write(line)
        except OSError as exc:
            # Never let logging crash the monitor, but leave a trace.
            _log.warning("incident log append failed: %s", exc)
            return
        self._enforce_size_cap_locked()

    def _enforce_size_cap_locked(self) -> None:
        """S144-Q-123: keep the file at or under `max_bytes`. Caller holds lock.

        Over the cap: the age purge first (stale rows go before any fresh
        one), then, if still over, the oldest lines go until the file is at or
        under HALF the cap, so the next appends do not rewrite again. The
        tail reader (`core/metrics_cache.py`) and the 24 h summary read only
        the newest rows, so dropping the oldest is safe for both. Never raises.
        """
        try:
            if self.log_file.stat().st_size <= self.max_bytes:
                return
            self._purge_old_locked()
            data = self.log_file.read_bytes()
        except OSError:
            return
        if len(data) <= self.max_bytes:
            return
        budget = self.max_bytes // 2
        kept: list[bytes] = []
        total = 0
        for line in reversed(data.splitlines(keepends=True)):
            # The newest row always survives, even one wider than the budget
            # (a row is bounded but not small, and a hand-seeded line need
            # not be bounded at all).
            if kept and total + len(line) > budget:
                break
            kept.append(line)
            total += len(line)
        kept.reverse()
        try:
            atomic_write_bytes(self.log_file, b"".join(kept))
        except Exception as exc:  # noqa: BLE001
            _log.warning("incident log trim failed: %s", exc)

    def _read_log_locked(self, what: str) -> bytes | None:
        """Return the log's bytes, or None when absent / unreadable. Caller holds lock."""
        try:
            return self.log_file.read_bytes()
        except FileNotFoundError:
            return None
        except OSError as exc:
            _log.warning("incident log %s read failed: %s", what, exc)
            return None

    def _load_recent_entries_locked(self, hours: int = 24) -> list[Dict[str, Any]]:
        """Load entries from last N hours from the .jsonl file. Caller must hold lock.

        S144-T-2118: line by line on bytes - one byte that is not UTF-8 used
        to fail the whole read, so the summary reported zero entries.
        """
        data = self._read_log_locked("summary")
        if data is None:
            return []
        cutoff = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()
        entries: list[Dict[str, Any]] = []
        for raw in data.split(b"\n"):
            entry = _parse_line(raw)[1]
            if entry is None:
                continue
            ts = entry.get("ts", "")
            if isinstance(ts, str) and ts >= cutoff:
                entries.append(entry)
        return entries

    def _purge_old_locked(self) -> int:
        """Rewrite log file keeping only entries within retention window. Caller must hold lock.

        Returns the rows removed - 0 when the rewrite failed (it is logged),
        so a refused write never reports rows as gone. Malformed lines are
        kept (an entry with no "ts", or a non-str one, counts as malformed).
        S144-T-2118: one byte that is not UTF-8 used to disable the purge for
        good. S144-T-2116: NUL padding from a crash is stripped, so the entry
        behind it is parsed and ages out like any other, and the file is
        rewritten for that repair even when no row is stale.
        """
        data = self._read_log_locked("purge")
        if data is None:
            return 0
        cutoff_ts = (datetime.now(timezone.utc) -
                     timedelta(days=self.retention_days)).isoformat()
        kept: list[bytes] = []
        removed = 0
        repaired = False
        for raw in data.split(b"\n"):
            clean, entry = _parse_line(raw)
            if b"\x00" in raw and clean != raw:
                repaired = True
            if not clean:
                continue
            ts = entry.get("ts", "9999") if entry is not None else None
            if isinstance(ts, str) and ts < cutoff_ts:
                removed += 1
            else:
                kept.append(clean)
        if not (removed or repaired):
            return 0
        try:
            # S144-Q-123: atomic (scratch + replace) - metrics_cache
            # tail-reads this file from another process mid-rewrite.
            atomic_write_bytes(self.log_file, b"".join(ln + b"\n" for ln in kept))
        except OSError as exc:
            _log.warning("incident log purge failed: %s", exc)
            return 0
        return removed
