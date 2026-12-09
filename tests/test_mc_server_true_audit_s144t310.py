"""s144 true-audit of mc/server.py (cycle 310, S144-T-833..836).

S144-T-833 - an exception a request lets out of the Handler (a client reset
mid-head is enough: the stdlib's handle_one_request catches only
TimeoutError) reached socketserver's default ``handle_error``, which prints
a raw traceback to ``sys.stderr``. Mission Control runs under pythonw.exe,
where stderr is None, so every such error was silently lost and never
reached the mc log; under a console it went out unscrubbed. Now: a client
hang-up is DEBUG in the mc log; anything else is a WARNING with a scrubbed,
secret-redacted traceback, rate-capped, and ``handle_error`` never raises.

S144-T-834 - an unexpected exception from a listener (or from starting one)
escaped ``main()`` with nothing logged and the other listeners never shut
down. Now it is logged and ``main()`` returns a non-zero code.

S144-T-835 - a secondary listener (an extra bind address; production binds
127.0.0.1 alone since the s185 loopback-only order, but main() still
supervises a list, so these tests drive two) whose serve loop
died left the process up and serving loopback only, and ``main()`` later
returned 0 - a failure that looked like success. Now any listener stopping
on its own stops the process with a non-zero code.

S144-T-836 - on exit the secondary listen sockets were closed while their
``serve_forever`` was still selecting on them. Now every running listener
is ``shutdown()`` before ``server_close()``.
"""
from __future__ import annotations

import logging
import socket
import ssl
import struct
import threading
import time

import pytest

from mc import server as mod
from tests._timing_budget import fleet_test_guard

_LOGGER = "rc.mc.server"


class _PlainCtx:
    """A stand-in TLS context: the 'handshake' hands the socket back as is,
    so the request path past it can be driven with a plain TCP client."""

    def wrap_socket(self, sock, server_side=False):
        return sock


def _plain_server(monkeypatch, handler=None):
    monkeypatch.setattr(mod, "PORT", 0)
    srv = mod._Server(("127.0.0.1", 0), handler or mod.Handler,
                      ssl_ctx=_PlainCtx())
    t = threading.Thread(target=srv.serve_forever, daemon=True,
                         name="s144t310-serve")
    t.start()
    return srv, t


def _stop(srv, t) -> None:
    stopper = threading.Thread(target=srv.shutdown, daemon=True)
    stopper.start()
    stopper.join(timeout=3)
    srv.server_close()
    t.join(timeout=3)


def _raise_and_handle(srv, exc):
    try:
        raise exc
    except BaseException:  # noqa: BLE001 - feeding handle_error its context
        return srv.handle_error(None, ("127.0.0.1", 50000))


# -- S144-T-833: handle_error ------------------------------------------------

def test_an_unexpected_request_error_reaches_the_mc_log_not_stderr(
        monkeypatch, capsys, caplog):
    srv = mod._Server(("127.0.0.1", 0), mod.Handler, ssl_ctx=_PlainCtx())
    try:
        caplog.set_level(logging.DEBUG, logger=_LOGGER)
        _raise_and_handle(srv, ValueError("bad \x1b[31m value"))
    finally:
        srv.server_close()
    err = capsys.readouterr().err
    assert err == "", f"handle_error wrote to stderr: {err!r}"
    warns = [r for r in caplog.records
             if r.name == _LOGGER and r.levelno == logging.WARNING]
    assert len(warns) == 1, [r.getMessage() for r in caplog.records]
    msg = warns[0].getMessage()
    assert "ValueError" in msg and "Traceback" in msg
    assert "\x1b" not in msg, "client-controlled text reached the log raw"


