"""True-audit of ``core/port_handoff.py`` (s144 lane 8, S144-T-1030..1034).

The hand-off probe decides whether a launcher starts its server, skips it
(exit 0) or reports it stuck (exit 1). Five defects, each pinned here:

* S144-T-1030: ``require_loopback`` accepts the IPv6 loopback (``::1``,
  ``[::1]``, the IPv4-mapped ``::ffff:127.0.0.1``) but ``can_bind`` always
  built an AF_INET socket, so the bind raised ``gaierror`` and a FREE port
  read "held": ``await_port`` waited the whole 30 s window and then reported
  a holder that did not exist.
* S144-T-1031: a host padded with whitespace (or with one bracket) passed
  ``require_loopback`` (it stripped before checking) but the bind used the
  raw string, so the port read held for the whole window. A host the bind
  cannot use is now refused.
* S144-T-1032: a port outside 0..65535, a bool or a non-int raised
  ``OverflowError`` / ``TypeError`` out of ``can_bind`` and ``await_port``
  (and an ``OSError`` creating the probe socket escaped too). A bad port is
  now a ``ValueError`` before any bind or probe; a socket that cannot be
  created is "the bind did not succeed".
* S144-T-1033: a non-str host raised ``AttributeError`` / ``TypeError`` out
  of ``require_loopback`` (contract: ValueError) and out of
  ``health_answers`` (contract: never raises).
* S144-T-1034: ``poll_s`` of 0, negative or NaN busy-spun ``sleep(0)`` for
  the whole window; an infinite ``window_s`` never returned.

Every test is in process: ephemeral loopback ports, a fake clock, and fakes
bound to ``core.port_handoff``'s own globals only (tests/_module_view.py).
"""
from __future__ import annotations

import http.client
import math
import socket

import pytest

from core import port_handoff
from core.port_handoff import FREE, STUCK, await_port, can_bind, health_answers
from tests._module_view import bind_socket_class, bind_stdlib


class _Clock:
    """A fake monotonic clock that advances only when slept on."""

    def __init__(self, cap: int = 2000):
        self.t = 0.0
        self.sleeps: list[float] = []
        self.cap = cap

    def clock(self) -> float:
        return self.t

    def sleep(self, s: float) -> None:
        self.sleeps.append(s)
        if len(self.sleeps) > self.cap:
            raise AssertionError(f"await_port spun {self.cap} sleeps: {self.sleeps[-3:]}")
        self.t += s


def _never(*_a, **_k):
    raise AssertionError("must not be reached")


@pytest.fixture
def no_connection(monkeypatch):
    """Record every HTTPConnection health_answers opens (module-local fake)."""
    opened = []

    class _Conn:
        def __init__(self, host, port, timeout=None):
            opened.append((host, port))

        def request(self, *a, **k):
            raise OSError("refused")

        def close(self):
            pass

    bind_stdlib(monkeypatch, port_handoff, http.client, HTTPConnection=_Conn)
    return opened


# -- S144-T-1030: the IPv6 loopback the validator accepts is bindable ------------
@pytest.mark.parametrize("host", ["::1", "[::1]", "::ffff:127.0.0.1"])
def test_an_ipv6_loopback_host_binds_when_free(host):
    assert can_bind(host, 0) is True


def test_a_held_ipv6_loopback_port_still_reads_held():
    holder = socket.socket(socket.AF_INET6, socket.SOCK_STREAM)
    try:
        holder.bind(("::1", 0))
        holder.listen(1)
        port = holder.getsockname()[1]
        assert can_bind("::1", port) is False
        assert can_bind("[::1]", port) is False
    finally:
        holder.close()


def test_a_held_ipv4_mapped_port_reads_held():
    holder = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        holder.bind(("127.0.0.1", 0))
        holder.listen(1)
        port = holder.getsockname()[1]
        assert can_bind("::ffff:127.0.0.1", port) is False
    finally:
        holder.close()


def test_await_port_on_a_free_ipv6_loopback_is_free_at_once():
    c = _Clock()
    h = await_port("::1", 0, holder_live=_never, clock=c.clock, sleep=c.sleep)
    assert h.state == FREE
    assert c.sleeps == []


# -- S144-T-1031: a host the bind cannot use is refused, not waited on -----------
@pytest.mark.parametrize("host", [" 127.0.0.1", "127.0.0.1 ", "localhost\n",
                                  "\t::1", "[::1", "::1]", "[127.0.0.1"])
def test_a_padded_or_half_bracketed_host_is_refused(host):
    with pytest.raises(ValueError):
        port_handoff.require_loopback(host)
    with pytest.raises(ValueError):
        can_bind(host, 0)
    with pytest.raises(ValueError):
        await_port(host, 0, holder_live=_never, bind_ok=_never)


