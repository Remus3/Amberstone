"""
tests/snapshot_panels/test_shortcuts_list_stays_and_closes_s144u1042.py
The shortcuts list (? or H) stays long enough to read and closes when asked
(s144 lane uiux, S144-U-1042).

Before: the list faded 3.5 s after the press, short for five rows, and nothing
closed it sooner. A second ? only restarted the 3.5 s, Escape left it up
and could turn Zen off behind it, and a view change left it up with the old view's rows.
"""
import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_LIST = """() => {
  const t = document.getElementById('keybinds-toast');
  return !!t && t.classList.contains('show') && !!t.querySelector('kbd');
}"""
_ZEN = "() => document.body.dataset.zen || ''"
_RUNNING = "Analyze Now is running"


class _Page:
    def __init__(self, page):
        self.page = page
        self.held = []

    def hold(self, route):
        self.held.append(route)

    def press(self, key):
        self.page.keyboard.press(key)

    def list_shown(self):
        return self.page.evaluate(_LIST)

    def words(self):
        return self.page.locator("#keybinds-toast").text_content()

    def go(self, view):
        self.page.evaluate("(v) => { location.hash = '#' + v; }", view)
        self.page.wait_for_function(
            "(v) => document.body.dataset.view === v", arg=view, timeout=10_000)


@pytest.fixture
def open_page(pw_browser, mock_server):
    ctxs, pages, errors = [], [], []

    def _open(view="home", query="ui_mock=1"):
        ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
        ctxs.append(ctx)
        page = ctx.new_page()
        got = _Page(page)
        pages.append(got)
        page.clock.install()
        page.add_init_script(_WS_STUB)
        page.on("pageerror", lambda err: errors.append(str(err)))
        page.route("**/api/analyze", got.hold)
        page.goto(f"{mock_server.url}/?{query}#{view}",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "(v) => document.body.dataset.view === v", arg=view, timeout=10_000)
        return got

    yield _open
    for got in pages:
        for route in got.held:
            route.abort()
    for ctx in ctxs:
        ctx.close()
    assert not errors, errors[:3]


def test_the_list_is_still_there_after_14_seconds_and_then_goes(open_page):
    p = open_page()
    p.press("?")
    p.page.clock.run_for(14_000)
    assert p.list_shown()
    p.page.clock.run_for(2_000)
    assert not p.list_shown()
    assert p.words() == ""


@pytest.mark.parametrize("second", ["?", "h"])
def test_a_second_press_closes_it_and_a_third_opens_it(second, open_page):
    p = open_page()
    p.press("?")
    assert p.list_shown()
    p.press(second)
    assert not p.list_shown()
    p.page.clock.run_for(300)
    assert p.words() == ""
    p.press("?")
    assert p.list_shown()


def test_a_press_while_it_fades_opens_it_again(open_page):
    p = open_page()
    p.press("?")
    p.press("?")
    p.press("?")
    p.page.clock.run_for(1_000)
    assert p.list_shown()


def test_a_held_key_opens_it_once_and_never_flickers(open_page):
    p = open_page()
    for _ in range(4):
        p.page.keyboard.down("h")
        assert p.list_shown()
    p.page.keyboard.up("h")
    assert p.list_shown()


def test_escape_closes_the_list_and_only_the_list(open_page):
    p = open_page()
    p.press("z")
    assert p.page.evaluate(_ZEN) == "1"
    p.press("?")
    p.press("Escape")
    assert not p.list_shown()
    assert p.page.evaluate(_ZEN) == "1"
    p.press("Escape")
    assert p.page.evaluate(_ZEN) == "", "the list still took a press once closed"


def test_the_view_menu_opened_over_the_list_takes_the_first_escape(open_page):
    p = open_page()
    p.press("?")
    p.page.locator("#view-trigger").click()
    p.press("Escape")
    assert p.page.locator("#view-menu").get_attribute("aria-hidden") == "true"
    assert p.list_shown()
    p.press("Escape")
    assert not p.list_shown()


def test_a_view_change_closes_the_list(open_page):
    p = open_page("home")
    p.press("?")
    assert p.list_shown()
    p.go("history")
    assert not p.list_shown()
    p.page.clock.run_for(300)
    assert p.words() == ""


def test_a_view_change_and_escape_leave_the_analyze_now_words_up(open_page):
    p = open_page("home")
    with p.page.expect_request("**/api/analyze", timeout=5_000):
        p.press("a")
    assert p.words() == _RUNNING
    p.go("history")
    p.press("Escape")
    p.page.clock.run_for(1_000)
    assert p.words() == _RUNNING
    assert "show" in p.page.locator("#keybinds-toast").get_attribute("class")


def test_a_press_over_the_analyze_now_words_opens_the_list(open_page):
    p = open_page("home")
    with p.page.expect_request("**/api/analyze", timeout=5_000):
        p.press("a")
    p.press("?")
    assert p.list_shown()


def test_closing_the_list_over_a_live_run_says_it_is_still_running(open_page):
    p = open_page("home")
    with p.page.expect_request("**/api/analyze", timeout=5_000):
        p.press("a")
    p.press("?")
    p.press("?")
    p.page.clock.run_for(1_000)
    assert p.words() == _RUNNING


def test_the_overlay_list_closes_too(open_page):
    p = open_page("active-match", "overlay=1&ui_mock=1&mode=sr")
    p.press("?")
    assert p.list_shown()
    p.press("Escape")
    assert not p.list_shown()
    p.press("?")
    p.press("?")
    assert not p.list_shown()


def test_the_list_says_how_to_close_it(open_page):
    p = open_page()
    p.press("?")
    last = p.page.locator("#keybinds-toast div").last.text_content()
    assert " ".join(last.split()) == "? or H show or hide this"
