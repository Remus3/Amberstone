"""
tests/snapshot_panels/test_coach_choice_hotkey_needs_a_shown_choice_s144u1040.py
Alt+1 / 2 / 3 picks a coach choice only while that choice is on screen (s144
lane uiux, S144-U-1040).

Before: the A/B/C chips are painted into #rn-choices on every page, but their
grid is display: none on all eleven dashboard views, so only the overlay shows
them. The key asked only whether the chip existed, so on the dashboard it sent
POST /api/coach-choice for a choice nobody could see, and took the key from the
browser. A choices widget hidden on the overlay did the same.
"""
import json
import pathlib

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_BRAWL = (pathlib.Path(__file__).resolve().parents[2]
          / "web" / "data" / "ui_mock" / "active_match_brawl.json")
_CHOICES = json.loads(_BRAWL.read_text(encoding="utf-8"))["coach"]["choices"]

_VIEWS = ["home", "lobby", "champ-select", "active-match", "last-match",
          "session", "history", "replay", "user-builds", "build-insights",
          "settings"]

_PAINT = """async (choices) => {
  const K = await import('/js/panels/coach_choices.js');
  K.renderCoachChoices({mode_key: 'sr', liveclient: null, coach: {choices}});
  window.__alt = [];
  window.addEventListener('keydown', (e) => {
    if (e.key !== 'Alt') window.__alt.push(e.defaultPrevented);
  });
}"""

_CHIPS = """() => [...document.querySelectorAll('#rn-choices .rc-chip')]
  .map((c) => ({shown: c.getClientRects().length > 0,
                pressed: c.getAttribute('aria-pressed')}))"""


@pytest.fixture
def open_page(pw_browser, mock_server):
    ctxs, errors = [], []

    def _open(query, view):
        ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
        ctxs.append(ctx)
        page = ctx.new_page()
        page.add_init_script(_WS_STUB)
        page.on("pageerror", lambda err: errors.append(str(err)))
        posts = []

        def _answer(route):
            posts.append(json.loads(route.request.post_data)["choice_key"])
            route.fulfill(status=200, body='{"ok": true}',
                          content_type="application/json")

        page.route("**/api/coach-choice*", _answer)
        page.goto(f"{mock_server.url}/?{query}#{view}",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "(v) => document.body.dataset.view === v", arg=view, timeout=10_000)
        page.evaluate(_PAINT, _CHOICES)
        assert len(page.evaluate(_CHIPS)) == 3
        return page, posts

    yield _open
    for ctx in ctxs:
        ctx.close()
    assert not errors, errors[:3]


def _assert_nothing_picked(page, posts):
    # The handler marks the chip in the same task as the key, so this read
    # cannot run ahead of a pick.
    chips = page.evaluate(_CHIPS)
    assert [c["shown"] for c in chips] == [False] * 3, "the premise moved"
    assert [c["pressed"] for c in chips] == ["false"] * 3
    assert page.evaluate("window.__alt") == [False] * 3, "the key was taken"
    assert posts == []


@pytest.mark.parametrize("view", _VIEWS)
def test_the_dashboard_never_picks_a_choice_it_does_not_show(view, open_page):
    page, posts = open_page("ui_mock=1", view)
    for digit in "123":
        page.keyboard.press(f"Alt+{digit}")
    _assert_nothing_picked(page, posts)


def test_a_hidden_choices_widget_on_the_overlay_is_not_picked_from(open_page):
    page, posts = open_page("overlay=1", "active-match")
    page.evaluate(
        "document.getElementById('rn-choices').classList.add('ovx-hidden')")
    for digit in "123":
        page.keyboard.press(f"Alt+{digit}")
    _assert_nothing_picked(page, posts)


@pytest.mark.parametrize(("digit", "at"), [("1", 0), ("2", 1), ("3", 2)])
def test_the_overlay_still_picks_the_choice_it_shows(digit, at, open_page):
    page, posts = open_page("overlay=1", "active-match")
    assert all(c["shown"] for c in page.evaluate(_CHIPS))
    with page.expect_response("**/api/coach-choice*"):
        page.keyboard.press(f"Alt+{digit}")
    want = ["false"] * 3
    want[at] = "true"
    assert [c["pressed"] for c in page.evaluate(_CHIPS)] == want
    assert posts == ["ABC"[at]]
