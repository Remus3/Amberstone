"""Boot launcher for the Daemon Slayer engine on :8860.

Calls ``agents.daemon_slayer.server.serve_forever`` directly (the same
call ``agents.daemon_slayer.cli serve`` makes at the default host, port,
patch and data root; the CLI itself is never imported) after pinning
``cwd`` to the project root - scheduled tasks invoke us with whatever
working directory the scheduler hands over (``C:\\Windows\\System32`` for
SYSTEM-context tasks), and ``data_loader`` resolves snapshots relative to
``cwd`` when no data root is given (S144-T-2043).

Status (2026-10-31 launcher cutover): the ``RC-DaemonSlayer`` scheduled task
that used to run this launcher is unregistered (docs/OPERATIONS.md, "Moved to
the app"); on this host RC's DsWatchdog starts it as its own child
(``core/daemon_slayer_client.py`` ``_spawn_child``). A host that still
registers the task runs it the same way. Manual invocation works too -
``$env:LOCALAPPDATA/Programs/Python/Python314/python.exe tools/start_daemon_slayer.py``.

Port preflight (session 129, sibling of the RC-DS-MatchDB-MCP restart race):
a start that finds :8860 bound WAITS for the holder to let go
(``core/port_handoff.py``) and exits 0 only when a live DS engine still holds
it after the window, never on the first sight of a bound port.

No silent death (s144 true-audit, S144-T-703 and S144-T-2041): DsWatchdog
starts us with stdout and stderr on DEVNULL, so the startup log is the only
trace a failed start leaves. A server-module import failure (the import
pulls in the whole DS engine, so one SyntaxError or import-time raise in any
engine module is enough), a preflight that raises and a serve() that raises
are each logged with their traceback and exit 1, and the logger itself never
raises on a message utf-8 cannot encode.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent.parent

os.chdir(_PROJECT_ROOT)
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

import datetime
import traceback
from typing import Callable, Optional

# core.port_handoff is stdlib-only by design (its own docstring: import it
# before a server's heavy imports), so it is imported unguarded. So is
# core.jsonl_append, which holds one small append helper.
from core.jsonl_append import append_lines
from core.port_handoff import (  # noqa: E402
    LIVE,
    POLL_S,
    STUCK,
    WINDOW_S,
    await_port,
    health_answers,
    json_check,
)

# Mirror agents.daemon_slayer.server.DEFAULT_HOST / DEFAULT_PORT (a test pins
# the equality). Used only when that import fails, so the failure line names
# the right port.
_DEFAULT_HOST = "127.0.0.1"
_DEFAULT_PORT = 8860

# The server module imports the whole DS engine (abilities, dps, beam, ehp,
# ...), so one ImportError, SyntaxError or import-time raise in any engine
# module used to escape here, before any logger existed - with stderr on
# DEVNULL, a death with no trace, and DsWatchdog respawned it into the same
# one. Keep the traceback for main() to log instead (S144-T-2041). Exception,
# not ImportError: a SyntaxError or a raise from a module body is the
# realistic failure (BLE001 is waived for this file in ruff.toml).
_SERVER_IMPORT_ERROR: str | None = None
try:
    from agents.daemon_slayer.server import (
        DEFAULT_HOST,
        DEFAULT_PORT,
        serve_forever,
    )
except Exception:
    _SERVER_IMPORT_ERROR = traceback.format_exc()
    DEFAULT_HOST, DEFAULT_PORT = _DEFAULT_HOST, _DEFAULT_PORT
    serve_forever = None

# WA9 (s185 C45a): under the runtime-state root (core/runtime_paths.py, stdlib
# only): the checkout in dev, the per-user folder in the packaged profile.
from core.runtime_paths import state_path

_LOG_FILE = state_path("logs", "daemon_slayer_startup.log")
# A registered RC-DaemonSlayer task (unregistered on this host since the
# 2026-10-31 launcher cutover) runs as SYSTEM; appends under
# _PROJECT_ROOT can fail there, and the launcher is invoked via pythonw.exe
# (no console) so sys.stderr may be unusable too. ProgramData is always
# SYSTEM-writable - fall back to it so a boot-time failure still leaves a
# trace instead of vanishing into a swallowed OSError.
_FALLBACK_LOG_FILE = (
    Path(os.environ.get("PROGRAMDATA") or r"C:\ProgramData")
    / "Amberstone" / "daemon_slayer_startup.log"
)


def _write_log_line(target: Path, line: str) -> bool:
    """Append one line to ``target``. True on success, False on OSError.

    ``errors="backslashreplace"``: a line holding text utf-8 cannot encode
    (a lone surrogate from an exception naming an undecodable path) is
    written escaped. Strict encoding raised UnicodeEncodeError, a ValueError
    this function did not catch, out of a logger that must never raise
    (S144-T-703).
    """
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        append_lines(target, "")  # ends a half-written last line first
        with target.open("a", encoding="utf-8", errors="backslashreplace",
                         newline="\n") as f:
            f.write(line)
        return True
    except OSError:
        return False


def _log_startup(msg: str) -> Path | None:
    """Append a timestamped startup line; return the Path written, or None.

    Tries the canonical logs/ file, then the SYSTEM-writable ProgramData
    fallback, and always echoes to stderr (best-effort). Never raises on
    any failure a real file or stream produces: boot-time traceability must
    not itself crash the launcher. The echo tolerates exactly those -
    AttributeError (``sys.stderr`` is None under pythonw), OSError (a dead
    handle) and ValueError (a closed stream, an encode error); anything
    else is a programming error and surfaces, after the file line is
    already on disk (S144-T-703).
    """
    ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    line = f"{ts}  {msg}\n"
    written: Path | None = None
    for target in (_LOG_FILE, _FALLBACK_LOG_FILE):
        if _write_log_line(target, line):
            written = target
            break
    try:
        sys.stderr.write(line)
        sys.stderr.flush()
    except (AttributeError, OSError, ValueError):
        pass
    return written


def holder_is_ds(host: str = DEFAULT_HOST, port: int = DEFAULT_PORT) -> bool:
    """True when ``host:port`` answers ``/health`` as the DS engine
    (a 200 JSON object naming ``engine_version``, ``_route_health``)."""
    return health_answers(host, port,
                          check=json_check(lambda d: "engine_version" in d))


def main(*, host: str = DEFAULT_HOST, port: int = DEFAULT_PORT,
         serve: Callable[..., int] | None = serve_forever,
         log: Optional[Callable[[str], object]] = None,
         window_s: float = WINDOW_S, poll_s: float = POLL_S,
         holder_live: Optional[Callable[[], bool]] = None) -> int:
    """Start DS unless a LIVE DS engine already serves ``port``.

    A held port is waited out (up to ``window_s``), never skipped on sight:
    exit 0 only when a live DS still holds it after the window, exit 1 when
    something else holds it (nothing was started). A preflight that raises
    (``require_loopback``'s ValueError for a non-loopback host, an OSError
    from creating the bind-probe socket) is logged with its traceback and
    exits 1 without starting anything: under pythonw an exception that
    escapes ``main()`` leaves no trace at all (S144-T-703).

    Also exit 1, traceback logged and nothing probed or started, when the
    server module failed to import and the default ``serve`` needs it
    (S144-T-2041). ``holder_is_ds`` needs only ``core.port_handoff``, so a
    caller that injects its own ``serve`` still runs.
    """
    log = log or _log_startup
    if serve is None and _SERVER_IMPORT_ERROR:
        log(f"server module import failed - not started (exit 1):\n"
            f"{_SERVER_IMPORT_ERROR}")
        return 1
    live = holder_live or (lambda: holder_is_ds(host, port))
    try:
        h = await_port(host, port, holder_live=live, window_s=window_s,
                       poll_s=poll_s)
    except Exception:
        tb = traceback.format_exc()
        log(f"port {port} preflight failed - not started (exit 1):\n{tb}")
        return 1
    if h.state == LIVE:
        log(f"port {port} already bound by a live DS engine "
            f"(checked after {h.waited_s:.0f}s) - skipping (exit 0)")
        return 0
    if h.state == STUCK:
        log(f"port {port} still bound after {h.waited_s:.0f}s and the holder "
            f"does not answer as DS - not started (exit 1)")
        return 1
    if h.waited_s >= poll_s:
        log(f"port {port} was bound; its holder released it after "
            f"{h.waited_s:.1f}s")
    log("starting serve_forever()")
    try:
        code = serve(host=host, port=port)
    except Exception:
        tb = traceback.format_exc()
        log(f"UNHANDLED EXCEPTION (exit 1):\n{tb}")
        return 1
    log(f"serve_forever() returned {code}")
    return code


if __name__ == "__main__":
    sys.exit(main())
