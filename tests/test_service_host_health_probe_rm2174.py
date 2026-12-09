"""RM-2174: the service host's 10 s health probe must not grow the host.

C50's packaged soak measured the service host at +53 MB/h with a ~25 MB
sawtooth. Root cause: fetch_health_origin() built a fresh TLS context (the
whole Windows CA store) and opener on every call and tried https first
against the packaged profile's plain-HTTP dashboard; the failed handshake's
traceback held the context in a reference cycle until a gen-2 GC (measured:
50 calls +33 MB, gc.collect() returned it). Fix: one opener per scheme for
the process, and the scheme that last answered healthy is tried first.
"""

from __future__ import annotations

import http.server
import json
import ssl
import threading

import pytest

from ops.launcher import service_host as sh


class _Health(http.server.BaseHTTPRequestHandler):
    tls_hellos = 0
    gets = 0

    def do_GET(self):  # noqa: N802 - http.server API
        type(self).gets += 1
        body = json.dumps({"alive": True}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_error(self, code, message=None, explain=None):
        if code == 400:  # a TLS ClientHello read as an HTTP request line
            type(self).tls_hellos += 1
        super().send_error(code, message, explain)

    def log_message(self, *_a):
        pass


@pytest.fixture
def plain_dashboard(monkeypatch):
    monkeypatch.setattr(sh, "_HEALTH_OPENERS", {}, raising=False)
    monkeypatch.setattr(sh, "_HEALTH_SCHEME", {}, raising=False)
    handler = type("H", (_Health,), {"tls_hellos": 0, "gets": 0})
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        yield srv.server_address[1], handler
    finally:
        srv.shutdown()
        srv.server_close()


def test_tls_context_built_once_across_probes(plain_dashboard, monkeypatch):
    port, _h = plain_dashboard
    real = ssl.create_default_context
    calls = []

    def counting(*a, **k):
        calls.append(1)
        return real(*a, **k)

    monkeypatch.setattr(sh.ssl, "create_default_context", counting)
    for _ in range(6):
        assert sh.fetch_health_origin(port) == f"http://127.0.0.1:{port}"
    assert len(calls) <= 1, f"a TLS context per probe: {len(calls)} for 6 probes"


def test_plain_http_dashboard_gets_no_tls_hello_after_first_answer(plain_dashboard):
    port, h = plain_dashboard
    assert sh.fetch_health_origin(port) == f"http://127.0.0.1:{port}"
    first = h.tls_hellos
    assert first <= 1
    for _ in range(5):
        assert sh.fetch_health_origin(port) == f"http://127.0.0.1:{port}"
    assert h.tls_hellos == first, f"{h.tls_hellos - first} TLS hellos after http answered"
    assert h.gets == 6


def test_closed_port_still_none(monkeypatch):
    monkeypatch.setattr(sh, "_HEALTH_SCHEME", {}, raising=False)
    monkeypatch.setattr(sh, "port_open", lambda *_a, **_k: False)
    assert sh.fetch_health_origin(1) is None
