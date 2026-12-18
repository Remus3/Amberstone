"""S144-U-1034: the hidden Home headline takes no room in the hero.

tests/snapshot_panels/test_home_hidden_headline_takes_no_room_s144u1034.py

#home-hero-headline has been hidden for good since 2026-07-05, when the
player-snapshot card took its words over (web/index.html `hidden`; main.js
fills the text and never shows it). The rule that kept its line box while
hidden (home.css, 2026-07-04) was written for a headline that showed on some
days and not on others. It left an empty line above the Find Match button:
27 px of hero at 1920, 47 px at 923 and narrower, and a button that sat
below the middle of the hero.

The contract pinned here:

- the hidden headline has no box, and the hero's middle column is exactly as
  tall as its button, at five widths, with the headline's words still written;
- the round-2 no-reflow ruling still holds: the hero keeps its height, and
  its button and the mode tabs keep their place under its top edge, between
  tabs whose day holds 4, 2 and 0 games. (Where the hero starts on the page
  does differ: the snapshot card above it hides on ALL, spec 7.1.)

The payloads are the ui_mock Home fixture's own, with the day's game count
changed. Synthetic values only (RM-906).
"""
import copy
import json
import re
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

ROOT = Path(__file__).resolve().parent.parent.parent
_HOME = json.loads((ROOT / "web" / "data" / "ui_mock" / "home.json").read_text(encoding="utf-8"))

# Games played today, per mode tab: over, under and at zero of the
# three-game gate the headline's words follow.
_DAY = {"ALL": 4, "SR": 2, "ARAM": 0}

_READ = """() => {
  const box = (s) => {
    const r = document.querySelector(s).getBoundingClientRect();
    return {top: Math.round(r.top * 10) / 10, h: Math.round(r.height * 10) / 10};
  };
  const head = document.getElementById('home-hero-headline');
  return {
    tab: document.getElementById('home-overlay').dataset.modeTab,
    sub: document.getElementById('home-hero-sub').textContent,
    words: head.textContent,
    boxes: head.getClientRects().length,
    hero: box('#home-hero'),
    center: box('.home-hero-center'),
    cta: box('#home-hero-cta'),
    tabs: box('#home-mode-tabs'),
  };
}"""


def _answer(route, request):
    found = re.search(r"[?&]mode=(\w+)", request.url)
    body = copy.deepcopy(_HOME)
    body["today"]["games"] = _DAY[found.group(1) if found else "ALL"]
    route.fulfill(status=200, content_type="application/json", body=json.dumps(body))


def _sub_shows(page, games: int) -> None:
    """Wait until the sub-line reads this day: the reply is painted. A day
    with no games leads with the play streak instead."""
    want = f"{games} games today" if games else f"{_HOME['streaks']['play_days']}-day play streak"
    page.wait_for_function(
        "(w) => document.getElementById('home-hero-sub').textContent.trim().startsWith(w)",
        arg=want, timeout=10_000)


@pytest.fixture
def home(mock_server, pw_browser):
    """Open the live Home route at a width, on the ALL tab."""
    made = []

    def _open(width: int):
        ctx = pw_browser.new_context(viewport={"width": width, "height": 920})
        page = ctx.new_page()
        errors: list[str] = []
        made.append((ctx, errors))
        page.add_init_script(_WS_STUB)
        page.on("pageerror", lambda err: errors.append(str(err)))
        page.route(re.compile(r"/api/home/summary"), _answer)
        page.goto(mock_server.url + "/#home", wait_until="domcontentloaded", timeout=15_000)
        _sub_shows(page, _DAY["ALL"])
        page.evaluate("document.fonts.ready.then(() => true)")
        return page

    mock_server._store["data"] = {}
    yield _open
    for ctx, errors in made:
        ctx.close()
        assert not errors, f"JS errors: {errors[:3]}"


@pytest.mark.parametrize("width", [1920, 1280, 923, 640, 380])
def test_hidden_headline_has_no_box(home, width):
    got = home(width).evaluate(_READ)
    assert got["words"].startswith("4 games"), f"the words are no longer written: {got}"
    assert got["boxes"] == 0, f"the hidden headline still has a box: {got}"
    assert got["center"]["h"] == got["cta"]["h"], f"empty room around Find Match: {got}"


@pytest.mark.parametrize("width", [1920, 923])
def test_hero_keeps_one_height_between_tabs(home, width):
    page = home(width)
    seen = {"ALL": page.evaluate(_READ)}
    for tab in ("SR", "ARAM"):
        page.locator(f'.home-mode-tab[data-hmode="{tab}"]').click()
        _sub_shows(page, _DAY[tab])
        seen[tab] = page.evaluate(_READ)
    assert [s["tab"] for s in seen.values()] == list(_DAY), seen
    # The three days differ in what the headline holds, so the gate is walked.
    assert seen["SR"]["words"] == "" and seen["ALL"]["words"] != seen["ARAM"]["words"] != "", seen
    in_hero = {tab: {"hero height": got["hero"]["h"],
                     "button": round(got["cta"]["top"] - got["hero"]["top"], 1),
                     "mode tabs": round(got["tabs"]["top"] - got["hero"]["top"], 1)}
               for tab, got in seen.items()}
    assert in_hero["ALL"] == in_hero["SR"] == in_hero["ARAM"], in_hero
