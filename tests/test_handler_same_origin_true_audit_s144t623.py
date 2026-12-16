r"""True-audit (s144 cycle 623) of dashboard._handler._same_origin_ok.

``_same_origin_ok`` is the same-origin rule for every state-changing POST on
the :8888 dashboard (``Handler._csrf_ok``) and the :8890 supervisor
(``agents/_supervisor_http.py``, RM-753). It reads the request's Origin and
Referer and refuses a page this machine does not serve.

Defects measured on HEAD by calling the real function on a head parsed by
``http.client.parse_headers`` (the stdlib server's own parser):

* S144-T-2562 - only the FIRST Origin / Referer line was read
  (``Message.get``), so ``Origin: <same host>`` followed by
  ``Origin: http://evil.example`` passed. The Host gate already reads every
  Host line for the same reason (RM-759 / RM-152).
* S144-T-2563 - ``urlsplit`` is lenient where a browser's Origin / Referer is
  not: it drops TAB / CR / LF anywhere and strips leading C0 controls, reads
  ``//host`` with no scheme, reads the host after a userinfo ``@`` and never
  checks the port, so ``http://127.0.0.\t1``, ``\x1fhttp://127.0.0.1``,
  ``//127.0.0.1``, ``http://evil.example@127.0.0.1`` and a port padded with
  NBSP all read as a clean loopback name and passed.
* S144-T-2564 - the ``do_POST CSRF reject`` warning logged the Origin,
  Referer and Host values with an unbounded ``%r`` and the path unbounded, so
  one refused request wrote up to three 64 KiB header values to the log; the
  Host gate's refusal line caps each field (``_log_field``).

Characterization tests (legitimate pages, script callers, the documented
refusals) are green at HEAD and stay green.
"""

from __future__ import annotations

import http.client
import io
import logging
import socket
import threading
from http.server import ThreadingHTTPServer

import pytest

from core import http_host_gate as _host_gate
from dashboard import _dispatch, _handler
from dashboard._handler import Handler

_HOST = "127.0.0.1"
_CLOSED = (ConnectionResetError, ConnectionAbortedError)

_CFG = {
    "tailnet_name": "rc-host",
    "tailnet_fqdn": "rc-host.example-tailnet.ts.net",
    "lan_ipv4": "192.0.2.10",
}


@pytest.fixture(autouse=True)
def injected_allowlist(monkeypatch):
    """The allowlist, built from placeholder config only (never the live file)."""
    names = _handler.build_allowed_host_names(cfg=_CFG, env="")
    monkeypatch.setattr(_host_gate, "_allowed_names_cache", names)
    return names


def _parsed(*lines: str) -> http.client.HTTPMessage:
    """A head parsed exactly as the stdlib server parses one."""
    raw = "".join(f"{line}\r\n" for line in lines) + "\r\n"
    return http.client.parse_headers(io.BytesIO(raw.encode("latin-1")))


_H = "Host: 127.0.0.1:8888"


# -- characterization: green at HEAD, green after ---------------------------

@pytest.mark.parametrize("lines", [
    (_H, "Origin: https://127.0.0.1:8888"),
    (_H, "Origin: http://127.0.0.1:8888"),
    (_H, "Origin: https://127.0.0.1"),
    (_H, "Referer: https://127.0.0.1:8888/"),
    (_H, "Referer: https://127.0.0.1:8888/home?mode=SR#top"),
    (_H, "Origin: https://127.0.0.1:8888",
     "Referer: https://127.0.0.1:8888/home"),
    ("Host: [::1]:8888", "Origin: https://[::1]:8888"),
    ("Host: localhost:8888", "Origin: https://LOCALHOST:8888"),
    ("Host: rc-host:8888", "Origin: https://127.0.0.1:8888"),
    ("Host: 127.0.0.1:8888", "Origin: https://localhost:9999"),
])
def test_legitimate_pages_pass(lines):
    assert _handler._same_origin_ok(_parsed(*lines)) is True


@pytest.mark.parametrize("lines", [
    (_H,),
    (_H, "Origin: "),
    (_H, "X-Other: 1"),
])
def test_a_script_caller_with_no_origin_or_referer_passes(lines):
    assert _handler._same_origin_ok(_parsed(*lines)) is True


