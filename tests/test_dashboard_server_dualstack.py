"""Regression guard for the :8888 listener's address family.

History: on 2026-06-02 the dashboard moved to a dual-stack ``::`` bind
(IPV6_V6ONLY=0) because an IPv6-first host name left a v4-only listener
answering half the browser's connects. The operator order of 2026-12-08
("remove tailscale as a thing"; docs/rulings/2026-12-08-remote-lcu-control.md
R0) made RC single-machine: the listener binds ``127.0.0.1`` only, so no
remote name resolves to it and the dual-stack default is gone.

THE ::1 STALL TRAP. ``localhost`` can resolve to ``::1`` first; a client that
dials ``localhost`` then tries an address nobody listens on before falling
back. Every caller dials ``127.0.0.1``, never ``localhost``.

The ``_DualStackMixin`` machinery stays: an IPv4 literal gets an AF_INET
socket, and an IPv6 literal (a test's ``::1``) still gets IPV6_V6ONLY cleared.
"""
from __future__ import annotations

import socket
import sys
import unittest
from http.server import BaseHTTPRequestHandler

from dashboard import server as srv


class _Noop(BaseHTTPRequestHandler):
    def log_message(self, *args) -> None:  # silence per-request stderr noise
        pass


class LoopbackBindTests(unittest.TestCase):
    def test_host_is_ipv4_loopback(self) -> None:
        self.assertEqual(srv.HOST, "127.0.0.1")
        self.assertEqual(srv.bind_host(), "127.0.0.1")

    def test_the_bind_family_is_af_inet(self) -> None:
        self.assertEqual(srv._family_for(srv.HOST), socket.AF_INET)

    def test_a_real_bind_of_host_is_loopback_v4(self) -> None:
        s = srv._DualStackHTTPServer((srv.HOST, 0), _Noop)
        try:
            self.assertEqual(s.socket.family, socket.AF_INET)
            self.assertEqual(s.server_address[0], "127.0.0.1")
        finally:
            s.server_close()

    def test_an_ipv6_literal_still_clears_v6only(self) -> None:
        s = srv._DualStackHTTPServer(("::1", 0), _Noop)
        try:
            self.assertEqual(s.socket.family, socket.AF_INET6)
            got = s.socket.getsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY)
            # Windows keeps the cleared option on a specific address. Linux
            # (inet6_bind) forces IPV6_V6ONLY=1 for any non-wildcard IPv6
            # address, whatever was set before bind (measured on the s187 CI
            # runner and WSL), so ::1 cannot show the clear there; the
            # wildcard test below proves it on every platform.
            self.assertEqual(got, 1 if sys.platform.startswith("linux") else 0)
        finally:
            s.server_close()

    def test_the_ipv6_wildcard_bind_is_dual_stack(self) -> None:
        s = srv._DualStackHTTPServer(("::", 0), _Noop)
        try:
            self.assertEqual(s.socket.family, socket.AF_INET6)
            self.assertEqual(
                s.socket.getsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY), 0
            )
        finally:
            s.server_close()


if __name__ == "__main__":
    unittest.main()
