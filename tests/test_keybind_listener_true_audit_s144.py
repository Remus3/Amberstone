"""S144-T-816..824 - lane-8 true audit of tools/keybind_listener.py.

The ADR-007 Left Alt + 1/2/3 listener POSTs to /api/decisions/respond_active,
a CONTROL endpoint since RM-240 (dashboard/_handler.py is_control_endpoint).
Findings pinned here, one block each:

- S144-T-816: no X-RC-Token was ever sent, so once RC_DASH_TOKEN is set every
  keypress got a 401 and the log said only "HTTPError 401: Unauthorized".
- S144-T-817: the token goes only to a loopback host - the listener's TLS
  context does not verify the certificate, so a remote host could be anyone.
- S144-T-818: RC_LEGION_HOST was pasted into the URL unchecked: "::1" built an
  unparseable URL and "127.0.0.1@evil" moved the request to another host.
- S144-T-819: a reply that is not UTF-8 made a SUCCESSFUL post log as
  "post failed"; the reply body was read unbounded and logged raw (a newline
  forged a log line).
- S144-T-820: `except Exception` swallowed programming errors; only network /
  HTTP / URL failures are expected there now.
- S144-T-821: a typo in RC_KEY_A / B / DISMISS crashed main() with a
  traceback; a blank value replaced the default with "".
- S144-T-822: the debounce was a fixed window from the last ACCEPTED fire, so
  a held key (OS auto-repeat; keyboard 0.13.5 add_hotkey calls back on every
  KEY_DOWN) re-posted every 250 ms - the docstring claimed "exactly one" - and
  a first press within 250 ms of the monotonic clock origin was dropped.
- S144-T-823: logging.basicConfig ran at IMPORT, configuring the root logger
  of any importer.
- S144-T-824: the per-press POST thread is named.
"""
from __future__ import annotations

import email.message
import http.client
import importlib.util
import itertools
import logging
import ssl
import subprocess
import sys
import types
import urllib.error
import urllib.parse
from pathlib import Path

import pytest

from tests._module_view import bind_module_view, bind_urlopen

REPO_ROOT = Path(__file__).resolve().parent.parent
_PATH = REPO_ROOT / "tools" / "keybind_listener.py"
_ENV_KEYS = ("RC_LEGION_HOST", "RC_LEGION_PORT", "RC_KEY_A", "RC_KEY_B",
             "RC_KEY_DISMISS", "RC_DASH_TOKEN")
_TOKEN = "test-dash-token-816"
_COUNTER = itertools.count()


