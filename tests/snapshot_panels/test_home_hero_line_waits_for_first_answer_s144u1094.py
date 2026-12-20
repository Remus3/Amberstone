"""S144-U-1094: the Home hero line claims nothing before the first answer.

web/index.html authored the line as "no games yet today", so every load said
that until /api/home/summary answered, on a day with four games too. The
last-20 strip was authored hidden, so when it was drawn the hero line and
Find Match moved.

THE FIX: the line is authored "loading...", the strip is authored with its
room reserved (the state a mode tab with no strip already has), and the line
has a fixed line height, because the middle dot in the answer made it 2 px
taller (web/css/panels/home.css).

Determinism: the S144-U-1093 init script holds the first answer until the test
lets it go, so the waiting state is chosen, never raced.
"""
import json

import pytest

from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_home_tab_waits_for_its_summary_s144u1093 import (
    _API,
    _HOLD_ONE,
    _summary,
)

# Boxes are measured from the hero's own top: the snapshot card above it is a
# fetch of its own and can change size.
_READ = """() => {
  const top = document.querySelector("#home-hero").getBoundingClientRect().top;
  const box = (sel) => {
    const el = document.querySelector(sel);
    if (!el.getClientRects().length) return "not drawn";
    const r = el.getBoundingClientRect();
    return [r.x, r.y - top, r.width, r.height];
  };
  const boxes = {};
  for (const sel of ["#home-hero", "#home-hero-sub", "#home-hero-rank-wl",
                     "#home-hero-cta", ".home-hero-chips", "#home-mode-tabs"]) {
    boxes[sel] = box(sel);
  }
  return {
    sub: document.getElementById("home-hero-sub").textContent,
    strip: getComputedStyle(
      document.getElementById("home-hero-rank-wl")).visibility,
    boxes,
  };
}"""


def _idle():
    """A day with no game and no streak, with a last-20 strip."""
    out = _summary("ALL")
    return {**out, "today": {"games": 0, "avg_kda": None}, "streaks": {}}


def _empty():
    """A store with no games at all."""
    return {"ok": True, "recent": [], "this_week": [], "today": {},
            "streaks": {}, "trends": {}, "last20": {}, "tonight_pick": None}


def _assert_same_boxes(after, before):
    """Less than half a pixel apart: the kept room is 19.2 px, the strip 19."""
    for sel, box in before["boxes"].items():
        assert after["boxes"][sel] == pytest.approx(box, abs=0.49), sel


class _First:
    """Home, held at its first /api/home/summary request."""

    def __init__(self, mock_server, pw_browser, body, width=1920, height=920,
                 tab="ALL", status=200):
        mock_server._store["data"] = {}
        self.errors: list[str] = []
        self.ctx = pw_browser.new_context(
            viewport={"width": width, "height": height})
        self.page = self.ctx.new_page()
        self.page.on("pageerror", lambda err: self.errors.append(str(err)))
        self.page.add_init_script(_WS_STUB)
        self.page.add_init_script(_HOLD_ONE)
        self.page.add_init_script(
            f"window.__hold = ['{_API}'];"
            f"localStorage.setItem('rc-home-mode-tab', '{tab}');")
        self.page.route(
            "**/api/home/summary*",
            lambda route: route.fulfill(
                status=status, content_type="application/json",
                body=json.dumps(body)))
        self.page.goto(mock_server.url + "/#home",
                       wait_until="domcontentloaded", timeout=15_000)
        self.page.wait_for_function("() => window.__held() >= 1",
                                    timeout=10_000)
        self.page.evaluate("document.fonts.ready.then(() => null)")

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.ctx.close()
        if exc[0] is None:
            assert self.errors == []

    def read(self):
        return self.page.evaluate(_READ)

    def release(self):
        want = self.page.evaluate("window.__settled + window.__held()")
        self.page.evaluate("window.__release(true)")
        self.page.wait_for_function("(n) => window.__settled >= n",
                                    arg=want, timeout=10_000)


# 480 px gets the ARAM answer: the ALL one takes two lines there.
@pytest.mark.parametrize(("width", "height", "tab", "line"), [
    (1920, 920, "ALL", "4 games today"),
    (923, 1280, "ALL", "4 games today"),
    (480, 900, "ARAM", "1 game today"),
])
def test_the_line_loads_then_answers_and_the_hero_stays_put(
        mock_server, pw_browser, width, height, tab, line):
    with _First(mock_server, pw_browser, _summary(tab), width, height,
                tab) as view:
        before = view.read()
        assert before["sub"] == "loading..."
        assert before["strip"] == "hidden", "an empty strip is not drawn"
        view.release()
        after = view.read()
        assert after["sub"].startswith(line)
        assert after["strip"] == "visible"
        _assert_same_boxes(after, before)


def test_a_day_with_no_game_is_said_only_by_the_answer(
        mock_server, pw_browser):
    with _First(mock_server, pw_browser, _idle()) as view:
        before = view.read()
        assert before["sub"] == "loading..."
        view.release()
        after = view.read()
        assert after["sub"] == "no games yet today"
        _assert_same_boxes(after, before)


def test_a_store_with_no_games_gives_the_strip_room_back(
        mock_server, pw_browser):
    with _First(mock_server, pw_browser, _empty()) as view:
        assert view.read()["sub"] == "loading..."
        view.release()
        after = view.read()
        assert after["sub"] == "no games yet today"
        assert after["boxes"]["#home-hero-rank-wl"] == "not drawn"


def test_a_first_answer_that_fails_says_so(mock_server, pw_browser):
    with _First(mock_server, pw_browser, {"ok": False}, status=500) as view:
        assert view.read()["sub"] == "loading..."
        view.release()
        assert view.read()["sub"] == "summary did not load - retrying"


def test_a_tab_picked_before_the_first_answer_still_loads(
        mock_server, pw_browser):
    with _First(mock_server, pw_browser, _summary("SR")) as view:
        view.page.click(".home-mode-tab[data-hmode='SR']")
        view.page.wait_for_function("() => window.__held() >= 2",
                                    timeout=10_000)
        assert view.read()["sub"] == "loading..."
        assert view.page.locator("#home-hero-sub").is_visible()
        view.release()
        assert view.read()["sub"].endswith("today")
