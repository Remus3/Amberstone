"""Dashboard HTTP request handler.

Tier 2 helper-shake (2026-05-01): extracted from web_dashboard.py.

`Handler` is the `BaseHTTPRequestHandler` subclass driving every
:8888 request. It owns:

  * `do_GET`  - delegates to `dashboard._dispatch.dispatch_get`,
                falls through to the agents-supervisor proxy for
                paths only :8890 implements, else 404
  * `do_POST` - same-origin CSRF guard, 411 on a chunked body (no
                Content-Length means no cap, no deadline and no shape
                check apply; the guard reads EVERY Transfer-Encoding
                header, not just the first). A body sent with neither
                Content-Length nor Transfer-Encoding is still read as
                empty - that is correct HTTP, not a second bypass.
                Then 1-MiB body cap, read deadline, JSON decode,
                dict-or-400, then delegates to
                `dashboard._dispatch.dispatch_post`, else 404
  * `_guarded_dispatch` - both dispatch calls run through it (RM-1288):
                an exception no route catches is the fixed 500 line, or
                nothing more if the route's reply had begun, then the
                connection closes; never a silent drop
  * request head - one total deadline for the request line + headers
                (RM-744, `core.http_head_deadline.HeadDeadlineMixin`),
                removed once the head is parsed
  * Host gate  - `HostAllowlistMixin` (RM-759; core/http_host_gate.py
                since RM-819, shared by every RC server): a request whose Host is
                not loopback, an IP literal or one of this machine's
                configured names gets 421 before any route runs (DNS
                rebinding); the :8890 supervisor server shares it. A head
                whose parse lost header lines (RM-773) or whose target is
                not origin-form (RM-774) gets 400 first
  * `log_message` / `_peer` - restore the two properties the stdlib
                gives every handler and an override silently drops:
                control characters escaped (`_scrub_log`) so a request
                target cannot inject into `logs/`, and the client
                address prefixed so a rejection is attributable
  * `_send`   - TLS-aware response writer; sets HSTS only when
                the connection itself is wrapped (matches the
                2026-04-29 audit)
  * `_csrf_ok` - same-origin guard rejecting cross-origin POSTs
                with browser-side Origin/Referer mismatches; script
                callers without those headers pass cleanly
  * `_proxy_to_supervisor` - forwards the active GET to
                127.0.0.1:8890 and streams the response back so the
                dashboard's side panels (adaptation, activity,
                minimap-crop, etc.) populate over the :8888 origin

`SUPERVISOR_PROXY_PATHS` is the curated set of GET prefixes that
only the agents supervisor implements. `SUPERVISOR_ORIGIN` is the
fixed loopback URL.

The shared logger name `rc.web_dashboard` is preserved so existing
log-filter rules keep matching.
"""
from __future__ import annotations

import hmac
import json
import logging
import os
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler

from core.http_head_deadline import HeadDeadlineMixin
# RM-819: the Host gate lives in core.http_host_gate (see the RM-759 note
# below); these names are re-exported for this module's callers.
from core.http_host_gate import (  # noqa: F401 - re-exports
    _LOOPBACK_NAMES,
    HeadOnlyMessage,
    HostAllowlistMixin,
    _canon_host,
    allowed_host_names,
    build_allowed_host_names,
    head_parse_defect,
    host_header_hostname,
    is_allowed_host,
    request_target_ok,
)
from core.log_scrub import CONTROL_CHAR_TABLE as _CONTROL_CHAR_TABLE
from core.log_scrub import SCRUB_RANGES as _SCRUB_RANGES  # noqa: F401 - re-export, see the RM-825 note below
from core.log_scrub import scrub_log as _core_scrub_log
from dashboard import _dispatch, _phase3_local
from dashboard._errors import forward_upstream_error, send_error
from dashboard.server import control_peer_allowed

log = logging.getLogger("rc.web_dashboard")

# Lane 8, 2026-08-30: the stdlib's own log hardening, which this module used
# to opt out of by accident. `BaseHTTPRequestHandler.log_message` translates
# C0 controls, DEL and the C1 range to `\xHH` before writing - OVERRIDING the
# method silently drops that, and the request target is attacker-controlled
# from anywhere the `HOST = "127.0.0.1"` bind reaches (dashboard/server.py `HOST`).
# Measured: `GET /api/<ESC>[31m...` put a raw 0x1b into the record, and the
# sink is logs/YYYY-MM-DD.log, which the operator reads in a terminal.
#
# Borrowed from the stdlib rather than re-rolled so it tracks any future
# widening of the table; the fallback covers a Python that drops the private
# attribute, and is asserted equivalent by tests. RM-825: both are core's
# objects, never a copy - this module used to pass the bare stdlib table
# through, which bypassed core's widening (U+2028 / U+2029, the bidi
# controls). `_CONTROL_CHAR_TABLE` and `_SCRUB_RANGES` are imported above under
# their module-private names, so there is no second binding to drift.
# `_SCRUB_RANGES` has no reader in this module: it is a re-export that
# tests/test_rm825_jsonrpc_scrub_host_residuals.py (test_one_shared_range_table)
# reads as `_handler._SCRUB_RANGES` to pin it to core's object.


