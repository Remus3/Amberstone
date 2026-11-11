"""
keybind_listener.py - Left Alt + 1/2/3 keybinds for decision_detector.

Runs Legion-local (1-PC, ADR-011). Hooks global keypresses (left alt+1 /
left alt+2 / left alt+3) and POSTs to Legion's /api/decisions/respond_active
so the operator can answer mid-game without alt-tabbing to the dashboard.

Left Alt + number row was chosen for tenkeyless keyboards (no numpad)
and because Alt+1..6 are NOT bound in League's default keymap - unlike
Ctrl+1..6 which would item-cast slots 1/2/3 alongside the listener fire.

ADR-007 (s169) - phase-1 ship. Optional install; the dashboard banner
buttons keep working without this. The point of the keybinds is to
preserve game focus.

Default keymap:
    Left Alt + 1   -> choice_index = 0  (decision.options[0])
    Left Alt + 2   -> choice_index = 1  (decision.options[1])
    Left Alt + 3   -> dismiss           ("skip")

Override via env vars RC_KEY_A / RC_KEY_B / RC_KEY_DISMISS (use `keyboard`
names - see https://github.com/boppreh/keyboard).

Status: optional and unscheduled (docs/ARCHITECTURE.md agent table); the
rc-shell service host does not start it. It runs straight from the repo, so
there is no separate deploy folder to copy it to.

Run (one time), from the repo root:
    1. Install dependency:  $env:LOCALAPPDATA/Programs/Python/Python314/python.exe -m pip install keyboard
    2. Run:                 $env:LOCALAPPDATA/Programs/Python/Python314/python.exe tools/keybind_listener.py

Scheduled task, only if you want it at every logon (PowerShell; runs as the
current user, ONLOGON; <repo> is this checkout's root). RM-404: this was a caret-
continued `schtasks /Create`, and a caret does NOT continue a line in
PowerShell - it parsed as two commands with zero errors and dropped the
/TR payload. Register-ScheduledTask takes the executable and its
arguments separately. Pinned by
tests/test_scheduled_task_docstring_commands.py.

    Register-ScheduledTask -TaskName "RC-KeybindListener" -Force -RunLevel Highest `
        -Trigger (New-ScheduledTaskTrigger -AtLogOn) `
        -Action (New-ScheduledTaskAction -Execute "$env:LOCALAPPDATA/Programs/Python/Python314/python.exe" -Argument '<repo>\\tools\\keybind_listener.py')

Note on permissions: the `keyboard` library hooks the Win32 low-level
keyboard event API. On Windows it works without admin for most users;
some League fullscreen modes block global hooks - start the listener
BEFORE launching League to be safe.

Rate-limit: a per-key QUIET-PERIOD debounce (S144-T-822). A key fires only
when it has been quiet for _DEBOUNCE_S (1.1 s) since its previous press
event, and every event - fired or not - restarts that window. The
`keyboard` library (0.13.5) calls a hotkey back on EVERY key-down, OS
auto-repeat included, and the old fixed 250 ms window re-posted every
250 ms while a key was held. 1.1 s covers the longest Windows repeat delay
(about 1 s), so a held key fires once. It also stops a quick second press
from answering a decision the operator has not seen: the endpoint resolves
whichever decision is FIRST pending, and the first press already resolved
the one on screen.

Control token (S144-T-816 / S144-T-817): /api/decisions/respond_active is
a control endpoint (RM-240), so once the dashboard runs with RC_DASH_TOKEN
set every POST needs a matching X-RC-Token. Set the same RC_DASH_TOKEN in
this listener's environment. It is sent only to a loopback host: the TLS
context below does not verify the certificate, so a remote host could be
anyone. The token is never logged.

RC_LEGION_HOST (S144-T-818) must be a bare host name, an IPv4 address or
an IPv6 address (bracketed or not); anything else - a port, a path, user
info, whitespace - falls back to 127.0.0.1 with a warning.

Failure mode: if the dashboard is unreachable, the script logs and keeps
running - no game disruption. The dashboard banner still records
choices on its own. A 401 / 403 is logged with what to fix.
"""
from __future__ import annotations

import http.client
import ipaddress
import json
import logging
import os
import re
import ssl
import sys
import threading
import time
import urllib.error
import urllib.request

_log = logging.getLogger("rc.keybind")

_DEFAULT_HOST = "127.0.0.1"
# One DNS label: letters, digits and inner hyphens, at most 63 chars.
_LABEL = r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
_HOSTNAME = re.compile(rf"{_LABEL}(?:\.{_LABEL})*")


