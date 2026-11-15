"""s144 true-audit (cycle 481) of dashboard/server.py - the :8888 listener.

S144-T-1795: the stdlib ``HTTPServer`` sets ``allow_reuse_address``, so the
listener carried SO_REUSEADDR. On Windows that option lets a SECOND socket
that also sets it bind the same address while the first is still listening
(measured 2026-11-15 on this box, CPython 3.14: a second
``_DualStackHTTPServer`` on a live 127.0.0.1 port and on a live ``::`` port
both bound). A second RC instance, a lingering one mid-restart, or any local
process setting SO_REUSEADDR shared :8888 with the live dashboard, and
Windows split the connections between them with no error anywhere. The
listener now binds exclusively on Windows (SO_EXCLUSIVEADDRUSE, no
SO_REUSEADDR), so the second bind fails and ``_build_server`` reports the
port unavailable. A restart is unaffected: a fresh bind after the old
listener closed (with a server-closed connection in TIME_WAIT) still works.

S144-T-1796: with a cert pair present, ``_build_server`` caught the TLS
server's BIND failure as "TLS setup failed, falling back to HTTP" and then
tried a plain-HTTP listener on the same port. A port that freed in between
served the whole dashboard as plain HTTP although a cert existed - a silent
TLS downgrade - and a port that stayed taken logged a misleading TLS
failure. A bind failure now returns ``(None, "https")`` with the
"unavailable" warning; only a TLS CONTEXT failure (bad cert or key) still
falls back to plain HTTP, as before.
"""
from __future__ import annotations

import http.client
import logging
import socket
import ssl
import sys
from http.server import BaseHTTPRequestHandler

import pytest

from dashboard import server


class _Noop(BaseHTTPRequestHandler):
    def log_message(self, *args) -> None:
        pass


def _bind_plain(host: str = "127.0.0.1", port: int = 0):
    return server._DualStackHTTPServer((host, port), _Noop)


# -- S144-T-1795: no co-bind of a live listener --------------------------------

@pytest.mark.parametrize("host", ["127.0.0.1", "::"])
def test_a_second_dashboard_server_cannot_bind_a_live_port(host):
    first = _bind_plain(host)
    try:
        port = first.server_address[1]
        with pytest.raises(OSError):
            second = _bind_plain(host, port)
            second.server_close()
    finally:
        first.server_close()


def test_a_reuse_addr_socket_cannot_hijack_the_live_port():
    first = _bind_plain()
    try:
        port = first.server_address[1]
        rogue = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            rogue.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            with pytest.raises(OSError):
                rogue.bind(("127.0.0.1", port))
        finally:
            rogue.close()
    finally:
        first.server_close()


def test_build_server_returns_none_while_a_previous_dashboard_holds_the_port(
        tmp_path):
    previous = _bind_plain()
    try:
        port = previous.server_address[1]
        srv, scheme = server._build_server(tmp_path, _Noop, host="127.0.0.1",
                                           port=port)
        if srv is not None:
            srv.server_close()
        assert srv is None
        assert scheme == "http"
    finally:
        previous.server_close()


@pytest.mark.skipif(not hasattr(socket, "SO_EXCLUSIVEADDRUSE"),
                    reason="SO_EXCLUSIVEADDRUSE is Windows-only")
@pytest.mark.parametrize("host", ["127.0.0.1", "::"])
def test_windows_listener_is_exclusive_and_not_reuse(host):
    srv = _bind_plain(host)
    try:
        sock = srv.socket
        assert sock.getsockopt(socket.SOL_SOCKET,
                               socket.SO_EXCLUSIVEADDRUSE) == 1
        assert sock.getsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR) == 0
    finally:
        srv.server_close()


@pytest.mark.skipif(sys.platform == "win32",
                    reason="non-Windows keeps the stdlib SO_REUSEADDR")