# D9 control-endpoint class: two gates, in this order. (1) The PEER (PKG-5,
# M5, 2026-10-26, narrowed by the 2026-12-08 ruling R0,
# docs/rulings/2026-12-08-remote-lcu-control.md): a control POST is served
# only to a loopback or same-machine peer (dashboard/server.py
# control_peer_allowed) and every other peer gets 403, token or not. (2)
# X-RC-Token == RC_DASH_TOKEN when that env var is set (REL-3, s185 C43: the
# service host sets it in the `packaged` profile, keyed by the shell's
# safeStorage secret; the dev profile leaves it unset, so the operator's own
# checkout stays open). The listener itself binds 127.0.0.1 only, so (1) is
# defense in depth behind the bind.
#
# RM-296c (2026-10-03), decided deliberately rather than by omission: every
# POST that WRITES TO THE LCU COMMAND QUEUE is a control endpoint, because it
# drives the live League client (lock_pick, start_matchmaking,
# lobby.kick_member, lobby.invite_player, rune / item / spell pushes) - at
# least as consequential as the four original members. That is /api/lcu-cmd
# plus the two routes that reach the SAME queue by the same token:
# /api/loadout/apply and /api/sr-draft/apply. Read-only siblings
# (/api/lcu-cmd-result, /api/loadout/list, /api/loadout/rune-pages) are NOT
# members - they enqueue nothing.
# RM-251(a): "/api/loop-control" was dropped from this set - S10 Task 9
# de-registered it from the :8888 dispatch table (Mission Control serves it),
# so on this surface it 404s and the literal was dead.
#
# PKG-5 fix round (2026-10-26), three more writers a remote peer must not reach:
# /api/lcu/auto-accept persists the ready-check flag that the frozen
# lcu/lcu_client.py auto-accept tick reads before it accepts a queue pop (it
# drives the client exactly like a queue writer); /api/vision-reference
# opens a caller-named file (the route now also confines it to
# data/vision_calib_reference, dashboard/routes_vision_calibrator.py); and
# /api/coach-choice appends to the same data/decisions_log.jsonl the RM-240
# decision writers below are gated for. Their browser callers
# (web/js/main.js auto-accept fetch, web/vision_calibrator.html ingest(),
# web/js/panels/coach_choices.js _postSelection) send no X-RC-Token: fine
# under the peer gate, a 401 once a token is set (PACKAGING_PLAN V3).
_CONTROL_ENDPOINTS = frozenset({
    "/api/command", "/api/input", "/api/analyze",
    "/api/lcu-cmd", "/api/loadout/apply", "/api/sr-draft/apply",
    "/api/lcu/auto-accept", "/api/vision-reference", "/api/coach-choice",
})


# RM-240 (2026-10-03): the two decision-resolving POSTs -
# /api/decisions/<id> and /api/decisions/respond_active - write through
# DecisionStore.record_choice (removes the pending decision, appends to
# data/decisions_log.jsonl: irreversible) and were in NEITHER list, so they
# joined the control class: both gates above apply (the dashboard client
# already sends `localStorage.rc_dash_token` as X-RC-Token on control POSTs,
# now also from coach_decisions.js). Every POST under the prefix is covered
# (both routes, and any future decision writer). The GETs under
# /api/decisions/ (log, heartbeat) are never POSTed and are unaffected.
_CONTROL_PREFIXES = ("/api/decisions/",)


def is_control_endpoint(path_base: str) -> bool:
    """True when a POST to ``path_base`` must pass the peer and token gates."""
    return (path_base in _CONTROL_ENDPOINTS
            or path_base.startswith(_CONTROL_PREFIXES))


def _scrub_log(text: str) -> str:
    """Escape control characters so a request cannot inject into the log.

    RM-321: the implementation was lifted to ``core.log_scrub`` so the
    servers that must not import ``dashboard/`` can share it; this module's
    table is passed through so the fallback arm stays testable here.
    """
    return _core_scrub_log(text, _CONTROL_CHAR_TABLE)


# S144-T-2564: a header or path value for a log line - repr() cut to
# _LOG_VALUE_CAP characters BEFORE the scrub, so a value of control bytes
# (escaped up to four characters each) is still bounded. The Host gate's
# refusal line applies the same rule (core.http_host_gate._log_field).
_LOG_VALUE_CAP = 256


def _log_value(value: object) -> str:
    text = repr(value)
    if len(text) > _LOG_VALUE_CAP:
        text = (f"{text[:_LOG_VALUE_CAP]}[... "
                f"{len(text) - _LOG_VALUE_CAP} chars cut]")
    return _scrub_log(text)

# OVL2 (Electron Phase 6, Pengu Surface C): loopback origins always allowed
# to read responses cross-origin. The Pengu Loader plugin (pengu/) runs in
# the League client UX at https://127.0.0.1:<port> and fetches /api/state.
_CORS_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


