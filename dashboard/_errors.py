# arch: shared JSON error envelope for the :8888 dashboard + :8895 Mission Control | section=dashboard | frozen=no
"""Scrubbed JSON error envelope shared by every dashboard/MC route module.

RM-134. This helper is the last-resort error path for BOTH surfaces: `:8888`
serves the dashboard route modules directly, and `mc/routes.py` splices the
`routes_loop_status` / `routes_loop_control` tables into `:8895`. CORRECTED
2026-09-18 (RM-239 / RM-242 adjudication): the superseded wording read "`:8888`
serves these route modules directly" of ALL of them, which is FALSE at HEAD for
BOTH spliced modules - `routes_loop_control` AND `routes_loop_status` are
MC-ONLY. Settled by executing the matchers, not by grep: the dashboard dispatch
source carries no reference to either, `/api/loop-control` and `/api/loop-status`
each match zero routes in both the `:8888` POST and GET tables, the MC route
table's sole POST entry resolves to `_serve_loop_control`, and the auth-tuple
entry in the dashboard handler is vestigial (auth runs, then 404). Each module's
own header records the same de-registration. Do NOT infer from the splice clause
above that either module is dual-surfaced - the splice is how they are served AT
ALL, not a second surface.
The splice half above is the TRUE half and is kept. It used to
serialize ``str(exc)[:200]`` verbatim, so a filesystem path, a module name or a
secret-shaped traceback fragment reached the wire on any unhandled route error.

CLAUDE.md Error Handling: render a friendly degraded-mode message to the client
and log the raw error. `agents/_supervisor_http._send_error` already worked this
way; this is the same contract for the dashboard/MC envelope. Callers that have
a better user-facing wording pass ``public_msg``; everyone else gets the generic
line. The raw cause is logged here as well as at the call site, so a future
route that forgets its own ``log.warning`` still leaves a trail.

Pinned by tests/test_dashboard_error_scrub_rm134.py; the scoped never-raises
and framing contract of both helpers (S144-T-779..784) by
tests/test_dashboard_errors_true_audit_s144.py.
"""
from __future__ import annotations

import json
import logging
from http.server import BaseHTTPRequestHandler

from core.log_scrub import scrub_log

log = logging.getLogger("rc.web_dashboard")

# The wording already used by dashboard/builders_last_match.py for the same class
# of failure - keep one phrase so the UI never shows two dialects of "it broke".
GENERIC_ERROR = "internal error - see logs"


# s144 true-audit (S144-T-779): the cause is capped before it is scrubbed,
# so one exception quoting a client's payload in full (float("x" * n), a
# KeyError on a client key) can no longer write a megabyte-long log line;
# the scrub's own expansion is bounded too because it runs on the capped
# text. ``log_traceback=True`` still renders the whole traceback (opt-in).
_CAUSE_LOG_CAP = 500


def send_json_bytes(h: BaseHTTPRequestHandler, code: int, body: bytes) -> None:
    """Send a JSON reply through the handler's one framing and header path."""
    h._send(code, body, "application/json")


def _cause_text(exc) -> str:
    """The exception's text for the one log line, capped.

    The caller scrubs the result (``scrub_log(_cause_text(exc))``), so the
    scrub runs on at most ``_CAUSE_LOG_CAP`` characters plus the marker.

    S144-T-780: ``str(exc)`` runs the exception's own ``__str__`` (a
    ``KeyError`` runs its key's ``repr``); when that raised, the last-resort
    path raised too and the client got no reply at all. It now reads
    ``<unprintable T: __str__ raised E>``.
    """
    try:
        text = str(exc)
    except Exception as err:  # noqa: BLE001 - a broken __str__ must not cost the reply
        return (f"<unprintable {type(exc).__name__}: __str__ raised "
                f"{type(err).__name__}>")
    extra = len(text) - _CAUSE_LOG_CAP
    if extra > 0:
        return f"{text[:_CAUSE_LOG_CAP]} ...[+{extra} chars]"
    return text


def _envelope(fields, msg: str) -> bytes:
    """``fields`` then ``error``, as strict JSON.

    S144-T-781: fields json cannot encode (an object, a tuple key, a cycle,
    nesting past the recursion limit, a value ``dict()`` cannot build a
    mapping from) raised out of the last-resort path, and a non-finite
    float went out as a bare ``NaN`` token no strict JSON parser accepts.
    Such fields are dropped, logged by type only, and the reply is the bare
    ``{"error": msg}``. ``dict()`` takes any iterable of pairs as before, so
    ``[("ok", False)]`` still reads as ``{"ok": false}``.
    """
    try:
        body = dict(fields) if fields is not None else {}
        body["error"] = msg
        return json.dumps(body, allow_nan=False).encode("utf-8")
    except Exception as err:  # noqa: BLE001 - the reply must go out whatever the fields are
        log.warning("error envelope fields dropped: %s", type(err).__name__)
        return json.dumps({"error": msg}).encode("utf-8")


def _error_status(status) -> int | None:
    """``status`` as a plain int when it is an HTTP error status, else None.

    An ``http.HTTPStatus`` (an int subclass) is accepted and returned as its
    plain int; a float, a str or anything outside 400..599 (a bool reads as
    0 / 1) is not.
    """
    if isinstance(status, int) and 400 <= status <= 599:
        return int(status)
    return None


