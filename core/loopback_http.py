"""One way for RC's own clients to call RC's own loopback servers.

s197. The dashboard token (RC_DASH_TOKEN) and the vision token both travel as
``X-RC-Token``, and ``urllib.request.urlopen`` can hand that header to someone
else in three ways:

- a configured target that is not this machine;
- a proxy: HTTP_PROXY / the Windows proxy settings apply to 127.0.0.1 too;
- a redirect: urllib copies the header onto the next request, whatever host
  the ``Location`` names.

:func:`open_local` closes all three: it refuses a token-bearing request for a
host that is not loopback, never uses a proxy and never follows a redirect
(RC's servers send none; a 30x raises ``HTTPError``). Files that also run
without the repo above them (``tools/liveclient_relay.py``,
``tools/phase_watcher.py``, ``tools/screen_agent.py``) keep their own copy.

s144 true-audit (cycle 669): the token is found under any spelling of the
header name (urllib sends a ``req.headers`` entry whatever its case); a
Request already routed through a proxy (``set_proxy``) is refused, since
urllib would connect it to the proxy whatever this module's opener says;
only http and https are opened (urllib's file:, data: and ftp: handlers are
not RC's servers); and the timeout must be a finite number above zero and
at most :data:`MAX_TIMEOUT_S`, so None can no longer block a poll loop
without bound.
"""
from __future__ import annotations

import functools
import ipaddress
import math
import re
import urllib.error
import urllib.request
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import ssl
    from http.client import HTTPResponse

# Compared against every header name stripped and lower-cased: add_header
# stores "X-rc-token", but a ``req.headers`` entry set directly keeps its own
# spelling and urllib sends it all the same.
_GUARDED_HEADER = "x-rc-token"

_SCHEMES = frozenset({"http", "https"})

# The longest wait a caller may ask for. RC's own senders use 0.25 s to 45 s;
# a value past this is a bug, and past float range the socket layer raises.
MAX_TIMEOUT_S = 600.0

# The whole of a loopback ``Request.host``. urllib percent-decodes the host
# before it connects, so "127.0.0.1%23.evil.example" is the DNS name
# "127.0.0.1#.evil.example"; a URL parser would stop at the "#" and call it
# 127.0.0.1. A port that is not digits hides a name the same way.
_LOOPBACK_SHAPE = re.compile(
    r"(localhost|[0-9.]+|\[[0-9a-f:.]+\])(?::[0-9]*)?", re.IGNORECASE | re.ASCII)


def is_loopback_host(host: object) -> bool:
    """Tell localhost, 127.0.0.0/8 and ::1 from every other host.

    Returns:
        True for a loopback host, bracketed or not.

    """
    name = str(host or "").strip()
    if name.startswith("[") and name.endswith("]"):
        name = name[1:-1]
    if name.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(name).is_loopback
    except ValueError:
        return False


def is_loopback_url(url: str | urllib.request.Request) -> bool:
    """Return True when urllib would connect ``url`` to a loopback host.

    Judged on ``Request.host``, the value urllib connects to, matched whole:
    user info, a leftover escape, a delimiter, white space or a bad port is
    not loopback, and neither is a URL that does not parse or is not http(s).
    A Request routed through a proxy is not loopback, whatever the proxy's
    host: urllib connects it to the proxy, which forwards it on.

    Returns:
        True for a loopback target.

    """
    try:
        req = _as_request(url)
    except ValueError:
        return False
    if req.type not in _SCHEMES or _is_proxied(req):
        return False
    shape = _LOOPBACK_SHAPE.fullmatch(req.host or "")
    return shape is not None and is_loopback_host(shape[1])


def _as_request(url: str | urllib.request.Request) -> urllib.request.Request:
    """Return ``url`` as a Request; a str that does not parse raises ValueError."""
    if isinstance(url, urllib.request.Request):
        return url
    return urllib.request.Request(url)


def _is_proxied(req: urllib.request.Request) -> bool:
    """Return True for a Request ``set_proxy`` already routed (http or tunnel)."""
    return req.has_proxy() or bool(getattr(req, "_tunnel_host", None))


def _carries_token(req: urllib.request.Request) -> bool:
    """Return True when any header name of ``req`` spells X-RC-Token."""
    names = [*req.headers, *req.unredirected_hdrs]
    return any(str(name).strip().lower() == _GUARDED_HEADER for name in names)


# Raises ValueError for None, a bool, a non-number, NaN, an infinity, zero,
# a negative value or one past MAX_TIMEOUT_S.
def _checked_timeout(timeout: object) -> float:
    """Return ``timeout`` when it is a real number in (0, MAX_TIMEOUT_S].

    Raises:
        ValueError: for None, a bool, a non-number, NaN, an infinity, zero,
            a negative value or one past MAX_TIMEOUT_S.

    """
    ok = isinstance(timeout, (int, float)) and not isinstance(timeout, bool)
    if ok:
        try:
            ok = math.isfinite(timeout) and 0 < timeout <= MAX_TIMEOUT_S
        except OverflowError:
            ok = False
    if not ok:
        msg = (f"timeout must be a number above 0 and at most {MAX_TIMEOUT_S:g}"
               f" seconds, not {type(timeout).__name__}")
        raise ValueError(msg)
    return timeout


# Refuses every redirect; the 30x then raises as an HTTPError.
class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_args: object, **_kwargs: object) -> None:
        """Return None: no follow-up request."""


# Cached per TLS context: building the default HTTPS handler loads the CA store.
@functools.lru_cache(maxsize=8)
def _opener(context: ssl.SSLContext | None) -> urllib.request.OpenerDirector:
    handlers: list[urllib.request.BaseHandler] = [
        urllib.request.ProxyHandler({}), _NoRedirect()]
    if context is not None:
        handlers.append(urllib.request.HTTPSHandler(context=context))
    return urllib.request.build_opener(*handlers)


def open_local(url: str | urllib.request.Request, *, timeout: float,
               context: ssl.SSLContext | None = None) -> HTTPResponse:
    """Open ``url`` like ``urlopen``, with no proxy and no redirect.

    Nothing is sent when a check fails.

    Returns:
        The open response.

    Raises:
        ValueError: ``timeout`` is not a number in (0, MAX_TIMEOUT_S], or
            ``url`` does not parse.
        urllib.error.URLError: the scheme is not http or https; the Request
            was already routed through a proxy; it carries X-RC-Token and
            its host is not loopback; or the request failed.

    """
    timeout = _checked_timeout(timeout)
    req = _as_request(url)
    if req.type not in _SCHEMES:
        msg = "refused: open_local opens http and https only"
        raise urllib.error.URLError(msg)
    if _is_proxied(req):
        msg = "refused: open_local never sends a request through a proxy"
        raise urllib.error.URLError(msg)
    if _carries_token(req) and not is_loopback_url(req):
        msg = "refused: X-RC-Token is sent to a loopback host only"
        raise urllib.error.URLError(msg)
    return _opener(context).open(url, timeout=timeout)
