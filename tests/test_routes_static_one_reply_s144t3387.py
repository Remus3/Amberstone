# arch: true-audit s144 cycle 875 tests for dashboard/routes_static | section=tests | frozen=no
"""dashboard/routes_static.py: one reply per request, and no legacy page when distributed.

S144-T-3387 (this module's sites): the index, web-asset, icon and agent-file
routes sent their reply inside their own try. A client that hung up was logged
as a route fault and then sent a second reply: a 500, or for the index a whole
second 200 carrying the legacy page.

Also: the legacy page carries a "Power spikes" button and none of the RM-2164
gate, yet a distributed build served it for ``?ui=legacy`` and whenever the new
page could not be built.

Every file is a throwaway under tmp_path.
"""
from __future__ import annotations

import logging

import pytest

from dashboard import routes_static as mod

_NEW = b"<html><body>new ui</body></html>"
_LEGACY = b"<html><body>legacy ui</body></html>"
_PNG = b"\x89PNG\r\n\x1a\nfake"
_HTML = "text/html; charset=utf-8"


class _Handler:
    def __init__(self, path, exc=None):
        self.path = path
        self.exc = exc
        self.sent = []

    def _send(self, code, body, ctype):
        self.sent.append((code, body, ctype))
        if self.exc is not None:
            raise self.exc


@pytest.fixture
def app_dir(tmp_path, monkeypatch):
    (tmp_path / "web" / "css").mkdir(parents=True)
    (tmp_path / "web" / "index.html").write_bytes(_NEW)
    (tmp_path / "web" / "css" / "a.css").write_bytes(b"a{}")
    for sub in ("champions", "aram_items"):
        folder = tmp_path / "data" / "icons" / sub
        folder.mkdir(parents=True)
        (folder / "Ahri.png").write_bytes(_PNG)
    (tmp_path / "tools").mkdir()
    (tmp_path / "tools" / "screen_agent.py").write_bytes(b"pass\n")
    monkeypatch.setattr(mod, "APP_DIR", tmp_path)
    monkeypatch.setattr(mod, "legacy_index_html", lambda: _LEGACY)
    monkeypatch.setattr(mod, "inject_asset_hash", lambda b: b)
    monkeypatch.setattr(mod, "is_distribution", lambda: False)
    return tmp_path


def _route(path):
    """The handler the real route table picks for `path`."""
    return next(handler for matcher, handler in mod.GET_ROUTES if matcher(path))


def _champion_icon(h):
    # Built here: the table's own handler bound the real APP_DIR at import.
    mod._make_icon_handler("champions")(h)


_CASES = [
    ("/", mod._serve_index, 200),
    ("/?ui=legacy", mod._serve_index, 200),
    ("/css/a.css", mod._serve_web_asset, 200),
    ("/css/none.css", mod._serve_web_asset, 404),
    ("/css/../x", mod._serve_web_asset, 400),
    ("/icons/champions/Ahri.png", _champion_icon, 200),
    ("/icons/champions/None.png", _champion_icon, 404),
    ("/icons/items/Ahri.png", mod._serve_icon_items_route, 200),
    ("/icons/items/None.png", mod._serve_icon_items_route, 404),
    ("/agent/screen_agent.py", mod._serve_agent_file, 200),
    ("/agent/evil.py", mod._serve_agent_file, 404),
    ("/agent/lcu_agent.py", mod._serve_agent_file, 404),
]


# -- one reply per request -----------------------------------------------------

@pytest.mark.parametrize("exc", [ConnectionAbortedError("gone"), RuntimeError("bug")])
@pytest.mark.parametrize(("path", "handler", "code"), _CASES)
def test_a_failed_send_is_not_answered_again_or_logged(app_dir, caplog, path, handler, code, exc):
    h = _Handler(path, exc)
    with caplog.at_level(logging.WARNING, logger="rc.web_dashboard"), \
         pytest.raises(type(exc)):
        handler(h)
    assert [s[0] for s in h.sent] == [code]
    assert not caplog.records


@pytest.mark.parametrize(("path", "handler", "code"), _CASES)
def test_the_reply_itself_is_unchanged(app_dir, path, handler, code):
    h = _Handler(path)
    handler(h)
    assert [s[0] for s in h.sent] == [code]


@pytest.mark.parametrize(("path", "handler", "patched", "body", "ctype"), [
    ("/css/a.css", mod._serve_web_asset, "web", b'{"error":"static_serve_failed"}',
     "application/json"),
    ("/icons/champions/Ahri.png", _champion_icon, "icon", b"icon_serve_failed", "text/plain"),
    ("/icons/items/Ahri.png", mod._serve_icon_items_route, "icon", b"icon_serve_failed",
     "text/plain"),
])
def test_a_read_fault_is_one_logged_fixed_500(app_dir, monkeypatch, caplog, path, handler,
                                             patched, body, ctype):
    def _boom(*_a, **_k):
        raise OSError("secret detail")

    if patched == "icon":
        monkeypatch.setattr(mod, "resolve_safe_icon", _boom)
    else:
        monkeypatch.setattr("pathlib.Path.read_bytes", _boom)
    h = _Handler(path)
    with caplog.at_level(logging.WARNING, logger="rc.web_dashboard"):
        handler(h)
    assert h.sent == [(500, body, ctype)]
    assert len(caplog.records) == 1


@pytest.mark.parametrize("path", ["/icons/spells/x.png", "/icons/items/x.png", "/agent/x"])
def test_the_route_table_still_reaches_a_handler(path):
    assert callable(_route(path))


# -- the legacy page and a distributed build ------------------------------------

def test_personal_tool_still_falls_back_to_the_legacy_page(app_dir, caplog):
    (app_dir / "web" / "index.html").unlink()
    h = _Handler("/")
    with caplog.at_level(logging.WARNING, logger="rc.web_dashboard"):
        mod._serve_index(h)
    assert h.sent == [(200, _LEGACY, _HTML)]
    assert len(caplog.records) == 1


def test_distributed_build_ignores_the_legacy_switch(app_dir, monkeypatch):
    monkeypatch.setattr(mod, "is_distribution", lambda: True)
    h = _Handler("/?ui=legacy")
    mod._serve_index(h)
    (code, body, _ctype), = h.sent
    assert code == 200
    assert b"new ui" in body
    assert b'data-distribution="1"' in body


def test_distributed_build_never_falls_back_to_the_legacy_page(app_dir, monkeypatch, caplog):
    monkeypatch.setattr(mod, "is_distribution", lambda: True)
    (app_dir / "web" / "index.html").unlink()
    h = _Handler("/")
    with caplog.at_level(logging.WARNING, logger="rc.web_dashboard"):
        mod._serve_index(h)
    (code, body, _ctype), = h.sent
    assert code == 500
    assert b"legacy" not in body
    assert str(app_dir).encode() not in body
    assert len(caplog.records) == 1


def test_every_allowlisted_agent_file_has_a_content_type():
    assert {name[name.rindex("."):] for name in mod._AGENT_ALLOWED} <= set(mod._AGENT_CTYPES)


# -- the web-asset edge ----------------------------------------------------------

def test_an_absolute_path_is_contained(app_dir):
    outside = app_dir / "outside.css"
    outside.write_bytes(b"secret")
    h = _Handler("/" + outside.as_posix())
    mod._serve_web_asset(h)
    assert h.sent == [(404, b'{"error":"not found"}', "application/json")]


def test_a_web_asset_query_is_not_part_of_the_file_name(app_dir):
    h = _Handler("/css/a.css?v=abc")
    mod._serve_web_asset(h)
    assert h.sent == [(200, b"a{}", "text/css; charset=utf-8")]
