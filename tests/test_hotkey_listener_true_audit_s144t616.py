"""Lane 8 (true-audit) s144 cycle 616 - tools/hotkey_listener.py.

The rc-shell service host runs this file as the live Ctrl+Shift+1 / 2 coach
decision hotkeys. Findings, each pinned below RED-first:

S144-T-2538  post_choice sent no X-RC-Token. Every POST under /api/decisions/
             is a control endpoint (dashboard/_handler.py _CONTROL_PREFIXES,
             RM-240) and once the launcher's dash_token_gate exports
             RC_DASH_TOKEN to every service the dashboard answers 401, so
             Ctrl+Shift+1 / 2 would silently stop answering decisions. The
             token now goes out from RC_DASH_TOKEN (stripped, printable ASCII
             only; LEGION_BASE is loopback), a bad token is withheld with a
             warning that never quotes it, and a 401 names the cause.
S144-T-2539  the decision id went into the URL path raw: a '#' is cut off as
             a fragment, a '?' starts a query the route splits away, and a
             space makes http.client refuse the request - so the POST answered
             the wrong id or none. The id is now percent-encoded (the route
             unquotes it, S144-T-2208), and a non-str or empty id is never
             posted.
S144-T-2540  one malformed pending entry (not a dict, no id, a created_at of
             mixed type) made DecisionCache.topmost raise, so EVERY coach
             hotkey press crashed in the dispatcher for as long as that list
             was served; handle_hotkey raised on a non-list options value and
             posted a non-str option as its repr. refresh keeps only dicts
             with a non-empty str id, topmost never raises, and only a
             non-empty str option is posted.
S144-T-2541  post_choice never closed an HTTPError (its response socket stayed
             open until GC) and logged a ValueError's text, which can quote a
             header value - the token. The error is closed and a ValueError
             is logged by type only.
"""
from __future__ import annotations

import ast
import io
import logging
import math
import sys
import urllib.error
import urllib.parse
from pathlib import Path

import pytest

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

import tools.hotkey_listener as hk  # noqa: E402
from tests._module_view import bind_urlopen  # noqa: E402
from tests._repo_walk import iter_repo_files  # noqa: E402

_TOKEN = "tok-abc123"
_PREFIX = "/api/decisions/"


class _Resp:
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self):
        return b'{"ok": true}'


class _ClosingBody(io.BytesIO):
    closed_by_test = False

    def close(self):
        type(self).closed_by_test = True
        super().close()


def _capture(monkeypatch, outcome=None):
    seen = []

    def fake(req, *a, **k):
        seen.append(req)
        if isinstance(outcome, BaseException):
            raise outcome
        return _Resp()

    bind_urlopen(monkeypatch, hk, fake)
    return seen


def _sent_id(req) -> str:
    raw = req.selector[req.selector.index(_PREFIX) + len(_PREFIX):]
    return urllib.parse.unquote(raw.split("?", 1)[0], errors="strict")


# -- S144-T-2538: the control token ------------------------------------------

def test_token_is_sent_when_rc_dash_token_is_set(monkeypatch):
    monkeypatch.setenv("RC_DASH_TOKEN", f"  {_TOKEN}  ")
    seen = _capture(monkeypatch)
    assert hk.post_choice("objective_contest:Dragon:300", "contest") is True
    assert seen[0].get_header("X-rc-token") == _TOKEN


@pytest.mark.parametrize("value", [None, "", "   "])
def test_no_token_header_without_a_configured_token(monkeypatch, value):
    if value is None:
        monkeypatch.delenv("RC_DASH_TOKEN", raising=False)
    else:
        monkeypatch.setenv("RC_DASH_TOKEN", value)
    seen = _capture(monkeypatch)
    assert hk.post_choice("d1", "contest") is True
    assert seen[0].get_header("X-rc-token") is None
    assert seen[0].get_header("Content-type") == "application/json"