@pytest.mark.parametrize("lines", [
    (_H, "Origin: null"),
    (_H, "Referer: null"),
    (_H, "Origin: http://evil.example"),
    (_H, "Referer: http://evil.example/x"),
    (_H, "Origin: https://127.0.0.1:8888", "Referer: http://evil.example/x"),
    ("Host: rc-host:8888", "Origin: https://192.0.2.10:8888"),
    # Loopback only (operator order 2026-12-08): a configured or LAN name is
    # not a page this machine serves, even when Origin equals Host.
    ("Host: rc-host:8888", "Origin: https://rc-host:8888"),
    ("Host: 192.0.2.10:8888", "Origin: https://192.0.2.10:8888"),
    ("Host: rc-host.example-tailnet.ts.net",
     "Origin: https://rc-host.example-tailnet.ts.net"),
    ("Host: rebind.example", "Origin: http://rebind.example"),
    ("Origin: https://127.0.0.1:8888",),
    ("Host: [::1", "Origin: https://127.0.0.1:8888"),
    (_H, "Origin: chrome-extension://abcdef"),
    (_H, "Origin: https://[::1"),
])
def test_documented_refusals_hold(lines):
    assert _handler._same_origin_ok(_parsed(*lines)) is False


def test_a_plain_mapping_still_reads():
    """A headers object without get_all (a dict) is read with .get."""
    ok = {"Host": "127.0.0.1:8888", "Origin": "https://127.0.0.1:8888"}
    bad = {"Host": "127.0.0.1:8888", "Origin": "http://evil.example"}
    assert _handler._same_origin_ok(ok) is True
    assert _handler._same_origin_ok(bad) is False
    assert _handler._same_origin_ok({"Host": "127.0.0.1:8888"}) is True


def test_a_headers_object_that_raises_refuses():
    class _Boom:
        def get(self, *_a, **_kw):
            raise RuntimeError("blew up")

        def get_all(self, *_a, **_kw):
            raise RuntimeError("blew up")
    assert _handler._same_origin_ok(_Boom()) is False


# -- S144-T-2562: every Origin / Referer line is read -----------------------

@pytest.mark.parametrize("lines", [
    (_H, "Origin: https://127.0.0.1:8888", "Origin: http://evil.example"),
    (_H, "Origin: http://evil.example", "Origin: https://127.0.0.1:8888"),
    (_H, "Origin: https://127.0.0.1:8888", "Origin: https://127.0.0.1:8888"),
    (_H, "Referer: https://127.0.0.1:8888/", "Referer: http://evil.example/"),
    (_H, "Origin: ", "Origin: http://evil.example"),
])
def test_a_repeated_origin_or_referer_refuses(lines):
    assert _handler._same_origin_ok(_parsed(*lines)) is False


# -- S144-T-2563: only the text a browser sends is read ---------------------

@pytest.mark.parametrize("value", [
    "Origin: http://127.0.0.\t1:8888",            # urlsplit drops the TAB
    "Origin: \x1fhttp://127.0.0.1:8888",          # leading C0 stripped
    "Origin: \x00http://127.0.0.1:8888",
    "Origin: http://127.0.0.1:8888\xa0",          # NBSP inside the port
    "Origin: http://127.0.0.1:8888\x85",
    "Origin: //127.0.0.1:8888",                   # no scheme
    "Origin: 127.0.0.1:8888",
    "Origin: ftp://127.0.0.1",                    # not an http(s) page
    "Origin: http://evil.example@127.0.0.1:8888",  # userinfo
    "Origin: http://evil.example:x@127.0.0.1:8888",  # rc-credential-scan: allow-fixture
    "Origin: http://127.0.0.1:8888/path",         # an origin has no path
    "Origin: http://127.0.0.1:8888?q",
    "Origin: http://127.0.0.1:8888#f",
    "Origin: http://127.0.0.1:99999",             # port out of range
    "Origin: http://127.0.0.1:88a8",
    "Referer: http://evil.example@127.0.0.1:8888/x",
    "Referer: //127.0.0.1:8888/x",
    "Referer: http://127.0.0.1:8888/a\tb",
    "Referer: \x1fhttp://127.0.0.1:8888/",
    "Referer: http://127.0.0.1:8888/\xe9",
    "Referer: http://127.0.0.1:99999/",
])
def test_text_a_browser_never_sends_refuses(value):
    assert _handler._same_origin_ok(_parsed(_H, value)) is False


