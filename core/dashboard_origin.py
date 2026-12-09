"""Where the :8888 dashboard actually serves, for RC's own local clients.

s185 C56. The dashboard speaks TLS only when the mkcert pair
``<app dir>/ops/tls/rc.pem`` + ``rc-key.pem`` exists (``dashboard/server.py``
``_build_server``); an installed app ships no pair, so it serves plain HTTP.
Clients that hard-coded ``https://127.0.0.1:8888`` (the hotkey listener, the
LCU agent's default) failed every request in the packaged profile.

:func:`dashboard_origin` resolves, in order:

1. ``RC_DASHBOARD_BASE`` - an explicit override (the knob ``tools/lcu_agent.py``
   always honoured), trailing ``/`` dropped.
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
from pathlib import Path
from typing import Mapping
from urllib.parse import urlsplit

from core.ports import DASHBOARD
from core.runtime_paths import install_root, state_path

OVERRIDE_ENV = "RC_DASHBOARD_BASE"
STATUS_PARTS = ("ops", "runtime", "launcher_status.json")
MAX_STATUS_BYTES = 64 * 1024
_LOOPBACK_NAMES = ("127.0.0.1", "localhost")


def tls_pair_paths(app_root: Path) -> tuple[Path, Path]:
    """The mkcert pair the dashboard looks for under ``app_root``."""
    tls = Path(app_root) / "ops" / "tls"
    return tls / "rc.pem", tls / "rc-key.pem"


def cert_rule_scheme(app_root: Path) -> str:
    """``https`` when the dashboard's TLS pair exists under ``app_root``, else ``http``."""
    cert, key = tls_pair_paths(app_root)
    return "https" if cert.exists() and key.exists() else "http"


def valid_origin(text: object, port: int = DASHBOARD) -> str | None:
    """``scheme://host:port`` when ``text`` is a bare loopback dashboard origin, else None."""
    if not isinstance(text, str) or not text or len(text) > 256:
        return None
    try:
        parts = urlsplit(text)
        got_port = parts.port
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or got_port != port:
        return None
    if parts.hostname not in _LOOPBACK_NAMES or parts.username or parts.password:
        return None
    if parts.path or parts.query or parts.fragment:
        return None
    return f"{parts.scheme}://{parts.hostname}:{port}"


def status_file_origin(path: Path, port: int = DASHBOARD) -> str | None:
    """The validated ``origin`` from a launcher status file, else None."""
    try:
        with open(path, "rb") as fh:
            raw = fh.read(MAX_STATUS_BYTES + 1)
        if len(raw) > MAX_STATUS_BYTES:
            return None
        doc = json.loads(raw.decode("utf-8"))
    except (OSError, ValueError):
        return None
    return valid_origin(doc.get("origin"), port) if isinstance(doc, dict) else None


def dashboard_origin(*, environ: Mapping[str, str] | None = None,
                     status_path: Path | None = None,
                     app_root: Path | None = None,
                     port: int = DASHBOARD) -> str:
    """The origin RC's local clients should use for the dashboard (see the module doc)."""
    env = os.environ if environ is None else environ
    override = (env.get(OVERRIDE_ENV) or "").strip()
    if override:
        return override.rstrip("/")
    try:
        path = status_path or state_path(*STATUS_PARTS, environ=env)
        measured = status_file_origin(path, port)
    except Exception:  # noqa: BLE001 - never raise on a client's poll path
        measured = None
    if measured:
        return measured
    root = install_root() if app_root is None else app_root
    try:
        scheme = cert_rule_scheme(root)
    except OSError:
        scheme = "https"
    return f"{scheme}://127.0.0.1:{port}"
