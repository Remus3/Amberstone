"""s197: the RC tokens leave this process only for a loopback host.

Three holes, each driven over real sockets: a configured non-loopback target,
an HTTP_PROXY (urllib proxies 127.0.0.1 like any other host) and a redirect
(urllib copies X-RC-Token onto the next hop). Every sender of RC_DASH_TOKEN or
the vision token goes through core/loopback_http.py ``open_local``, or through
its own no-proxy / no-redirect opener where the file also runs without a repo.
"""
from __future__ import annotations

import ast
import http.server
import importlib.util
import logging
import os
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from agents import _supervisor_http
from core import live_session_recorder, liveclient_cache, loopback_http, moon_proxy
from dashboard import (
    _liveclient,
    routes_diag,
    routes_loadout,
    routes_sr_draft,
)
from game_reader import poller
from modes import shared_vision
from tft import tft_standalone
from tests._module_view import bind_urlopen
from tests._repo_walk import iter_repo_files
from tools import (
    gated_g313_mayhem_aug,
    gated_g314_tower_input,
    gated_live_probe,
    hotkey_listener,
    keybind_listener,
    lcu_agent,
    liveclient_relay,
)

_ROOT = Path(__file__).resolve().parent.parent
_TOKEN = "tok-s197-abc"
_REMOTE = "http://192.0.2.5:8888"


class _Server:
    """A loopback HTTP server recording (path, token) for every request."""

    def __init__(self, status: int = 200, location: str | None = None) -> None:
        hits: list[tuple[str, str | None]] = []

        class Handler(http.server.BaseHTTPRequestHandler):
            def _answer(self) -> None:
                self.rfile.read(int(self.headers.get("Content-Length") or 0))
                hits.append((self.path, self.headers.get("X-RC-Token")))
                body = b'{"ok": true}'
                self.send_response(status)
                if location:
                    self.send_header("Location", location)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            do_GET = do_POST = _answer  # noqa: N815 - stdlib handler names

            def log_message(self, *_a: object) -> None:
                pass

        self.hits = hits
        self._srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.base = f"http://127.0.0.1:{self._srv.server_port}"
        threading.Thread(target=self._srv.serve_forever, args=(0.02,), daemon=True).start()

    def close(self) -> None:
        self._srv.shutdown()
        self._srv.server_close()


@pytest.fixture
def serve():
    made: list[_Server] = []

    def _make(**kw) -> _Server:
        made.append(_Server(**kw))
        return made[-1]

    yield _make
    for srv in made:
        srv.close()


def _use_proxy(monkeypatch, proxy: _Server) -> None:
    for name in ("HTTP_PROXY", "http_proxy", "HTTPS_PROXY", "https_proxy"):
        monkeypatch.setenv(name, proxy.base)
    for name in ("NO_PROXY", "no_proxy"):
        monkeypatch.delenv(name, raising=False)
    # The process-wide default opener freezes the proxies of its first use.
    monkeypatch.setattr(urllib.request, "_opener", None)
    # So does the helper's cached one: without this an opener an earlier test
    # built, before the proxy was set, hides a lost ProxyHandler({}).
    loopback_http._opener.cache_clear()