def _cors_allowed_origin(origin: str) -> str | None:
    """Return the Origin to echo in Access-Control-Allow-Origin, or None.

    Client-origin-GATED, never wildcard: only a loopback origin (the Pengu
    Loader plugin's League-client origin) or an exact match in the optional
    ``RC_CORS_ALLOW_ORIGINS`` env allowlist (comma-separated) is echoed back.
    Everything else (remote hosts, ``null``, absent) returns
    None so the browser blocks the cross-origin read. RC is loopback-only and this
    only governs READING GET responses (cross-origin POSTs are still rejected
    by ``_csrf_ok``), so echoing a same-machine loopback origin is safe.

    The echoed value is the REQUEST's own text, so it must never carry a line
    break into the response (CodeQL py/http-response-splitting, alert 53): an
    obs-folded request header keeps its CR / LF, and urlparse drops CR / LF /
    TAB before reading the host, so the loopback test alone let one through.
    A serialized origin is printable ASCII with no whitespace; refuse the rest.
    """
    if not origin or origin == "null":
        return None
    if any(not ("!" <= ch <= "~") for ch in origin):
        return None
    from urllib.parse import urlparse
    try:
        host = (urlparse(origin).hostname or "").lower()
    except Exception:  # noqa: BLE001
        return None
    if not host:
        return None
    if host in _CORS_LOOPBACK_HOSTS:
        return origin
    allow = os.environ.get("RC_CORS_ALLOW_ORIGINS", "")
    if allow and origin in {o.strip() for o in allow.split(",") if o.strip()}:
        return origin
    return None


# RM-759 (2026-10-22): DNS rebinding - the Host gate (421 for a Host this
# machine does not answer to, before any route runs), with RM-773 (a head
# whose parse lost header lines) and RM-774 (a target that is not
# origin-form) answered 400 first. RM-819 (2026-10-23): the gate was lifted
# to core.http_host_gate so the servers that must not import dashboard/ (DS
# :8860, mc/, vision :8889, the match-DB MCP server, the replay server) run
# this one implementation; the names are re-exported at the top of this
# module unchanged, and the process-wide allowlist cache now lives there
# (tests inject it there). The dashboard Handler reports refusals on this
# module's logger (``Handler.host_refusal_log``).


# S144-T-2562: every line of a header, never just the first. Message.get
# returns only the first of a repeated name (the RM-152 / Host-gate lesson),
# so a second, foreign Origin rode behind a same-host one and passed. A
# mapping with no get_all (one value per name) is read with get.
def _header_lines(headers: object, name: str) -> list:
    get_all = getattr(headers, "get_all", None)
    if callable(get_all):
        return list(get_all(name) or [])
    value = headers.get(name)
    return [] if value is None else [value]


# S144-T-2563: the canonical hostname of an Origin / Referer value, '' when
# the value is not text a browser sends. A serialized origin (RFC 6454 6.2)
# and a referrer URL (credentials stripped, Referrer Policy "strip url for
# use as a referrer") are printable ASCII with no whitespace, an http(s)
# scheme, a host and no userinfo; an Origin is scheme://host[:port] only.
# urlsplit is lenient where that text is not: it drops TAB / CR / LF
# anywhere, strips leading C0 controls and spaces, reads "//host" with no
# scheme, reads the host after a userinfo "@" and never checks the port, so
# each of those read as a clean loopback name and passed. Same shape as the
# ws_server /push origin check. An unparseable value (a bad bracket, a
# non-numeric or out-of-range port) raises ValueError; the caller refuses.
_SOURCE_SCHEMES = ("http", "https")


def _source_hostname(src: object, *, is_origin: bool) -> str:
    if not isinstance(src, str) or not all("!" <= ch <= "~" for ch in src):
        return ""
    from urllib.parse import urlsplit
    parts = urlsplit(src)
    host = parts.hostname
    if parts.scheme not in _SOURCE_SCHEMES or not host or "@" in parts.netloc:
        return ""
    if parts.port == 0 or (is_origin and (parts.path or parts.query
                                          or parts.fragment)):
        return ""
    return _canon_host(host)