def _load(monkeypatch, **env):
    """A fresh copy of the module under a private name, with ENV only."""
    for key in _ENV_KEYS:
        monkeypatch.delenv(key, raising=False)
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    name = f"_kbl_true_audit_{next(_COUNTER)}"
    spec = importlib.util.spec_from_file_location(name, _PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class _Resp:
    def __init__(self, body: bytes):
        self.body = body
        self.read_args: list[tuple] = []

    def read(self, *args):
        self.read_args.append(args)
        n = args[0] if args else -1
        return self.body if n is None or n < 0 else self.body[:n]

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _bind_post(monkeypatch, mod, body=b'{"ok": true}', exc=None):
    calls: list = []
    resp = _Resp(body)

    def fake(req, *args, **kwargs):
        calls.append((req, kwargs))
        if exc is not None:
            raise exc
        return resp

    bind_urlopen(monkeypatch, mod, fake)
    return calls, resp


def _headers(req) -> dict:
    return {k.lower(): v for k, v in req.header_items()}


def _http_error(code: int, reason: str) -> urllib.error.HTTPError:
    return urllib.error.HTTPError("https://127.0.0.1:8888/x", code, reason,
                                  email.message.Message(), None)


def _log_text(caplog) -> str:
    return "\n".join(r.getMessage() for r in caplog.records)


# --- S144-T-816 / 817: the control token --------------------------------------

def test_token_is_sent_to_the_loopback_dashboard(monkeypatch):
    mod = _load(monkeypatch, RC_DASH_TOKEN=_TOKEN)
    calls, _ = _bind_post(monkeypatch, mod)
    mod._post_respond(choice_index=0)
    assert len(calls) == 1
    assert _headers(calls[0][0]).get("x-rc-token") == _TOKEN


def test_token_is_stripped_and_a_blank_token_sends_no_header(monkeypatch):
    mod = _load(monkeypatch, RC_DASH_TOKEN=f"  {_TOKEN}  ")
    calls, _ = _bind_post(monkeypatch, mod)
    mod._post_respond(dismiss=True)
    assert _headers(calls[0][0]).get("x-rc-token") == _TOKEN

    mod = _load(monkeypatch, RC_DASH_TOKEN="   ")
    calls, _ = _bind_post(monkeypatch, mod)
    mod._post_respond(dismiss=True)
    assert "x-rc-token" not in _headers(calls[0][0])


def test_no_token_configured_sends_no_header(monkeypatch):
    mod = _load(monkeypatch)
    calls, _ = _bind_post(monkeypatch, mod)
    mod._post_respond(choice_index=1)
    hdrs = _headers(calls[0][0])
    assert "x-rc-token" not in hdrs
    assert hdrs.get("content-type") == "application/json"


@pytest.mark.parametrize("host", ["rc-host", "100.64.0.7", "192.0.2.10"])
def test_token_is_withheld_from_a_non_loopback_host(monkeypatch, caplog, host):
    mod = _load(monkeypatch, RC_LEGION_HOST=host, RC_DASH_TOKEN=_TOKEN)
    calls, _ = _bind_post(monkeypatch, mod)
    with caplog.at_level(logging.INFO, logger="rc.keybind"):
        mod._post_respond(choice_index=0)
    assert len(calls) == 1
    assert "x-rc-token" not in _headers(calls[0][0])
    assert _TOKEN not in _log_text(caplog)


# No NUL case: os.environ cannot hold one, so RC_DASH_TOKEN never does.
@pytest.mark.parametrize("bad", [f"{_TOKEN}\nX-Evil: 1", f"{_TOKEN}\rX",
                                 f"{_TOKEN}\x7f", _TOKEN + chr(0xE9),
                                 f"a\tb{_TOKEN}"])
def test_a_token_with_a_control_or_non_ascii_char_is_not_sent(monkeypatch, caplog, bad):
    """Verifier round 1: http.client rejects such a header with a ValueError
    that quotes the value, which was logged - the token reached the log."""
    mod = _load(monkeypatch)
    monkeypatch.setenv("RC_DASH_TOKEN", bad)
    calls, _ = _bind_post(monkeypatch, mod)
    with caplog.at_level(logging.INFO, logger="rc.keybind"):
        mod._post_respond(choice_index=0)
    assert len(calls) == 1
    assert "x-rc-token" not in _headers(calls[0][0])
    assert _TOKEN not in _log_text(caplog)


def test_a_token_with_a_newline_never_reaches_the_log_end_to_end(monkeypatch, caplog):
    """No fake urlopen: the real Request / http.client header check runs
    against a port nothing listens on."""
    mod = _load(monkeypatch, RC_LEGION_PORT="9")
    monkeypatch.setenv("RC_DASH_TOKEN", f"{_TOKEN}\nmore")
    with caplog.at_level(logging.INFO, logger="rc.keybind"):
        mod._post_respond(choice_index=0)
    assert _TOKEN not in _log_text(caplog)


def test_a_value_error_text_is_not_logged(monkeypatch, caplog):
    mod = _load(monkeypatch, RC_DASH_TOKEN=_TOKEN)
    _bind_post(monkeypatch, mod,
               exc=ValueError(f"Invalid header value b'{_TOKEN}'"))
    with caplog.at_level(logging.INFO, logger="rc.keybind"):
        mod._post_respond(choice_index=0)
    text = _log_text(caplog)
    assert "ValueError" in text
    assert _TOKEN not in text


def test_is_loopback_host():
    from tools import keybind_listener as mod
    for host in ("127.0.0.1", "127.0.0.9", "localhost", "LOCALHOST", "[::1]", "::1"):
        assert mod._is_loopback_host(host), host
    for host in ("rc-host", "100.64.0.1", "192.0.2.4", "", "localhost.example", "[::2]"):
        assert not mod._is_loopback_host(host), host


def test_401_log_is_actionable_and_never_carries_the_token(monkeypatch, caplog):
    mod = _load(monkeypatch, RC_DASH_TOKEN=_TOKEN)
    _bind_post(monkeypatch, mod, exc=_http_error(401, "Unauthorized"))
    with caplog.at_level(logging.INFO, logger="rc.keybind"):
        mod._post_respond(choice_index=0)
    text = _log_text(caplog)
    assert "RC_DASH_TOKEN" in text
    assert "rejected" in text, "a sent token must read as a wrong token"
    assert _TOKEN not in text


def test_401_without_a_token_says_to_set_one(monkeypatch, caplog):
    mod = _load(monkeypatch)
    _bind_post(monkeypatch, mod, exc=_http_error(401, "Unauthorized"))
    with caplog.at_level(logging.INFO, logger="rc.keybind"):
        mod._post_respond(choice_index=0)
    text = _log_text(caplog)
    assert "RC_DASH_TOKEN" in text
    assert "requires" in text and "rejected" not in text


def test_403_peer_refusal_is_named(monkeypatch, caplog):
    mod = _load(monkeypatch)
    _bind_post(monkeypatch, mod, exc=_http_error(403, "Forbidden"))
    with caplog.at_level(logging.INFO, logger="rc.keybind"):
        mod._post_respond(choice_index=0)
    assert "refused" in _log_text(caplog).lower()


def test_404_stays_an_info_line(monkeypatch, caplog):
    mod = _load(monkeypatch)
    _bind_post(monkeypatch, mod, exc=_http_error(404, "Not Found"))
    with caplog.at_level(logging.INFO, logger="rc.keybind"):
        mod._post_respond(choice_index=0)
    recs = [r for r in caplog.records if r.name == "rc.keybind"]
    assert recs and all(r.levelno == logging.INFO for r in recs)
    assert "no pending decision" in _log_text(caplog)


# --- S144-T-818: RC_LEGION_HOST -------------------------------------------------

@pytest.mark.parametrize("raw, host", [
    ("127.0.0.1", "127.0.0.1"),
    ("rc-host", "rc-host"),
    ("rc-host.example-tailnet.test", "rc-host.example-tailnet.test"),
    ("100.64.0.3", "100.64.0.3"),
    ("::1", "::1"),
    ("[::1]", "::1"),
    ("  localhost  ", "localhost"),
])
def test_valid_hosts_build_a_parseable_url(monkeypatch, raw, host):
    mod = _load(monkeypatch, RC_LEGION_HOST=raw)
    parts = urllib.parse.urlsplit(mod.RESPOND_URL)
    assert parts.scheme == "https"
    assert parts.hostname == host
    assert parts.port == 8888
    assert parts.path == "/api/decisions/respond_active"


@pytest.mark.parametrize("raw", [
    "", "   ", "127.0.0.1@evil.example", "evil.example/x?", "127.0.0.1#frag",
    "a b", "127.0.0.1:9000", "host\nname", "[::1", "::1]", "-leading",
    "user:pw@127.0.0.1", "x" * 300, "fe80::1%eth0", "[fe80::1%eth0]",
])
def test_junk_hosts_fall_back_to_loopback(monkeypatch, raw):
    mod = _load(monkeypatch, RC_LEGION_HOST=raw)
    parts = urllib.parse.urlsplit(mod.RESPOND_URL)
    assert parts.hostname == "127.0.0.1"
    assert parts.port == 8888
    assert parts.username is None
    assert parts.path == "/api/decisions/respond_active"
    assert parts.query == "" and parts.fragment == ""


# --- S144-T-819: reply handling -------------------------------------------------

def test_non_utf8_reply_still_logs_a_successful_post(monkeypatch, caplog):
    mod = _load(monkeypatch)
    _bind_post(monkeypatch, mod, body=b'\xff\xfe{"ok": true}')
    with caplog.at_level(logging.INFO, logger="rc.keybind"):
        mod._post_respond(choice_index=0)
    text = _log_text(caplog)
    assert "posted choice" in text
    assert "post failed" not in text


def test_reply_read_is_bounded(monkeypatch):
    mod = _load(monkeypatch)
    _, resp = _bind_post(monkeypatch, mod, body=b"x" * 100000)
    mod._post_respond(choice_index=0)
    assert resp.read_args, "the reply was never read"
    for args in resp.read_args:
        assert args and isinstance(args[0], int) and 0 < args[0] <= 65536, args


def test_an_http_error_response_is_closed(monkeypatch):
    closed = []

    class _Err(urllib.error.HTTPError):
        def close(self):
            closed.append(self.code)
            super().close()

    for code in (404, 401, 500):
        mod = _load(monkeypatch)
        _bind_post(monkeypatch, mod, exc=_Err("https://127.0.0.1:8888/x", code,
                                              "r", email.message.Message(), None))
        mod._post_respond(choice_index=0)
    assert closed == [404, 401, 500]


def test_reply_cannot_forge_a_log_line(monkeypatch, caplog):
    mod = _load(monkeypatch)
    _bind_post(monkeypatch, mod,
               body=b'{"ok":true}\n12:00:00 [INFO] forged\r\x1b[2J')
    with caplog.at_level(logging.INFO, logger="rc.keybind"):
        mod._post_respond(choice_index=0)
    for rec in caplog.records:
        msg = rec.getMessage()
        assert "\n" not in msg and "\r" not in msg and "\x1b" not in msg, msg


# --- S144-T-820: narrowed except --------------------------------------------------

@pytest.mark.parametrize("exc", [
    urllib.error.URLError("refused"),
    TimeoutError("timed out"),
    ConnectionResetError("reset"),
    http.client.RemoteDisconnected("gone"),
    http.client.IncompleteRead(b"x"),
    ssl.SSLError("bad record"),
    ValueError("bad url"),
])
def test_expected_failures_are_logged_not_raised(monkeypatch, caplog, exc):
    mod = _load(monkeypatch)
    _bind_post(monkeypatch, mod, exc=exc)
    with caplog.at_level(logging.INFO, logger="rc.keybind"):
        mod._post_respond(choice_index=0)
    assert any(r.levelno >= logging.WARNING for r in caplog.records
               if r.name == "rc.keybind")


def test_a_programming_error_surfaces(monkeypatch):
    mod = _load(monkeypatch)
    _bind_post(monkeypatch, mod, exc=RuntimeError("bug"))
    with pytest.raises(RuntimeError):
        mod._post_respond(choice_index=0)


# --- S144-T-821: hotkey names -------------------------------------------------------

def _fake_keyboard(bad=()):
    kb = types.ModuleType("keyboard")
    kb.hotkeys = []
    kb.waited = 0

    def add_hotkey(name, callback, *args, **kwargs):
        if name in bad:
            raise ValueError(f"Key {name!r} is not mapped to any known key.")
        kb.hotkeys.append((name, callback))

    def wait(*args, **kwargs):
        kb.waited += 1
        raise KeyboardInterrupt

    kb.add_hotkey = add_hotkey
    kb.wait = wait
    return kb


def test_main_registers_the_three_defaults(monkeypatch):
    mod = _load(monkeypatch)
    kb = _fake_keyboard()
    monkeypatch.setitem(sys.modules, "keyboard", kb)
    fired = []
    monkeypatch.setattr(mod, "_fire", lambda label, **kw: fired.append((label, kw)))
    assert mod.main() == 0
    assert [h[0] for h in kb.hotkeys] == ["left alt+1", "left alt+2", "left alt+3"]
    assert kb.waited == 1
    for _, cb in kb.hotkeys:
        cb()
    assert fired == [("A", {"choice_index": 0}), ("B", {"choice_index": 1}),
                     ("dismiss", {"dismiss": True})]


@pytest.mark.parametrize("var", ["RC_KEY_A", "RC_KEY_B", "RC_KEY_DISMISS"])
def test_an_unknown_key_name_exits_2_naming_the_variable(monkeypatch, caplog, var):
    mod = _load(monkeypatch, **{var: "notakey+9"})
    kb = _fake_keyboard(bad=("notakey+9",))
    monkeypatch.setitem(sys.modules, "keyboard", kb)
    with caplog.at_level(logging.INFO, logger="rc.keybind"):
        assert mod.main() == 2
    assert kb.waited == 0
    assert var in _log_text(caplog)


@pytest.mark.parametrize("var, attr, default", [
    ("RC_KEY_A", "KEY_A", "left alt+1"),
    ("RC_KEY_B", "KEY_B", "left alt+2"),
    ("RC_KEY_DISMISS", "KEY_DISMISS", "left alt+3"),
])
def test_a_blank_key_variable_keeps_the_default(monkeypatch, var, attr, default):
    mod = _load(monkeypatch, **{var: "   "})
    assert getattr(mod, attr) == default
    mod = _load(monkeypatch, **{var: " ctrl+alt+9 "})
    assert getattr(mod, attr) == "ctrl+alt+9"


def test_main_without_keyboard_exits_2(monkeypatch):
    mod = _load(monkeypatch)
    monkeypatch.setitem(sys.modules, "keyboard", None)
    assert mod.main() == 2


# --- S144-T-822 / 824: debounce and the POST thread -------------------------------

class _Clock:
    def __init__(self, t: float):
        self.t = t

    def __call__(self) -> float:
        return self.t


def _bind_fire(monkeypatch, mod, t0: float):
    clock = _Clock(t0)
    started: list[dict] = []

    class _Thread:
        def __init__(self, *args, **kwargs):
            self.kwargs = kwargs

        def start(self):
            started.append(self.kwargs)

    bind_module_view(monkeypatch, mod, "time", monotonic=clock)
    bind_module_view(monkeypatch, mod, "threading", Thread=_Thread)
    return clock, started


@pytest.mark.parametrize("repeat_delay", [0.25, 0.5, 0.75, 1.0])
def test_a_held_key_fires_once(monkeypatch, repeat_delay):
    """Windows auto-repeat: the press, then after the repeat delay (0.25 to
    about 1 s) a key-down every ~33 ms for as long as the key is held."""
    mod = _load(monkeypatch)
    clock, started = _bind_fire(monkeypatch, mod, 1000.0)
    mod._fire("A", choice_index=0)
    for i in range(60):
        clock.t = 1000.0 + repeat_delay + i * 0.033
        mod._fire("A", choice_index=0)
    assert len(started) == 1


def test_a_quick_second_press_is_not_sent(monkeypatch):
    """The endpoint answers the FIRST pending decision; a second press half
    a second later would answer one the operator has not seen yet."""
    mod = _load(monkeypatch)
    clock, started = _bind_fire(monkeypatch, mod, 1000.0)
    mod._fire("A", choice_index=0)
    clock.t = 1000.5
    mod._fire("A", choice_index=0)
    assert len(started) == 1


def test_a_second_press_after_a_quiet_gap_fires(monkeypatch):
    mod = _load(monkeypatch)
    clock, started = _bind_fire(monkeypatch, mod, 1000.0)
    mod._fire("A", choice_index=0)
    clock.t = 1001.2
    mod._fire("A", choice_index=0)
    assert len(started) == 2


def test_keys_debounce_independently(monkeypatch):
    mod = _load(monkeypatch)
    clock, started = _bind_fire(monkeypatch, mod, 1000.0)
    mod._fire("A", choice_index=0)
    clock.t = 1000.05
    mod._fire("B", choice_index=1)
    assert [s["kwargs"] for s in started] == [
        {"choice_index": 0, "dismiss": False}, {"choice_index": 1, "dismiss": False}]


def test_the_first_press_near_the_clock_origin_fires(monkeypatch):
    mod = _load(monkeypatch)
    _, started = _bind_fire(monkeypatch, mod, 0.1)
    mod._fire("dismiss", dismiss=True)
    assert len(started) == 1


def test_the_post_thread_is_a_named_daemon(monkeypatch):
    mod = _load(monkeypatch)
    _, started = _bind_fire(monkeypatch, mod, 1000.0)
    mod._fire("A", choice_index=0)
    assert started[0]["daemon"] is True
    assert str(started[0].get("name", "")).startswith("rc-keybind")
    assert started[0]["target"] is mod._post_respond


# --- S144-T-823: no logging side effect at import -----------------------------------

def test_import_does_not_configure_the_root_logger():
    code = ("import logging\n"
            "from tools import keybind_listener\n"
            "print(len(logging.getLogger().handlers))\n")
    out = subprocess.run(
        [sys.executable, "-c", code], cwd=str(REPO_ROOT), capture_output=True,
        text=True, timeout=60, check=False,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    assert out.returncode == 0, out.stderr[-2000:]
    assert out.stdout.strip() == "0"


def test_main_configures_logging(monkeypatch):
    mod = _load(monkeypatch)
    calls = []
    bind_module_view(monkeypatch, mod, "logging",
                     basicConfig=lambda **kw: calls.append(kw))
    monkeypatch.setitem(sys.modules, "keyboard", _fake_keyboard())
    assert mod.main() == 0
    assert len(calls) == 1