def test_a_secret_in_a_request_error_is_redacted(monkeypatch, capsys, caplog):
    """The call site scrubs on its own: the package's ScrubFilter backstop
    (mc/__init__.py) is taken off the logger for this test, so a mutant that
    logs the raw traceback is caught here rather than rescued by it."""
    monkeypatch.setattr(logging.getLogger(_LOGGER), "filters", [])
    srv = mod._Server(("127.0.0.1", 0), mod.Handler, ssl_ctx=_PlainCtx())
    fake = "sk-ant-api03-" + "A" * 40  # rc-credential-scan: allow-fixture
    try:
        caplog.set_level(logging.DEBUG, logger=_LOGGER)
        _raise_and_handle(srv, RuntimeError(f"upstream said {fake} \x1b[2J"))
    finally:
        srv.server_close()
    assert capsys.readouterr().err == ""
    text = "\n".join(r.getMessage() for r in caplog.records)
    assert "RuntimeError" in text
    assert fake not in text
    assert "\x1b" not in text


@pytest.mark.parametrize("exc", [
    ConnectionResetError(10054, "reset"),
    ConnectionAbortedError(10053, "aborted"),
    BrokenPipeError(32, "pipe"),
    TimeoutError("slow"),
    ssl.SSLEOFError(8, "eof"),
])
def test_a_client_hang_up_is_debug_only(exc, capsys, caplog):
    srv = mod._Server(("127.0.0.1", 0), mod.Handler, ssl_ctx=_PlainCtx())
    try:
        caplog.set_level(logging.DEBUG, logger=_LOGGER)
        _raise_and_handle(srv, exc)
    finally:
        srv.server_close()
    assert capsys.readouterr().err == ""
    mine = [r for r in caplog.records if r.name == _LOGGER]
    assert mine, "the hang-up left no trace in the mc log"
    assert all(r.levelno == logging.DEBUG for r in mine)
    assert srv.handler_errors == 0


def test_handle_error_never_raises(monkeypatch, capsys):
    class _Unprintable(Exception):
        def __str__(self):
            raise RuntimeError("no str for you")

    srv = mod._Server(("127.0.0.1", 0), mod.Handler, ssl_ctx=_PlainCtx())
    try:
        assert _raise_and_handle(srv, _Unprintable()) is None

        def _broken(*a, **k):
            raise OSError("log disk full")

        monkeypatch.setattr(mod.log, "warning", _broken)
        monkeypatch.setattr(mod.log, "debug", _broken)
        assert _raise_and_handle(srv, ValueError("x")) is None
        assert _raise_and_handle(srv, ConnectionResetError("x")) is None
        # No live exception at all (a direct call): still quiet.
        assert srv.handle_error(None, ("127.0.0.1", 1)) is None
    finally:
        srv.server_close()
    assert capsys.readouterr().err == ""


def test_request_error_warnings_are_rate_capped(caplog):
    srv = mod._Server(("127.0.0.1", 0), mod.Handler, ssl_ctx=_PlainCtx())
    try:
        caplog.set_level(logging.WARNING, logger=_LOGGER)
        for i in range(250):
            _raise_and_handle(srv, ValueError(f"n{i}"))
    finally:
        srv.server_close()
    warns = [r for r in caplog.records if r.name == _LOGGER]
    assert srv.handler_errors == 250
    # The first ten, then every 100th.
    assert len(warns) == 12, len(warns)


def test_a_live_reset_mid_head_never_reaches_stderr(monkeypatch, capfd, caplog):
    """End to end: a client that sends half a request line then resets."""
    caplog.set_level(logging.DEBUG, logger=_LOGGER)
    srv, t = _plain_server(monkeypatch)
    try:
        port = srv.server_address[1]
        c = socket.create_connection(("127.0.0.1", port), timeout=3)
        c.sendall(b"GET /api/loop-sta")
        time.sleep(0.3)
        c.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER,
                     struct.pack("ii", 1, 0))
        c.close()
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            if any(r.name == _LOGGER for r in caplog.records):
                break
            time.sleep(0.05)
    finally:
        _stop(srv, t)
    err = capfd.readouterr().err
    assert "Traceback" not in err and "Exception occurred" not in err, err
    mine = [r for r in caplog.records if r.name == _LOGGER]
    assert mine and all(r.levelno == logging.DEBUG for r in mine)