@pytest.mark.parametrize("host", ["127.0.0.1", "127.9.9.9", "::1", "[::1]",
                                  "localhost", "LocalHost", "::ffff:127.0.0.1"])
def test_require_loopback_still_returns_the_host_unchanged(host):
    assert port_handoff.require_loopback(host) == host


# -- S144-T-1032: a bad port is a ValueError, never an OverflowError -------------
@pytest.mark.parametrize("port", [-1, 65536, 70000, True, False, 1.5, "8860", None])
def test_a_bad_port_is_refused_before_any_bind(port):
    with pytest.raises(ValueError):
        can_bind("127.0.0.1", port)
    with pytest.raises(ValueError):
        await_port("127.0.0.1", port, holder_live=_never, bind_ok=_never)


@pytest.mark.parametrize("port", [-1, 65536, True, "8860", None])
def test_health_answers_on_a_bad_port_is_false_without_connecting(no_connection, port):
    assert health_answers("127.0.0.1", port) is False
    assert no_connection == []


def test_a_probe_socket_that_cannot_be_created_reads_not_bound(monkeypatch):
    class _NoSocket:
        def __init__(self, *a, **k):
            raise OSError(10055, "no buffer space")

    bind_socket_class(monkeypatch, port_handoff, _NoSocket)
    assert can_bind("127.0.0.1", 0) is False
    c = _Clock()
    h = await_port("127.0.0.1", 0, holder_live=lambda: False, window_s=1.0,
                   poll_s=0.25, clock=c.clock, sleep=c.sleep)
    assert h.state == STUCK


# -- S144-T-1033: a non-str host is a ValueError / False, never a crash ----------
@pytest.mark.parametrize("host", [127, b"127.0.0.1", 2130706433, ["127.0.0.1"], 1.0])
def test_a_non_str_host_is_a_value_error(host):
    with pytest.raises(ValueError):
        port_handoff.require_loopback(host)
    with pytest.raises(ValueError):
        can_bind(host, 0)


@pytest.mark.parametrize("host", [127, b"127.0.0.1", ["127.0.0.1"], None])
def test_health_answers_never_raises_on_a_non_str_host(no_connection, host):
    assert health_answers(host, 8861) is False
    assert no_connection == []


def test_health_answers_still_probes_a_valid_loopback(no_connection):
    assert health_answers("[::1]", 8861) is False
    assert no_connection == [("[::1]", 8861)]


# -- S144-T-1034: a junk poll never spins, a junk window never hangs ------------
@pytest.mark.parametrize("poll_s", [0, 0.0, -1.0, math.nan, -math.inf, None, True])
def test_a_junk_poll_interval_never_busy_spins(poll_s):
    c = _Clock()
    h = await_port("127.0.0.1", 1, holder_live=lambda: False, window_s=2.0,
                   poll_s=poll_s, bind_ok=lambda h, p: False,
                   clock=c.clock, sleep=c.sleep)
    assert h.state == STUCK
    assert c.sleeps, "a held port is polled"
    assert all(s > 0 for s in c.sleeps), c.sleeps[:5]
    assert len(c.sleeps) <= math.ceil(2.0 / port_handoff.POLL_S)


@pytest.mark.parametrize("window_s", [math.inf, math.nan, None, "junk"])
def test_a_non_finite_window_waits_the_default_window_then_ends(window_s):
    c = _Clock()
    h = await_port("127.0.0.1", 1, holder_live=lambda: False, window_s=window_s,
                   bind_ok=lambda h, p: False, clock=c.clock, sleep=c.sleep)
    assert h.state == STUCK
    assert h.waited_s == pytest.approx(port_handoff.WINDOW_S)


@pytest.mark.parametrize("window_s", [-5.0, 0, -math.inf])
def test_a_negative_or_zero_window_checks_once_and_ends(window_s):
    c = _Clock()
    h = await_port("127.0.0.1", 1, holder_live=lambda: False, window_s=window_s,
                   bind_ok=lambda h, p: False, clock=c.clock, sleep=c.sleep)
    assert h.state == STUCK
    assert c.sleeps == []


def test_a_finite_window_and_poll_are_honoured():
    c = _Clock()
    h = await_port("127.0.0.1", 1, holder_live=lambda: False, window_s=1.0,
                   poll_s=0.3, bind_ok=lambda h, p: False,
                   clock=c.clock, sleep=c.sleep)
    assert h.state == STUCK
    assert c.sleeps == pytest.approx([0.3, 0.3, 0.3, 0.1])
