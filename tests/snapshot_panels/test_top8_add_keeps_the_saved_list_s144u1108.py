"""S144-U-1108: adding a friend never overwrites a Top 8 that was not read.

POST /api/top8 replaces the whole list. The page read a list it had not got yet
as an empty one, so a friend added while /api/top8 was still being asked, or
after that read had failed, was saved as the only entry: the saved friends were
gone. A failed read also pushed this browser's old backup copy over the saved
list, and it was never asked again.

THE FIX (web/js/main.js): only an answer with a list in it is a list. An add
waits for that answer; a read that failed says so, saves nothing and is asked
again.
"""
import json

import pytest

from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_lobby_keeps_its_place_s144u1107 import (
    _LOBBY, _READ, _CARDS, _PARTS, _TOP8, _solo,
)

_SAVED = _LOBBY["top8"][:2]
_NAMES = [e["riot_id"] for e in _SAVED]
_NEW = "NewFriend#EUW"
_UNAVAILABLE = "My Top 8 unavailable right now."


class _Page:
    """The live Lobby over a Top 8 route the test answers itself."""

    def __init__(self, mock_server, pw_browser, backup=None):
        mock_server._store["data"] = {"lcu": {
            "phase": "Lobby", "lobby": _solo(), "config": {}}}
        self.asked: list = []      # reads the test has not answered yet
        self.saved: list = []      # the riot ids of every save
        self.alerts: list[str] = []
        self.errors: list[str] = []
        self.ctx = pw_browser.new_context(
            viewport={"width": 1920, "height": 920})
        self.page = self.ctx.new_page()
        self.page.clock.install()
        self.page.on("pageerror", lambda err: self.errors.append(str(err)))
        self.page.on("dialog", self._dialog)
        self.page.add_init_script(_WS_STUB)
        if backup is not None:
            self.page.add_init_script(
                f"localStorage.setItem('rc-top8-list', {json.dumps(json.dumps(backup))});")
        self.page.route("**/api/top8", self._route)
        self.page.goto(mock_server.url + "/#lobby",
                       wait_until="domcontentloaded", timeout=15_000)
        self.page.wait_for_selector("#lv-members-list .is-self", timeout=10_000)
        self.until(lambda: self.asked)

    def _dialog(self, dialog):
        self.alerts.append(dialog.message)
        dialog.accept()

    def _route(self, route):
        if route.request.method == "POST":
            body = json.loads(route.request.post_data)
            self.saved.append([e["riot_id"] for e in body["entries"]])
            route.fulfill(status=200, content_type="application/json",
                          body=json.dumps({"ok": True, **body}))
        else:
            self.asked.append(route)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.ctx.close()
        if exc[0] is None:
            assert self.errors == []

    def until(self, done):
        for _ in range(100):
            if done():
                return
            self.page.clock.run_for(20)
            self.page.wait_for_timeout(20)
        raise AssertionError("it never happened")

    def answer(self, status=200, body=None):
        self.asked.pop(0).fulfill(
            status=status, content_type="application/json",
            body=json.dumps(body or {"ok": True, "entries": _SAVED}))

    def add(self, name=_NEW, times=1):
        self.page.fill("#lv-top8-search-input", name)
        for _ in range(times):
            self.page.click("#lv-top8-search-add")

    def says(self):
        return self.page.evaluate(_READ, [_CARDS, _PARTS])["shown"][_TOP8]

    def typed(self):
        return self.page.input_value("#lv-top8-search-input")


def test_an_add_waits_for_the_saved_list(mock_server, pw_browser):
    with _Page(mock_server, pw_browser) as view:
        view.add(times=2)
        assert view.says() == ["loading..."]
        assert (view.saved, view.typed()) == ([], _NEW)
        view.answer()
        view.until(lambda: view.saved)
        assert view.saved == [[*_NAMES, _NEW]]
        assert view.typed() == ""
        assert "NewFriend" in view.says()
        assert view.alerts == []


@pytest.mark.parametrize(("status", "body"), [
    (503, {"error": "x"}), (200, {"ok": True})], ids=["503", "no-list"])
def test_a_failed_read_saves_nothing_and_is_asked_again(
        mock_server, pw_browser, status, body):
    with _Page(mock_server, pw_browser, backup=[{"riot_id": "OldCopy#EUW"}]) as view:
        view.answer(status, body)
        view.until(lambda: view.says() == [_UNAVAILABLE])
        assert view.saved == []
        # An add asks again at once; it fails too, says so and keeps the name.
        view.add()
        view.until(lambda: view.asked)
        view.answer(status, body)
        view.until(lambda: view.alerts)
        assert view.alerts == ["Your Top 8 could not be read, so "
                               f"{_NEW} was not added. Try again."]
        assert (view.saved, view.typed()) == ([], _NEW)
        # The page asks again by itself, but not on every 2 s refresh.
        view.page.clock.run_for(10_000)
        view.page.wait_for_timeout(50)
        assert view.asked == []
        view.page.clock.run_for(8_000)
        view.until(lambda: view.asked)
        view.answer()
        view.until(lambda: view.says() != [_UNAVAILABLE])
        assert "Brawler" in view.says()
        view.add()
        view.until(lambda: view.saved)
        assert view.saved == [[*_NAMES, _NEW]]


def test_an_empty_saved_list_still_takes_the_old_backup(mock_server, pw_browser):
    with _Page(mock_server, pw_browser, backup=[{"riot_id": "OldCopy#EUW"}]) as view:
        view.answer(body={"ok": True, "entries": []})
        view.until(lambda: view.saved)
        assert view.saved == [["OldCopy#EUW"]]
        assert "OldCopy" in view.says()