@pytest.mark.parametrize("bad", ["tok\x01en", "tok\N{LATIN SMALL LETTER E WITH ACUTE}n", "tok\x7fen"])
def test_a_token_with_a_control_or_non_ascii_char_is_withheld(
        monkeypatch, caplog, bad):
    monkeypatch.setenv("RC_DASH_TOKEN", bad)
    seen = _capture(monkeypatch)
    with caplog.at_level(logging.DEBUG, logger="rc.hotkey"):
        hk.post_choice("d1", "contest")
    assert seen[0].get_header("X-rc-token") is None
    assert "RC_DASH_TOKEN" in caplog.text
    assert bad not in caplog.text
    assert repr(bad)[1:-1] not in caplog.text


def _http_error(code: int) -> urllib.error.HTTPError:
    _ClosingBody.closed_by_test = False
    return urllib.error.HTTPError(
        "https://127.0.0.1:8888/api/decisions/d1", code, "x", {},
        _ClosingBody(b"{}"))


def test_a_401_with_a_token_says_the_token_was_rejected(monkeypatch, caplog):
    monkeypatch.setenv("RC_DASH_TOKEN", _TOKEN)
    _capture(monkeypatch, _http_error(401))
    with caplog.at_level(logging.DEBUG, logger="rc.hotkey"):
        assert hk.post_choice("d1", "contest") is False
    assert "rejected" in caplog.text
    assert "RC_DASH_TOKEN" in caplog.text
    assert _TOKEN not in caplog.text


def test_a_401_without_a_token_says_to_set_one(monkeypatch, caplog):
    monkeypatch.delenv("RC_DASH_TOKEN", raising=False)
    _capture(monkeypatch, _http_error(401))
    with caplog.at_level(logging.DEBUG, logger="rc.hotkey"):
        assert hk.post_choice("d1", "contest") is False
    assert "set RC_DASH_TOKEN" in caplog.text


# -- S144-T-2541: HTTPError closed, ValueError text never logged --------------

def test_an_http_error_is_closed(monkeypatch):
    monkeypatch.delenv("RC_DASH_TOKEN", raising=False)
    _capture(monkeypatch, _http_error(404))
    assert hk.post_choice("d1", "contest") is False
    assert _ClosingBody.closed_by_test is True


def test_a_value_error_is_logged_by_type_only(monkeypatch, caplog):
    monkeypatch.setenv("RC_DASH_TOKEN", _TOKEN)
    _capture(monkeypatch, ValueError(f"Invalid header value {_TOKEN!r}"))
    with caplog.at_level(logging.DEBUG, logger="rc.hotkey"):
        assert hk.post_choice("d1", "contest") is False
    assert "ValueError" in caplog.text
    assert _TOKEN not in caplog.text


def test_an_os_error_still_reads_as_a_failed_post(monkeypatch, caplog):
    monkeypatch.delenv("RC_DASH_TOKEN", raising=False)
    _capture(monkeypatch, ConnectionRefusedError("refused"))
    with caplog.at_level(logging.DEBUG, logger="rc.hotkey"):
        assert hk.post_choice("d1", "contest") is False
    assert "refused" in caplog.text


# -- S144-T-2539: the id is percent-encoded in the path ----------------------

@pytest.mark.parametrize("decision_id", [
    "objective_contest:Dragon:300",
    "low_hp_back:3",
])
def test_a_minted_id_round_trips_through_the_route_unquote(
        monkeypatch, decision_id):
    monkeypatch.delenv("RC_DASH_TOKEN", raising=False)
    seen = _capture(monkeypatch)
    hk.post_choice(decision_id, "contest")
    assert _sent_id(seen[0]) == decision_id


@pytest.mark.parametrize("decision_id", [
    "a#b", "a?b=1", "a b", "a/../b", "x%41y",
])
def test_an_id_with_url_syntax_reaches_the_route_intact(
        monkeypatch, decision_id):
    monkeypatch.delenv("RC_DASH_TOKEN", raising=False)
    seen = _capture(monkeypatch)
    hk.post_choice(decision_id, "contest")
    req = seen[0]
    assert _sent_id(req) == decision_id
    assert not any(ord(c) <= 0x20 or ord(c) == 0x7F for c in req.selector)
    assert "#" not in req.full_url


# -- S144-T-2540: junk pending entries never break the hotkeys ---------------

def _cache_with(items) -> hk.DecisionCache:
    cache = hk.DecisionCache()
    cache._pending = list(items)
    return cache


