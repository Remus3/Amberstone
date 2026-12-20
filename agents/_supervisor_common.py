"""Internal: shared constants, leaf helpers, and the module logger for
the Phase 3 supervisor.

Behavior-preserving split (s243) of agents/supervisor.py - see that
module's split note. Leaf module: depends only on the stdlib and
core.local_hosts, core.log_rotation, core.log_scrub and core.polled_json
(each stdlib-only). Do NOT add
imports of agents.supervisor / _supervisor_http / _supervisor_ephemeral
here - that would create a cycle. The public surface is re-exported by
agents.supervisor; import from there (not this module) in tests/callers.
"""
from __future__ import annotations

import json
import logging
import os
import re
import socket
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from core import local_hosts as _local_hosts
from core import log_rotation
from core.jsonl_append import append_lines
from core.log_rotation import LFRotatingFileHandler
from core.log_scrub import MAX_LINE_CHARS, ScrubFilter, install_scrub_filter
from core.polled_json import atomic_write_text, remove_if_holds


_PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _env_port(name: str, default: int) -> int:
    """Read an int port from the environment, falling back to ``default``.

    RM-170 (2026-08-06): the ports and the state dir are env-overridable so a
    test can spawn a supervisor on FREE ports with a throwaway state dir while
    a live Phase 3 supervisor still holds :8890/:8891. The DEFAULTS are
    unchanged, so the live supervisor (which sets none of these) behaves
    exactly as before. A malformed value falls back to the default rather than
    crashing the daemon at import time.

    Status (2026-10-31 launcher cutover): the RC-Phase3-Supervisor task that
    held those ports when RM-170 was written is unregistered (docs/OPERATIONS.md,
    "Moved to the app"); the rc-shell service host runs ``-m agents.supervisor``
    now, dev profile only (ops/launcher/services.json, ``phase3_supervisor``).
    The ports and the reason to override them are unchanged.

    S144-T-1271: a value outside 1..65535 is malformed too. ``70000`` reached
    ``bind`` as an OverflowError the preflight does not catch, and ``0``
    passed the preflight and bound a random port nothing could find.
    """
    raw = os.environ.get(name)
    if not raw:
        return default
    try:
        port = int(raw)
    except (TypeError, ValueError):
        return default
    return port if 0 < port <= 65535 else default


# RM-170: overriding STATE_DIR relocates the lockfile, the lockfile sentinel,
# the orphan-tmp reap glob AND the resolved_decisions.json load together, which
# is exactly the set a hermetic supervisor test has to move as a unit.
STATE_DIR = Path(os.environ.get("RC_PHASE3_STATE_DIR") or (_PROJECT_ROOT / "agents" / "state"))
LOCKFILE = STATE_DIR / "lockfile"
WEB_ROOT = _PROJECT_ROOT / "web"
# RM-812: a non-empty RC_PHASE3_LOG_DIR relocates logs/agents/ - supervisor.log
# (built at import below), agent<N>.log and task-<id>.log (the ephemeral spawn
# and _run_deterministic) - as a unit, read at IMPORT like STATE_DIR above. The
# test suites set it before anything imports this module, so neither an
# in-process spawn nor a supervisor child a test starts writes the live logs.
LOG_DIR_ENV = "RC_PHASE3_LOG_DIR"


def _resolve_log_root(environ=os.environ) -> Path:
    """logs/agents/, or a non-empty ``RC_PHASE3_LOG_DIR``."""
    raw = (environ.get(LOG_DIR_ENV) or "").strip()
    return Path(raw) if raw else _PROJECT_ROOT / "logs" / "agents"


LOG_ROOT = _resolve_log_root()

# S144-Q-123 (RM-718 residue): the size cap on LOG_ROOT/agent<N>.log. Nothing
# else bounds those files - core/log_retention sweeps only the top-level
# logs/*.log* and prune_task_logs only ages out task-*.log - and agent6.log was
# measured at 2,078,244 B (15,811 rows since 2026-04-22) on 2026-11-08. Read at
# call time, so a test can lower it.
AGENT_LOG_MAX_BYTES = log_rotation.DEFAULT_MAX_BYTES
AGENT_LOG_BACKUPS = log_rotation.DEFAULT_BACKUP_COUNT


def _rotate_agent_log(path: Path) -> str:
    """Rotate an agent log BEFORE an append when it is at or over the cap.

    Returns the one-line refusal note to write ahead of the row when the
    rotation is refused (another process holds the file), else "". Recovers a
    crashed rotation's scratch even under the cap (this is the writer's open).
    Never raises: a failing cap must not cost a task its row.
    """
    try:
        log_rotation.recover_orphans(path, AGENT_LOG_BACKUPS)
        try:
            oversize = path.stat().st_size >= AGENT_LOG_MAX_BYTES
        except OSError:
            return ""
        if not oversize:
            return ""
        err = log_rotation.try_rotate(path, AGENT_LOG_BACKUPS)
        return "" if err is None else log_rotation.refusal_note(path, err)
    except Exception:  # noqa: BLE001 - the cap is best effort; the row is not
        return ""