def _fresh(name: str):
    """Execute the tool again: its opener reads the proxy env at import."""
    spec = importlib.util.spec_from_file_location(
        f"_s197_{name}", _ROOT / "tools" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# The ctypes names CPython defines on Windows only.
_NO_WIN32_CTYPES = """
import ctypes, sys
for name in ("WinDLL", "OleDLL", "windll", "oledll", "WINFUNCTYPE", "HRESULT",
             "FormatError", "GetLastError", "WinError", "get_last_error",
             "set_last_error"):
    if hasattr(ctypes, name):
        delattr(ctypes, name)
sys.path.insert(0, ".")
import tests.test_token_stays_on_loopback_s197 as mod
print("no win32:", mod.hotkey_listener._user32 is None)
"""


def test_this_file_imports_where_ctypes_has_no_win32(tmp_path):
    # RM-2210: the hosted Linux runner died collecting this file, so none of
    # the token assertions below ran there.
    env = dict(os.environ, RC_STATE_ROOT=str(tmp_path / "state"))
    env.setdefault("RC_VISION_TOKEN", "t" * 32)
    out = subprocess.run([sys.executable, "-c", _NO_WIN32_CTYPES], cwd=str(_ROOT),
                         env=env, capture_output=True, text=True, timeout=120,
                         check=False)
    assert out.returncode == 0, out.stderr[-3000:]
    assert out.stdout.strip() == "no win32: True", out.stdout


# One call per sender: aim it at BASE, then make it send once.

def _hotkey(mp, base):
    mp.setenv("RC_DASH_TOKEN", _TOKEN)
    mp.setenv("RC_DASHBOARD_BASE", base)
    mp.setattr(hotkey_listener, "_ORIGIN_CACHE", {})
    hotkey_listener.post_choice("d1", "yes")


def _keybind(mp, base):
    mp.setenv("RC_DASH_TOKEN", _TOKEN)
    mp.setattr(keybind_listener, "RESPOND_URL", base + "/r")
    mp.setattr(keybind_listener, "LEGION_HOST",
               base.split("//", 1)[1].rsplit(":", 1)[0])
    keybind_listener._post_respond(choice_index=0)


def _relay(mp, base):
    mp.setenv("RC_VISION_UPLOAD_URL", base + "/upload-liveclient")
    mp.setattr(liveclient_relay, "_token", liveclient_relay._Token(_TOKEN))
    mp.setattr(liveclient_relay, "_DIRECT", liveclient_relay._build_direct_opener())
    liveclient_relay.upload(b"{}")


def _lcu_get(mp, base):
    mp.setattr(lcu_agent, "LEGION", base)
    mp.setattr(lcu_agent, "TOKEN", _TOKEN)
    lcu_agent.get("/lcu-cmd")


def _lcu_post(mp, base):
    mp.setattr(lcu_agent, "LEGION", base)
    mp.setattr(lcu_agent, "TOKEN", _TOKEN)
    lcu_agent.post("/upload-lcu", {})


def _phase(_mp, base):
    mod = _fresh("phase_watcher")
    mod.LEGION_VISION = base
    mod.AUTH_TOKEN = _TOKEN
    mod.upload_event_frame({})


def _screen(_mp, base):
    mod = _fresh("screen_agent")
    mod.LEGION_URL = base + "/upload-frame"
    mod.AUTH_TOKEN = _TOKEN
    mod.upload("", "jpeg", 1, 1)


def _poller(mp, base):
    mp.setattr(poller, "RELAY_URL", base + "/latest-liveclient")
    mp.setattr(poller, "RELAY_TOKEN", _TOKEN)
    type("R", (poller._PollerMixin,), {})()._try_relay()


def _cache(mp, base):
    mp.setattr(liveclient_cache, "_RELAY_URL", base + "/latest-liveclient")
    mp.setattr(liveclient_cache, "_auth_headers", lambda: {"X-RC-Token": _TOKEN})
    liveclient_cache._fetch_once()


def _vision(mp, base):
    mp.setattr(shared_vision, "_VISION_SERVER", base)
    mp.setattr(shared_vision, "_AUTH_TOKEN", _TOKEN)
    shared_vision._capture_screen()


def _g313(_mp, base):
    gated_g313_mayhem_aug._http_json(base + "/latest-frame/meta", _TOKEN)


def _g314(_mp, base):
    gated_g314_tower_input._http_json(base + "/latest-frame/meta", _TOKEN)


def _readback(mp, base):
    mp.setenv("RC_VISION_TOKEN", _TOKEN)
    _fresh("gated_frame_readback").read_back(base + "/latest-frame")


def _live_probe(_mp, base):
    gated_live_probe._get_json(base + "/latest-frame/meta", _TOKEN)


_SENDERS = [_hotkey, _keybind, _relay, _lcu_get, _lcu_post, _phase, _screen,
            _poller, _cache, _vision, _g313, _g314,
            _readback, _live_probe]
_each_sender = pytest.mark.parametrize(
    "send", _SENDERS, ids=lambda f: f.__name__.lstrip("_"))


def _quietly(send, mp, base) -> None:
    try:
        send(mp, base)
    except (OSError, ValueError, liveclient_relay._UploadRejectedError):
        pass  # a refused send may raise; what left the process is asserted


@_each_sender
def test_loopback_still_gets_the_token(monkeypatch, serve, send):
    target = serve()
    send(monkeypatch, target.base)
    assert [tok for _path, tok in target.hits] == [_TOKEN]


@_each_sender
def test_a_proxy_never_sees_a_loopback_request(monkeypatch, serve, send):
    target, proxy = serve(), serve()
    _use_proxy(monkeypatch, proxy)
    send(monkeypatch, target.base)
    assert proxy.hits == []
    assert [tok for _path, tok in target.hits] == [_TOKEN]


@_each_sender
@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
def test_a_redirect_never_carries_the_token_on(monkeypatch, serve, send, status):
    other = serve()
    target = serve(status=status, location=other.base + "/elsewhere")
    _quietly(send, monkeypatch, target.base)
    assert len(target.hits) == 1
    assert other.hits == []


# urllib percent-decodes the host before it connects, and http.client splits
# the port at the LAST colon: each of these starts like loopback and is not.
_LOOKALIKES = [
    "http://127.0.0.1%23.evil.example", "http://127.0.0.1%2f.evil.example",
    "http://127.0.0.1%3F.evil.example", "http://127.0.0.1%40evil.example",
    "http://127.0.0.1%5c.evil.example", "http://127.0.0.1%2523.evil.example",
    "http://127.0.0.1%3a80.evil.example", "http://127.0.0.1%20",
    "http://127.0.0.1:.evil.example%3a80", "http://127.0.0.1:.evil.example:80",
    "http://[::1].evil.example", "http://127.0.0.1%0a",
    "http://localhost%23.evil.example:8888", "http://[::1%25evil]:8888",
]


@_each_sender
@pytest.mark.parametrize("base", [_REMOTE, *_LOOKALIKES])
def test_a_remote_target_never_gets_the_token(monkeypatch, serve, send, base):
    # The proxy stands in for the network: without the fix the request for
    # the remote host arrives there; with it nothing carrying a token leaves.
    proxy = serve()
    _use_proxy(monkeypatch, proxy)
    sent: list[urllib.request.Request] = []

    def _no_network(_self, req, _data=None, *_a, **_k):
        sent.append(req)
        raise urllib.error.URLError("no network in this test")

    monkeypatch.setattr(urllib.request.OpenerDirector, "_open", _no_network)
    _quietly(send, monkeypatch, base)
    # A token may leave only for loopback, and never for BASE: since
    # S144-T-2718 core/dashboard_origin.py ignores an RC_DASHBOARD_BASE no
    # request could use (a port that does not parse, a bracket that does not
    # close), so the hotkey listener posts to the resolver's own loopback
    # origin instead - the same fallback keybind_listener's host gate makes.
    for req in sent:
        if req.get_header("X-rc-token") is not None:
            assert loopback_http.is_loopback_url(req), req.full_url
            assert not req.full_url.startswith(base), req.full_url
    assert all(tok is None for _path, tok in proxy.hits)


# -- core/moon_proxy.py: four calls, /health without a token -----------------

_MOON_CALLS = {
    "/health": (lambda p: p._ping(), None),
    "/vision": (lambda p: p.extract_vision("aW1n"), _TOKEN),
    "/coach": (lambda p: p.get_coaching("prompt"), _TOKEN),
    "/ocr": (lambda p: p.ocr_crops({"gold": "aW1n"}), _TOKEN),
}
_each_moon_call = pytest.mark.parametrize("path", _MOON_CALLS)


def _moon(mp, base) -> moon_proxy.MoonProxy:
    mp.setattr(moon_proxy, "MOON_BASE", base)
    mp.setattr(moon_proxy, "AUTH_TOKEN", _TOKEN)
    proxy = moon_proxy.MoonProxy()
    mp.setattr(proxy, "is_available", lambda: True)
    return proxy


@_each_moon_call
def test_moon_proxy_call_skips_the_proxy(monkeypatch, serve, path):
    target, proxy = serve(), serve()
    _use_proxy(monkeypatch, proxy)
    call, token = _MOON_CALLS[path]
    call(_moon(monkeypatch, target.base))
    assert proxy.hits == []
    assert target.hits == [(path, token)]


@_each_moon_call
@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
def test_moon_proxy_call_stops_at_a_redirect(monkeypatch, serve, path, status):
    other = serve()
    target = serve(status=status, location=other.base + "/elsewhere")
    call, token = _MOON_CALLS[path]
    assert not call(_moon(monkeypatch, target.base))
    assert other.hits == []
    assert target.hits == [(path, token)]


@pytest.mark.parametrize(("path", "want", "fails"), [
    ("/health", False, 0), ("/vision", None, 1), ("/coach", None, 1), ("/ocr", None, 0)])
def test_moon_proxy_callers_see_the_same_when_the_server_is_down(
        monkeypatch, serve, path, want, fails):
    gone = serve()
    gone.close()
    proxy = _moon(monkeypatch, gone.base)
    assert _MOON_CALLS[path][0](proxy) is want
    assert proxy.status()["fail_count"] == fails


# -- the hotkey listener, the reported defect -------------------------------

def test_hotkey_withholds_the_token_warns_and_never_logs_it(
        monkeypatch, caplog):
    monkeypatch.setenv("RC_DASH_TOKEN", _TOKEN)
    monkeypatch.setenv("RC_DASHBOARD_BASE", _REMOTE)
    monkeypatch.setattr(hotkey_listener, "_ORIGIN_CACHE", {})
    seen = []

    def fake(req, **_k):
        seen.append(req)
        raise urllib.error.URLError("down")

    bind_urlopen(monkeypatch, hotkey_listener, fake)
    with caplog.at_level(logging.DEBUG, logger="rc.hotkey"):
        assert hotkey_listener.post_choice("d1", "yes") is False
    assert seen[0].get_header("X-rc-token") is None
    assert "loopback" in caplog.text
    assert _TOKEN not in caplog.text


def test_hotkey_poll_skips_the_proxy(monkeypatch, serve):
    target, proxy = serve(), serve()
    _use_proxy(monkeypatch, proxy)
    monkeypatch.setenv("RC_DASHBOARD_BASE", target.base)
    monkeypatch.setattr(hotkey_listener, "_ORIGIN_CACHE", {})
    hotkey_listener.DecisionCache().refresh()
    assert proxy.hits == []
    assert [path for path, _tok in target.hits] == ["/api/decisions"]


# -- the shared helper ------------------------------------------------------

@pytest.mark.parametrize(("host", "want"), [
    ("127.0.0.1", True), ("127.8.9.1", True), ("localhost", True),
    ("LOCALHOST", True), ("::1", True), ("[::1]", True),
    ("192.0.2.5", False), ("10.0.0.1", False), ("", False), (None, False),
    ("localhost.example.com", False), ("127.0.0.1.example.com", False),
    ("rc-host", False),
])
def test_is_loopback_host(host, want):
    assert loopback_http.is_loopback_host(host) is want


@pytest.mark.parametrize(("url", "want"), [
    ("http://127.0.0.1:8888/x", True), ("https://localhost:8888", True),
    ("http://[::1]:8888/x", True), ("http://192.0.2.5:8888/x", False),
    ("http://127.0.0.1@192.0.2.5:8888/x", False),
    ("http://127.0.0.1:pw@192.0.2.5/x", False),  # rc-credential-scan: allow-fixture
    ("http://192.0.2.5/#@127.0.0.1", False),
    ("http://192.0.2.5\\@127.0.0.1/x", False),
    *((base + "/x", False) for base in _LOOKALIKES),
    ("http://%31%32%37.0.0.1:8888/x", True), ("http://127.0.0.1:/x", True),
    ("file:///c:/x", False), ("http://[bad/x", False), ("", False),
])
def test_is_loopback_url(url, want):
    assert loopback_http.is_loopback_url(url) is want


def test_open_local_refuses_a_token_for_a_remote_host(monkeypatch):
    monkeypatch.setattr(urllib.request.OpenerDirector, "open",
                        lambda *_a, **_k: pytest.fail("request left"))
    req = urllib.request.Request(_REMOTE, headers={"x-rc-TOKEN": _TOKEN})
    with pytest.raises(urllib.error.URLError) as err:
        loopback_http.open_local(req, timeout=1)
    assert _TOKEN not in str(err.value)


# -- the sweep holds --------------------------------------------------------

# Files that name the token header AND call urllib's own urlopen. Each listed
# call was read: it carries no RC token. A new entry needs the same reading.
_PLAIN_URLOPEN_OK = {
    "dashboard/_handler.py": {"_proxy_to_supervisor"},
    "game_reader/poller.py": {"_get", "_lcu_get"},
    "tools/gated_tls_2999_probe.py": {"read_state"},
    "tools/lcu_agent.py": {"lcu_request", "post_team_context_refresh",
                           "post_last_match_ingest"},
    "tools/liveclient_relay.py": {"_try_one"},
}


def _plain_urlopen_functions(source: str) -> set[str]:
    out: set[str] = set()

    def walk(node: ast.AST, func: str) -> None:
        for child in ast.iter_child_nodes(node):
            name = (child.name if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef))
                    else func)
            if (isinstance(child, ast.Call) and isinstance(child.func, ast.Attribute)
                    and child.func.attr == "urlopen"):
                out.add(name)
            if (isinstance(child, ast.ImportFrom) and child.module == "urllib.request"
                    and any(a.name == "urlopen" for a in child.names)):
                out.add(name)
            walk(child, name)

    walk(ast.parse(source), "<module>")
    return out


def test_no_token_sender_uses_the_default_opener():
    found = {}
    for path in iter_repo_files(_ROOT):
        rel = path.relative_to(_ROOT).as_posix()
        if rel.startswith("tests/"):
            continue
        source = path.read_text(encoding="utf-8")
        if '"X-RC-Token"' in source and (funcs := _plain_urlopen_functions(source)):
            found[rel] = funcs
    assert found == _PLAIN_URLOPEN_OK


# Senders of a fixed 127.0.0.1:8889 URL, not aimable at a test server.
@pytest.mark.parametrize("mod", [
    _liveclient, live_session_recorder, routes_diag, routes_loadout,
    routes_sr_draft, tft_standalone, _supervisor_http,
], ids=lambda m: m.__name__)
def test_fixed_url_senders_use_the_shared_opener(mod):
    assert mod.open_local is loopback_http.open_local


@pytest.mark.parametrize("base", _LOOKALIKES)
def test_keybind_host_setting_never_keeps_a_lookalike(base):
    # RESPOND_URL is built from this value, so it is the listener's own gate.
    host = base.split("//", 1)[1]
    assert keybind_listener._legion_host_from_env(host) == "127.0.0.1"