def test_topmost_skips_non_dict_and_id_less_entries():
    good = {"id": "d1", "created_at_unix": 5, "options": ["a", "b"]}
    cache = _cache_with([None, 7, "x", {"created_at_unix": 99},
                         {"id": 3, "created_at_unix": 98},
                         {"id": "", "created_at_unix": 97}, good])
    assert cache.topmost() is good


def test_topmost_never_raises_on_mixed_created_at_types():
    a = {"id": "a", "created_at_unix": None}
    b = {"id": "b", "created_at_unix": "late"}
    c = {"id": "c", "created_at_unix": 0.5}
    d = {"id": "d", "created_at_unix": math.nan}
    e = {"id": "e", "created_at_unix": math.inf}
    f = {"id": "f", "created_at_unix": True}
    g = {"id": "g", "created_at_unix": 10 ** 400}
    cache = _cache_with([a, b, c, d, e, f, g])
    assert cache.topmost() is c


def test_topmost_still_prefers_the_newest_then_the_larger_id():
    old = {"id": "z", "created_at_unix": 1}
    new_a = {"id": "a", "created_at_unix": 2}
    new_b = {"id": "b", "created_at_unix": 2}
    assert _cache_with([old, new_a, new_b]).topmost() is new_b
    assert _cache_with([]).topmost() is None


def test_refresh_keeps_only_usable_entries(monkeypatch):
    body = (b'{"pending": [null, 1, "s", {"created_at_unix": 9},'
            b' {"id": 5}, {"id": "ok", "created_at_unix": 1}]}')

    class _R(_Resp):
        def read(self):
            return body

    bind_urlopen(monkeypatch, hk, lambda *a, **k: _R())
    cache = hk.DecisionCache()
    cache.refresh()
    assert cache._pending == [{"id": "ok", "created_at_unix": 1}]
    assert cache._last_fetch_ok > 0


def _posts(monkeypatch):
    calls = []
    monkeypatch.setattr(hk, "post_choice",
                        lambda did, choice: calls.append((did, choice)))
    return calls


@pytest.mark.parametrize("options", [5, 2.5, {"a": 1}, "ab", None])
def test_handle_hotkey_never_raises_on_a_non_list_options(monkeypatch, options):
    calls = _posts(monkeypatch)
    cache = _cache_with([{"id": "d1", "created_at_unix": 1, "options": options}])
    hk.handle_hotkey(cache, 1)
    assert calls == []


@pytest.mark.parametrize("option", ["", "   ", None, 3, {"x": 1}, ["a"]])
def test_handle_hotkey_posts_only_a_non_empty_str_option(monkeypatch, option):
    calls = _posts(monkeypatch)
    cache = _cache_with([{"id": "d1", "created_at_unix": 1,
                          "options": [option, "give"]}])
    hk.handle_hotkey(cache, 1)
    assert calls == []
    hk.handle_hotkey(cache, 2)
    assert calls == [("d1", "give")]


def test_handle_hotkey_posts_the_chosen_option(monkeypatch):
    calls = _posts(monkeypatch)
    cache = _cache_with([{"id": "objective_contest:Dragon:300",
                          "created_at_unix": 1, "options": ["contest", "give"]}])
    hk.handle_hotkey(cache, 1)
    hk.handle_hotkey(cache, 2)
    hk.handle_hotkey(cache, 3)
    assert calls == [("objective_contest:Dragon:300", "contest"),
                     ("objective_contest:Dragon:300", "give")]


def test_the_repo_root_constant_is_bound_once():
    src = Path(hk.__file__).read_text(encoding="utf-8")
    assert src.count("\n_REPO_ROOT = ") == 1


# -- RM-2210: off Windows the listener refuses before it starts anything -------

def test_main_refuses_without_win32_before_any_thread_or_hook(monkeypatch, caplog):
    started = []
    monkeypatch.setattr(hk, "_HAS_WIN32", False)
    monkeypatch.setattr(hk, "_refresh_loop", lambda *_a: started.append("refresh"))
    monkeypatch.setattr(hk, "_dispatch_loop", lambda *_a: started.append("dispatch"))
    monkeypatch.setattr(hk, "_install_hook", lambda: started.append("hook"))
    monkeypatch.setattr(hk, "message_loop", lambda: started.append("pump"))
    # The red run reaches the hook teardown: keep it off the real user32.
    monkeypatch.setattr(hk, "_user32", None)
    with caplog.at_level(logging.DEBUG, logger="rc.hotkey"):
        code = hk._entrypoint()
    assert started == []
    assert code == 2
    assert [r.getMessage() for r in caplog.records] == [
        "hotkey_listener needs Windows: no Win32 keyboard hook on this platform"]


