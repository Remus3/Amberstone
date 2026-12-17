"""
liveclient_relay.py - Legion-local liveclient relay (relocated 2026-05-29,
ADR-011); self-heals in-process.

Polls Riot's local Live Client API (:2999 /liveclientdata/allgamedata) and
POSTs the JSON to the in-process vision server which caches it for the
dashboard / coaches. Post 1-PC consolidation everything runs on Legion, so
the relay reads :2999 in-process and self-heals when the cached snapshot
goes stale.

Started by the rc-shell service host (ops/launcher/service_host.py, manifest
ops/launcher/services.json, service `liveclient_relay`), which restarts it if
it exits. The old RC-LiveClientRelay ONLOGON task was unregistered by the
2026-10-31 launcher cutover (docs/OPERATIONS.md, "Moved to the app"): do not
register it again, a second relay would race the host's. Nothing starts it at
boot. To run it by hand (the host's copy stopped), from the repo root:
  python tools/liveclient_relay.py

When in champ select / not in game, /liveclientdata returns 404 - relay
backs off and retries.
"""
from __future__ import annotations

import importlib.util
import json
import logging
import os
import re
import ssl
import sys
import time
import urllib.request
import urllib.error
import urllib.parse
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from types import ModuleType

LIVE_URLS = [
    "https://127.0.0.1:2999/liveclientdata/allgamedata",
    "http://127.0.0.1:2999/liveclientdata/allgamedata",
]

_ROOT = Path(__file__).resolve().parent.parent


def _load_sibling(name: str, rel: str) -> ModuleType | None:
    """Return a core helper loaded by file path, or None.

    The relay also runs as a standalone copy with no repo (so no ``core/``)
    above it, and it never puts the repo on sys.path, so the helper is loaded
    from its file when present.
    """
    path = _ROOT / rel
    if not path.is_file():
        return None
    mod = sys.modules.get(name)
    if mod is not None:
        return mod
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        return None
    mod = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(mod)
    except (ImportError, OSError, SyntaxError):
        return None
    sys.modules[name] = mod
    return mod


def _state_root() -> Path:
    """Return the runtime-state root (WA9, s185 C45a; core/runtime_paths.py).

    The per-user folder in the packaged profile, else this checkout.
    """
    paths = _load_sibling("rc_relay_runtime_paths", "core/runtime_paths.py")
    return paths.state_root() if paths is not None else _ROOT


# Lane 8 audit 2026-08-03. The service host runs this under pythonw.exe
# (originally read from the RC-LiveClientRelay task XML; the host keeps that
# windowless interpreter and sends service stdout to DEVNULL), which has NO
# CONSOLE, so every print() this module used to emit went nowhere - including
# the errors. The module even documented that exact failure ("401s ...
# silently (pythonw, no console) -> coach dead") and then reported through
# print() anyway. Log to a
# file, on the in-tree precedent in tools/daemon_slayer_extract.py
# `_configure_logging`.
# RM-812: a non-empty RC_LIVECLIENT_RELAY_LOG replaces the default file. It is
# read at import, when the handler is built; the test suite points it at
# tmp_path, so a relay child a test starts leaves the live log alone.
LOG_FILE_ENV = "RC_LIVECLIENT_RELAY_LOG"
_DEFAULT_LOG_FILE = _ROOT / "logs" / "liveclient_relay.log"


def _log_file() -> Path:
    """<state root>/logs/liveclient_relay.log, or a non-empty ``RC_LIVECLIENT_RELAY_LOG``."""
    override = (os.environ.get(LOG_FILE_ENV) or "").strip()
    return Path(override) if override else _state_root() / "logs" / "liveclient_relay.log"


class _LFFileHandler(logging.FileHandler):
    """FileHandler that writes LF rows on every OS (RM-481).

    The stdlib ``FileHandler._open`` passes no ``newline=``, so on Windows each
    record's LF becomes CRLF. This is an inline copy of
    ``core.log_rotation.LFFileHandler`` on purpose: the file also runs as a
    standalone copy with no repo (so no ``core/``) above it, and cannot import it.
    tests/test_log_handlers_lf_s144p199.py pins the three copies identical.
    """

    def _open(self):
        return self._builtin_open(
            self.baseFilename, self.mode,
            encoding=self.encoding, errors=self.errors, newline="\n")