def _same_origin_ok(headers) -> bool:
    """The same-origin rule for state-changing POSTs (``Handler._csrf_ok``).

    Module level so the :8890 supervisor server (``agents/_supervisor_http.py``,
    RM-753) applies this exact rule rather than a copy. ``headers`` is the
    request's ``http.client.HTTPMessage``. See ``Handler._csrf_ok`` for the
    rule and its rationale.

    RM-759: the Origin / Referer hostname must also be one this machine
    answers to (``is_allowed_host``). Before, a rebound page passed because
    its Origin equals its Host. The Host is parsed bracket-aware (``[::1]``
    used to read as ``[``), and a parse failure now REFUSES - it used to
    allow, which made any unexpected header shape a bypass.

    S144-T-2562 / 2563: a repeated Origin or Referer refuses, and only text
    a browser sends is read (``_source_hostname``): printable ASCII, an
    http(s) scheme, a host, no userinfo, a valid port, and for an Origin
    nothing after the port.
    """
    try:
        origins  = _header_lines(headers, "Origin")
        referers = _header_lines(headers, "Referer")
        # S144-T-2562: a browser sends one of each at most; a repeat refuses.
        if len(origins) > 1 or len(referers) > 1:
            return False
        origin = origins[0] if origins else ""
        referer = referers[0] if referers else ""
        if not origin and not referer:
            return True
        host_h = host_header_hostname(headers.get("Host", "") or "")
        if not host_h:
            return False
        local_aliases = _LOOPBACK_NAMES
        for src, is_origin in ((origin, True), (referer, False)):
            if not src:
                continue
            # "null" Origin is what some sandboxed iframes / file://
            # contexts send. Treat as cross-origin.
            if src == "null":
                return False
            src_hp = _source_hostname(src, is_origin=is_origin)
            # RM-759: a page served from a name this machine does not
            # answer to is a rebinding, whatever its port or Host.
            if not src_hp or not is_allowed_host(src_hp):
                return False
            # Same hostname is fine (port may differ - e.g. a page on
            # another loopback port of this machine).
            if src_hp == host_h:
                continue
            # Origin from local loopback when the request host is another
            # name of this machine is also fine - script callers, dev probes.
            if src_hp in local_aliases and host_h not in local_aliases:
                continue
            if host_h in local_aliases and src_hp in local_aliases:
                continue
            # Anything else: reject.
            return False
        return True
    except Exception:  # noqa: BLE001
        log.debug("csrf_ok parse failed; refusing")
        return False


def proxy_error_status(path: str, upstream_code: int | None) -> int:
    """Status the :8888 proxy returns when a supervisor fetch fails.

    item 281: ``/api/minimap-crop`` has no frame to serve whenever the
    vision producer is idle/down (1-PC with no separate screen agent) - a
    normal condition, not an error. Forwarding the supervisor's non-2xx made
    the browser log a 502 console error on every ~2s poll. Collapse it to
    204 No Content so the panel hides quietly with zero console noise.
    Every other proxied path forwards the upstream code (or 502 when the
    supervisor is unreachable) so genuine outages still surface.
    """
    if path.startswith("/api/minimap-crop"):
        return 204
    return upstream_code if upstream_code is not None else 502


# Paths that only the agents supervisor (:8890) implements. :8888 proxies
# GETs for these so the new dashboard, when accessed via :8888, gets full
# side-panel data without having to know about port 8890.
SUPERVISOR_PROXY_PATHS = (
    "/api/activity",
    "/api/adaptation",
    "/api/advisories",
    "/api/day-of-week",
    "/api/digest",
    "/api/duration",
    "/api/env",
    "/api/insight-card",
    "/api/locked-champion",
    "/api/minimap-crop",
    "/api/queue",
    "/api/session",
    "/api/session-games",
    "/api/task",          # /api/task/<id>
    "/api/time-of-day",
    "/api/trending",
)
SUPERVISOR_ORIGIN = "http://127.0.0.1:8890"

_MAX_POST_BYTES = 1 << 20

# RM-152: wall-clock budget for reading a POST body off the socket. The cap
# above bounds SIZE, which does nothing about a client that declares a legal
# length and then sends nothing - that pins a ThreadingHTTPServer thread until
# the client goes away (from any process on this machine since the
# 127.0.0.1-only bind, 2026-12-08), and it happens before the peer and token
# checks so neither gates it.
#
# 10s is roughly three orders of magnitude more than a real 1 MiB body needs
# over loopback, which is the only place RC's clients live.
_BODY_READ_TIMEOUT_S = 10.0

# High-frequency dashboard pollers - the dashboard hits these at 2Hz across
# every open tab and they make up ~90% of log_message volume (~7100 lines/hr
# in a 2.5h sample). Suppress at the BaseHTTPRequestHandler request-trace
# hook only; do not suppress lower-frequency endpoints (they retain
# diagnostic value when something breaks). Error/info log calls elsewhere
# in the handler are unaffected.
_SUPPRESS_LOG_PATHS = (
    "GET /api/state",
    "GET /api/decisions",
    "GET /api/decisions/heartbeat",
    "GET /api/vision-state",
    "GET /api/asset-stamp",
    "GET /api/ui-version",
    "GET /api/activity",
    "GET /api/env",
    "GET /api/locked-champion",
    "GET /api/minimap-crop",
    "POST /api/loadout/list",
)


