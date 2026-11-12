"""S144-Q-225 (S144-R-36): an exception a :8890 handler lets out answers 500.

Measured before the fix (research cycle 188, re-measured by this slice):
``_QuietHandler.do_GET`` / ``do_POST`` dispatch to the ``_handle_*`` methods
with no try, ``do_HEAD`` routes ``/api/*`` through ``do_GET``, and
``_WebServer`` keeps socketserver's default ``handle_error``. So a handler
that raised closed the socket with no HTTP reply (the client read
``RemoteDisconnected``), its traceback went to stderr (nothing under
pythonw) instead of the supervisor log, and the :8888 proxy reported the
crashed handler as ``supervisor_unreachable``. The :8888 server closed the
same class with ``_guarded_dispatch`` (RM-1288,
``tests/test_dashboard_uncaught_route_s144d68.py``); this is its :8890 twin.

The contract pinned here, on a real port-0 server from ``start_web_server``:
- a GET, a same-origin POST and a HEAD whose handler raises answer 500 with
  the fixed ``_send_error`` body, never the exception text;
- a ``ConnectionError`` from the handler sends nothing and logs at debug,
  never a warning;
- a handler that raises after its status line went out gets no second
  status line, and the connection is closed;
- one warning line names the method, the path (no query) and the exception
  type, with every control character escaped;
- the server keeps serving the next request.
"""
from __future__ import annotations

import json
import logging
import re
import socket
import threading
import types
from pathlib import Path

import pytest

import agents._supervisor_http as http_mod
from agents._supervisor_common import log as sup_log

_HOST = "127.0.0.1"
_SECRET = "synthetic-secret-in-the-handler-exception"
_FIXED = {"error": "internal error - see supervisor log"}
# A status line, not the "SimpleHTTP/0.6" Server header that also holds "HTTP/".
_STATUS_LINE = re.compile(rb"(?:^|\r\n)HTTP/\d\.\d \d{3} ")


class _Cap(logging.Handler):
    def __init__(self) -> None:
        super().__init__(level=logging.DEBUG)
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)

    def at(self, level: int) -> list[str]:
        return [r.getMessage() for r in self.records if r.levelno == level]


@pytest.fixture
def cap():
    """A capturing handler on the supervisor logger, isolated from its real
    handlers (they write the live supervisor.log) and from any filter."""
    saved = (list(sup_log.handlers), list(sup_log.filters),
             sup_log.propagate, sup_log.level)
    c = _Cap()
    sup_log.handlers = [c]
    sup_log.filters = []
    sup_log.propagate = False
    sup_log.setLevel(logging.DEBUG)
    try:
        yield c
    finally:
        sup_log.handlers, sup_log.filters, sup_log.propagate = saved[:3]
        sup_log.setLevel(saved[3])


@pytest.fixture
def served(monkeypatch, tmp_path: Path, cap):
    """``start_web_server`` on port 0 with a static file to prove the server
    still serves after a failure. Nothing real may run: the LLM spawn is
    replaced by a stub that fails loudly."""
    root = tmp_path / "webroot"
    root.mkdir()
    (root / "ok.txt").write_bytes(b"public\n")
    monkeypatch.setattr(http_mod, "WEB_ROOT", root)

    def _refuse(*_a, **_kw):
        raise AssertionError("real work dispatched (S144-Q-225 test)")

    monkeypatch.setattr(http_mod, "spawn_ephemeral_llm", _refuse)
    sup = types.SimpleNamespace(scheduler=None, warm_agent7=None)
    srv = http_mod.start_web_server(port=0, supervisor=sup)
    try:
        yield srv
    finally:
        srv.shutdown()
        srv.server_close()


def _raw(srv, raw: bytes) -> bytes:
    """Send one raw request; read until the server closes. b"" means the
    connection was closed with no reply at all."""
    port = srv.server_address[1]
    buf = b""
    with socket.create_connection((_HOST, port), timeout=10) as s:
        s.sendall(raw)
        while True:
            try:
                chunk = s.recv(65536)
            except (ConnectionResetError, ConnectionAbortedError):
                break
            if not chunk:
                break
            buf += chunk
    return buf


def _req(srv, method: str, path: str, body: bytes = b"") -> bytes:
    port = srv.server_address[1]
    head = f"{method} {path} HTTP/1.0\r\nHost: {_HOST}:{port}\r\n"
    if method == "POST":
        head += ("Content-Type: application/json\r\n"
                 f"Content-Length: {len(body)}\r\n")
    return _raw(srv, head.encode("latin-1") + b"\r\n" + body)


def _status(reply: bytes) -> int | None:
    if not reply.startswith(b"HTTP/"):
        return None
    return int(reply.split(b" ", 2)[1])


def _status_lines(reply: bytes) -> int:
    return len(_STATUS_LINE.findall(reply))


def _body(reply: bytes) -> bytes:
    return reply.split(b"\r\n\r\n", 1)[1] if b"\r\n\r\n" in reply else b""


def _strict(raw: bytes):
    def _refuse(tok):
        raise ValueError(f"non-standard JSON token {tok}")
    return json.loads(raw, parse_constant=_refuse)


