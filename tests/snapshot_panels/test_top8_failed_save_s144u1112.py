"""S144-U-1112: a My Top 8 change that was not saved says so and is sent again.

POST /api/top8 takes the whole list. Two defects:

- A save that failed was silent. The page went on showing the change, and the
  next load showed the old list.
- Every change sent its own request at once, and each answer replaced the
  page's list. An answer to an older change put the older list back, so a
  change made on top of it was saved without the one before.

THE FIX (web/js/main.js): one save at a time, always of the newest list; an
answer to an older list replaces nothing. A failed save reads "not saved yet"
beside the card's title and is sent again after 15 s, or with the next change.
"""
import json

import pytest

from tests.snapshot_panels.test_lobby_keeps_its_place_s144u1107 import (
    _CARDS, _LOBBY, _PARTS, _READ, _same,
)
from tests.snapshot_panels.test_top8_add_keeps_the_saved_list_s144u1108 import (
    _Page,
)

_SAVED = _LOBBY["top8"][:3]
_A, _B, _C = (e["riot_id"] for e in _SAVED)
_TITLE = ".lobby-view-card-friends .lv-friends-title"
_NOT_SAVED = "My Top 8 not saved yet"


class _Saves(_Page):
    """The live Lobby with its saved list read, and every save held."""

    def __init__(self, mock_server, pw_browser):
        self.held: list = []
        super().__init__(mock_server, pw_browser)
        self.answer(body={"ok": True, "entries": _SAVED})
        self.until(lambda: self.names() == [_A, _B, _C])

    def _route(self, route):
        if route.request.method == "POST":
            self.saved.append([
                e["riot_id"]
                for e in json.loads(route.request.post_data)["entries"]])
            self.held.append(route)
        else:
            self.asked.append(route)

    def land(self, status=200, body=None):
        """Answer the oldest held save; a good answer echoes what it was sent."""
        route = self.held.pop(0)
        if status is None:
            route.abort()
            return
        route.fulfill(
            status=status, content_type="application/json",
            body=json.dumps(body or {
                "ok": True, **json.loads(route.request.post_data)}))

    def names(self):
        return self.page.eval_on_selector_all(
            "#lv-top8-list .lv-top8-name", "(ns) => ns.map((n) => n.title)")

    def title(self):
        return " ".join(self.page.inner_text(_TITLE).split()).lower()

    def down(self, idx):
        self.page.click(
            f'#lv-top8-list [data-action="down"][data-idx="{idx}"]')

    def settle(self):
        self.page.clock.run_for(100)
        self.page.wait_for_timeout(100)


@pytest.mark.parametrize(("status", "body"), [
    (500, {"error": "x"}), (200, {"ok": True}), (None, None),
], ids=["500", "no-list", "no-answer"])
def test_a_failed_save_says_so_and_is_sent_again(
        mock_server, pw_browser, status, body):
    with _Saves(mock_server, pw_browser) as view:
        assert view.title() == "my top 8"
        view.down(0)
        view.until(lambda: view.held)
        assert view.title() == "my top 8"      # still being saved
        view.land(status, body)
        view.until(lambda: view.title() == _NOT_SAVED.lower())
        assert view.names() == [_B, _A, _C]
        # Not on every 2 s refresh, but by itself after 15 s.
        view.page.clock.run_for(12_000)
        view.page.wait_for_timeout(50)
        assert view.held == []
        view.page.clock.run_for(4_000)
        view.until(lambda: view.held)
        assert view.title() == _NOT_SAVED.lower()
        view.land()
        view.until(lambda: view.title() == "my top 8")
        assert view.saved == [[_B, _A, _C]] * 2
        # Saved is saved: nothing is sent again.
        view.page.clock.run_for(40_000)
        view.page.wait_for_timeout(50)
        assert view.held == []


def test_the_next_change_sends_a_failed_one_at_once(mock_server, pw_browser):
    with _Saves(mock_server, pw_browser) as view:
        view.down(0)
        view.until(lambda: view.held)
        view.land(500, {"error": "x"})
        view.until(lambda: view.title() == _NOT_SAVED.lower())
        view.down(1)
        view.until(lambda: view.held)
        assert view.saved[-1] == [_B, _C, _A]
        view.land()
        view.until(lambda: view.title() == "my top 8")
        # The retry of the failed save is off.
        view.page.clock.run_for(40_000)
        view.page.wait_for_timeout(50)
        assert len(view.saved) == 2


def test_a_late_answer_never_undoes_a_newer_change(mock_server, pw_browser):
    with _Saves(mock_server, pw_browser) as view:
        view.down(0)
        view.until(lambda: view.held)
        view.down(1)
        view.settle()
        assert view.names() == [_B, _C, _A]
        # One at a time, so the older list cannot be written last.
        assert view.saved == [[_B, _A, _C]]
        view.land()
        view.until(lambda: len(view.saved) == 2)
        view.settle()
        assert view.names() == [_B, _C, _A]
        view.down(0)
        view.land()
        view.until(lambda: len(view.saved) == 3)
        view.land()
        view.settle()
        assert view.saved == [[_B, _A, _C], [_B, _C, _A], [_C, _B, _A]]
        assert view.names() == [_C, _B, _A]
        assert view.title() == "my top 8"


@pytest.mark.parametrize("size", [
    (1920, 920), (1440, 900), (923, 1280), (640, 900), (360, 800), (320, 800),
], ids=lambda s: f"{s[0]}x{s[1]}")
def test_the_words_move_nothing_and_are_spoken(mock_server, pw_browser, size):
    with _Saves(mock_server, pw_browser) as view:
        view.page.set_viewport_size({"width": size[0], "height": size[1]})
        view.down(0)
        view.until(lambda: view.held)
        before = view.page.evaluate(_READ, [_CARDS, _PARTS])
        view.land(500, {"error": "x"})
        view.until(lambda: view.title() == _NOT_SAVED.lower())
        # At 320 px the words do not fit beside the title and take a line.
        if size[0] > 320:
            _same(view.page.evaluate(_READ, [_CARDS, _PARTS]), before)
        got = view.page.eval_on_selector(_TITLE, """(t) => {
          const w = t.querySelector("#lv-top8-save-state");
          const r = w.getBoundingClientRect(), b = t.getBoundingClientRect();
          return {
            inside: r.left >= b.left && r.right <= b.right
              && r.top >= b.top && r.bottom <= b.bottom,
            px: parseFloat(getComputedStyle(w).fontSize),
            role: t.getAttribute("role"),
          };
        }""")
        assert got == {"inside": True, "px": 16, "role": "status"}
