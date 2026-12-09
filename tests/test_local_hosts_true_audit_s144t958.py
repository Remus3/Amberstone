"""core/local_hosts.py after the loopback-only order (OPERATOR ORDER 2026-12-08).

S144-T-958..962 hardened a per-host config READER (BOM / UTF-16 decoding,
nesting depth, warnings, non-dict cfg, unusable SANs). The order "remove
tailscale as a thing" removed the reader itself: RC answers to loopback only,
so there is no file content left to mis-decode. These tests pin that the
stale gitignored ``ops/local_hosts.json`` an older install still has - in
any encoding or shape the old audit covered - can never widen a bind, a cert
SAN, a Host allow-list or a WebSocket Origin allow-list, and that the module
never raises or logs on it.
"""

from __future__ import annotations

import json
import logging
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from core import http_host_gate, local_hosts  # noqa: E402

LOOPBACK = frozenset({"localhost", "127.0.0.1", "::1"})
_DOC = {
    "tailnet_name": "rc-host",
    "tailnet_fqdn": "rc-host.example-tailnet.ts.net",
    "tailnet_ipv4": "100.64.0.7",
    "lan_ipv4": "192.0.2.10",
    "lan_subnet": "192.0.2.0/24",
    "cert_sans": ["rc-host", "rc-host.example-tailnet.ts.net", "100.64.0.7"],
}
_ENCODINGS = {
    "utf8": json.dumps(_DOC).encode("ascii"),
    "utf8-bom": b"\xef\xbb\xbf" + json.dumps(_DOC).encode("ascii"),
    "utf16": json.dumps(_DOC).encode("utf-16"),
    "nested": ("[" * 100_000 + "]" * 100_000).encode("ascii"),
    "garbage": b"\xff\xfe\x00{not json",
}


@pytest.fixture(params=sorted(_ENCODINGS))
def stale_file(request, tmp_path, monkeypatch):
    """A stale tailnet-bearing ops/local_hosts.json at local_hosts.PATH."""
    p = tmp_path / "ops" / "local_hosts.json"
    p.parent.mkdir()
    p.write_bytes(_ENCODINGS[request.param])
    monkeypatch.setattr(local_hosts, "PATH", p)
    return p


def test_stale_file_never_yields_a_tailnet_bind(stale_file):
    assert local_hosts.tailnet_ipv4() is None
    assert local_hosts.tailnet_ipv4(_DOC) is None


def test_stale_file_never_widens_the_cert_sans(stale_file):
    assert frozenset(local_hosts.cert_sans()) == LOOPBACK
    assert frozenset(local_hosts.cert_sans(_DOC)) == LOOPBACK


def test_stale_file_never_widens_mc_bind(stale_file):
    from mc import server
    assert server.bind_addresses() == ["127.0.0.1"]
    assert server.bind_addresses(_DOC) == ["127.0.0.1"]


def test_stale_file_never_widens_the_host_allowlist(stale_file, monkeypatch):
    monkeypatch.setattr(http_host_gate, "_allowed_names_cache", None)
    monkeypatch.setenv("RC_ALLOWED_HOSTS", "rc-host,evil.example")
    assert http_host_gate.allowed_host_names() == LOOPBACK
    assert http_host_gate.build_allowed_host_names(cfg=_DOC) == LOOPBACK
    for host in ("rc-host", "rc-host.example-tailnet.ts.net", "100.64.0.7",
                 "192.0.2.10", "evil.example"):
        assert not http_host_gate.is_allowed_host(host), host


def test_stale_file_never_widens_ws_origin_hosts(stale_file):
    from agents.agent2_backend import ws_server
    hosts = ws_server._load_origin_hosts()
    assert hosts == LOOPBACK
    assert ws_server._normalise_hosts(_DOC["cert_sans"]) == frozenset()
    for origin in ("https://rc-host:8888", "https://100.64.0.7:8888",
                   "https://rc-host.example-tailnet.ts.net:8888"):
        assert ws_server.handshake_refusal(
            "/push", [origin], ("127.0.0.1", 1), hosts) is not None


def test_module_never_logs_on_a_stale_file(stale_file, caplog):
    with caplog.at_level(logging.DEBUG):
        local_hosts.tailnet_ipv4()
        local_hosts.cert_sans()
    assert [r for r in caplog.records if r.name == "rc.local_hosts"] == []


@pytest.mark.parametrize("junk", [[], ["tailnet_ipv4"], "tailnet_ipv4", 5, 1.5,
                                  True, object(), None, _DOC])
def test_any_cfg_argument_is_ignored_never_raises(junk):
    assert local_hosts.tailnet_ipv4(junk) is None
    assert frozenset(local_hosts.cert_sans(junk)) == LOOPBACK