def _raiser(exc: BaseException):
    def _handler(self) -> None:
        raise exc
    return _handler


def _assert_fixed_500(reply: bytes, *, head: bool = False) -> None:
    assert _status(reply) == 500, (
        f"no 500 reply (None = socket closed with no reply): {reply[:200]!r}")
    assert _SECRET.encode() not in reply
    if head:
        assert _body(reply) == b"", "HEAD must not carry a body"
    else:
        assert _strict(_body(reply)) == _FIXED
    assert _status_lines(reply) == 1


def test_get_handler_raise_is_a_fixed_500(served, monkeypatch, cap):
    monkeypatch.setattr(http_mod._QuietHandler, "_handle_queue_snapshot",
                        _raiser(RuntimeError(_SECRET)))
    _assert_fixed_500(_req(served, "GET", "/api/queue"))


def test_post_handler_raise_is_a_fixed_500(served, monkeypatch, cap):
    monkeypatch.setattr(http_mod._QuietHandler, "_handle_input",
                        _raiser(RuntimeError(_SECRET)))
    _assert_fixed_500(_req(served, "POST", "/api/input", b'{"text": "x"}'))


def test_head_on_a_get_route_raise_is_a_bodiless_500(served, monkeypatch, cap):
    monkeypatch.setattr(http_mod._QuietHandler, "_handle_queue_snapshot",
                        _raiser(RuntimeError(_SECRET)))
    _assert_fixed_500(_req(served, "HEAD", "/api/queue"), head=True)


def test_supervisor_none_attribute_error_is_a_500_too(served, monkeypatch, cap):
    """The research probe's own trigger: a handler reaching a supervisor
    attribute that is not there. Covered by the dispatch guard, not by a
    per-handler None-guard (the row's DO-NOT-REDO)."""
    served.supervisor = None
    _assert_fixed_500(_req(served, "GET", "/api/queue"))


def test_connection_error_sends_nothing_and_logs_debug(served, monkeypatch, cap):
    monkeypatch.setattr(http_mod._QuietHandler, "_handle_queue_snapshot",
                        _raiser(ConnectionResetError(_SECRET)))
    reply = _req(served, "GET", "/api/queue")
    assert reply == b"", f"a client that went away was answered: {reply[:200]!r}"
    assert cap.at(logging.WARNING) == []
    debug = [m for m in cap.at(logging.DEBUG) if "/api/queue" in m]
    assert debug, f"no debug line for the gone client: {cap.at(logging.DEBUG)}"
    assert "ConnectionResetError" in debug[0]
    assert _SECRET not in debug[0]


def test_raise_after_the_status_line_sends_no_second_status(served, monkeypatch, cap):
    def _half(self) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b'{"partial": ')
        raise RuntimeError(_SECRET)

    monkeypatch.setattr(http_mod._QuietHandler, "_handle_queue_snapshot", _half)
    reply = _req(served, "GET", "/api/queue")
    assert _status(reply) == 200, reply[:200]
    assert _status_lines(reply) == 1, f"a second status line went out: {reply!r}"
    assert b"internal error" not in reply
    assert _SECRET.encode() not in reply
    warns = cap.at(logging.WARNING)
    assert len(warns) == 1, warns
    assert "started=True" in warns[0]


def test_one_scrubbed_warning_names_method_path_and_type(served, monkeypatch, cap):
    monkeypatch.setattr(http_mod._QuietHandler, "_handle_advisories",
                        _raiser(ValueError("boom\x1b[2J\r\nforged line")))
    reply = _req(served, "GET", "/api/advisories?q=query-secret")
    assert _status(reply) == 500
    warns = cap.at(logging.WARNING)
    assert len(warns) == 1, warns
    line = warns[0]
    assert "GET" in line
    assert "/api/advisories" in line
    assert "query-secret" not in line, "the query string reached the log"
    assert "ValueError" in line
    assert "started=False" in line
    for ch in ("\x1b", "\r", "\n"):
        assert ch not in line, f"raw control char {ch!r} reached the log"


def test_the_server_keeps_serving_after_a_failure(served, monkeypatch, cap):
    monkeypatch.setattr(http_mod._QuietHandler, "_handle_queue_snapshot",
                        _raiser(RuntimeError(_SECRET)))
    assert _status(_req(served, "GET", "/api/queue")) == 500
    reply = _req(served, "GET", "/ok.txt")
    assert _status(reply) == 200
    assert _body(reply) == b"public\n"


def test_unrouted_get_and_static_head_are_unchanged(served, cap):
    """Positive controls: routing outside the patched handlers is untouched
    (a missing static file is still the stdlib 404, a static HEAD is 200)."""
    assert _status(_req(served, "GET", "/missing.txt")) == 404
    reply = _req(served, "HEAD", "/ok.txt")
    assert _status(reply) == 200
    assert _body(reply) == b""
    assert _status(_req(served, "POST", "/api/nope", b"{}")) == 404
    assert cap.at(logging.WARNING) == []