def _legion_host_from_env(raw=None):
    """``RC_LEGION_HOST`` as a bare host, else 127.0.0.1 (S144-T-818).

    Accepts a DNS name or IPv4 address (``_HOSTNAME``, at most 253 chars)
    or an IPv6 address with or without brackets (returned unbracketed, no
    zone id). Anything else - ``host:port``, a path, ``user@host``,
    whitespace inside, a half bracket - was pasted into the URL as-is
    before, which made it unparseable or moved the request to another host.
    """
    if raw is None:
        raw = os.environ.get("RC_LEGION_HOST")
    if raw is None:
        return _DEFAULT_HOST
    host = str(raw).strip()
    if host.startswith("[") and host.endswith("]"):
        host = host[1:-1]
    # A half bracket is left in place: it fails both checks below.
    if ":" in host:
        try:
            if "%" not in host:
                return str(ipaddress.IPv6Address(host))
        except ValueError:
            pass
    elif len(host) <= 253 and _HOSTNAME.fullmatch(host):
        return host
    if host or str(raw).strip():
        _log.warning("RC_LEGION_HOST=%r is not a bare host name or IP "
                     "address; using %s", str(raw)[:80], _DEFAULT_HOST)
    return _DEFAULT_HOST


def _url_host(host: str) -> str:
    """HOST as it goes into a URL: an IPv6 address is bracketed."""
    return f"[{host}]" if ":" in host else host


def _is_loopback_host(host: str) -> bool:
    """True for localhost, 127.0.0.0/8 and ::1 (bracketed or not)."""
    h = str(host or "").strip()
    if h.startswith("[") and h.endswith("]"):
        h = h[1:-1]
    if h.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(h).is_loopback
    except ValueError:
        return False


LEGION_HOST = _legion_host_from_env()


def _legion_port_from_env(raw=None):
    """``RC_LEGION_PORT`` as a TCP port (1-65535), else the dashboard's 8888.

    S144-P-366: this was ``int(os.environ.get(...))`` at import, so a typo
    crashed the listener before it could bind a single key.
    """
    if raw is None:
        raw = os.environ.get("RC_LEGION_PORT")
    try:
        port = int(raw) if raw is not None else 8888
    except (TypeError, ValueError):
        return 8888
    return port if 1 <= port <= 65535 else 8888


LEGION_PORT = _legion_port_from_env()
RESPOND_URL = (f"https://{_url_host(LEGION_HOST)}:{LEGION_PORT}"
               "/api/decisions/respond_active")


def _key_from_env(name: str, default: str) -> str:
    """Env var NAME as a `keyboard` hotkey name; blank or unset = DEFAULT.

    S144-T-821: a blank value used to replace the default with "" (or
    spaces), which the keyboard library rejects at startup.
    """
    raw = os.environ.get(name)
    value = raw.strip() if isinstance(raw, str) else ""
    return value or default


# Default keybinds - use `keyboard` library names. Left Alt + number row
# above QWERTY (tenkeyless-friendly; collision-free with League which
# only binds Ctrl+1..6 to items, not Alt+1..6).
KEY_A = _key_from_env("RC_KEY_A", "left alt+1")
KEY_B = _key_from_env("RC_KEY_B", "left alt+2")
KEY_DISMISS = _key_from_env("RC_KEY_DISMISS", "left alt+3")

# Quiet-period debounce (module docstring, S144-T-822): a key fires only
# after this long with no press event of its own.
_DEBOUNCE_S = 1.1

# The reply is logged as a 120-char snippet; never read more than this.
_MAX_REPLY_BYTES = 4096

# RC's own dashboard serves an mkcert leaf that this process does not
# verify (1-PC, ADR-011: the default host is loopback). Because nothing
# here proves who answers, the control token goes to a loopback host only
# (_request_headers). Census row: tests/test_tls_noverify_census_s144p313.py.
_SSL_CTX = ssl.create_default_context()
_SSL_CTX.check_hostname = False
_SSL_CTX.verify_mode = ssl.CERT_NONE

_last_press_at: dict[str, float] = {}
_fire_lock = threading.Lock()
_token_withheld_warned = False


def _dash_token() -> str:
    """RC_DASH_TOKEN, stripped like the dashboard's own gate strips it."""
    raw = os.environ.get("RC_DASH_TOKEN")
    return raw.strip() if isinstance(raw, str) else ""


def _request_headers(host: str) -> tuple[dict[str, str], bool]:
    """(headers, token_sent) for a POST to HOST (S144-T-816 / S144-T-817)."""
    global _token_withheld_warned
    headers = {"Content-Type": "application/json"}
    token = _dash_token()
    if not token:
        return headers, False
    if not (token.isascii() and token.isprintable()):
        # http.client rejects a CR / LF / control character in a header
        # with a ValueError that QUOTES the value, and the dashboard's gate
        # could never match a non-ASCII token against a latin-1 header.
        _log.warning("RC_DASH_TOKEN holds a control or non-ASCII character; "
                     "not sent")
        return headers, False
    if _is_loopback_host(host):
        headers["X-RC-Token"] = token
        return headers, True
    if not _token_withheld_warned:
        _token_withheld_warned = True
        _log.warning("RC_DASH_TOKEN is set but NOT sent: %s is not a loopback "
                     "host and this listener does not verify the dashboard's "
                     "certificate", host)
    return headers, False


def _snippet(raw: bytes) -> str:
    """A reply body as one printable ASCII log token (S144-T-819)."""
    return ascii(raw.decode("utf-8", errors="replace")[:120])