_LOG_FILE = _log_file()
_LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
        _LFFileHandler(str(_LOG_FILE), encoding="utf-8"),
    ],
)
# REL-3 (ADR-021 D4, s185 C45a): a separate process, so the main process's
# redaction never reaches it; secrets are redacted on its own root handlers
# (core/log_scrub.py, loaded from its file; a standalone copy has none).
_SCRUB = _load_sibling("rc_relay_log_scrub", "core/log_scrub.py")
if _SCRUB is not None:
    _SCRUB.install_root_redaction()
log = logging.getLogger("liveclient_relay")


def _upload_url() -> str:
    """Where to POST the snapshot.

    Defaults to LOOPBACK. This used to be a hardcoded LAN address, which
    still resolves on this box but is wrong on both counts post-ADR-011: both
    ends are the same machine, so the X-RC-Token crossed the LAN interface in
    cleartext for nothing, and a DHCP change would have killed the relay
    silently (see the logging note above). Overridable for the same reason
    `core/game_host.py` is - the host is config, not code.

    s144 true-audit (S144-T-2352): an empty or blank RC_VISION_UPLOAD_URL was
    returned as-is, so every upload raised ValueError ("unknown url type");
    it now means the default, like an unset one.
    """
    return ((os.environ.get("RC_VISION_UPLOAD_URL") or "").strip()
            or "http://127.0.0.1:8889/upload-liveclient")


_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


# S144-T-2352: the override was never checked, so a file:// or ftp:// value
# failed on every tick instead of once at start. Only http(s) with a host and
# a usable port is a target. s197: the host must be loopback. A remote one was
# allowed with a warning, and the upload carries the vision token; RC listens
# on loopback only (operator order 2026-12-08), so nothing valid is lost.
def _upload_url_problem(url: str) -> str | None:
    """Why ``url`` cannot be the upload target, or None when it can."""
    try:
        parts = urllib.parse.urlsplit(url)
        host = parts.hostname
    except ValueError:
        return "not a parseable URL"
    try:
        port_ok = parts.port != 0
    except ValueError:
        port_ok = False
    if parts.scheme not in {"http", "https"}:
        return "scheme must be http or https"
    if not host:
        return "no host"
    if not port_ok:
        return "port must be a number from 1 to 65535"
    if "@" in parts.netloc or host not in _LOOPBACK_HOSTS:
        return "host must be loopback: the vision token is sent nowhere else"
    return None


# S144-T-2350: urlopen's default opener honours HTTP_PROXY / HTTPS_PROXY and
# the Windows Internet Settings proxy with no loopback exception (measured: a
# set HTTP_PROXY received "POST http://127.0.0.1:.../upload-liveclient" with
# the X-RC-Token header). The upload carries the token, so it never goes
# through a proxy. s197: nor after a redirect, where urllib copies the header
# onto the next host. Own copy of core/loopback_http.py (see _load_sibling).
class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_args: object, **_kwargs: object) -> None:
        """Return None: the 30x raises, nothing follows it."""


def _build_direct_opener() -> urllib.request.OpenerDirector:
    """Return an opener that uses no proxy and follows no redirect."""
    return urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())


_DIRECT = _build_direct_opener()


def _token_candidates() -> list[Path]:
    """Config files searched for the vision token, in priority order."""
    return [_state_root() / "config" / "vision_token.txt",
            Path(__file__).resolve().parent / "vision_token.txt"]


