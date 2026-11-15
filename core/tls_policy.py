"""One TLS protocol floor for the ssl.SSLContext objects RC builds (RM-752).

What is enforced, and where (re-measured 2026-11-14, S144-T-1769):

* Every bare ``ssl.SSLContext(...)`` construction in production code comes
  from a factory here, so its floor is one constant instead of a per-site
  default. ``tests/test_tls_floor_rm752.py`` pins that census and its three
  recorded exemptions (``tools/phase_watcher.py`` sets the same floor inline;
  ``tools/liveclient_relay.py`` and ``tools/gated_tls_2999_probe.py`` keep a
  TLSv1 floor for Riot's :2999 by the RM-752 KEEP decision).
* Sites that call ``ssl.create_default_context()`` themselves (the LCU and
  Live Client readers, ``lib/http/client.py``) do NOT go through this module:
  they sit at TLSv1_2 because the interpreter puts it there, so they do not
  follow a change to ``TLS_MIN_VERSION``.
* No production statement may lower a context below this floor (a low
  ``minimum_version`` / ``maximum_version``, a ``set_ciphers`` call, a legacy
  ``PROTOCOL_*`` constant) outside the named list in
  ``tests/test_tls_policy_true_audit_s144t1769.py``: the relay, its probe, and
  ``tools/lcu_agent.py`` (``@SECLEVEL=0`` ciphers on the LCU context).

Why TLSv1_2 and not TLSv1_3-only (measured 2026-10-20, session 125; decision
recorded in docs/OPERATIONS.md "TLS protocol floor (RM-752)"):

* Python 3.14.4 / OpenSSL 3.0.19 already gives a bare
  ``ssl.SSLContext(PROTOCOL_TLS_SERVER | PROTOCOL_TLS_CLIENT)`` a TLSv1_2
  floor, so pinning TLSv1_2 changes no handshake; it makes the floor explicit
  (CodeQL py/insecure-protocol reads an unset floor as "any version") and
  independent of the interpreter.
* A TLSv1_3-only :8888 / :8895 refuses this box's own tools: both curl.exe
  builds and PowerShell 5.1 use Schannel, which has no TLS 1.3 client on
  Windows 10 (curl rc=35 against a 1.3-only loopback server).
* The LCU peer is Riot's; RC's default-context LCU readers prove it speaks
  TLS 1.2, nothing here proves it speaks 1.3.

The floor is read at CALL time, so a test can move it and see every routed
site follow (tests/test_tls_floor_rm752.py).
"""
from __future__ import annotations

import ssl

TLS_MIN_VERSION = ssl.TLSVersion.TLSv1_2


def server_context() -> ssl.SSLContext:
    """A TLS server context at the RC floor; the caller loads its cert."""
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = TLS_MIN_VERSION
    return ctx


def client_context_noverify() -> ssl.SSLContext:
    """A client context at the RC floor with verification OFF.

    For loopback peers that present a self-signed certificate (the :8888
    dashboard's mkcert cert, the LCU's Riot cert). Hostname and chain checks
    are off; the protocol floor still applies.
    """
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.minimum_version = TLS_MIN_VERSION
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return ctx


def client_context_verified() -> ssl.SSLContext:
    """A client context at the RC floor that VERIFIES the peer (RM-1175).

    For public hosts with a CA-signed certificate (raw.communitydragon.org
    and the like): the system trust store, chain and hostname checks on.
    ``ssl.create_default_context`` loads the trust store; it builds no
    ``ssl.SSLContext(...)`` call here, so the RM-752 construction census is
    unchanged.
    """
    ctx = ssl.create_default_context()
    ctx.minimum_version = TLS_MIN_VERSION
    return ctx
