r"""s144 true-audit cycle 621 - core/lcu_pool.py second pass.

HttpsConnectionPool keeps one socket alive per (host, port) and hands it to
the next caller. Measured at HEAD (172daf3cec) before this slice:

  S144-T-2556  request() passed caller-supplied FRAMING headers straight to
      http.client, which then skips its own framing. A Content-Length that
      disagrees with the body, a Transfer-Encoding header on a raw body, or a
      case-variant duplicate desyncs the kept-alive socket: the peer reads
      the body tail as a NEXT request, and its response is handed to the
      NEXT caller. Probe on a real loopback server: a PUT carrying
      "Content-Length: 0" and a smuggled "GET /smuggled" body, then a pooled
      GET /session, returned (200, b"served GET /smuggled") to the session
      read. An Upgrade header switches the socket to another protocol the
      pool would then reuse.
  S144-T-2557  is_idempotent() claims "fail-closed: an unrecognised verb is
      treated as a write", but ran str.strip() and str.upper() with no ASCII
      gate, so "OPT\u0131ONS" (dotless i) and "OPTION\u017f" (long s) read
      as OPTIONS, and U+3000 / U+00A0 / U+0085 padding or an ASCII separator
      (U+001C..U+001F, which str.strip() also eats) read as a real verb.

Every pool test uses fakes except the two real-loopback-socket tests, which
start a plain-HTTP server on 127.0.0.1 port 0 and shut it down.
"""
from __future__ import annotations

import http.client
import http.server
import logging
import threading

import pytest

from core import lcu_pool

_OK = b'{"ok": true}'
_TOKEN = "cmlvdDpzZWNyZXQtdG9rZW4tdmFsdWU="  # synthetic Basic value


class _Resp:
    def __init__(self, status: int = 200, body: bytes = _OK) -> None:
        self.status = status
        self._body = body

    def read(self) -> bytes:
        return self._body


class _Conn:
    def __init__(self, sent: list) -> None:
        self.sent = sent
        self.closed = 0

    def request(self, method, path, body=None, headers=None) -> None:
        self.sent.append((method, path, body, dict(headers or {})))

    def getresponse(self) -> _Resp:
        return _Resp()

    def close(self) -> None:
        self.closed += 1


class _Factory:
    def __init__(self) -> None:
        self.sent: list = []
        self.built = 0

    def __call__(self, host, port) -> _Conn:
        self.built += 1
        return _Conn(self.sent)


def _pool(factory: _Factory) -> lcu_pool.HttpsConnectionPool:
    return lcu_pool.HttpsConnectionPool(connection_factory=factory)


# ------------------------------------------------------ characterization


