# arch: vision server config + Anthropic client | section=vision | frozen=no
"""Configuration constants, logging, API key resolution, and lazy Anthropic client.

Split out of moon_vision_server.py during Phase 2.4. Owns:
- PORT / model / auth constants.
- The single shared logger ``log``.
- ``_API_KEY`` + ``_get_client()`` (thread-safe lazy init).
- ``_START_TIME`` + ``SYNC_DIR``.
"""
from __future__ import annotations

import logging
import os
import sys
import threading
import time
from pathlib import Path

from core.log_rotation import LFFileHandler
from core.log_scrub import install_root_redaction
from core.runtime_paths import state_path

# -- Logger -----------------------------------------------------------------
# P2-W1-app-A CWD hardening: anchor the log file to the repo root (this
# module's grandparent dir) instead of the process CWD. dashboard/server.py
# spawns this server by file path, so a CWD other than the repo root would
# otherwise scatter moon_vision_server.log to wherever the spawn happened.
# WA9 (s185 C45a): the root is the runtime-state root (core/runtime_paths.py),
# the checkout in dev and the per-user folder in the packaged profile.
_LOG_PATH = state_path("moon_vision_server.log")
# RM-812: a non-empty RC_VISION_SERVER_LOG replaces _LOG_PATH (the default,
# kept as the anchored constant) as the handler's file. Read at import, when
# the handler is built; the test suite points it at tmp_path, so a child that
# imports this module leaves the live log alone.
LOG_PATH_ENV = "RC_VISION_SERVER_LOG"


def _log_target() -> Path:
    """``_LOG_PATH``, or a non-empty ``RC_VISION_SERVER_LOG``."""
    override = (os.environ.get(LOG_PATH_ENV) or "").strip()
    return Path(override) if override else _LOG_PATH


# S144-T-1566..1568: everything below runs at IMPORT inside the pythonw :8889
# server, where a raised exception kills the whole process (the relays too)
# with no console to show it. So no import-time step may raise on a path the
# OS refuses: each refusal is appended here (fixed text, the error TYPE and a
# file NAME only, never a machine path) and logged once logging is up.
IMPORT_PROBLEMS: list[str] = []


def _log_handlers() -> list[logging.Handler]:
    """The root handlers for this process: stdout (when there is one) + the log file.

    pythonw with no redirected handle leaves ``sys.stdout`` None, and a
    StreamHandler built on it raises into handleError on every record, so it
    is skipped. A log file the OS refuses (a missing directory, a directory
    where the file should be, a denied path) is not fatal: the server logs
    without a file and says why.
    """
    handlers: list[logging.Handler] = []
    if sys.stdout is not None:
        handlers.append(logging.StreamHandler(sys.stdout))
    target = _log_target()
    try:
        if target == _LOG_PATH:
            # WA9: a fresh per-user state root has no folder yet. Only the
            # default is created; an RC_VISION_SERVER_LOG override keeps the
            # missing-directory contract below.
            target.parent.mkdir(parents=True, exist_ok=True)
        handlers.append(LFFileHandler(str(target), encoding="utf-8"))
    except OSError as exc:
        source = LOG_PATH_ENV if target != _LOG_PATH else "default"
        IMPORT_PROBLEMS.append(
            f"log file {target.name!r} ({source}) could not be opened "
            f"({type(exc).__name__}); logging without a file")
    return handlers


def _configure_logging() -> None:
    """``basicConfig`` with ``_log_handlers()``, only on an unconfigured root.

    basicConfig ignores its handlers when the root logger already has some,
    and building them first would still open (create and hold) the log file
    for a handler that is never attached. An importer that configured logging
    itself keeps its own setup untouched.
    """
    if logging.getLogger().handlers:
        return
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        handlers=_log_handlers(),
    )
    # REL-3 (ADR-021 D4, s185 C45a): the vision server is its own process,
    # so the main process's redaction never reaches it; secrets are redacted
    # on the root handlers built here.
    install_root_redaction()


_configure_logging()
log = logging.getLogger("moon_vision")