def test_non_windows_listener_keeps_reuse_addr():
    srv = _bind_plain()
    try:
        assert srv.socket.getsockopt(socket.SOL_SOCKET,
                                     socket.SO_REUSEADDR) != 0
    finally:
        srv.server_close()


def test_a_restart_rebinds_the_port_after_a_served_connection():
    # The restart path must survive the exclusive bind: serve one request
    # (HTTP/1.0, so the SERVER closes first and its side sits in TIME_WAIT),
    # close the listener, then bind a fresh one on the same port.
    import threading

    first = _bind_plain()
    port = first.server_address[1]
    t = threading.Thread(target=first.serve_forever, daemon=True,
                         name="s144t481-first")
    t.start()
    try:
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        conn.request("GET", "/")
        resp = conn.getresponse()
        resp.read()
        assert resp.status == 501
        conn.close()
    finally:
        first.shutdown()
        first.server_close()
        t.join(10)
    again = _bind_plain("127.0.0.1", port)
    again.server_close()


# -- S144-T-1796: a TLS bind failure is not a TLS failure ----------------------

def _cert_pair(tmp_path):
    tls = tmp_path / "ops" / "tls"
    tls.mkdir(parents=True)
    (tls / "rc.pem").write_text("placeholder", encoding="ascii")
    (tls / "rc-key.pem").write_text("placeholder", encoding="ascii")


def test_tls_bind_failure_never_falls_back_to_plain_http(tmp_path, monkeypatch,
                                                         caplog):
    _cert_pair(tmp_path)
    monkeypatch.setattr(server, "_tls_context",
                        lambda c, k: ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER))

    def taken(*a, **kw):
        raise OSError(10048, "address already in use (injected)")

    plain_calls = []

    def plain(*a, **kw):
        plain_calls.append(a)
        return _bind_plain()

    monkeypatch.setattr(server, "_DualProtocolHTTPServer", taken)
    monkeypatch.setattr(server, "_DualStackHTTPServer", plain)
    with caplog.at_level(logging.WARNING, logger="rc.web_dashboard"):
        srv, scheme = server._build_server(tmp_path, _Noop, host="127.0.0.1",
                                           port=0)
    if srv is not None:
        srv.server_close()
    assert srv is None, "a cert exists: a bind failure must not serve plain HTTP"
    assert scheme == "https"
    assert plain_calls == []
    text = " ".join(r.getMessage() for r in caplog.records)
    assert "unavailable" in text
    assert "TLS setup failed" not in text


def test_tls_bind_failure_on_a_real_taken_port_reports_https_unavailable(
        tmp_path, monkeypatch):
    _cert_pair(tmp_path)
    monkeypatch.setattr(server, "_tls_context",
                        lambda c, k: ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER))
    holder = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    holder.bind(("127.0.0.1", 0))
    holder.listen(1)
    try:
        port = holder.getsockname()[1]
        srv, scheme = server._build_server(tmp_path, _Noop, host="127.0.0.1",
                                           port=port)
        if srv is not None:
            srv.server_close()
        assert srv is None
        assert scheme == "https"
    finally:
        holder.close()


def test_tls_context_failure_still_falls_back_to_plain_http(tmp_path,
                                                            monkeypatch,
                                                            caplog):
    # Characterization of the documented fallback, kept: a bad cert or key
    # (the CONTEXT, not the bind) still serves plain HTTP.
    _cert_pair(tmp_path)

    def bad_ctx(c, k):
        raise ssl.SSLError("bad cert (injected)")

    monkeypatch.setattr(server, "_tls_context", bad_ctx)
    with caplog.at_level(logging.WARNING, logger="rc.web_dashboard"):
        srv, scheme = server._build_server(tmp_path, _Noop, host="127.0.0.1",
                                           port=0)
    try:
        assert scheme == "http"
        assert type(srv) is server._DualStackHTTPServer
        text = " ".join(r.getMessage() for r in caplog.records)
        assert "TLS setup failed" in text
    finally:
        if srv is not None:
            srv.server_close()
