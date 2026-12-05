"""Second true-audit pass of dashboard/routes_auto_accept.py (s144 cycle 637).

The first pass (s144 cycle 83) hardened the route body itself; every one of
its tests drives ``_serve_get`` / ``_serve_post`` through a stub handler. This
pass measured the route through the REAL ``dashboard._handler.Handler`` on a
loopback socket (port 0), with the real dispatch table, and found the module
docstring describing a contract the HTTP path does not serve:

* it did not say what the PKG-5 peer gate
  (``dashboard.server.control_peer_allowed``) answers: it runs first, token or
  not (R0, ruling 2026-12-08), and a peer other than loopback or this machine
  is refused with 403 ``control_peer_refused`` before the route runs;
* it listed ``400 {"ok": false, ...}`` for a non-object body, but over HTTP a
  non-object or unparseable body never reaches the route: the handler answers
  400 ``{"error": "bad_body"}`` (no "ok" key) first, and a cross-origin
  browser POST is a 403 ``cross_origin`` before any gate.

The docstring tests below are red on the HEAD docstring; the live tests pin
the end-to-end contract (green before and after - characterization). The
pref file is redirected to tmp_path for every test, so the live
data/auto_accept_pref.json is never read or written.
"""
from __future__ import annotations

import json
import socket
import threading
from http.server import ThreadingHTTPServer

import pytest

from core import auto_accept_pref
from core import http_host_gate as _host_gate
from dashboard import _handler
from dashboard import routes_auto_accept as mod
from dashboard._handler import Handler

_HOST = "127.0.0.1"
_PATH = "/api/lcu/auto-accept"
_CLOSED = (ConnectionResetError, ConnectionAbortedError)
_CFG = {
    "tailnet_name": "rc-host",
    "tailnet_fqdn": "rc-host.example-tailnet.ts.net",
    "lan_ipv4": "192.0.2.10",
}


@pytest.fixture(autouse=True)
def pref_file(tmp_path, monkeypatch):
    """Redirect the pref file and reset the read memo for every test."""
    p = tmp_path / "auto_accept_pref.json"
    monkeypatch.setattr(auto_accept_pref, "_PREF_PATH", p)
    monkeypatch.setattr(auto_accept_pref, "_last_good", None)
    monkeypatch.setattr(auto_accept_pref, "_last_problem", None)
    return p


@pytest.fixture(autouse=True)
def no_token(monkeypatch):
    """The dev default: no RC_DASH_TOKEN."""
    monkeypatch.delenv("RC_DASH_TOKEN", raising=False)


@pytest.fixture(autouse=True)
def injected_allowlist(monkeypatch):
    """Host allowlist built from placeholder config only (never the live file)."""
    names = _handler.build_allowed_host_names(cfg=_CFG, env="")
    monkeypatch.setattr(_host_gate, "_allowed_names_cache", names)


@pytest.fixture
def port():
    srv = ThreadingHTTPServer((_HOST, 0), Handler)
    srv.daemon_threads = True
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        yield srv.server_address[1]
    finally:
        srv.shutdown()
        srv.server_close()


def _raw(port: int, payload: bytes) -> bytes:
    buf = b""
    with socket.create_connection((_HOST, port), timeout=8.0) as s:
        s.sendall(payload)
        while True:
            try:
                chunk = s.recv(65536)
            except _CLOSED:
                break
            if not chunk:
                break
            buf += chunk
    return buf


def _request(port: int, method: str, body: bytes = b"", *extra: str):
    head = (f"{method} {_PATH} HTTP/1.0\r\nHost: 127.0.0.1:{port}\r\n"
            "Content-Type: application/json\r\n"
            f"Content-Length: {len(body)}\r\n")
    head += "".join(f"{line}\r\n" for line in extra)
    reply = _raw(port, head.encode("latin-1") + b"\r\n" + body)
    status_line, _, rest = reply.partition(b"\r\n")
    status = int(status_line.split()[1])
    payload = rest.partition(b"\r\n\r\n")[2]
    return status, json.loads(payload.decode("utf-8"))


# -- the docstring describes the contract the HTTP path serves ---------------

def test_docstring_names_the_peer_gate_and_the_token_gate():
    doc = mod.__doc__ or ""
    assert "control_peer_allowed" in doc
    assert "control_peer_refused" in doc
    assert "RC_DASH_TOKEN" in doc


def test_docstring_names_the_handler_answers_before_the_route():
    doc = mod.__doc__ or ""
    assert "bad_body" in doc
    assert "cross_origin" in doc


def test_route_path_is_a_control_endpoint():
    assert _handler.is_control_endpoint(_PATH)


# -- the real Handler over a real loopback socket ---------------------------

def test_live_loopback_post_saves_and_get_reads_it_back(port, pref_file):
    status, body = _request(port, "POST", b'{"enabled": true}')
    assert (status, body) == (200, {"ok": True, "enabled": True})
    assert json.loads(pref_file.read_text(encoding="utf-8")) == {"enabled": True}
    status, body = _request(port, "GET")
    assert (status, body) == (200, {"ok": True, "enabled": True})
    status, body = _request(port, "POST", b'{"enabled": false}')
    assert (status, body) == (200, {"ok": True, "enabled": False})
    status, body = _request(port, "GET")
    assert (status, body) == (200, {"ok": True, "enabled": False})


def test_live_get_with_no_file_is_off(port, pref_file):
    status, body = _request(port, "GET")
    assert (status, body) == (200, {"ok": True, "enabled": False})
    assert not pref_file.exists()


@pytest.mark.parametrize("raw", [b"[true]", b"true", b"{", b'"enabled"'])
def test_live_non_object_body_is_the_handlers_bad_body(port, pref_file, raw):
    status, body = _request(port, "POST", raw)
    assert (status, body) == (400, {"error": "bad_body"})
    assert not pref_file.exists()


def test_live_cross_origin_post_is_refused_before_the_route(port, pref_file):
    status, body = _request(port, "POST", b'{"enabled": true}',
                            "Origin: https://evil.example")
    assert (status, body) == (403, {"error": "cross_origin"})
    assert not pref_file.exists()


def test_live_refused_peer_never_reaches_the_route(port, pref_file,
                                                    monkeypatch):
    # Stand-in for a LAN peer: loopback cannot be re-addressed in a test.
    seen = []

    def _refuse(peer, local=None):
        seen.append(peer)
        return False

    monkeypatch.setattr(_handler, "control_peer_allowed", _refuse)
    status, body = _request(port, "POST", b'{"enabled": true}')
    assert (status, body) == (403, {"error": "control_peer_refused"})
    assert seen == [_HOST]
    assert not pref_file.exists()


def test_live_token_gate_refuses_a_missing_token_when_set(port, pref_file,
                                                        monkeypatch):
    monkeypatch.setenv("RC_DASH_TOKEN", "synthetic-test-token")
    status, body = _request(port, "POST", b'{"enabled": true}')
    assert (status, body) == (401, {"error": "unauthorized"})
    assert not pref_file.exists()
    status, body = _request(port, "POST", b'{"enabled": true}',
                            "X-RC-Token: synthetic-test-token")
    assert (status, body) == (200, {"ok": True, "enabled": True})


def test_live_route_level_refusals_keep_the_ok_shape(port, pref_file):
    for raw in (b"{}", b'{"enabled": 1}', b'{"enabled": true, "x": 1}'):
        status, body = _request(port, "POST", raw)
        assert status == 400, raw
        assert body["ok"] is False, raw
    assert not pref_file.exists()