# -- Constants --------------------------------------------------------------
PORT         = 8889
VISION_MODEL = "claude-haiku-4-5-20251001"
COACH_MODEL  = "claude-haiku-4-5-20251001"
# AUDIT (2026-04-22): token resolved via core.vision_token (env var, config
# file, legacy default). AUDIT 2026-04-28 (proposal 1.7): no in-source
# fallback. core.vision_token is the only resolver; if it can't be imported,
# fail loud rather than silently authenticate every probe with a constant.
from core.vision_token import get_vision_token as _get_vision_token
AUTH_TOKEN   = _get_vision_token()
AUTH_HEADER  = "X-RC-Token"
# RM-828 (c): the sync inbox is anchored to the repo root, like _LOG_PATH, not
# to the process CWD. It used to be Path("moon_sync_inbox"), so every import -
# a test module collected by pytest included - created the directory wherever
# the process stood. The RM-735 watchdog spawns this server with cwd=<repo>
# (dashboard/_vision_watchdog.spawn_vision), so the live inbox does not move.
# A non-empty RC_VISION_SYNC_DIR replaces it; tests/conftest.py points it at
# tmp at import, before collection imports this module.
_SYNC_DIR    = Path(__file__).resolve().parent.parent / "moon_sync_inbox"
SYNC_DIR_ENV = "RC_VISION_SYNC_DIR"


def _sync_target() -> Path:
    """``_SYNC_DIR``, or a non-empty ``RC_VISION_SYNC_DIR``."""
    override = (os.environ.get(SYNC_DIR_ENV) or "").strip()
    return Path(override) if override else _SYNC_DIR


SYNC_DIR     = _sync_target()
try:
    SYNC_DIR.mkdir(parents=True, exist_ok=True)
except OSError as _exc:
    # S144-T-1566: a path held by a file, or one the OS refuses. The /sync
    # routes (vision_server/_http.py) already turn a missing inbox into a
    # per-request OSError, so the relays keep serving.
    IMPORT_PROBLEMS.append(
        f"sync inbox {SYNC_DIR.name!r} could not be created "
        f"({type(_exc).__name__}); /sync routes will fail until it exists")
    del _exc
for _problem in IMPORT_PROBLEMS:
    log.warning("vision config: %s", _problem)
_START_TIME  = time.monotonic()


# -- API key + Anthropic client ---------------------------------------------
from core import anthropic_key  # noqa: E402 - beside its only consumer


def _load_key(app_dir: Path | None = None) -> str:
    """ENVIRONMENT first, then API-Key-Claude.txt at the RC repo root.

    ENV-APIKEY (s112): delegates to the ONE shared lookup
    (core.anthropic_key). The two legacy locations OUTSIDE the repo - the
    home folder and the Desktop - are no longer read. Runs at IMPORT time,
    so it must never raise (RM-487: a non-UTF8 key file used to take the
    :8889 server down); the shared lookup never does. ``app_dir`` None = the
    RC repo root. Pinned by tests/test_api_key_load_order.py and
    tests/test_api_key_single_lookup_env_apikey.py.
    """
    return anthropic_key.read_anthropic_key(app_dir)


_API_KEY = _load_key()
_client = None
_client_lock = threading.Lock()


class NoApiKeyError(RuntimeError):
    """No usable Anthropic key: no client is built (fixed text, never a key)."""


def _get_client():
    """The shared Anthropic client, built once on first use.

    S144-T-1569: without a usable key it raises ``NoApiKeyError`` and caches
    NOTHING, so the next call reads the key again. It used to build
    ``Anthropic(api_key="")`` and cache it, and that dead client (every
    request a TypeError) outlived a key that appeared later. Callers already
    treat a raise as a failed call (``main`` warm-up, the /vision and /coach
    handlers through the HTTP 500 net).
    """
    global _client, _API_KEY
    if _client is None:
        with _client_lock:
            if _client is None:
                if not _API_KEY:
                    _API_KEY = _load_key()
                if not _API_KEY:
                    raise NoApiKeyError("no usable Anthropic API key")
                import anthropic
                # max_retries=0: the SDK default of 2 retries a timeout, so one
                # request held a worker for three timeouts plus backoff, long
                # after core/moon_proxy.py (TIMEOUT_S = 8) had given up on it.
                _client = anthropic.Anthropic(api_key=_API_KEY, base_url="https://api.anthropic.com",
                                              max_retries=0)
    return _client


def api_key_present() -> bool:
    return bool(_API_KEY)