def _resolve_auth_token() -> str:
    """Resolve env -> config file -> "" (NEVER a hardcoded token).

    Canonical source (item 242) is repo config/vision_token.txt. There used to
    be a hardcoded 32-hex fallback here, directly beneath a comment saying
    "Never reintroduce a token hardcode as the live path". It was dead (it did
    not match the live token) but it was actively harmful in two ways: a
    missing config silently produced a WRONG token, so every upload 401'd with
    no report; and `dashboard/routes_static.py` serves this file's SOURCE at
    /agent/liveclient_relay.py with no auth check, on a `::` bind - so the
    literal was published to the LAN and tailnet. Returning "" instead lets
    the caller fail loudly.

    s144 true-audit (S144-T-2347): a value that cannot be sent as an
    X-RC-Token header is no token. An EMPTY config file raised IndexError at
    import (``"".splitlines()[0]``) and a non-UTF-8 one UnicodeDecodeError -
    both crashed the module before ``__main__`` ran, under pythonw with stdout
    on DEVNULL, so the service host restarted a silent crash forever. A
    BOM-prefixed file (Notepad's UTF-8) kept U+FEFF on the token, and
    http.client then raised UnicodeEncodeError on every upload. A
    whitespace-only RC_VISION_TOKEN returned "" WITHOUT reading the config
    file. Now each source is decoded as utf-8-sig, stripped, and must be 1..512
    printable non-space ASCII characters; anything else is skipped with a
    warning that never carries the value.
    """
    env = _clean_token(os.environ.get("RC_VISION_TOKEN") or "")
    if env is None:
        log.warning("RC_VISION_TOKEN is not a printable-ASCII token; ignored")
    elif env:
        return env
    for cand in _token_candidates():
        try:
            raw = cand.read_bytes() if cand.is_file() else b""
            first = raw.decode("utf-8-sig").splitlines()[:1]
        except (OSError, UnicodeDecodeError) as exc:
            log.warning("vision token file %s unreadable: %s", cand.name,
                        type(exc).__name__)
            continue
        tok = _clean_token(first[0] if first else "")
        if tok is None:
            log.warning("vision token file %s does not hold a printable-ASCII "
                        "token on its first line; ignored", cand.name)
        elif tok:
            return tok
    return ""


_TOKEN_RE = re.compile(r"[!-~]{1,512}")


def _clean_token(raw: str) -> str | None:
    """Return the stripped token, "" when blank, None when not sendable."""
    tok = raw.strip()
    if not tok:
        return ""
    return tok if _TOKEN_RE.fullmatch(tok) else None


# The current X-RC-Token, re-read from its sources after a 401.
#
# s144 true-audit (S144-T-2349): the token was resolved ONCE at import, so a
# rewritten config/vision_token.txt left the relay 401ing every tick until
# something restarted it - the module docstring's own "coach dead" case. A
# 401 now re-resolves it, at most once per ``REREAD_S`` so a server that
# refuses every token is not hammered with file reads.
class _Token:
    REREAD_S = 30.0

    def __init__(self, value: str) -> None:
        self.value = value
        self._next_reread = 0.0

    def after_401(self, now: float) -> bool:
        """Re-resolve the token; True when a DIFFERENT usable one was found."""
        if now < self._next_reread:
            return False
        self._next_reread = now + self.REREAD_S
        fresh = _resolve_auth_token()
        if fresh and fresh != self.value:
            self.value = fresh
            log.info("vision token re-read after a 401: it changed")
            return True
        return False


TOKEN = _resolve_auth_token()
_token = _Token(TOKEN)
INTERVAL = 1.0   # seconds between polls when in-game
BACKOFF = 2.0    # seconds when not in-game (short so verbose log shows quickly)
# vision_server/_http.py MAX_BODY_BYTES (not importable: this file also runs as
# a standalone copy). A bigger :2999 body would only be refused there, every
# tick, after being read into memory here without a bound.
MAX_PAYLOAD_BYTES = 10 * 1024 * 1024
_MAX_REPLY_BYTES = 64 * 1024

# Riot's :2999 uses a self-signed cert with older crypto. Python 3.10+
# defaults reject it ("UNEXPECTED_EOF_WHILE_READING"). Loosen the context:
# - skip verification (self-signed)
# - drop the cipher security level (legacy ciphers OK for localhost)
# - allow older TLS versions
_ssl_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
_ssl_ctx.check_hostname = False
_ssl_ctx.verify_mode = ssl.CERT_NONE
try:
    _ssl_ctx.set_ciphers("ALL:@SECLEVEL=0")
