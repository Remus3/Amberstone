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
"""
from __future__ import annotations

import functools
import ipaddress
import urllib.error
import urllib.request
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

if TYPE_CHECKING:
    import ssl
    from http.client import HTTPResponse

# urllib.request.Request stores header names capitalized.
_TOKEN_HEADER = "X-RC-Token".capitalize()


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

    Judged on ``Request.host``, the value urllib connects to. Anything that
    does not parse, is not http(s) or carries user info is not loopback.

    Returns:
        True for a loopback target.

    """
    try:
        req = (url if isinstance(url, urllib.request.Request)
               else urllib.request.Request(url))
        if req.type not in {"http", "https"} or not req.host or "@" in req.host:
            return False
        return is_loopback_host(urlsplit(f"//{req.host}").hostname)
    except ValueError:
        return False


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

    Returns:
        The open response.

    Raises:
        urllib.error.URLError: the request carries X-RC-Token and its host is
            not loopback (nothing is sent), or the request failed.

    """
    if (isinstance(url, urllib.request.Request) and url.has_header(_TOKEN_HEADER)
            and not is_loopback_url(url)):
        msg = "refused: X-RC-Token is sent to a loopback host only"
        raise urllib.error.URLError(msg)
    return _opener(context).open(url, timeout=timeout)
