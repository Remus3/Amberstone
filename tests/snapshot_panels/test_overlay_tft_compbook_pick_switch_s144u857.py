"""
tests/snapshot_panels/test_overlay_tft_compbook_pick_switch_s144u857.py
S144-U-857 (s144 uiux): an in-page pick switch on the in-game TFT Comp Book
leaves the PASSIVE pick card exactly as a fresh paint of the new pick would.

The S144-U-855 verifier's gap: the "*calc" key and its words span were only
pinned on two SEPARATE pages, one per pick, so nothing proved the words
re-hide when the same card goes from a computed pick to an observed one.

THE SWITCH (headless Chromium, ?ui_mock=1&mode=tft&overlay=1, 1920x1080):
the page paints the computed pick s-92d4a6c801 PASSIVE; the test lights the
overlay ACTIVE the way rc-shell does (the "rc-shell-active" class on <html>),
picks the observed pick op-ahri-line from the picker by keyboard (focus +
Enter), and drops ACTIVE again. Then it switches back the same way.

FOUND BY IT: a first cut clicked the row with the pointer, which then rested
on the card's stage line, so the app tooltip lifted that line's title and
the card no longer equalled a fresh paint (one stage line held the other
pick's names in data-tt). Probing that found S144-U-856 (web/js/main.js: a
title retitled while lifted kept the old words in the tip and on
aria-description), fixed beside this pin.

WHAT IS MEASURED: after each switch, the card's visible text, its hidden
flags, its titles and aria attributes, and the planner's accessibility tree
equal a fresh page painted with that pick selected; the observed card shows
no "*calc" key, no words, no starred item; the computed card shows them
again.
"""
import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_REPO = Path(__file__).resolve().parents[2]
_BOOK = json.loads((_REPO / "web/data/ui_mock/tft_compbook.json").read_text(encoding="utf-8"))
_PLANNER = ".ovx-widget[data-ovx-id='w-tft-planner']"
_WORDS = "starred items computed from component data, not seen on a board"
_COMPS = {c["comp_id"]: c for c in _BOOK["book"]["comps"]}
_CALC = "s-92d4a6c801"
_SEEN = "op-ahri-line"

# Anchors: one pick's carry is computed, the other's is not.
assert _COMPS[_CALC]["carry"]["items_source"] == "computed"
assert "computed" not in _COMPS[_SEEN]["carry"]["item_sources"]

# Every node of the card: tag, class, text of a leaf, hidden, and the
# attributes a screen reader or the app tooltip reads.
_READ = """(sel) => {
  const w = document.querySelector(sel);
  const card = w.querySelector('.ovc-card');
  const attrs = ['hidden', 'title', 'aria-hidden', 'aria-label', 'data-tt'];
  const nodes = [card, ...card.querySelectorAll('*')].map((e) => {
    const o = {tag: e.tagName, cls: e.className};
    if (!e.children.length) o.text = e.textContent;
    for (const a of attrs) if (e.hasAttribute(a)) o[a] = e.getAttribute(a);
    return o;
  });
  const words = card.querySelector('.ovc-calc-words');
  return {
    cardShown: !!card.offsetParent,
    visible: card.innerText,
    nodes,
    noteShown: !!card.querySelector('.ovc-carry-note').offsetParent,
    wordsHidden: !words || !!words.closest('[hidden]'),
    items: [...card.querySelectorAll('.ovc-item')].map((e) => e.textContent),
  };
}"""

_CARD_UP = (
    "(sel) => { const w = document.querySelector(sel);"
    " const n = w && !w.hidden && w.querySelector('.ovc-card');"
    " return !!n && !!n.offsetParent; }"
)


def _open(ctx, mock_server, pick, errors):
    book = json.loads(json.dumps(_BOOK))
    book["book"]["selected_comp_id"] = pick
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route(
        "**/data/ui_mock/tft_compbook.json",
        lambda route: route.fulfill(status=200, content_type="application/json",
                                    body=json.dumps(book)),
    )
    page.goto(mock_server.url + "/?ui_mock=1&mode=tft&overlay=1",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function(_CARD_UP, arg=_PLANNER, timeout=10_000)
    page.wait_for_timeout(120)
    return page


def _read(page):
    got = page.evaluate(_READ, _PLANNER)
    got["ax"] = page.locator(_PLANNER).aria_snapshot()
    return got


def _switch(page, to):
    page.evaluate("() => document.documentElement.classList.add('rc-shell-active')")
    row = page.locator(f"{_PLANNER} .ovc-row[data-comp-id='{to}']")
    row.wait_for(state="visible", timeout=5_000)
    # The keyboard picks (focus + Enter), so no pointer rests on the card:
    # a hover lifts titles into data-tt (S144-U-851), which a fresh page
    # never has, and that would not be the card's own paint.
    row.focus()
    page.keyboard.press("Enter")
    page.wait_for_function(
        "([sel, id]) => { const r = document.querySelector("
        "sel + ' .ovc-row[data-comp-id=\"' + id + '\"]');"
        " return !!r && r.getAttribute('aria-pressed') === 'true'; }",
        arg=[_PLANNER, to], timeout=5_000)
    page.evaluate("() => document.documentElement.classList.remove('rc-shell-active')")
    page.wait_for_function(_CARD_UP, arg=_PLANNER, timeout=5_000)
    page.wait_for_timeout(120)


@pytest.fixture(scope="module")
def painted(mock_server, pw_browser):
    errors: list[str] = []
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 1080})
    out = {}
    try:
        for pick in (_CALC, _SEEN):
            page = _open(ctx, mock_server, pick, errors)
            out[("fresh", pick)] = _read(page)
            page.close()
        page = _open(ctx, mock_server, _CALC, errors)
        out[("start", _CALC)] = _read(page)
        _switch(page, _SEEN)
        out[("switched", _SEEN)] = _read(page)
        _switch(page, _CALC)
        out[("switched", _CALC)] = _read(page)
        page.close()
    finally:
        ctx.close()
    assert not errors, f"page errors: {errors[:3]}"
    return out


def test_start_is_the_computed_card(painted):
    got = painted[("start", _CALC)]
    assert got["cardShown"] and got["noteShown"] and not got["wordsHidden"], got
    assert got["ax"].count(_WORDS) == 1, got["ax"]


def test_switch_to_observed_drops_key_words_and_stars(painted):
    got = painted[("switched", _SEEN)]
    assert got["cardShown"], got
    assert not got["noteShown"], got
    assert got["wordsHidden"], got
    assert "*calc" not in got["visible"], got["visible"]
    assert _WORDS not in got["ax"] and "computed" not in got["ax"], got["ax"]
    assert all(not t.endswith("*") for t in got["items"]), got["items"]


@pytest.mark.parametrize("pick", [_SEEN, _CALC])
def test_switched_card_equals_a_fresh_paint(painted, pick):
    sw, fresh = painted[("switched", pick)], painted[("fresh", pick)]
    assert sw["visible"] == fresh["visible"], (sw["visible"], fresh["visible"])
    assert sw["ax"] == fresh["ax"], (sw["ax"], fresh["ax"])
    diff = [(a, b) for a, b in zip(sw["nodes"], fresh["nodes"]) if a != b]
    assert len(sw["nodes"]) == len(fresh["nodes"]) and not diff, diff[:5]