except ssl.SSLError:
    pass
try:
    _ssl_ctx.minimum_version = ssl.TLSVersion.TLSv1
except (AttributeError, ValueError):
    pass


def _try_one(url: str) -> tuple[bytes | None, str]:
    """Try one URL. Returns (payload, status_string)."""
    try:
        kwargs = {"timeout": 2}
        if url.startswith("https"):
            kwargs["context"] = _ssl_ctx
        with urllib.request.urlopen(url, **kwargs) as r:
            body = r.read(MAX_PAYLOAD_BYTES + 1)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None, "404"
        return None, f"http {e.code} {e.reason}"
    except urllib.error.URLError as e:
        return None, f"url {e.reason}"
    except Exception as e:  # noqa: BLE001
        return None, f"{type(e).__name__}: {e}"
    problem = _payload_problem(body)
    return (None, problem) if problem else (body, "ok")


# s144 true-audit (S144-T-2348): the body was read without a bound and
# forwarded unparsed. The vision server answers a non-object or non-JSON
# body with HTTP 200 and ``{"error": ...}`` (vision_server/_relay.py
# handle_upload_liveclient), which ``upload`` never read, so junk was
# dropped there on every tick while this side logged success. The body must
# now be at most MAX_PAYLOAD_BYTES and a JSON object.
def _payload_problem(body: bytes) -> str | None:
    """Why a :2999 body is not worth uploading, or None when it is."""
    if len(body) > MAX_PAYLOAD_BYTES:
        return f"payload over {MAX_PAYLOAD_BYTES} bytes"
    try:
        parsed = json.loads(body)
    except (ValueError, RecursionError):
        return "payload is not JSON"
    if not isinstance(parsed, dict):
        return "payload is not a JSON object"
    return None


def fetch_live() -> bytes | None:
    """Return the :2999 snapshot as checked bytes, or None (no game, or a failure)."""
    last_err = ""
    for url in LIVE_URLS:
        payload, status = _try_one(url)
        if payload is not None:
            _note_fetch_recovered()
            return payload
        if status == "404":
            log.debug("skip %s -> 404 (not in game)", url)
            return None
        last_err = f"{url[:8]} -> {status}"
    _log_fetch_failure(last_err)
    return None


_last_fetch_failure: str | None = None


def _log_fetch_failure(detail: str) -> None:
    """WARNING on a CHANGE of failure mode, DEBUG while it repeats.

    Caught immediately after deploying the FileHandler, by reading the log
    the old code could never write: with no game running, :2999 is not
    listening, so every poll fails and the first version logged a WARNING
    every ~6 seconds forever - roughly 2 MB/day of identical lines, which
    would bury the one line that matters (the 401 this audit exists to make
    visible). Giving the module a real output channel is only half the job;
    the other half is not flooding it. The transition is the signal.
    """
    global _last_fetch_failure
    if detail != _last_fetch_failure:
        log.warning("liveclient fetch failing: %s", detail)
        _last_fetch_failure = detail
    else:
        log.debug("liveclient fetch still failing: %s", detail)


def _note_fetch_recovered() -> None:
    global _last_fetch_failure
    if _last_fetch_failure is not None:
        log.info("liveclient fetch recovered")
        _last_fetch_failure = None


# The vision server answered the upload without ``{"ok": true}``.
class _UploadRejectedError(Exception):
    pass


_REPLY_TOKEN_RE = re.compile(r"[a-z_ ]{1,40}")