def test_char_lcu_client_header_shape_is_sent_unchanged():
    """The exact header map lcu/lcu_client.py _request builds still goes out."""
    f = _Factory()
    hdrs = {
        "Authorization": f"Basic {_TOKEN}",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    body = b'{"x": 1}'
    out = _pool(f).request("127.0.0.1", 5000, "POST", "/a", headers=hdrs, body=body)
    assert out == (200, _OK)
    assert f.sent == [("POST", "/a", body, hdrs)]


def test_char_poller_header_shape_is_sent_unchanged():
    """The single-header map game_reader/poller.py _lcu_get sends."""
    f = _Factory()
    hdrs = {"Authorization": f"Basic {_TOKEN}"}
    assert _pool(f).request("127.0.0.1", 5000, "GET", "/s", headers=hdrs) == (200, _OK)
    assert f.sent == [("GET", "/s", None, hdrs)]


@pytest.mark.parametrize(('value', 'body'), [
    ("4", b"abcd"), (" 4 ", b"abcd"), ("4", bytearray(b"abcd")), ("0", None), ("0", b""),
])
def test_char_content_length_matching_the_body_is_accepted(value, body):
    f = _Factory()
    out = _pool(f).request("127.0.0.1", 5000, "PUT", "/a",
                           headers={"Content-Length": value}, body=body)
    assert out == (200, _OK)
    assert len(f.sent) == 1


@pytest.mark.parametrize("method", ["GET", "HEAD", "PUT", "DELETE", "OPTIONS", "TRACE",
                                    "get", " delete ", "\tPUT\n", "\x0bGET\x0c"])
def test_char_is_idempotent_true_for_ascii_verbs(method):
    assert lcu_pool.is_idempotent(method) is True


@pytest.mark.parametrize("method", ["POST", "PATCH", "CONNECT", "", None, b"GET", 5, "GE T",
                                    "\uff27\uff25\uff34"])
def test_char_is_idempotent_false_for_writes_and_junk(method):
    assert lcu_pool.is_idempotent(method) is False


# ------------------------------------------------- S144-T-2556 framing


class _Boom:
    def __call__(self, host, port):  # pragma: no cover - failure path
        raise AssertionError("factory reached on a self-framed request")


@pytest.mark.parametrize(('headers', 'body'), [
    ({"Transfer-Encoding": "chunked"}, b"abc"),
    ({"transfer-encoding": "chunked"}, None),
    ({"TRANSFER-ENCODING": "identity"}, b"abc"),
    ({"Upgrade": "websocket", "Connection": "Upgrade"}, None),
    ({"upgrade": "h2c"}, None),
])
def test_t2556_transfer_encoding_and_upgrade_are_refused(headers, body):
    pool = lcu_pool.HttpsConnectionPool(connection_factory=_Boom())
    assert pool.request("127.0.0.1", 5000, "PUT", "/a", headers=headers, body=body) is None


@pytest.mark.parametrize(('value', 'body'), [
    ("0", b"abcd"), ("5", b"abcd"), ("3", b"abcd"), ("5", None), ("1", b""),
    ("+4", b"abcd"), ("04", b"abcd"), ("4, 4", b"abcd"), ("-4", b"abcd"), ("", b"abcd"),
    ("\u0664", b"abcd"),
])
def test_t2556_content_length_disagreeing_with_the_body_is_refused(value, body):
    pool = lcu_pool.HttpsConnectionPool(connection_factory=_Boom())
    out = pool.request("127.0.0.1", 5000, "PUT", "/a",
                       headers={"Content-Length": value}, body=body)
    assert out is None


@pytest.mark.parametrize("headers", [
    {"Authorization": f"Basic {_TOKEN}", "authorization": "Basic other"},
    {"Content-Length": "3", "content-length": "3"},
    {"Accept": "a", "ACCEPT": "b"},
])
def test_t2556_a_name_repeated_in_another_case_is_refused(headers):
    pool = lcu_pool.HttpsConnectionPool(connection_factory=_Boom())
    assert pool.request("127.0.0.1", 5000, "PUT", "/a", headers=headers, body=b"abc") is None


def test_t2556_refusal_logs_the_field_name_never_the_token(caplog):
    pool = lcu_pool.HttpsConnectionPool(connection_factory=_Boom())
    hdrs = {"Authorization": f"Basic {_TOKEN}", "Transfer-Encoding": "chunked"}
    with caplog.at_level(logging.DEBUG, logger="rc.lcu_pool"):
        assert pool.request("127.0.0.1", 5000, "POST", "/a", headers=hdrs, body=b"x") is None
    text = "\n".join(r.getMessage() for r in caplog.records)
    assert "invalid headers" in text
    assert _TOKEN not in text


# --------------------------------------- real loopback keep-alive socket


class _EchoHandler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def _answer(self) -> None:
        size = int(self.headers.get("Content-Length") or 0)
        if size:
            self.rfile.read(size)
        body = f"served {self.command} {self.path}".encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args) -> None:
        pass

    def log_error(self, *args) -> None:
        pass


for _verb in ("GET", "PUT", "POST"):
    setattr(_EchoHandler, f"do_{_verb}", _EchoHandler._answer)


@pytest.fixture
def loopback_server():
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _EchoHandler)
    srv.daemon_threads = True
    srv.handle_error = lambda request, client_address: None
    thread = threading.Thread(target=srv.serve_forever, name="t621-echo", daemon=True)
    thread.start()
    try:
        yield srv.server_address[1]
    finally:
        srv.shutdown()
        srv.server_close()
        thread.join(5.0)


def _plain_pool() -> lcu_pool.HttpsConnectionPool:
    return lcu_pool.HttpsConnectionPool(
        connection_factory=lambda h, p: http.client.HTTPConnection(h, p, timeout=3),
    )


def test_char_real_socket_sequential_reads_get_their_own_answers(loopback_server):
    pool = _plain_pool()
    try:
        assert pool.request("127.0.0.1", loopback_server, "GET", "/one") == (200, b"served GET /one")
        assert pool.request("127.0.0.1", loopback_server, "GET", "/two") == (200, b"served GET /two")
    finally:
        pool.close_all()


def test_t2556_real_socket_next_caller_never_gets_a_smuggled_answer(loopback_server):
    pool = _plain_pool()
    smuggled = b"GET /smuggled HTTP/1.1\r\nHost: x\r\n\r\n"
    try:
        first = pool.request("127.0.0.1", loopback_server, "PUT", "/write",
                             headers={"Content-Length": "0"}, body=smuggled)
        second = pool.request("127.0.0.1", loopback_server, "GET", "/session")
    finally:
        pool.close_all()
    assert first is None
    assert second == (200, b"served GET /session")


# ---------------------------------------------- S144-T-2557 is_idempotent


@pytest.mark.parametrize("method", [
    "OPT\u0131ONS", "opt\u0131ons", "OPTION\u017f", "option\u017f",
    "\u3000GET", "GET\u3000", "GET\xa0", "\u0085PUT", "GET\u2003",
    "GET\x1c", "\x1dPUT", "DELETE\x1e", "\x1fHEAD",
])
def test_t2557_lookalike_or_non_ascii_padded_verb_is_not_idempotent(method):
    assert lcu_pool.is_idempotent(method) is False