@pytest.mark.parametrize(("src", "is_origin", "want"), [
    ("https://127.0.0.1:8888", True, "127.0.0.1"),
    ("https://LOCALHOST", True, "localhost"),
    ("https://[::1]:8888", True, "::1"),
    ("https://rc-host:8888/home?x=1", False, "rc-host"),
    ("http://", True, ""),                        # no host: '' not a raise
    ("http://:8888", True, ""),
    ("https://:8888/x", False, ""),
    ("http://evil.example@127.0.0.1", True, ""),
    ("//127.0.0.1", True, ""),
    ("https://127.0.0.1:8888/x", True, ""),
    (None, True, ""),
])
def test_source_hostname_contract(src, is_origin, want):
    """The helper returns the canonical name, or '' (never raises) for a
    value with no host; only an unparseable value raises ValueError."""
    assert _handler._source_hostname(src, is_origin=is_origin) == want


def test_source_hostname_raises_value_error_on_an_unparseable_value():
    for src in ("https://[::1", "http://127.0.0.1:99999", "http://h:x"):
        with pytest.raises(ValueError, match=r"IPv6|[Pp]ort"):
            _handler._source_hostname(src, is_origin=True)


def test_a_non_string_value_refuses():
    assert _handler._same_origin_ok(
        {"Host": "127.0.0.1:8888", "Origin": 7}) is False
    assert _handler._same_origin_ok(
        {"Host": "127.0.0.1:8888", "Referer": b"http://127.0.0.1/"}) is False


# -- the real Handler over a real socket ------------------------------------

@pytest.fixture
def dashboard(monkeypatch):
    calls: list[tuple] = []

    def _post(h, payload):
        calls.append(("POST", h.path, payload))
        h._send(200, b"{}", "application/json")
        return True

    monkeypatch.setattr(_dispatch, "dispatch_post", _post)
    srv = ThreadingHTTPServer((_HOST, 0), Handler)
    srv.daemon_threads = True
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        yield srv.server_address[1], calls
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


def _post(port: int, *extra: str, path: str = "/api/x") -> bytes:
    head = (f"POST {path} HTTP/1.0\r\nHost: 127.0.0.1:{port}\r\n"
            "Content-Type: application/json\r\nContent-Length: 2\r\n")
    head += "".join(f"{line}\r\n" for line in extra)
    return _raw(port, (head + "\r\n{}").encode("latin-1"))


def test_live_same_origin_post_reaches_the_route(dashboard):
    port, calls = dashboard
    reply = _post(port, f"Origin: https://127.0.0.1:{port}")
    assert reply.startswith(b"HTTP/1.0 200"), reply[:200]
    assert len(calls) == 1


def test_live_repeated_origin_is_refused_before_the_route(dashboard):
    port, calls = dashboard
    reply = _post(port, f"Origin: https://127.0.0.1:{port}",
                  "Origin: http://evil.example")
    assert reply.startswith(b"HTTP/1.0 403"), reply[:200]
    assert b"cross_origin" in reply
    assert calls == []


def test_live_userinfo_origin_is_refused_before_the_route(dashboard):
    port, calls = dashboard
    reply = _post(port, f"Origin: http://evil.example@127.0.0.1:{port}")
    assert reply.startswith(b"HTTP/1.0 403"), reply[:200]
    assert calls == []


# -- S144-T-2564: the reject line is bounded --------------------------------

def test_live_reject_log_line_is_bounded(dashboard, caplog):
    port, calls = dashboard
    big = "http://evil.example/" + "a" * 20000
    with caplog.at_level(logging.WARNING, logger="rc.web_dashboard"):
        reply = _post(port, f"Origin: {big}", f"Referer: {big}",
                      path="/api/x?" + "p" * 20000)
    assert reply.startswith(b"HTTP/1.0 403"), reply[:200]
    assert calls == []
    lines = [r.getMessage() for r in caplog.records
             if "CSRF reject" in r.getMessage()]
    assert len(lines) == 1
    assert len(lines[0]) < 2000, len(lines[0])
    assert "chars cut" in lines[0]


def test_live_reject_log_line_names_every_origin_line(dashboard, caplog):
    port, _calls = dashboard
    with caplog.at_level(logging.WARNING, logger="rc.web_dashboard"):
        _post(port, f"Origin: https://127.0.0.1:{port}",
              "Origin: http://evil.example")
    lines = [r.getMessage() for r in caplog.records
             if "CSRF reject" in r.getMessage()]
    assert len(lines) == 1
    assert "evil.example" in lines[0]
