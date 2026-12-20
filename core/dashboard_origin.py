"""Where the :8888 dashboard actually serves, for RC's own local clients.

s185 C56. The dashboard speaks TLS only when the mkcert pair
``<app dir>/ops/tls/rc.pem`` + ``rc-key.pem`` exists (``dashboard/server.py``
``_build_server``); an installed app ships no pair, so it serves plain HTTP.
Clients that hard-coded ``https://127.0.0.1:8888`` (the hotkey listener, the
LCU agent's default) failed every request in the packaged profile.

:func:`dashboard_origin` resolves, in order:

1. ``RC_DASHBOARD_BASE`` - an explicit override (the knob ``tools/lcu_agent.py``
   always honoured), ASCII whitespace and trailing ``/`` dropped. Any host is
   allowed (``tools/hotkey_listener._dash_headers`` withholds the token from a
   non-loopback one, s197), but a value no request could use - no http(s)
   scheme, no host, a bad port, userinfo, a query or fragment, or a space,
   control or non-ASCII character - is ignored and the next step answers
   (S144-T-2718).
2. The ``origin`` the service host MEASURED (``fetch_health_origin``) and wrote
   to ``<state root>/ops/runtime/launcher_status.json`` - the field the shell
   reads too (``rc-shell/src/service_status.js``). Accepted only as an exact
   ``http(s)://127.0.0.1|localhost:<port>`` with nothing after the port.
3. The dashboard's own rule, :func:`cert_rule_scheme`: https with the pair
   (today's dev behaviour), http without it.

Never raises: a client calls it on its poll path.
"""
from __future__ import annotations

import json
import os
from collections.abc import Mapping
from pathlib import Path
from urllib.parse import urlsplit

from core.ports import DASHBOARD
from core.runtime_paths import install_root, state_path

OVERRIDE_ENV = "RC_DASHBOARD_BASE"
STATUS_PARTS = ("ops", "runtime", "launcher_status.json")
MAX_STATUS_BYTES = 64 * 1024
MAX_ORIGIN_CHARS = 256
_LOOPBACK_NAMES = frozenset({"127.0.0.1", "localhost"})
_SCHEMES = frozenset({"http", "https"})
# ASCII whitespace only: str.strip() also eats U+3000 and friends (S144-T-2719).
_ASCII_WS = " \t\n\r\f\v"


def tls_pair_paths(app_root: Path) -> tuple[Path, Path]:
    """Return the mkcert pair the dashboard looks for under ``app_root``."""
    tls = Path(app_root) / "ops" / "tls"
    return tls / "rc.pem", tls / "rc-key.pem"


def cert_rule_scheme(app_root: Path) -> str:
    """``https`` when the dashboard's TLS pair exists under ``app_root``, else ``http``."""
    cert, key = tls_pair_paths(app_root)
    return "https" if cert.exists() and key.exists() else "http"


def valid_origin(text: object, port: int = DASHBOARD) -> str | None:
    """``scheme://host:port`` when ``text`` is a bare loopback dashboard origin, else None."""
    if not isinstance(text, str) or not text or len(text) > MAX_ORIGIN_CHARS:
        return None
    try:
        parts = urlsplit(text)
        got_port = parts.port
    except ValueError:
        return None
    if parts.scheme not in _SCHEMES or got_port != port:
        return None
    if parts.hostname not in _LOOPBACK_NAMES or parts.username or parts.password:
        return None
    if parts.path or parts.query or parts.fragment:
        return None
    return f"{parts.scheme}://{parts.hostname}:{port}"


def _usable_base(value: str) -> bool:
    """Whether a trimmed override is an http(s) URL a request could use."""
    # Printable ASCII with no space, no "?" or "#" (a query or fragment breaks
    # f"{base}/api/..."), within the length cap; then a parse with a host, a
    # valid port (or none) and no userinfo.
    if not value or len(value) > MAX_ORIGIN_CHARS or not value.isascii():
        return False
    if not value.isprintable() or any(ch in value for ch in " ?#"):
        return False
    try:
        parts = urlsplit(value)
        _ = parts.port
    except ValueError:
        return False
    return (parts.scheme.lower() in _SCHEMES and bool(parts.hostname)
            and parts.username is None and parts.password is None)


def valid_override(text: object) -> str | None:
    """Return a usable ``RC_DASHBOARD_BASE`` value, trimmed, else None."""
    # The value comes back as written, minus ASCII whitespace and trailing
    # "/" - a path prefix and any host stay (see the module doc, step 1).
    if not isinstance(text, str):
        return None
    value = text.strip(_ASCII_WS).rstrip("/")
    return value if _usable_base(value) else None


def status_file_origin(path: Path, port: int = DASHBOARD) -> str | None:
    """Return the validated ``origin`` from a launcher status file, else None."""
    try:
        with Path(path).open("rb") as fh:
            raw = fh.read(MAX_STATUS_BYTES + 1)
        if len(raw) > MAX_STATUS_BYTES:
            return None
        doc = json.loads(raw.decode("utf-8"))
    except (OSError, ValueError, RecursionError):
        # RecursionError: deeply nested JSON well inside the byte cap
        # (S144-T-2717); callers call this outside their own try blocks.
        return None
    return valid_origin(doc.get("origin"), port) if isinstance(doc, dict) else None


def dashboard_origin(*, environ: Mapping[str, str] | None = None,
                     status_path: Path | None = None,
                     app_root: Path | None = None,
                     port: int = DASHBOARD) -> str:
    """Return the origin RC's local clients should use for the dashboard (see the module doc)."""
    env = os.environ if environ is None else environ
    override = valid_override(env.get(OVERRIDE_ENV))
    if override:
        return override
    path = status_path or state_path(*STATUS_PARTS, environ=env)
    measured = status_file_origin(path, port)
    if measured:
        return measured
    root = install_root() if app_root is None else app_root
    try:
        scheme = cert_rule_scheme(root)
    except OSError:
        scheme = "https"
    return f"{scheme}://127.0.0.1:{port}"