# -- RM-2214: the listener imports on every host, so no test hides it by platform

_PLATFORM_READS = {"sys.platform", "os.name", "platform.system"}


def _platform_gated_listener_lines(src: str) -> list[int]:
    """Lines where a platform test decides whether a hotkey_listener check runs.

    Reads a decorator, an ``if`` and a conditional expression, each also through
    a name bound to a platform test. Not read: a gate inside a helper function,
    on a ctypes feature (``hasattr(ctypes, ...)``, ``hk._HAS_WIN32``), or on a name
    from ``from sys import platform``.
    """
    tree = ast.parse(src)
    aliases = {a.asname or a.name for n in ast.walk(tree)
               if isinstance(n, (ast.Import, ast.ImportFrom)) for a in n.names
               if a.name.endswith("hotkey_listener")}
    flags: set[str] = set()

    def on_platform(node: ast.AST) -> bool:
        return any((isinstance(n, ast.Attribute) and ast.unparse(n) in _PLATFORM_READS)
                   or (isinstance(n, ast.Name) and n.id in flags) for n in ast.walk(node))

    def on_listener(nodes: list) -> bool:
        return any("hotkey_listener" in ast.unparse(top)
                   or any(isinstance(n, ast.Name) and n.id in aliases for n in ast.walk(top))
                   for top in nodes)

    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and on_platform(node.value):
            flags |= {t.id for t in node.targets if isinstance(t, ast.Name)}
    hits = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
            gated = any(on_platform(d) for d in node.decorator_list) and on_listener(node.body)
        elif isinstance(node, ast.If):
            skips = aliases and "pytest.skip(" in ast.unparse(node)
            gated = on_platform(node.test) and (skips or on_listener(node.body + node.orelse))
        elif isinstance(node, ast.IfExp):
            gated = on_platform(node.test) and on_listener([node.body, node.orelse])
        else:
            continue
        if gated:
            hits.append(node.lineno)
    return sorted(hits)


@pytest.mark.parametrize(("src", "lines"), [
    ("@pytest.mark.skipif(os.name != 'nt', reason='x')\n"
     "def test_a():\n    run('import tools.hotkey_listener as hk')\n", [2]),
    ("if sys.platform == 'win32':\n    from tools import hotkey_listener as hk\n", [1]),
    ("import tools.hotkey_listener as hk\nWIN = pytest.mark.skipif(os.name != 'nt')\n"
     "@WIN\ndef test_a():\n    hk.post_choice('d', 'c')\n", [4]),
    ("import tools.hotkey_listener as hk\nif sys.platform != 'win32':\n"
     "    pytest.skip('x', allow_module_level=True)\n", [2]),
    ("win = os.name == 'nt'\ncode = 'import tools.hotkey_listener' if win else ''\n", [2]),
    ("import tools.hotkey_listener as hk\n@pytest.mark.skipif(os.name != 'nt')\n"
     "def test_a():\n    job_object()\ndef test_b():\n    hk.post_choice('d', 'c')\n", []),
    ("@pytest.mark.skipif(shutil.which('node') is None)\n"
     "def test_a():\n    run('hotkey_listener')\n", []),
])
def test_the_gate_reader_sees_each_shape(src, lines):
    assert _platform_gated_listener_lines(src) == lines


def test_no_listener_check_is_limited_to_windows():
    # A check that really needs the keyboard hook would be added here by name.
    read, gated = 0, []
    for path in iter_repo_files(_PROJECT_ROOT / "tests"):
        src = path.read_text(encoding="utf-8")
        if "hotkey_listener" in src:
            read += 1
            gated += [f"{path.name}:{n}" for n in _platform_gated_listener_lines(src)]
    assert read > 5, "the walk must reach the listener's own tests"
    assert gated == []