def send_error(h, exc: Exception, status: int = 500, *,
               public_msg: str | None = None, fields: dict | None = None,
               log_traceback: bool = False) -> None:
    """Send a user-safe JSON error envelope and log the raw cause.

    ``exc`` never reaches the response body. Pass ``public_msg`` for a curated
    degraded-mode line; omit it for the generic one. A non-text or empty
    ``public_msg`` reads as the generic line (S144-T-781), so a caller that
    passes the exception itself by mistake cannot echo it.

    RM-835: ``fields`` are a route's own envelope keys, placed before
    ``error`` (``{"ok": False}`` keeps a route's ``{ok, error}`` shape), so a
    route can adopt this path without changing the keys its client reads.
    They are server-authored constants and are NOT sanitised - never put the
    exception or request data in them - and an ``error`` key among them is
    overwritten by the fixed line. ``log_traceback=True`` adds the traceback
    to the one log line (the logger's RM-811 scrub filter renders it) when
    ``exc`` is a real exception. Only the bool ``True`` turns it on (every
    route passes the literal), so no other value's truth test runs here.

    S144-T-782 (same rule as ``forward_upstream_error``): only a 400..599
    ``status`` is sent; anything else (a 2xx / 304, a bool, a non-int) is
    sent as 500, so this path never writes a body under a status that must
    carry none. Every route passes a 4xx / 5xx literal, unchanged.

    Contract (scoped, S144-T-784): for an exception raised by real code and
    caught in an ``except`` clause, and for ``public_msg`` / ``fields`` of
    the built-in types, nothing here raises before ``h._send``. Objects
    built to sabotage the call (raising ``__bool__`` / ``__len__`` /
    metaclass slots) are out of scope. A failure of ``h._send`` itself (the
    client went away) propagates to the caller's dispatcher as before.
    """
    msg = public_msg if isinstance(public_msg, str) and public_msg else GENERIC_ERROR
    code = _error_status(status)
    if code is None:
        code = 500
    # RM-811 residuals: the raw cause is scrubbed (RM-321) - this is the
    # last-resort path of every route, Mission Control's two included, and an
    # exception's text can carry the client's own characters.
    log.warning("%s: %s: %s", msg, scrub_log(type(exc).__name__),
                scrub_log(_cause_text(exc)),
                exc_info=(exc if log_traceback is True
                          and isinstance(exc, BaseException) else None))
    send_json_bytes(h, code, _envelope(fields, msg))


# RM-838: the fixed line a :8888 proxy sends in place of an upstream's non-2xx
# body. The proxies used to forward that body (and the supervisor proxy its
# Content-Type) verbatim, so any upstream that put exception text in an error
# reply leaked it through :8888. Decision: scrub here, at the trust boundary,
# rather than rely on every upstream staying clean - the live consumers branch
# on the STATUS (kept), never on the error body.
_UPSTREAM_ERROR_LINES = {
    400: "bad request",
    401: "unauthorized",
    403: "forbidden",
    404: "not found",
}
UPSTREAM_ERROR = "upstream error - see logs"
_UPSTREAM_LOG_CAP = 200


def _status_for_log(status, code: int | None) -> str:
    """How the debug line names the upstream status."""
    if code is not None:
        return str(code)
    if (isinstance(status, int) and not isinstance(status, bool)
            and -1000 < status < 1000):
        return f"{int(status)} as 502"
    # a bool, a non-int, or an int too long for str() (it caps at 4300 digits)
    return f"<{type(status).__name__}> as 502"


def forward_upstream_error(h, status: int, body: bytes, where: str, *,
                           lines: dict[int, str] | None = None) -> None:
    """Send an upstream's error status with a fixed JSON line, never its body.

    ``lines`` lets a route keep a status word its client knows (the
    ``/api/lcu-cmd-result`` pollers' 404 ``pending``). The upstream body is
    logged once at debug (a polled 404 must not flood the log), capped and
    scrubbed, with the status.

    S144-T-782: only a 400..599 status is forwarded. Anything else - a 304,
    204 or 1xx, which must carry no content, so the JSON bytes stayed in
    the keep-alive stream and framed the next reply; a 2xx / 3xx, which is
    not an error; an out-of-range or non-int code - is sent as 502 with
    ``UPSTREAM_ERROR``. Decision: fail closed rather than forward a bodiless
    304, because ``_send`` always writes Content-Type and Content-Length and
    this path keeps no ETag; no RC upstream sends a 304 today (measured).

    S144-T-783: a non-bytes ``body`` is not decoded (it used to raise
    AttributeError), a non-text or empty ``lines`` value (or a ``lines``
    that is not a dict) falls back to the fixed line for the status, and a
    non-text ``where`` is logged by type.

    Contract (scoped, S144-T-784): the routes pass an int or ``HTTPStatus``
    status, the bytes of ``HTTPError.read()``, a str ``where`` and a dict
    literal ``lines``. For those, and for a junk value of any built-in
    type in any argument, nothing here raises before ``h._send``. Objects
    built to sabotage the call are out of scope.
    """
    code = _error_status(status)
    snippet = ""
    if isinstance(body, (bytes, bytearray, memoryview)):
        try:
            snippet = bytes(body[:_UPSTREAM_LOG_CAP]).decode("utf-8", "replace")
        except (TypeError, ValueError):  # a 0-dim or released memoryview
            snippet = ""
    where_text = where if isinstance(where, str) else f"<{type(where).__name__}>"
    log.debug("%s: upstream HTTPError %s: %s", scrub_log(where_text),
              _status_for_log(status, code), scrub_log(snippet))
    if code is None:
        code = 502
    line = lines.get(code) if isinstance(lines, dict) else None
    if not (isinstance(line, str) and line):
        line = _UPSTREAM_ERROR_LINES.get(code) or UPSTREAM_ERROR
    send_json_bytes(h, code, json.dumps({"error": line}).encode("utf-8"))