# S144-T-2348: the reply was read and discarded, so an upload the server
# REFUSED in a 200 body (``{"error": "bad_body"}``) counted as delivered.
# S144-T-2350: sent through ``_DIRECT``, never a configured proxy.
def upload(data: bytes) -> None:
    """POST one snapshot; raise unless the vision server acknowledged it.

    Raises:
        _UploadRejectedError: the reply is not an ``ok`` acknowledgement.
        urllib.error.URLError: the target is refused, or the request failed.

    """
    target = _upload_url()
    problem = _upload_url_problem(target)
    if problem:
        raise urllib.error.URLError(problem)
    req = urllib.request.Request(
        target, data=data, method="POST",
        headers={"X-RC-Token": _token.value,
                 "Content-Type": "application/json"},
    )
    with _DIRECT.open(req, timeout=3) as resp:
        raw = resp.read(_MAX_REPLY_BYTES + 1)
    try:
        reply = json.loads(raw) if len(raw) <= _MAX_REPLY_BYTES else None
    except (ValueError, RecursionError):
        reply = None
    if isinstance(reply, dict) and reply.get("ok") is True:
        return
    err = reply.get("error") if isinstance(reply, dict) else None
    # The server's error is a fixed token; anything else is not echoed.
    if not (isinstance(err, str) and _REPLY_TOKEN_RE.fullmatch(err)):
        err = "unreadable reply"
    raise _UploadRejectedError(err)


# Log a CHANGE of failure at ERROR, a repeat at DEBUG, then recovery.
#
# S144-T-2351: every failed upload logged an ERROR, so a vision server that
# was down or refusing the token during a game wrote one identical line per
# second - the flood ``_log_fetch_failure`` already prevents on the fetch
# side, burying the one 401 line this module exists to make visible.
class _FailureLog:
    def __init__(self, what: str) -> None:
        self.what = what
        self.last: str | None = None

    def fail(self, detail: str) -> None:
        if detail != self.last:
            log.error("%s failed: %s", self.what, detail)
            self.last = detail
        else:
            log.debug("%s still failing: %s", self.what, detail)

    def ok(self) -> None:
        if self.last is not None:
            log.info("%s recovered", self.what)
            self.last = None


_upload_log = _FailureLog("upload")
_HTTP_UNAUTHORIZED = 401


# Never raises: the service host would restart a dead relay, but a tick
# error is a reason to log, not to drop the process.
#
# S144-T-2353: paced on time.monotonic. The wall clock let a backward clock
# step stall the relay for the size of the step (``INTERVAL - (now - t0)``
# with ``now < t0``); the sleep is now also capped at INTERVAL.
def _tick() -> float:
    """One poll + upload; return the seconds to sleep before the next one."""
    t0 = time.monotonic()
    payload = fetch_live()
    if payload is None:
        return BACKOFF
    try:
        upload(payload)
    except urllib.error.HTTPError as exc:
        # 401 here is the documented killer: a stale or missing token means
        # the relay cache stays empty and the coach never sees the live game.
        # It must be loud in the LOG, the only channel that survives pythonw.
        if exc.code == _HTTP_UNAUTHORIZED:
            _token.after_401(time.monotonic())
        _upload_log.fail(f"HTTP {exc.code} {exc.reason}")
    except _UploadRejectedError as exc:
        _upload_log.fail(f"rejected by the vision server: {exc}")
    except Exception as exc:  # noqa: BLE001
        _upload_log.fail(f"{type(exc).__name__}: {exc}")
    else:
        _upload_log.ok()
        log.debug("ok %dB in %dms", len(payload),
                  int((time.monotonic() - t0) * 1000))
    return min(INTERVAL, max(0.1, INTERVAL - (time.monotonic() - t0)))


def loop(ticks: int | None = None) -> None:
    """Relay forever, or for ``ticks`` ticks (tests)."""
    target = _upload_url()
    log.info("liveclient relay -> %s every %ss", target, INTERVAL)
    done = 0
    while ticks is None or done < ticks:
        time.sleep(_tick())
        done += 1


# A blank token or a refused target exits 2 (SystemExit) so the service host
# records a failed exit (its launcher_status.json last_error) instead of a
# reassuring 0 while the relay does nothing.
def main() -> int:
    """Check the token and target, then relay; the exit code for the host."""
    if not _token.value:
        log.error("no vision token: set RC_VISION_TOKEN or create %s",
                  _token_candidates()[0])
        sys.exit(2)
    problem = _upload_url_problem(_upload_url())
    if problem:
        log.error("RC_VISION_UPLOAD_URL refused: %s", problem)
        sys.exit(2)
    try:
        loop()
    except KeyboardInterrupt:
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