def _log_http_error(exc: urllib.error.HTTPError, token_sent: bool,
                    choice_index, dismiss) -> None:
    code = exc.code
    if code == 404:
        # The common case: no decision is pending. Info, not error - the
        # operator pressed early or after the decision auto-expired.
        _log.info("no pending decision (idx=%s dismiss=%s)",
                  choice_index, dismiss)
    elif code == 401 and token_sent:
        _log.warning("401 unauthorized: the dashboard rejected the X-RC-Token "
                     "from RC_DASH_TOKEN - set it to the dashboard's value")
    elif code == 401:
        _log.warning("401 unauthorized: the dashboard requires a control "
                     "token - set RC_DASH_TOKEN in this listener's "
                     "environment (sent to a loopback host only)")
    elif code == 403:
        _log.warning("403 refused: the dashboard refused this peer for "
                     "control POSTs (cross-origin or not a loopback / "
                     "tailnet peer)")
    else:
        _log.warning("HTTPError %s: %s", code, ascii(str(exc.reason))[:200])


def _post_respond(*, choice_index: int | None = None,
                  dismiss: bool = False) -> None:
    body = {"dismiss": dismiss}
    if not dismiss and choice_index is not None:
        body["choice_index"] = choice_index
    data = json.dumps(body).encode("utf-8")
    headers, token_sent = _request_headers(LEGION_HOST)
    req = urllib.request.Request(
        RESPOND_URL,
        data=data,
        method="POST",
        headers=headers,
    )
    try:
        with urllib.request.urlopen(req, context=_SSL_CTX, timeout=3) as r:
            payload = r.read(_MAX_REPLY_BYTES)
        _log.info("posted choice (idx=%s dismiss=%s) -> %s",
                  choice_index, dismiss, _snippet(payload))
    except urllib.error.HTTPError as exc:
        try:
            _log_http_error(exc, token_sent, choice_index, dismiss)
        finally:
            exc.close()
    except urllib.error.URLError as exc:
        _log.warning("URLError: %s", ascii(str(exc.reason))[:200])
    except ValueError as exc:
        # A bad URL or header. Its text can quote a header value, and the
        # X-RC-Token is a header, so only the type is logged.
        _log.warning("post failed: %s", type(exc).__name__)
    except (OSError, http.client.HTTPException) as exc:
        # S144-T-820: was `except Exception`. A socket / TLS / timeout
        # error or a broken HTTP reply is expected here; any other
        # exception is a bug and now surfaces from the POST thread.
        _log.warning("post failed: %s: %s", type(exc).__name__,
                     ascii(str(exc))[:200])


def _fire(label: str, *, choice_index: int | None = None,
          dismiss: bool = False) -> None:
    now = time.monotonic()
    with _fire_lock:
        prev = _last_press_at.get(label)
        # Every press event restarts the quiet window, fired or not, so
        # OS auto-repeat on a held key never re-fires (S144-T-822). A key
        # never pressed before always fires, whatever the clock reads.
        _last_press_at[label] = now
        if prev is not None and now - prev < _DEBOUNCE_S:
            return
    # Dispatch on a background thread so the keyboard hook returns fast.
    # Daemon: a POST in flight (3 s timeout) must not hold up Ctrl+C.
    threading.Thread(
        target=_post_respond,
        kwargs={"choice_index": choice_index, "dismiss": dismiss},
        daemon=True,
        name=f"rc-keybind-post-{label}",
    ).start()


def main() -> int:
    # S144-T-823: was at import, configuring the root logger of anything
    # that imported this module (tests included).
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%H:%M:%S",
    )
    try:
        import keyboard
    except ImportError:
        sys.stderr.write(
            "ERROR: `keyboard` package not installed.\n"
            "Install with:  $env:LOCALAPPDATA/Programs/Python/Python314/python.exe -m pip install keyboard\n"
        )
        return 2

    _log.info("RC keybind listener starting")
    _log.info("  endpoint: %s", RESPOND_URL)
    _log.info("  A      = %s", KEY_A)
    _log.info("  B      = %s", KEY_B)
    _log.info("  dismiss= %s", KEY_DISMISS)
    _log.info("  token  = %s", "RC_DASH_TOKEN set" if _dash_token() else "none")
    _log.info("press Ctrl+C to exit")

    bindings = (
        ("RC_KEY_A", KEY_A, lambda: _fire("A", choice_index=0)),
        ("RC_KEY_B", KEY_B, lambda: _fire("B", choice_index=1)),
        ("RC_KEY_DISMISS", KEY_DISMISS, lambda: _fire("dismiss", dismiss=True)),
    )
    for var, key, callback in bindings:
        try:
            keyboard.add_hotkey(key, callback)
        except ValueError as exc:
            # S144-T-821: a typo here used to end the listener in a
            # traceback. The library's hook threads are daemons, so
            # returning ends the process with no hook left behind.
            _log.error("%s=%s is not a key the keyboard library knows (%s); "
                       "fix or unset it", var, ascii(key), ascii(str(exc)))
            return 2
    try:
        keyboard.wait()   # blocks forever
    except KeyboardInterrupt:
        _log.info("interrupted, exiting")
    return 0


if __name__ == "__main__":
    sys.exit(main())