def append_agent_log(path: Path, text: str) -> None:
    """Append ``text`` (one or more LF-terminated rows) to an agent<N>.log.

    The one writer for the per-agent rollup logs (agents/supervisor.py
    _run_deterministic, agents/_supervisor_ephemeral.py spawn_ephemeral_llm):
    creates the dir, rotates at AGENT_LOG_MAX_BYTES keeping AGENT_LOG_BACKUPS
    generations, then appends LF rows, ending a half-written last line first.
    Only the open / write can raise, as the plain appends it replaces did.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    note = _rotate_agent_log(path)
    append_lines(path, note + text)


# CAUTION: these resolve at IMPORT time, and tests/test_ports.py asserts the
# repo-wide port registry equals these two values. Pass the overrides in a
# CHILD process env (as agent3_testing/suite/test_supervisor.py does); do NOT
# export RC_PHASE3_WEB_PORT / RC_PHASE3_WS_PORT into a pytest process itself,
# or that registry assertion flips repo-wide with no obvious cause.
WS_PORT = _env_port("RC_PHASE3_WS_PORT", 8891)
WEB_PORT = _env_port("RC_PHASE3_WEB_PORT", 8890)


# Bind address for :8890 / :8891: always 127.0.0.1 (RM-231, s185 C35).
# Measured 2026-10-04 before narrowing: every in-repo client reaches these
# ports on 127.0.0.1 - the :8888 dashboard proxies :8890 via
# `dashboard/_handler.py` SUPERVISOR_ORIGIN and `routes_state` /api/analyze,
# and `web/js/main.js` routes the :8891 WS to 127.0.0.1. The env override it
# once had is gone (operator order 2026-12-08, "remove tailscale as a
# thing"): RC is single-PC and loopback-only, so nothing moves this bind.
# IPv4 because both listeners are AF_INET (the :8890 ThreadingTCPServer and
# the `_port_available` preflight probe; S144-T-1272).
BIND_HOST = _local_hosts.BIND_HOST
HEARTBEAT_INTERVAL = 5.0
# Legacy 2-PC SMB-push target (Game-PC LAN IP). Retired post-1PC (ADR-011):
# Game-PC is out of the pipeline, so the cross-machine push path is dead and
# this is only read by the no-op smb_credential_present() safeguard. Kept for
# the re-exported surface + tests; do not wire new cross-machine writes to it.
SMB_TARGET = "192.0.2.237"

# AUDIT P-audit3-h03 (2026-04-22): pin the framework version the code
# was built against. On startup, resolved_decisions.json must match.
# Bump this constant whenever resolved_decisions.json version increments
# AND the code has been updated to honour the new contract.
EXPECTED_DECISIONS_VERSION = "phase3-1.1"

AGENT_MODELS = {
    "2": "claude-sonnet-5-5",
    "3": "claude-sonnet-5-5",
    "4": "claude-sonnet-5-5",
    "5": "claude-sonnet-5-5",
    "6": "claude-opus-5-5",
    # Dated id, matching agents/agent7_context/warm_session.py DEFAULT_MODEL
    # and the core/cost_tracker.py price key (RM-511).
    "7": "claude-haiku-4-5-20251001",
}

# Where each agent's charter lives. Loaded and passed via
# --append-system-prompt at spawn time. Missing charters are non-fatal -
# the agent still spawns with just its model; we log a WARNING.
AGENT_CHARTERS = {
    "2": _PROJECT_ROOT / "agents" / "agent2_backend" / "charter.md",
    "3": _PROJECT_ROOT / "agents" / "agent3_testing" / "charter.md",
    "4": _PROJECT_ROOT / "agents" / "agent4_coach_mentor" / "charter.md",
    "5": _PROJECT_ROOT / "agents" / "agent5_ui" / "charter.md",
    "6": _PROJECT_ROOT / "agents" / "agent6_auditor" / "charter.md",
    "7": _PROJECT_ROOT / "agents" / "agent7_context" / "charter.md",
}

# Spawn defaults (tunable per-task via payload["spawn_budget_usd"] /
# payload["spawn_timeout_sec"]).
DEFAULT_SPAWN_BUDGET_USD = 2.0
DEFAULT_SPAWN_TIMEOUT_SEC = 900   # 15 min
CLAUDE_CLI = "claude"

# Agent 7 charter: "Warm ends when UI closes". A brief grace after the
# last /push subscriber disconnects so tab refreshes don't flush the
# conversation context.
WARM_UI_CLOSE_GRACE_SEC = 300         # 5 min
WARM_UI_CHECK_INTERVAL_SEC = 30

# Agent 4 charter: "runs at system idle (not in-game, not in champ
# select) - >=2 minutes idle". We auto-schedule an analyzer run this
# long after a game ends so adaptation_buckets absorb the newest match.
IDLE_ANALYZE_SEC = 120

# Op allowlist for the dispatch loop: these run through the deterministic
# handler regardless of the owner_agent field. Keeps the audit trail
# honest (owner_agent records who *owns* the work) without accidentally
# spawning an LLM for a pure-Python operation.
DETERMINISTIC_OPS = frozenset({
    "game-summary",       # agent 2 in charter, but consumer is plain Python
    "ui-proposal",        # round 42 - agent7 sim-mode UI feedback applier
})

# Round 43: explicit allowlist of op names that may reach the
# deterministic path without a dedicated in-process handler. They fall
# into two categories:
#   1. Notifications / record-keeping tasks (advisories, user notes)
#      that exist to produce audit trail + dashboard visibility; the
#      act of filing IS the work.
#   2. Real ops that have handlers registered in ``_run_deterministic``.
# Anything outside this set hitting the deterministic path is a bug -
# almost certainly Agent 7's LLM fallback fabricating a free-form op
# name. Fail loudly so the UI surfaces the problem instead of showing
# a completed-but-no-op task.
_DETERMINISTIC_HANDLED_OPS = frozenset({
    "game-summary",
    "ui-proposal",
})
_DETERMINISTIC_RECORDKEEPING_OPS = frozenset({
    "cold-streak-advisory",
    "coaching-insight-advisory",
    "user-note",
    "user-direct-order",
    "user-destructive-request",
    "user-unparsed",
    "ui-feedback-unhandled",
})

# Audit-8 H-02 reconciler: task_queue.jsonl state-machine leak guard.
# Periodic scan closes IN_PROGRESS envelopes that never received a
# terminal event (e.g. supervisor crash mid-dispatch, ephemeral session
# aborted, audit cron exceeded budget). Threshold + interval mirror the
# bridge watchdog cadence so the two background loops co-exist cheaply.
_RECONCILE_INTERVAL_S = 300.0    # 5 min between scans
_RECONCILE_STALE_S = 1800.0      # 30 min before in_progress is considered stale

# Gate-limbo reaper (WP-F5-H02): dead-letter needs_approval / agent0_review
# / retry_pending envelopes that have waited on an external actor far past
# any reasonable window. Generous threshold (7 days) so a genuine pending
# approval is never reaped out from under the operator.
_GATE_LIMBO_STALE_S = 7 * 86400.0   # 7 days


def _iso_now() -> str:
    return datetime.now(timezone.utc).isoformat()


# Captured once at module import (~process start for `python -m
# agents.supervisor`). The 5s heartbeat (refresh_lock) re-stamps this
# value UNCHANGED so _Phase3Watcher in ops/rc_supervisor.py can compare
# it against the import-chain mtimes and auto-restart a supervisor that
# is serving stale code after a deploy - the 2026-05-17 incident, where
# a ~27h-old process never picked up keystone 3eb2e2d and silently
# broadcast un-mirrored WS health.
_STARTED_AT: str = _iso_now()


# AUDIT 2026-04-28 (P-audit4-m03): patterns for secret-shaped substrings
# that should never land in a per-task log. Conservative - false positives
# are fine, missing a real key is not.
_SECRET_PATTERNS = (
    re.compile(r"sk-ant-[A-Za-z0-9_\-]{20,}"),
    re.compile(r"(?i)ANTHROPIC_API_KEY\s*[:=]\s*\S+"),
    re.compile(r"(?i)api[_\-]?key[\"'\s:=]+[A-Za-z0-9_\-]{20,}"),
    re.compile(r"(?i)bearer\s+[A-Za-z0-9_\-]{20,}"),
)


def _redact_secrets(s: str) -> str:
    """Replace secret-shaped substrings with [REDACTED-SECRET]. Idempotent.
    Empty/non-str inputs pass through untouched."""
    if not isinstance(s, str) or not s:
        return s or ""
    for p in _SECRET_PATTERNS:
        s = p.sub("[REDACTED-SECRET]", s)
    return s


# S144-T-2569: the bound on one written line. supervisor.log is a 3 MB file
# with 3 backups, and ScrubFilter (below) caps traceback lines but not the
# message, so one logged exception text of 100000 characters was one
# 100033-character line (measured), and a few hundred flushed the whole
# history. Every line of the formatted record, the message included, keeps
# its first MAX_LINE_CHARS characters and core.log_scrub's "[... N chars cut]"
# marker. It sits on the HANDLERS' formatter, so it also bounds the rc.*
# records _install_rc_log_tee routes through the same handlers.
class _CappedFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        text = super().format(record)
        if len(text) <= MAX_LINE_CHARS:
            return text
        return "\n".join(
            line if len(line) <= MAX_LINE_CHARS
            else f"{line[:MAX_LINE_CHARS]} [... {len(line) - MAX_LINE_CHARS} chars cut]"
            for line in text.split("\n")
        )


# S144-T-2570: a logger's filters see only the records created on THAT
# logger, never a propagated child's, so the "supervisor" logger's
# ScrubFilter never saw the rc.* records _install_rc_log_tee routes through
# the same handlers. Measured before: an "rc.probe" record carrying ESC,
# CR LF and an sk-ant- key reached supervisor.log raw - a forged line after
# the CR LF and the key unredacted. A HANDLER's filters see every record it
# handles, propagated ones included, so each handler the supervisor writes
# through carries one too. Idempotent (one per handler), and ScrubFilter is
# idempotent over its own output, so a supervisor record that passes the
# logger filter and then the handler filter is escaped once.
def _scrub_handler(handler: logging.Handler) -> None:
    if not any(isinstance(f, ScrubFilter) for f in handler.filters):
        handler.addFilter(ScrubFilter())


def _build_logger() -> logging.Logger:
    lg = logging.getLogger("supervisor")
    # S144-T-2568: core.log_scrub's backstop (control characters escaped,
    # secret shapes redacted, traceback lines bounded), the one the dashboard,
    # MC and DS loggers carry. Measured before: a client-sized exception text
    # with ESC / CR / LF reached supervisor.log raw and forged a line after
    # the CR LF. On the LOGGER, so a swapped or added handler keeps it;
    # idempotent, so a second build adds none.
    install_scrub_filter(lg)
    if lg.handlers:
        return lg
    lg.setLevel(logging.INFO)
    LOG_ROOT.mkdir(parents=True, exist_ok=True)
    h = LFRotatingFileHandler(
        LOG_ROOT / "supervisor.log", maxBytes=3 * 1024 * 1024, backupCount=3, encoding="utf-8",
    )
    h.setFormatter(_CappedFormatter("%(asctime)s %(name)s %(levelname)s %(message)s"))
    _scrub_handler(h)
    lg.addHandler(h)
    # Also to stderr for foreground runs.
    sh = logging.StreamHandler(sys.stderr)
    sh.setFormatter(_CappedFormatter("%(asctime)s %(levelname)s %(message)s"))
    _scrub_handler(sh)
    lg.addHandler(sh)
    return lg


log = _build_logger()


def _install_rc_log_tee() -> None:
    """Route the rc.* loggers into the supervisor's handlers. Process-wide.

    T3 #15 follow-on (2026-05-01): decision_detector, liveclient_cache, etc.
    run inside the supervisor process, and their rc.* records belong in
    supervisor.log. Same handler instances - Python's logging.Handler.emit
    holds a per-handler lock so concurrent writes interleave safely.

    RM-909 (d): called by ``agents.supervisor.main()`` only, never at import.
    "rc" is the parent of every RC module's logger, so the old import-time tee
    duplicated a whole test worker's rc.* traffic to the stderr bound at
    import and pinned rc at INFO. A no-op when "rc" already has handlers.

    S144-T-2570: every shared handler carries a ScrubFilter (added here too,
    for a handler _build_logger did not make), since the "supervisor"
    logger's own filter never sees an rc.* record.
    """
    rc_lg = logging.getLogger("rc")
    if not rc_lg.handlers:
        rc_lg.setLevel(logging.INFO)
        for handler in log.handlers:
            _scrub_handler(handler)
            rc_lg.addHandler(handler)


# -------- PID lock ----------------------------------------------------

def _atomic_write_json(target: Path, obj: object) -> None:
    """Write ``obj`` as JSON to ``target`` atomically (CLAUDE.md hard rule).

    The lockfile is polled by the frozen ``_Phase3Watcher`` in
    ``ops/rc_supervisor.py`` every cycle; a direct ``write_text`` is
    observable mid-write and a torn read decodes as missing_lockfile,
    contributing a spurious unhealthy signal toward a false restart. Write
    to a per-writer (pid + token) temp in the same dir (so the rename is
    same-filesystem and never collides with a concurrent reclaiming starter),
    then ``os.replace`` - atomic on POSIX and Windows.

    Audit L-02 (2026-07-12) / RM-261: delegated to
    ``core.polled_json.atomic_write_text``, which fsyncs, retries ``os.replace``
    on transient Windows PermissionError (reference_os_replace_winerror5) with
    a bounded backoff, re-raises on exhaustion, and always unlinks the ``.tmp``
    sibling so a crash or WinError 5 never orphans a temp file into
    ``agents/state/``. Compact ``json.dumps(obj)`` is kept: same bytes as before.
    """
    atomic_write_text(target, json.dumps(obj))


# S144-T-1270: the Windows liveness answer (the ops/loop/slots.py pid_alive
# rule, re-implemented here because this leaf imports only the stdlib + core).
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_STILL_ACTIVE = 259
_ERROR_INVALID_PARAMETER = 87
_MAX_WIN_PID = 0xFFFFFFFF  # a Win32 pid is a DWORD


def _win_api():
    """``(kernel32, get_last_error)`` with typed prototypes.

    A PRIVATE ``WinDLL`` instance, so setting ``restype`` / ``argtypes`` here
    never changes the shared ``ctypes.windll.kernel32`` other modules call
    with their own argument types. ``restype = HANDLE`` keeps a 64-bit handle
    from being truncated to a C int. Raises off Windows (no ``WinDLL``).
    """
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.OpenProcess.restype = wintypes.HANDLE
    k32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    k32.GetExitCodeProcess.restype = wintypes.BOOL
    k32.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
    k32.CloseHandle.restype = wintypes.BOOL
    k32.CloseHandle.argtypes = (wintypes.HANDLE,)
    return k32, ctypes.get_last_error


def _win_pid_alive(pid: int) -> bool:
    """Windows liveness from OpenProcess / GetExitCodeProcess. No spawn.

    No such process (``ERROR_INVALID_PARAMETER``) or an exit code is DEAD.
    Anything this cannot query - access denied, a failed exit-code read, no
    usable kernel32 - is ALIVE: a wrong "dead" lets ``acquire_lock`` reclaim
    a live supervisor's claim (two daemons), a wrong "alive" only refuses a
    start. Stated limit: a process that exited with code 259 reads alive.
    """
    import ctypes
    try:
        k32, last_error = _win_api()
    except (AttributeError, ImportError, OSError, ValueError):
        return True
    handle = k32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return last_error() != _ERROR_INVALID_PARAMETER
    try:
        code = ctypes.c_ulong()
        if not k32.GetExitCodeProcess(handle, ctypes.byref(code)):
            return True
        return code.value == _STILL_ACTIVE
    finally:
        k32.CloseHandle(handle)


def _pid_alive(pid: int) -> bool:
    """True while ``pid`` names a live process. Never raises.

    S144-T-1270. Windows never uses ``os.kill(pid, 0)``: signal 0 is
    ``CTRL_C_EVENT`` there, so the call is ``GenerateConsoleCtrlEvent`` -
    measured on this box (Python 3.14) it returns normally for a DEAD pid from
    a console-attached process and raises WinError 87 for a LIVE pid from a
    CREATE_NO_WINDOW one (the service host's spawn). The old ``tasklist``
    fallback then read a live pid DEAD whenever its spawn failed or hit the
    5 s timeout (a blocking 5 s inside the asyncio heartbeat, too). And a pid
    past the C int range (a corrupt sentinel) made ``os.kill`` raise
    OverflowError, which crashed ``acquire_lock`` on every start.
    """
    if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
        return False
    if sys.platform.startswith("win"):
        return pid <= _MAX_WIN_PID and _win_pid_alive(pid)
    try:
        os.kill(pid, 0)
    except PermissionError:
        return True  # it exists; another user owns it
    except (OSError, OverflowError):
        return False  # ProcessLookupError (an OSError), or no such pid_t
    return True


def _reap_orphan_lockfile_tmps() -> None:
    """Delete ``lockfile.<pid>[.<token>].tmp`` files where ``<pid>`` is not a
    live process (``.<token>`` is the core.polled_json per-writer suffix).

    Called once at ``acquire_lock()`` startup. Cleans up tmps orphaned by a
    prior crash or transient WinError 5 before the current supervisor takes
    ownership (audit L-02, 2026-07-12).
    """
    for p in STATE_DIR.glob("lockfile.*.tmp"):
        # "lockfile.<pid>.tmp" (legacy) or "lockfile.<pid>.<token>.tmp"
        parts = p.name.split(".")
        if len(parts) not in (3, 4) or parts[0] != "lockfile":
            continue
        try:
            pid = int(parts[1])
        except ValueError:
            continue
        if not _pid_alive(pid):
            try:
                p.unlink(missing_ok=True)
            except OSError:
                pass


def _sentinel_path() -> Path:
    """Path of the exclusive-claim sentinel beside the lockfile.

    Derived from ``LOCKFILE`` rather than ``STATE_DIR`` so the two always move
    together; by default both resolve under ``STATE_DIR`` exactly as before
    (``<state>/lockfile`` -> ``<state>/lockfile.sentinel``).
    """
    return LOCKFILE.with_name(LOCKFILE.name + ".sentinel")


# RM-173: the claim this process actually won, or None. BOTH halves are
# load-bearing and neither is sufficient alone.
#
# The pid, because ownership is per-PID: a forked child inherits this module
# global, so every consumer compares it against the CURRENT os.getpid(). It is
# only ever set by a successful acquire_lock(), never inferred from the
# lockfile - this process rewrites that every 5s, so the lockfile always looks
# like it names us.
#
# The PATH, because the pid alone proves "this pid won A claim", not "this pid
# won THIS sentinel". Without it the following sequence stamps a live foreign
# pid into the real sentinel, which is the worst outcome in this whole module:
# a process wins acquire_lock() against a RELOCATED sentinel (any test, any
# alternate RC_PHASE3_STATE_DIR), the paths are later restored, and the next
# unrelocated refresh_lock() sees a missing real sentinel plus a matching pid
# and claims it. That claim never expires while the process lives, and
# acquire_lock only reclaims from a DEAD owner, so it wedges every future
# legitimate supervisor start. Verified reproducible before this pair existed.
_LOCK_OWNER_PID: int | None = None
_LOCK_OWNER_SENTINEL: Path | None = None

# Count of sentinel re-assertions performed by refresh_lock in this process.
_SENTINEL_REPAIRS: int = 0

# Count of heartbeats that found the sentinel held by a pid that is NOT ours
# while this process believed it owned the lock - i.e. the real two-daemon
# condition, or someone else's claim having replaced ours. Distinct from a
# repair: nothing is written, but it must never be silent.
_SENTINEL_CONFLICTS: int = 0
_SENTINEL_CONFLICT_PID: int | None = None
_SENTINEL_CONFLICT_LOGGED_AT: float = 0.0
# Re-log a persisting conflict at most this often (seconds). The condition is
# re-observed every 5s; logging every observation would bury the rest of
# supervisor.log at ~17k lines/day, and a signal that drowns its own log is
# the same silence in a different costume.
_SENTINEL_CONFLICT_LOG_INTERVAL_S = 300.0

# S144-Q-132: an EMPTY (or unparseable) sentinel younger than this is a live
# starter's claim between its O_EXCL create and its pid write, not a stale one,
# so acquire_lock refuses it rather than reclaiming it. Older, it is a claim
# whose writer crashed in that gap, and is reclaimed as before. The gap is two
# syscalls; the margin covers a starved or suspended starter.
EMPTY_SENTINEL_GRACE_S = 10.0


def _remove_if_holds(path: Path, expected: bytes) -> bool:
    """Remove ``path`` only if it still holds ``expected`` (S144-Q-132).

    True when it is gone (removed here, or already gone); False when it holds
    anything else or cannot be moved (left in place, or put back). The break is
    the shared ``core.polled_json.remove_if_holds`` (S144-Q-139; mechanism,
    Windows open-handle behaviour and the accepted three-starter residual are
    documented there). ``keep_suffix=False`` keeps this module's side name
    ``<name>.break-<pid>-<hex>``, which ``_reap_orphan_lockfile_tmps``
    (``lockfile.*.tmp``) never matches.
    """
    return remove_if_holds(path, expected, keep_suffix=False)


def _parse_sentinel_pid(raw: bytes | None) -> int:
    """The pid a sentinel's bytes name, 0 when empty, unparseable or absent."""
    if not raw:
        return 0
    try:
        return int(raw.decode("ascii").strip() or "0")
    except (UnicodeDecodeError, ValueError):
        return 0


def acquire_lock() -> bool:
    """Acquire the supervisor singleton lock.

    Audit L1: avoid TOCTOU by using ``O_CREAT|O_EXCL`` on a sentinel file
    for the claim step, then writing the metadata to the real lockfile.
    Stale sentinels (dead pid) are reclaimed after the exclusive-create
    fails.

    S144-Q-132: the reclaim judges the sentinel from ONE read of its bytes and
    removes it only while it still holds those bytes (``_remove_if_holds``).
    It used to unlink by path, so a starter that read a dead pid could delete
    the fresh claim another starter had made since, and both ran. A young
    empty sentinel is a claim in flight and is refused, not reclaimed.
    """
    global _LOCK_OWNER_PID, _LOCK_OWNER_SENTINEL
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    _reap_orphan_lockfile_tmps()
    sentinel = _sentinel_path()

    def _write_lock_metadata() -> None:
        _atomic_write_json(LOCKFILE, {
            "pid": os.getpid(),
            "started_at": _STARTED_AT,
            "host": socket.gethostname(),
        })

    # Try exclusive-create first.
    try:
        fd = os.open(str(sentinel), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        try:
            os.write(fd, str(os.getpid()).encode("ascii"))
        finally:
            os.close(fd)
        _LOCK_OWNER_PID, _LOCK_OWNER_SENTINEL = os.getpid(), sentinel
        _write_lock_metadata()
        return True
    except FileExistsError:
        pass

    # Sentinel exists - read its claim ONCE; every decision below, and the
    # break itself, uses these bytes (S144-Q-132).
    try:
        seen: bytes | None = sentinel.read_bytes()
    except OSError:
        seen = None  # released (or unreadable) since the O_EXCL: retry below
    prior_pid = _parse_sentinel_pid(seen)

    if prior_pid and _pid_alive(prior_pid):
        log.error("another supervisor is alive (pid=%s) - aborting", prior_pid)
        return False

    if seen is not None and not prior_pid:
        try:
            age = time.time() - sentinel.stat().st_mtime
        except OSError:
            age = EMPTY_SENTINEL_GRACE_S  # gone or unreadable: not in flight
        # abs(): a clock stepped back must not hold a crashed claim for hours.
        if abs(age) < EMPTY_SENTINEL_GRACE_S:
            log.error(
                "sentinel %s carries no pid and is %.1fs old - another "
                "starter's claim is in flight; aborting", sentinel, age)
            return False

    # Stale sentinel - reclaim: remove it only while it still holds the bytes
    # read above, so a fresh claim made since then is never deleted.
    log.warning("reclaiming stale lock from pid=%s", prior_pid)
    if seen is not None and not _remove_if_holds(sentinel, seen):
        log.error("lost race to another reclaiming starter "
                  "(the sentinel changed after it was read)")
        return False
    try:
        fd = os.open(str(sentinel), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        try:
            os.write(fd, str(os.getpid()).encode("ascii"))
        finally:
            os.close(fd)
    except FileExistsError:
        log.error("lost race to another reclaiming starter")
        return False
    _LOCK_OWNER_PID, _LOCK_OWNER_SENTINEL = os.getpid(), sentinel
    _write_lock_metadata()
    return True


def _verify_decisions_version() -> None:
    """AUDIT P-audit3-h03 (2026-04-22): fail closed if
    ``agents/state/resolved_decisions.json`` version drifts from the
    constant this codebase was built against. Stops accidental
    downgrade or hand-edit from booting silently.

    S144-T-1273: every failure is the RuntimeError ``agents.supervisor._run``
    logs as "supervisor failed to start" - before, a JSON list raised
    AttributeError, undecodable bytes UnicodeDecodeError, a deeply nested
    document RecursionError and an unreadable path a raw OSError. One read,
    so a file removed after an ``exists()`` check cannot escape either.
    Strict UTF-8 (a BOM is malformed JSON), the same as ``lib/modes.py``,
    which reads this file at import.
    """
    path = STATE_DIR / "resolved_decisions.json"
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        raise RuntimeError(
            f"resolved_decisions.json missing at {path} - run "
            "`python ops/phase3_setup.py` to restore"
        ) from None
    except OSError as e:
        raise RuntimeError(
            f"resolved_decisions.json at {path} cannot be read: {e}"
        ) from e
    try:
        data = json.loads(raw.decode("utf-8"))
    except UnicodeDecodeError as e:
        raise RuntimeError(
            f"resolved_decisions.json is not valid UTF-8: {e}"
        ) from e
    except (ValueError, RecursionError) as e:
        # JSONDecodeError is a ValueError; deep nesting exhausts the decoder.
        raise RuntimeError(
            f"resolved_decisions.json is malformed JSON: {type(e).__name__}: {e}"
        ) from e
    if not isinstance(data, dict):
        raise RuntimeError(
            "resolved_decisions.json is not a JSON object "
            f"(top level is {type(data).__name__})"
        )
    actual = str(data.get("version") or "")
    if actual != EXPECTED_DECISIONS_VERSION:
        raise RuntimeError(
            f"resolved_decisions.json version mismatch - "
            f"expected {EXPECTED_DECISIONS_VERSION!r}, got {actual!r}. "
            "Either update the code to honour the new contract, or "
            "restore the decisions file from backup."
        )


# RM-777: the probe binds the way the real servers bind. asyncio's
# create_server (the ws_server serve()) sets SO_REUSEADDR only on POSIX, and
# the :8890 ThreadingTCPServer never sets it. On Windows SO_REUSEADDR lets a
# probe CO-BIND a port another socket holds with the same option, so setting
# it there made the preflight report a held port as free. A plain bind still
# succeeds on a port left with only TIME_WAIT entries (measured), so this is
# not the exclusive-bind restart loop RM-761 ruled out.
_PROBE_REUSE_ADDRESS = os.name == "posix" and sys.platform != "cygwin"


def _port_available(host: str, port: int) -> bool:
    """Audit L2: quick TCP bind check so supervisor fails with a clear message
    rather than raising deep inside an asyncio serve() call."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    if _PROBE_REUSE_ADDRESS:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        sock.bind((host, port))
    except OSError:
        return False
    finally:
        sock.close()
    return True


def _check_sentinel_conflict(sentinel: Path) -> bool:
    """Report a sentinel that exists but is NOT held by this process.

    RM-173 follow-up. The repair path only fires when the sentinel is ABSENT,
    so on its own it treats "present" as healthy without ever reading it. That
    hides the condition this row exists to expose: a sentinel holding a
    FOREIGN pid while this process believes it owns the lock is the actual
    two-supervisors-running state, and it would otherwise be indistinguishable
    from healthy and recorded nowhere, indefinitely.

    Deliberately does NOT act - no unlink, no rewrite, no reclaim. Whoever
    holds the sentinel holds the lock; stealing it back is the wedge this
    module spends most of its guards avoiding. This function only observes and
    makes noise. Returns True when a conflict is present.

    Called only from the owner path, so an unparseable sentinel counts as a
    conflict too: our claim is a plain decimal pid, so anything else means the
    file is no longer the one we wrote.
    """
    global _SENTINEL_CONFLICTS, _SENTINEL_CONFLICT_PID, _SENTINEL_CONFLICT_LOGGED_AT
    try:
        holder = int(sentinel.read_text(encoding="ascii").strip() or "0")
    except (OSError, ValueError):
        holder = 0
    if holder == os.getpid():
        # Ours, intact. Clear any prior conflict state - the counter stays,
        # the CURRENT pid does not, so a resolved conflict stops reading as live.
        _SENTINEL_CONFLICT_PID = None
        return False

    _SENTINEL_CONFLICTS += 1
    new_holder = holder != _SENTINEL_CONFLICT_PID
    _SENTINEL_CONFLICT_PID = holder
    now = time.monotonic()
    if new_holder or (now - _SENTINEL_CONFLICT_LOGGED_AT) >= _SENTINEL_CONFLICT_LOG_INTERVAL_S:
        _SENTINEL_CONFLICT_LOGGED_AT = now
        alive = _pid_alive(holder) if holder else False
        log.warning(
            "singleton sentinel CONFLICT: %s is held by pid=%s (alive=%s) but "
            "this process (pid=%s) owns the lock. %s Not reclaiming - the "
            "holder's claim stands. Observed %s time(s).",
            sentinel, holder or "unparseable", alive, os.getpid(),
            ("TWO SUPERVISORS ARE PROBABLY RUNNING." if alive
             else "The holder is dead, so the next start will reclaim it."),
            _SENTINEL_CONFLICTS,
        )
    return True


def _reassert_sentinel() -> bool:
    """Re-create the singleton sentinel if it vanished under its live owner.

    RM-173. ``acquire_lock`` writes the sentinel exactly once; only the
    lockfile was re-stamped by the heartbeat. So any path that clears state
    under a running daemon (an operator cleanup, a stray unlink, a partial
    restore) disarmed the singleton silently: MEASURED on Legion 2026-08-06,
    the sentinel was absent from 02:54 to 20:44 while the owning pid
    heartbeated normally and every health signal read green. With no sentinel
    a second supervisor's exclusive create SUCCEEDS and two daemons run.

    Three guards, and the asymmetry of the failure modes is what shapes them.
    A dead pid in the sentinel is no worse than no sentinel at all - the next
    boot reclaims either. A LIVE pid belonging to some OTHER process is far
    worse than absent: reclaim only fires when the recorded owner is dead, so
    a wrongly-written live pid wedges every future legitimate start. Hence:

    1. only the process that actually WON the exclusive create repairs, and
       only while it is still that pid (a forked child inherits the global);
    2. only at the exact PATH it won, because the pid alone proves "won A
       claim", not "won THIS one" - see the _LOCK_OWNER_SENTINEL note;
    3. the write itself is ``O_CREAT|O_EXCL``, so a sentinel that reappears
       between the check and the write - a competing starter legitimately
       claiming the lock - wins, and this call quietly loses.

    A sentinel that is PRESENT is not assumed healthy: it is read and its pid
    compared, so the two-daemon condition is reported rather than passed over
    (``_check_sentinel_conflict``).

    A stale dead-pid sentinel is deliberately left alone: reclaiming it is
    ``acquire_lock``'s job, and duplicating that unlink-then-recreate here
    would add a second racing writer to the one file whose entire purpose is
    to be created exactly once.

    Best-effort: any OSError is swallowed, because the caller is the liveness
    heartbeat and a failed repair must never stop the lockfile stamp.
    Returns True only when this call actually restored the sentinel.
    """
    global _SENTINEL_REPAIRS
    sentinel = _sentinel_path()
    if (_LOCK_OWNER_PID is None
            or os.getpid() != _LOCK_OWNER_PID
            or sentinel != _LOCK_OWNER_SENTINEL):
        return False
    if sentinel.exists():
        _check_sentinel_conflict(sentinel)
        return False
    try:
        fd = os.open(str(sentinel), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        # Lost the race to a legitimate claimant - leave its bytes alone.
        return False
    except OSError as e:
        log.warning("could not re-arm the singleton sentinel: %s", e)
        return False
    try:
        os.write(fd, str(os.getpid()).encode("ascii"))
    finally:
        os.close(fd)
    _SENTINEL_REPAIRS += 1
    log.warning(
        "singleton sentinel was MISSING under live owner pid=%s - re-armed "
        "(repair #%s). Something removed %s while this supervisor was running; "
        "until now a second supervisor could have started alongside it.",
        os.getpid(), _SENTINEL_REPAIRS, sentinel,
    )
    return True


def release_lock_ownership() -> None:
    """Forget that this process holds the singleton lock.

    RM-173. ``Supervisor.stop`` unlinks BOTH lock files, which is correct
    release semantics. Ownership is dropped in the same breath so a heartbeat
    still in flight cannot re-arm a sentinel that was deliberately released.

    Correct but INERT in production, and worth being precise about rather than
    claiming a race is closed: ``refresh_lock`` has exactly one caller, the
    asyncio ``_heartbeat_loop`` in agents/supervisor.py, and ``stop()``
    contains no ``await`` between this call and the unlinks, so on a single
    event loop the two cannot interleave anyway. This makes the ordering
    robust to that changing, not load-bearing today.

    Idempotent; safe to call when this process never owned the lock.
    """
    global _LOCK_OWNER_PID, _LOCK_OWNER_SENTINEL
    _LOCK_OWNER_PID = None
    _LOCK_OWNER_SENTINEL = None


def release_lock_files() -> None:
    """Remove the lock pair, each file only while it carries this process's
    claim (S144-Q-132).

    ``Supervisor.stop`` used to unlink both by path with no owner check, so a
    supervisor stopping after another had taken the lock deleted that one's
    live claim. Now the sentinel goes only while its bytes are this pid, and
    the lockfile only while its JSON ``pid`` is this pid; each is removed
    through ``_remove_if_holds`` on the bytes just read, and each is judged on
    its own. A foreign or unreadable file stays. Paths come from
    ``_sentinel_path()`` / ``LOCKFILE`` (RM-173: never a second literal).
    Idempotent; never raises.
    """
    mine = str(os.getpid()).encode("ascii")
    sentinel = _sentinel_path()
    try:
        seen = sentinel.read_bytes()
    except OSError:
        seen = None
    if seen is not None:
        if seen.strip() == mine:
            _remove_if_holds(sentinel, seen)
        else:
            log.info("leaving sentinel %s in place: it names pid=%s, not "
                     "this process", sentinel, _parse_sentinel_pid(seen) or "?")
    try:
        raw = LOCKFILE.read_bytes()
    except OSError:
        return
    try:
        pid = json.loads(raw.decode("utf-8")).get("pid")
    except (UnicodeDecodeError, ValueError, AttributeError):
        pid = None
    if pid == os.getpid():
        _remove_if_holds(LOCKFILE, raw)
    else:
        log.info("leaving lockfile %s in place: it names pid=%s, not this "
                 "process", LOCKFILE, pid)


def lock_health() -> dict[str, object]:
    """Singleton-lock health, for any live reader that wants it.

    RM-173. Exists because the repair counter needed a reader that is not the
    FROZEN ``_Phase3Watcher``: that watcher polls the lockfile FILE, but only
    for ``pid`` / ``heartbeat_at`` / ``started_at``, so a new key in there is
    written and never read by anything. Wired into ``GET /api/env``.

    ``owned`` answers the question the pid alone cannot: whether this process
    holds the claim at the path it is currently configured for.
    """
    sentinel = _sentinel_path()
    return {
        "owned": os.getpid() == _LOCK_OWNER_PID and sentinel == _LOCK_OWNER_SENTINEL,
        "sentinel_present": sentinel.exists(),
        "sentinel_repairs": _SENTINEL_REPAIRS,
        "sentinel_conflicts": _SENTINEL_CONFLICTS,
        "sentinel_conflict_pid": _SENTINEL_CONFLICT_PID,
    }


def refresh_lock() -> None:
    _reassert_sentinel()
    if not LOCKFILE.exists():
        LOCKFILE.parent.mkdir(parents=True, exist_ok=True)
    payload: dict[str, object] = {
        "pid": os.getpid(),
        "started_at": _STARTED_AT,
        "heartbeat_at": _iso_now(),
        "host": socket.gethostname(),
    }
    # RM-173 health signal, part 2 of 3. The other two are the WARNING lines
    # (supervisor.log, the only signal that reaches an operator unprompted)
    # and lock_health() on GET /api/env (the only one a live reader consumes).
    # These keys ride in the lockfile because it is the natural place to
    # inspect lock state by hand - NOT because the frozen _Phase3Watcher reads
    # them, which it does not: it only looks at pid / heartbeat_at /
    # started_at. Emitted only once something has actually gone wrong, so the
    # steady-state payload keeps its exact prior key set. Sticky and
    # cumulative - a count that cleared on the next heartbeat would be
    # invisible again within 5 seconds.
    if _SENTINEL_REPAIRS:
        payload["sentinel_repairs"] = _SENTINEL_REPAIRS
    if _SENTINEL_CONFLICTS:
        payload["sentinel_conflicts"] = _SENTINEL_CONFLICTS
        payload["sentinel_conflict_pid"] = _SENTINEL_CONFLICT_PID
    _atomic_write_json(LOCKFILE, payload)


# -------- cmdkey check ------------------------------------------------

def smb_credential_present(target: str = SMB_TARGET) -> bool:
    if not sys.platform.startswith("win"):
        return False
    try:
        out = subprocess.check_output(
            ["cmdkey", f"/list:{target}"], text=True, errors="replace", timeout=5, stderr=subprocess.STDOUT,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (subprocess.SubprocessError, OSError) as e:
        log.warning("cmdkey probe failed: %s", e)
        return False
    # Windows English localisation outputs "Target:" when an entry exists.
    return "Target:" in out or "target=" in out.lower()