def test_a_live_handler_crash_is_logged_not_printed(monkeypatch, capfd,
                                                     caplog):
    class _Boom(mod.Handler):
        def handle(self):
            raise ValueError("handler blew up")

    caplog.set_level(logging.DEBUG, logger=_LOGGER)
    srv, t = _plain_server(monkeypatch, _Boom)
    try:
        port = srv.server_address[1]
        with socket.create_connection(("127.0.0.1", port), timeout=3) as c:
            c.sendall(b"GET / HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n")
            c.settimeout(3)
            try:
                c.recv(1)
            except OSError:
                pass
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline and srv.handler_errors < 1:
            time.sleep(0.05)
    finally:
        _stop(srv, t)
    err = capfd.readouterr().err
    assert "handler blew up" not in err, err
    assert srv.handler_errors == 1
    assert any("handler blew up" in r.getMessage() and
               r.levelno == logging.WARNING for r in caplog.records)


# -- S144-T-834 / 835 / 836: main() supervision -----------------------------

class _FakeServer:
    """A listener stand-in: serve_forever blocks until shutdown(), or raises
    ``fail`` at once."""

    def __init__(self, address, events, fail=None):
        self.server_address = (address, 0)
        self.events = events
        self.fail = fail
        self._stop = threading.Event()

    def serve_forever(self, poll_interval=0.5):
        self.events.append((self.server_address[0], "serve"))
        if self.fail is not None:
            raise self.fail
        self._stop.wait(20)

    def shutdown(self):
        self.events.append((self.server_address[0], "shutdown"))
        self._stop.set()

    def server_close(self):
        self.events.append((self.server_address[0], "close"))


def _wire(monkeypatch, tmp_path, fails):
    cert = tmp_path / "rc.pem"
    key = tmp_path / "rc-key.pem"
    cert.write_text("x", encoding="utf-8")
    key.write_text("x", encoding="utf-8")
    monkeypatch.setattr(mod, "CERT_PATH", cert)
    monkeypatch.setattr(mod, "KEY_PATH", key)
    monkeypatch.setattr(mod, "_ssl_context", lambda: object())
    addrs = list(fails)
    monkeypatch.setattr(mod, "BIND_ADDRESSES", addrs)
    events: list = []
    made: list = []

    def _make(address, ctx):
        srv = _FakeServer(address, events, fails[address])
        made.append(srv)
        return srv

    monkeypatch.setattr(mod, "_make_server", _make)
    monkeypatch.setattr(mod, "_SUPERVISE_POLL_S", 0.05, raising=False)
    return events, made


def _run_main(timeout=5.0):
    box: dict = {}

    def _go():
        try:
            box["rc"] = mod.main()
        except BaseException as exc:  # noqa: BLE001 - reported below
            box["exc"] = exc

    t = threading.Thread(target=_go, daemon=True, name="s144t310-main")
    t.start()
    t.join(timeout)
    assert not t.is_alive(), f"main() did not return within {timeout}s"
    assert "exc" not in box, f"main() raised {box.get('exc')!r}"
    return box["rc"]


def _closed_after_shutdown(events, address):
    mine = [e for a, e in events if a == address]
    assert "close" in mine, (address, events)
    if "shutdown" in mine:
        assert mine.index("shutdown") < mine.index("close"), (address, events)


def test_a_primary_listener_crash_is_logged_and_exits_non_zero(
        monkeypatch, tmp_path, caplog):
    caplog.set_level(logging.INFO, logger=_LOGGER)
    events, _made = _wire(monkeypatch, tmp_path, {
        "127.0.0.1": RuntimeError("selector died"),
        "127.0.0.2": None,
    })
    rc = _run_main()
    assert rc not in (0, None)
    assert any(r.levelno >= logging.ERROR and "RuntimeError" in r.getMessage()
               for r in caplog.records), [r.getMessage() for r in caplog.records]
    assert ("127.0.0.2", "shutdown") in events, events
    for addr in ("127.0.0.1", "127.0.0.2"):
        _closed_after_shutdown(events, addr)


