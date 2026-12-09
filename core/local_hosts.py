# arch: loopback-only network identity | section=core
"""
core/local_hosts.py - this machine's network identity: loopback only.

OPERATOR ORDER 2026-12-08 ("remove tailscale as a thing"): RC is a
single-machine, loopback-only app. No tailnet name, tailnet or LAN address,
or extra TLS SAN is read from anywhere. Every Host / Origin allow-list and
the certificate SAN list are exactly ``LOOPBACK_HOSTS``.

The gitignored ``ops/local_hosts.json`` (``PATH``) may still exist on an
older install, holding tailnet / LAN keys. No RC code reads it for live
config any more, so those keys are inert; only the leak scanner
(tools/credential_history_scan.py) reads it, for values to hunt for in
history. ``tailnet_ipv4`` and ``cert_sans`` keep their signatures for their
callers (mc/server.py, agents/agent2_backend/ws_server.py) and ignore any
``cfg`` they are given.
"""
from __future__ import annotations

from pathlib import Path

PATH = Path(__file__).resolve().parent.parent / "ops" / "local_hosts.json"

# The only names this machine answers to, and the dashboard cert's SANs.
LOOPBACK_HOSTS: tuple[str, ...] = ("localhost", "127.0.0.1", "::1")


def tailnet_ipv4(cfg: object = None) -> None:
    """Return None: RC binds no tailnet address (``cfg`` is ignored)."""
    del cfg
    return None


def cert_sans(cfg: object = None) -> list[str]:
    """Return the TLS SAN list: the loopback names only (``cfg`` is ignored)."""
    del cfg
    return list(LOOPBACK_HOSTS)