class Handler(HostAllowlistMixin, HeadDeadlineMixin, BaseHTTPRequestHandler):
    # RM-759: a Host this machine does not answer to is a 421 before any
    # route runs (HostAllowlistMixin, core/http_host_gate.py since RM-819),
    # reported on this module's logger.
    host_refusal_log = log
    # RM-744: the request line + headers share one total deadline
    # (``head_read_timeout_s``, core/http_head_deadline.py), removed once the
    # head is parsed. Before it, a client that connected or handshook and
    # then sent nothing held its thread and socket with no limit. NOT a
    # class-level ``timeout`` - see _read_body_deadlined for why.

    # RM-1288: set by send_response, so the dispatch guard can tell a route
    # that failed BEFORE it replied (answer 500) from one that failed after its
    # status line went out (write nothing: a second status line would corrupt
    # the first reply). Reset at the start of every guarded dispatch because a
    # keep-alive connection reuses this instance.
    _reply_started = False

    def send_response(self, code, message=None):
        self._reply_started = True
        super().send_response(code, message)

    def _guarded_dispatch(self, dispatch, *args) -> bool:
        """Run a dispatcher; an exception it lets out never closes the socket
        with no reply (RM-1288, measured: do_GET / do_POST had no try, so the
        stdlib dropped the connection and a browser saw a network failure).

        Returns True once the request is dealt with, so the caller never also
        writes its 404. The reply is the fixed 500 line of
        ``dashboard._errors.send_error`` (the exception text stays in the log,
        scrubbed). The connection is closed after any failure: a route that
        died part-way leaves the request stream in an unknown state.
        """
        self._reply_started = False
        try:
            return dispatch(self, *args)
        except Exception as exc:  # noqa: BLE001
            self.close_connection = True
            path = _scrub_log(self.path.split("?", 1)[0])
            if isinstance(exc, ConnectionError):
                log.debug("route %s: client went away: %s", path, type(exc).__name__)
                return True
            log.warning("uncaught route failure: peer=%s path=%s started=%s",
                        self._peer(), path, self._reply_started)
            if not self._reply_started:
                try:
                    send_error(self, exc)
                except Exception:  # noqa: BLE001
                    pass
            return True

    def _peer(self) -> str:
        """Client address for a log line, never raising.

        The stdlib prefixes ``address_string()`` to every log_message; this
        override used to drop it, so no HTTP log line named who sent the
        request (the port was then reachable from other hosts as well).

        Narrowed deliberately rather than suppressed with a noqa: the
        stdlib body is ``return self.client_address[0]``, so the only ways
        it fails are a missing attribute or a client_address that is not
        indexable. Anything else is a real bug and should surface.
        """
        try:
            return self.address_string()
        except (AttributeError, IndexError, TypeError):
            return "?"

    def _control_peer_ok(self) -> bool:
        """Report whether this connection's peer may drive a control endpoint (PKG-5, M5).

        The peer and the address it arrived on go to
        ``control_peer_allowed`` (dashboard/server.py). A handler with NO
        connection is an in-process double, never a served request -
        socketserver sets ``client_address`` and the socket before
        ``handle()`` - so, as in ``_read_body_deadlined``, there is no
        network peer to defend against and it passes. A connection whose
        peer address cannot be read is refused.
        """
        sock = getattr(self, "connection", None)
        if sock is None:
            return True
        try:
            peer = self.client_address[0]
        except (AttributeError, IndexError, TypeError):
            return False
        try:
            local = sock.getsockname()[0]
        except Exception:  # noqa: BLE001 - unknown arrival address: loopback only
            local = None
        try:
            return bool(control_peer_allowed(peer, local))
        except Exception:  # noqa: BLE001 - fail closed, never a traceback
            return False

    def log_message(self, fmt: str, *a: object) -> None:
        msg = "HTTP " + (fmt % a if a else fmt)
        for needle in _SUPPRESS_LOG_PATHS:
            if needle in msg:
                return
        # Suppression matches on the raw text so the needle set keeps its
        # existing meaning; only what is EMITTED is scrubbed and attributed.
        log.debug("%s %s", self._peer(), _scrub_log(msg))

    def _minimap_no_frame(self) -> None:
        """Send 204 No Content for a minimap-crop with no frame to serve."""
        self._send(204, b"", "application/octet-stream")

    def _read_body_deadlined(self, n: int) -> bytes:
        """Read exactly ``n`` body bytes or raise ``TimeoutError``.

        The deadline is armed on the socket immediately before the read and
        restored in the ``finally``, so it is scoped to the request BODY and
        nothing else. The simpler alternative - a class-level ``timeout``,
        which socketserver arms on the connection in ``setup()`` - is wrong,
        though MEASURED 2026-08-04 not for the reason RM-152 assumed. It does
        NOT truncate the long responses on this socket: with it armed, an
        8 MiB ``_proxy_to_supervisor`` payload still arrived byte-complete at
        a reader stalled 3s mid-stream, and ``/api/state-stream`` still
        delivered frames. What it does break is the READ side, because it
        also deadlines the request line and headers: a client slow to speak,
        or one whose headers arrive in two packets with a gap, is aborted
        outright. Every 2 Hz poller opens a fresh connection (this handler
        answers HTTP/1.0, so there is no keep-alive) and would be exposed.

        The budget is absolute, not per-chunk: a trickle client that sends
        one byte every second must not be able to re-arm it forever, so the
        remaining time is recomputed on each pass rather than reset.

        With no socket to arm, the read is performed plainly. That is the
        correct semantics rather than a concession: the thing being defended
        against is a peer holding a socket open, so where there is no socket
        there is nothing to defend. It also matters for correctness of the
        REPLY, because this read runs ahead of the RC_DASH_TOKEN gate below
        and ``do_POST`` funnels every exception raised here into a 400 - so
        an unhandled failure to arm would answer bad_body to a caller who is
        owed 401.
        """
        sock = getattr(self, "connection", None)
        if not callable(getattr(sock, "settimeout", None)):
            return self.rfile.read(n)
        try:
            prior = sock.gettimeout()
        except OSError:
            prior = None
        deadline = time.monotonic() + _BODY_READ_TIMEOUT_S
        chunks: list[bytes] = []
        remaining = n
        try:
            while remaining > 0:
                left = deadline - time.monotonic()
                if left <= 0:
                    raise TimeoutError("body read exceeded the deadline")
                sock.settimeout(left)
                chunk = self.rfile.read(min(remaining, 65536))
                if not chunk:
                    break  # client closed early - caller sees a short body
                chunks.append(chunk)
                remaining -= len(chunk)
            return b"".join(chunks)
        finally:
            try:
                sock.settimeout(prior)
            except OSError:
                pass

    def _proxy_to_supervisor(self):
        """Forward the current GET to 127.0.0.1:8890 and stream the
        response back. Body is read in full first so we can set a proper
        Content-Length; requests here return <100KB (minimap PNG is the
        biggest) so memory cost is negligible."""
        import urllib.request as _ur
        import urllib.error as _ue
        if _phase3_local.phase3_absent():
            # s185 C56: this profile runs no Phase 3 (packaged), so :8890 is
            # never there - answer in-process instead of a 502 every poll.
            if proxy_error_status(self.path, None) == HTTPStatus.NO_CONTENT:
                self._minimap_no_frame()
                return
            status, obj = _phase3_local.local_answer(self.path)
            self._send(status, json.dumps(obj).encode("utf-8"), "application/json")
            return
        url = SUPERVISOR_ORIGIN + self.path
        try:
            req = _ur.Request(url, method=self.command)
            # Pass through conditional headers the dashboard might send.
            for h in ("If-None-Match", "If-Modified-Since", "Accept"):
                v = self.headers.get(h)
                if v:
                    req.add_header(h, v)
            with _ur.urlopen(req, timeout=4) as r:
                body = r.read()
                ctype = r.headers.get("Content-Type", "application/octet-stream")
                self._send(r.status, body, ctype)
        except _ue.HTTPError as e:
            if proxy_error_status(self.path, e.code) == 204:
                self._minimap_no_frame()
                return
            # Forward the non-2xx STATUS - 404 from supervisor should still
            # look like 404 to the dashboard, not 500 here. RM-838: the
            # upstream body and Content-Type are not forwarded (a fixed JSON
            # line), so an upstream error reply carrying exception text
            # cannot leak through :8888.
            try:
                body = e.read() or b""
            except Exception:  # noqa: BLE001
                body = b""
            forward_upstream_error(self, e.code, body, f"proxy {self.path}")
        except Exception as exc:  # noqa: BLE001
            # The exception text is scrubbed too. MEASURED: no currently
            # reachable exception here carries raw control bytes (int()'s
            # ValueError repr-escapes its operand, and urllib does not raise
            # on an ESC in the path at all), so this closes the CLASS rather
            # than a demonstrated instance - the alternative is betting on
            # every future exception type formatting its payload safely.
            log.debug("proxy %s: %s", _scrub_log(self.path), _scrub_log(str(exc)))
            if proxy_error_status(self.path, None) == 204:
                self._minimap_no_frame()
                return
            self._send(502, b'{"error":"supervisor_unreachable"}', "application/json")

    def _send(self, code: int, body: bytes, ctype: str, cache_control: str | None = None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache_control or "no-store")
        # AUDIT 2026-04-29: Strict-Transport-Security so any browser that
        # touches the dashboard once over HTTPS never falls back to plain
        # HTTP for this origin again - eliminates the original Game-PC
        # "http://... not connecting" symptom permanently. 1-year max-age is
        # standard. We don't include preload / includeSubDomains because
        # this is loopback-only and we don't own the rest of the IP space.
        # Only set when the connection itself is TLS - when wrap_socket
        # is in play, the underlying request socket has an .cipher() attr.
        try:
            sock = self.connection
            if hasattr(sock, "cipher") and callable(sock.cipher):
                self.send_header("Strict-Transport-Security", "max-age=31536000")
        except Exception:  # noqa: BLE001
            pass
        # OVL2: client-origin-gated CORS. Echo the request Origin only when it
        # is an allowed cross-origin client (loopback / env allowlist), never
        # wildcard, so the Pengu Loader plugin can read /api/state. Vary:Origin
        # keeps any cache from serving one origin's ACAO to another.
        try:
            allow_origin = _cors_allowed_origin(self.headers.get("Origin", "") or "")
            if allow_origin:
                self.send_header("Access-Control-Allow-Origin", allow_origin)
                self.send_header("Vary", "Origin")
        except Exception:  # noqa: BLE001
            pass
        self.end_headers()
        try: self.wfile.write(body)
        except Exception: pass  # noqa: BLE001

    def do_GET(self) -> None:
        # Slice 2C (2026-05-01): all GET routes live in dashboard/routes_*.
        # Anything that doesn't match a registered route either falls
        # through to the agents-supervisor proxy (:8890) for routes that
        # only exist there, or returns 404.
        if self._guarded_dispatch(_dispatch.dispatch_get):
            return
        if any(self.path == p or self.path.startswith(p + "?") or self.path.startswith(p + "/")
               for p in SUPERVISOR_PROXY_PATHS):
            # 2026-04-23: forward routes that only exist on the agents
            # supervisor (:8890) through :8888 so the new dashboard's
            # side panels (adaptation, activity, env, minimap-crop,
            # locked-champion, etc.) populate when accessed via 8888.
            self._proxy_to_supervisor()
        else:
            self._send(404, b"not found", "text/plain")

    def _csrf_ok(self) -> bool:
        """AUDIT 2026-04-28 (deferred-low-value): same-origin guard for
        POST endpoints. RC is loopback-only so cross-site CSRF is mitigated by
        threat model, but a misbehaving / compromised tab on Legion could
        still cross-origin-POST into 8888. Browsers send Origin (and
        Referer) on cross-origin POSTs; non-browser clients (curl, our
        own scripts) typically send neither and are allowed.

        Rule: if Origin or Referer is present, its hostname must match
        the request's Host header - OR the origin must itself be a local
        loopback address (127.0.0.1 / localhost) coming from a script on
        the same machine. Absent both headers -> allow (script caller).

        The rule lives in module-level ``_same_origin_ok`` so the :8890
        supervisor server applies the SAME one (RM-753), not a copy.
        """
        return _same_origin_ok(self.headers)

    def do_POST(self) -> None:
        # 2026-04-27 audit: cap POST body at 1 MiB. RC is loopback-only and
        # the legitimate inputs (chat text, /api/bridge messages) are tiny -
        # an unbounded read on Content-Length: 999999999 would let a local
        # process (or a misbehaving tab) allocate a multi-GB buffer per
        # request. Also: don't echo the exception message back to the
        # client, since urllib/json error strings can leak file paths or
        # unrelated headers.
        # AUDIT 2026-04-28 (deferred-low-value): same-origin CSRF guard.
        # Browser-driven cross-origin POSTs (Origin/Referer mismatch) are
        # rejected with 403; script callers without those headers pass.
        if not self._csrf_ok():
            # S144-T-2564: every field capped and scrubbed (_log_value); an
            # unbounded %r wrote up to three 64 KiB header values per
            # refused request. Every line of a repeated header is shown.
            log.warning("do_POST CSRF reject peer=%s path=%s origin=%s "
                        "referer=%s host=%s",
                        self._peer(),
                        _log_value(self.path),
                        _log_value(_header_lines(self.headers, "Origin")),
                        _log_value(_header_lines(self.headers, "Referer")),
                        _log_value(_header_lines(self.headers, "Host")))
            self._send(403, b'{"error":"cross_origin"}', "application/json")
            return
        # Lane 8, 2026-08-30: every body control below keys off Content-Length
        # - the 1 MiB cap, the read deadline, and the dict-or-400 guard. A
        # chunked request carries no Content-Length, so `n` was 0, the declared
        # body was never read off the socket, and the route was dispatched with
        # `{}` as though the client had sent an empty object. Measured against
        # the real Handler: a chunked POST /api/command reached
        # _dispatch._validate_request_body. That is a body silently DISCARDED,
        # not merely uncapped. Nothing in RC sends chunked (web/js uses fetch
        # with a string body, which sets Content-Length), so 411 is both
        # correct per RFC 7230 and free.
        # get_all, NOT get: `Message.get` returns only the FIRST header of a
        # repeated name, and the adversarial pass measured the bypass - two
        # Transfer-Encoding lines (`identity` then `chunked`) made `get` read
        # "identity", walked past this guard, and the body was discarded
        # exactly as before the fix. A comma-joined view of EVERY value is the
        # only shape that cannot be split across duplicate headers.
        _te = ", ".join(self.headers.get_all("Transfer-Encoding", []) or [])
        if "chunked" in _te.lower():
            log.warning("do_POST chunked body refused peer=%s path=%s",
                        self._peer(), _scrub_log(self.path))
            self.close_connection = True
            self._send(411, b'{"error":"length_required"}', "application/json")
            return
        try:
            n = int(self.headers.get("Content-Length", "0"))
            # Lane 8, 2026-08-03: the `n > _MAX_POST_BYTES` cap above does not
            # bound a NEGATIVE length - int("-1") is -1, which passes the cap,
            # and `self.rfile.read(n) if n else b""` then treats -1 as truthy
            # and reads to EOF. Measured against the real Handler on an
            # ephemeral port: the request hung with no response and completed
            # in 0.00s the instant the client shut down its write side. The
            # server was a wildcard-bound ThreadingHTTPServer then, so the
            # cost was one pinned thread per request from any host (loopback
            # only since 2026-12-08). Identical defect to the one closed in
            # vision_server/_http.py the same day (LEDGER 1177) - that sweep
            # did not look across files, so the wider surface kept it.
            if n < 0:
                self._send(400, b'{"error":"bad_body"}', "application/json")
                return
            if n > _MAX_POST_BYTES:
                self._send(413, b'{"error":"payload_too_large"}', "application/json")
                return
            # RM-152: the size cap above is not a bound on TIME. A legal
            # Content-Length with a body that never arrives pinned a handler
            # thread for as long as the client cared to hold the socket -
            # measured 4.01s with no response, released 0.18s after SHUT_WR.
            try:
                body = self._read_body_deadlined(n) if n else b""
            except TimeoutError:
                log.warning("do_POST body read timed out peer=%s path=%s "
                            "declared=%d",
                            self._peer(), _scrub_log(self.path), n)
                self.close_connection = True
                self._send(408, b'{"error":"body_read_timeout"}',
                           "application/json")
                return
            payload = json.loads(body.decode("utf-8", errors="replace")) if body else {}
        except Exception as exc:  # noqa: BLE001
            log.debug("do_POST bad_body: %s", _scrub_log(str(exc)))
            self._send(400, b'{"error":"bad_body"}', "application/json")
            return

        # Lane 8, 2026-08-03: a syntactically valid but NON-DICT body (`[1,2,3]`,
        # `"hello"`, `7`) reached the routes, which all call `payload.get(...)`.
        # Measured on the real handler: POST /api/command with `[1,2,3]` raised
        # an UNCAUGHT AttributeError in routes_state._serve_command_post - traceback to
        # stderr and the connection closed with NO HTTP RESPONSE AT ALL. Same
        # for /api/input; ds-preview, build-order and speak turned it into a
        # 500. `_dispatch._validate_request_body` already NOTICES this ("expected
        # dict, got list") and then returned without acting, because it was
        # soft-warn by design then (RM-243 later made dispatch_post refuse a
        # body that fails its model). Fixed here, at the single trust boundary, rather
        # than in ~40 route handlers: verified that zero POST routes consume a
        # positional/list body, so dict-or-400 costs nothing. Same root-cause
        # family as LEDGER 1180 - a payload shape assumed rather than asserted.
        if not isinstance(payload, dict):
            log.debug("do_POST non_dict_body: %s", type(payload).__name__)
            self._send(400, b'{"error":"bad_body"}', "application/json")
            return

        # D9: Control Endpoint Auth
        path_base = self.path.split("?", 1)[0]
        if is_control_endpoint(path_base):
            if not self._control_peer_ok():
                # PKG-5 (M5), narrowed by R0 (2026-12-08): the PEER decides
                # first, token or not - only loopback or this machine itself
                # may drive the client, and a token never admits anyone else.
                log.warning("control endpoint peer reject: peer=%s path=%s",
                            self._peer(), _scrub_log(path_base))
                self._send(403, b'{"error":"control_peer_refused"}',
                           "application/json")
                return
            dash_token = os.environ.get("RC_DASH_TOKEN", "").strip()
            if dash_token:
                req_token = (self.headers.get("X-RC-Token") or "").strip()
                # Constant-time compare. RC_DASH_TOKEN is set in the packaged
                # profile only (REL-3, s185 C43); in the dev profile this gate
                # does not run.
                # Both operands are encoded because compare_digest rejects a
                # str containing any non-ASCII, and the header is caller-set.
                # `surrogatepass` is not decoration: os.environ round-trips
                # lone surrogates on Windows, and a plain .encode() then raises
                # UnicodeEncodeError, turning this 401 into a traceback. It
                # must be surrogatepass and NOT surrogateescape - the latter
                # only covers the U+DC80..U+DCFF range that decoding produces,
                # so it still raises on a U+D800 and the first version of this
                # fix was wrong until the regression test caught it. The header
                # itself is iso-8859-1-decoded and cannot carry a surrogate, so
                # the handler only ever fires on the configured side.
                if not hmac.compare_digest(
                        req_token.encode("utf-8", "surrogatepass"),
                        dash_token.encode("utf-8", "surrogatepass")):
                    log.warning("control endpoint auth reject: peer=%s path=%s",
                                self._peer(), path_base)
                    self._send(401, b'{"error":"unauthorized"}', "application/json")
                    return

        # Slice 2C-7d (2026-05-01): every POST route lives in
        # dashboard/routes_*. Dispatcher handled or it's a 404.
        if self._guarded_dispatch(_dispatch.dispatch_post, payload):
            return
        self._send(404, b"not found", "text/plain")