def test_a_dead_secondary_listener_stops_the_process_non_zero(
        monkeypatch, tmp_path, caplog):
    caplog.set_level(logging.INFO, logger=_LOGGER)
    events, _made = _wire(monkeypatch, tmp_path, {
        "127.0.0.1": None,
        "127.0.0.2": OSError("select failed"),
    })
    t0 = time.monotonic()
    rc = _run_main()
    assert time.monotonic() - t0 < fleet_test_guard.budget(3.0), (
        "the dead listener went unnoticed")
    assert rc not in (0, None)
    assert ("127.0.0.1", "shutdown") in events, events
    assert any(r.levelno >= logging.ERROR and "127.0.0.2" in r.getMessage()
               for r in caplog.records)
    for addr in ("127.0.0.1", "127.0.0.2"):
        _closed_after_shutdown(events, addr)


def test_an_interrupt_shuts_every_listener_down_before_closing(
        monkeypatch, tmp_path):
    events, _made = _wire(monkeypatch, tmp_path, {
        "127.0.0.1": None,
        "127.0.0.2": None,
    })

    def _interrupt(stop):
        time.sleep(0.2)
        raise KeyboardInterrupt

    monkeypatch.setattr(mod, "_wait_for_stop", _interrupt, raising=False)
    rc = _run_main()
    assert rc == 0
    for addr in ("127.0.0.1", "127.0.0.2"):
        mine = [e for a, e in events if a == addr]
        assert mine == ["serve", "shutdown", "close"], (addr, events)


def test_a_listener_thread_that_cannot_start_exits_non_zero(
        monkeypatch, tmp_path, caplog):
    caplog.set_level(logging.INFO, logger=_LOGGER)
    events, _made = _wire(monkeypatch, tmp_path, {
        "127.0.0.1": None,
        "127.0.0.2": None,
    })
    real = mod._start_listener if hasattr(mod, "_start_listener") else None
    calls = []

    def _flaky(srv, stop, failures):
        calls.append(srv.server_address[0])
        if len(calls) == 2:
            raise RuntimeError("can't start new thread")
        return real(srv, stop, failures)

    if real is None:
        pytest.fail("mc/server.py has no _start_listener seam (S144-T-834)")
    monkeypatch.setattr(mod, "_start_listener", _flaky)
    rc = _run_main()
    assert rc not in (0, None)
    assert any("can't start new thread" in r.getMessage()
               for r in caplog.records)
    # The one that did start was shut down, then everything closed.
    assert ("127.0.0.1", "shutdown") in events, events
    for addr in ("127.0.0.1", "127.0.0.2"):
        _closed_after_shutdown(events, addr)


def test_two_real_listeners_stop_cleanly_on_interrupt(monkeypatch, tmp_path):
    """Real sockets: no listener thread dies on a socket closed under it."""
    cert = tmp_path / "rc.pem"
    key = tmp_path / "rc-key.pem"
    cert.write_text("x", encoding="utf-8")
    key.write_text("x", encoding="utf-8")
    monkeypatch.setattr(mod, "CERT_PATH", cert)
    monkeypatch.setattr(mod, "KEY_PATH", key)
    monkeypatch.setattr(mod, "_ssl_context", lambda: _PlainCtx())
    monkeypatch.setattr(mod, "PORT", 0)
    monkeypatch.setattr(mod, "BIND_ADDRESSES", ["127.0.0.1", "127.0.0.1"])
    monkeypatch.setattr(mod, "_SUPERVISE_POLL_S", 0.05, raising=False)
    crashed = []
    monkeypatch.setattr(threading, "excepthook",
                        lambda args: crashed.append(args.exc_value))

    def _interrupt(stop):
        time.sleep(0.3)
        raise KeyboardInterrupt

    monkeypatch.setattr(mod, "_wait_for_stop", _interrupt, raising=False)
    rc = _run_main(timeout=8.0)
    time.sleep(0.3)
    assert rc == 0
    assert crashed == [], crashed
    alive = [t.name for t in threading.enumerate()
             if t.name.startswith("MissionControl-")]
    assert alive == [], alive
