"""True-audit (lane 8, s144 cycle 669) of core/loopback_http.py.

The module promises that ``open_local`` hands X-RC-Token to a loopback host
only, never uses a proxy and never follows a redirect. Measured at HEAD:

- S144-T-2687: the token check read ``Request.has_header`` with the canonical
  name only, so a token stored under any other spelling ("X-RC-Token" set on
  ``req.headers`` directly, or a padded "X-RC-Token ") was sent to a remote
  host;
- S144-T-2688: a Request already routed through a proxy (``set_proxy``) was
  judged on the PROXY host, so a remote target behind a loopback proxy got
  the token, and any proxied Request went out through that proxy;
- S144-T-2689: any scheme urllib knows was opened (file:, data:, ftp:), so
  the "RC's own loopback servers" helper read local files;
- S144-T-2690: the timeout was not checked: None blocked without bound, and
  NaN / inf / a negative value escaped as ValueError / OverflowError from
  deep inside the socket layer after the request was built.

Every test stubs the opener, so nothing leaves the machine.
"""
from __future__ import annotations

import math
import urllib.error
import urllib.request

import pytest

from core import loopback_http

_TOKEN = "s144t669-synthetic-token"
_REMOTE = "http://192.0.2.5:8888/x"
_LOCAL = "http://127.0.0.1:8888/x"


@pytest.fixture
def sent(monkeypatch):
    """Record every request the shared opener is asked to open."""
    calls: list[tuple[str, str, float]] = []

    def _open(_self, req, *_a, timeout=None, **_k):
        full = req.full_url if isinstance(req, urllib.request.Request) else req
        host = req.host if isinstance(req, urllib.request.Request) else ""
        calls.append((full, host, timeout))
        return "opened"

    monkeypatch.setattr(urllib.request.OpenerDirector, "open", _open)
    loopback_http._opener.cache_clear()
    return calls


def _refused(url, sent, **kw):
    with pytest.raises(urllib.error.URLError) as err:
        loopback_http.open_local(url, timeout=kw.pop("timeout", 1), **kw)
    assert sent == []
    assert _TOKEN not in str(err.value)
    return err.value


# -- S144-T-2687: the token is found under any spelling ------------------------

@pytest.mark.parametrize("name", [
    "X-RC-Token", "x-rc-token", "X-RC-TOKEN", "X-RC-Token ", " X-RC-Token",
    "\tx-rc-token\t",
])
def test_token_set_on_headers_directly_is_refused_for_a_remote_host(name, sent):
    req = urllib.request.Request(_REMOTE)
    req.headers[name] = _TOKEN
    _refused(req, sent)


def test_padded_token_header_name_is_refused_for_a_remote_host(sent):
    req = urllib.request.Request(_REMOTE, headers={"X-RC-Token ": _TOKEN})
    _refused(req, sent)


@pytest.mark.parametrize("name", ["X-RC-Token", "x-rc-token "])
def test_unredirected_token_is_refused_for_a_remote_host(name, sent):
    req = urllib.request.Request(_REMOTE)
    req.unredirected_hdrs[name] = _TOKEN
    _refused(req, sent)


def test_other_headers_alone_do_not_count_as_a_token(sent):
    req = urllib.request.Request(_REMOTE, headers={"X-RC-Tokens": "a",
                                                   "Authorization": "b"})
    assert loopback_http.open_local(req, timeout=1) == "opened"
    assert sent == [(_REMOTE, "192.0.2.5:8888", 1)]


# -- S144-T-2688: a pre-proxied Request is never sent ---------------------------

@pytest.mark.parametrize(("target", "kind"), [
    (_REMOTE, "http"), ("https://192.0.2.5:8888/x", "https"),
    (_LOCAL, "http"), ("https://127.0.0.1:8888/x", "https"),
])
def test_a_proxied_request_is_refused_with_or_without_a_token(target, kind, sent):
    for headers in ({"X-RC-Token": _TOKEN}, {}):
        req = urllib.request.Request(target, headers=headers)
        req.set_proxy("127.0.0.1:9", kind)
        assert loopback_http.is_loopback_url(req) is False
        _refused(req, sent)


def test_is_loopback_url_judges_the_target_not_a_loopback_proxy():
    req = urllib.request.Request(_REMOTE)
    req.set_proxy("127.0.0.1:9", "http")
    assert req.host == "127.0.0.1:9"  # what HEAD judged
    assert loopback_http.is_loopback_url(req) is False


# -- S144-T-2689: http and https only -----------------------------------------

@pytest.mark.parametrize("url", [
    "data:,secret", "file:///c:/x.txt", "ftp://127.0.0.1/x",
])
def test_a_non_http_scheme_is_refused_before_any_open(url, sent):
    _refused(url, sent)
    _refused(urllib.request.Request(url), sent)


def test_a_real_local_file_is_not_read(tmp_path, monkeypatch):
    loopback_http._opener.cache_clear()
    target = tmp_path / "secret.txt"
    target.write_bytes(b"local file")
    with pytest.raises(urllib.error.URLError):
        loopback_http.open_local(target.as_uri(), timeout=1)


def test_an_unparsable_url_still_raises_value_error(sent):
    with pytest.raises(ValueError, match="unknown url type"):
        loopback_http.open_local("not a url", timeout=1)
    assert sent == []


# -- S144-T-2690: the timeout is a finite positive number ----------------------

@pytest.mark.parametrize("timeout", [
    None, math.nan, math.inf, -math.inf, -1, 0, 0.0, True, False, "1", b"1",
    10**400, 1e300, loopback_http.MAX_TIMEOUT_S + 1,
], ids=lambda v: f"{type(v).__name__}-{repr(v)[:12]}")
def test_a_junk_timeout_is_refused_before_any_open(timeout, sent):
    with pytest.raises(ValueError, match="timeout"):
        loopback_http.open_local(_LOCAL, timeout=timeout)
    assert sent == []


@pytest.mark.parametrize("timeout", [0.25, 1, 1.5, 8, 45.0, 600])
def test_a_real_timeout_reaches_the_opener_unchanged(timeout, sent):
    assert loopback_http.open_local(_LOCAL, timeout=timeout) == "opened"
    assert sent == [(_LOCAL, "", timeout)]


# -- positive controls: what worked keeps working ----------------------------

@pytest.mark.parametrize("url", [
    _LOCAL, "https://localhost:8888/x", "http://[::1]:8889/latest-frame",
])
def test_a_loopback_token_request_is_opened(url, sent):
    req = urllib.request.Request(url, headers={"X-RC-Token": _TOKEN})
    assert loopback_http.open_local(req, timeout=2) == "opened"
    assert sent == [(url, req.host, 2)]


def test_a_remote_request_without_a_token_is_opened(sent):
    assert loopback_http.open_local(_REMOTE, timeout=2) == "opened"
    assert sent == [(_REMOTE, "", 2)]


def test_the_canonical_token_for_a_remote_host_is_still_refused(sent):
    req = urllib.request.Request(_REMOTE, headers={"X-RC-Token": _TOKEN})
    err = _refused(req, sent)
    assert "loopback" in str(err)
