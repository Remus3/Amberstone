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
import importlib.util
import logging
import os
import ssl
import sys
import time
import urllib.request
import urllib.error
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from types import ModuleType

LIVE_URLS = [
    "https://127.0.0.1:2999/liveclientdata/allgamedata",
    "http://127.0.0.1:2999/liveclientdata/allgamedata",
]

_ROOT = Path(__file__).resolve().parent.parent


def _load_sibling(name: str, rel: str) -> "ModuleType | None":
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
    """
    return os.environ.get(
        "RC_VISION_UPLOAD_URL", "http://127.0.0.1:8889/upload-liveclient")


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
    """
    env = os.environ.get("RC_VISION_TOKEN")
    if env:
        return env.strip()
    for cand in _token_candidates():
        try:
            if cand.exists():
                line = cand.read_text(encoding="utf-8").splitlines()[0].strip()
                if line:
                    return line
        except OSError:
            pass
    return ""


TOKEN = _resolve_auth_token()
INTERVAL = 1.0   # seconds between polls when in-game
BACKOFF = 2.0    # seconds when not in-game (short so verbose log shows quickly)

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
            return r.read(), "ok"
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None, "404"
        return None, f"http {e.code} {e.reason}"
    except urllib.error.URLError as e:
        return None, f"url {e.reason}"
    except Exception as e:  # noqa: BLE001
        return None, f"{type(e).__name__}: {e}"


def fetch_live() -> bytes | None:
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


def upload(data: bytes) -> None:
    req = urllib.request.Request(
        _upload_url(), data=data, method="POST",
        headers={"X-RC-Token": TOKEN, "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=3) as resp:
        resp.read()


def loop() -> None:
    target = _upload_url()
    log.info("liveclient relay -> %s every %ss", target, INTERVAL)
    while True:
        t0 = time.time()
        try:
            payload = fetch_live()
            if payload is None:
                time.sleep(BACKOFF)
                continue
            upload(payload)
            log.debug("ok %dB in %dms", len(payload),
                      int((time.time() - t0) * 1000))
        except urllib.error.HTTPError as exc:
            # 401 here is the documented killer: a stale or missing token
            # means the relay cache stays empty and the coach never sees the
            # live game. It must be loud in the LOG, which is the only channel
            # that survives pythonw.
            log.error("upload failed: HTTP %s %s", exc.code, exc.reason)
        except Exception as exc:  # noqa: BLE001
            log.error("relay tick failed: %s", exc)
        sleep_for = max(0.1, INTERVAL - (time.time() - t0))
        time.sleep(sleep_for)


if __name__ == "__main__":
    if not TOKEN:
        # Exit non-zero so the service host records a failed exit (its
        # launcher_status.json last_error) instead of a reassuring 0 while the
        # relay does nothing.
        log.error("no vision token: set RC_VISION_TOKEN or create %s",
                  _token_candidates()[0])
        sys.exit(2)
    try:
        loop()
    except KeyboardInterrupt:
        sys.exit(0)
