"""
tests/snapshot_panels/test_overlay_tft_compbook_carry_s144u837.py
S144-U-837 (s144 uiux): the in-game TFT Comp Book pick card keeps its carry
row on one whole line, and the OWN-HISTORY + INFERRED worst case fits the
planner slot.

THE DEFECTS. MEASURED headless on the prior tree (?ui_mock=1&mode=tft&overlay=1,
1920x1080 and 2560x1440 with ovscale=1.333, the planner reading the s182 C5
worst-case book of test_tft_overlay_active_match.py):
  1. The carry row (.ovc-carry: "Carry", name, cost, the "*calc" key) needed
     about 188 of its 180 px, so the flex row squeezed its texts and they broke
     INSIDE themselves: "Aurelion / Sol" (name box 73.9 x 32.5 px) and
     "5- / cost" (27.5 px tall). The row was 32.5 px, two lines, on every
     worst-case card, PINNED included.
  2. An OWN-HISTORY + INFERRED pick on a thin sample: its badges leave the
     sample no room (78.6 + 52.9 + 67.9 px + gaps in a 180 px row), so the
     sample wraps WHOLE to its own line (S144-U-835) and the card grows 13 px.
     With the two-line carry row the planner clipped: scrollHeight -
     clientHeight = 6 px at 1080 and 5 px at 1440 (the FUTURE row S144-U-836
     carried as "about 7 px").

THE FIX. The "*calc" key ends the items row, after the starred items it
explains, so the carry row reads "Carry Aurelion Sol 5-cost" on one line. The
name and the cost never break inside themselves (a cost that does not fit
drops whole; an over-long name ellipsises and keeps its text on title).

WHAT IS MEASURED (headless Chromium, the painted widget), for a PINNED and an
OWN-HISTORY + INFERRED thin-sample worst case at both scales:
  - the widget does not clip (the 1080 slot fit is also pinned by
    test_tft_overlay_active_match.py test_overlay_comp_card_fits_the_slot_and_reads_at_13px);
  - the carry row is one line, and its name and cost are each one line;
  - the "*calc" key is shown, sits in the items row after the last item, and
    is whole inside that row and the card;
  - the thin sample reads "only 2 games, avg place 4.5" on one line inside the
    card (S144-U-838 put the place back on the card; it was "only 2 games").
NEGATIVE control: an observed (not computed) carry shows no "*calc" key.
"""
import json

import pytest

from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_tft_overlay_active_match import (
    _PLANNER,
    _WAIT_TFT_FIELD,
    _worst_book,
)

_SCALES = {
    "1080p": ({"width": 1920, "height": 1080}, ""),
    "1440p": ({"width": 2560, "height": 1440}, "&ovscale=1.333"),
}
_SOURCES = {"pinned": "7 games, avg place 3.2", "own_thin": "only 2 games, avg place 4.5"}
# Anchors: an empty table would make every check below vacuous.
assert len(_SCALES) == 2 and len(_SOURCES) == 2

_READ = """(sel) => {
  const w = document.querySelector(sel);
  const card = w.querySelector('.ovc-card');
  const r = (e) => e.getBoundingClientRect();
  // rects are in zoomed px (the 1440 field zooms the body by ovscale), the
  // computed font size is not; one line is under 1.5x the zoomed font size
  const z = parseFloat(getComputedStyle(document.body).zoom) || 1;
  const lh = (e) => parseFloat(getComputedStyle(e).fontSize) * z * 1.5;
  const one = (e) => ({ h: r(e).height, max: lh(e) });
  const box = (e) => { const b = r(e); return [b.left, b.top, b.right, b.bottom]; };
  const carry = card.querySelector('.ovc-carry');
  const note = card.querySelector('.ovc-carry-note');
  const items = Array.from(card.querySelectorAll('.ovc-items .ovc-item'));
  const last = items[items.length - 1];
  const sample = card.querySelector('.ovc-id .ovc-sample');
  return {
    clip: w.scrollHeight - w.clientHeight,
    cardHidden: card.hidden,
    carry: one(carry),
    name: one(carry.querySelector('.ovc-carry-name')),
    cost: one(carry.querySelector('.ovc-carry-cost')),
    nameText: carry.querySelector('.ovc-carry-name').textContent,
    nameTitle: carry.querySelector('.ovc-carry-name').getAttribute('title'),
    costText: carry.querySelector('.ovc-carry-cost').textContent,
    carryHasNote: !!carry.querySelector('.ovc-carry-note'),
    noteShown: !!note && !note.hidden && r(note).width > 0,
    noteText: note ? note.textContent : null,
    noteParent: note ? note.parentElement.className : null,
    noteAfterLast: !!note && !!last && (last.compareDocumentPosition(note) & 4) === 4,
    note: note ? box(note) : null,
    noteOne: note ? one(note) : null,
    itemsBox: box(card.querySelector('.ovc-items')),
    lastItemText: last ? last.textContent : null,
    cardBox: box(card),
    sampleText: sample.textContent,
    sample: one(sample),
    sampleBox: box(sample),
  };
}"""


def _inside(inner, outer, slack=0.5):
    return (inner[0] >= outer[0] - slack and inner[1] >= outer[1] - slack
            and inner[2] <= outer[2] + slack and inner[3] <= outer[3] + slack)


def _open(pw_browser, mock_server, scale, book):
    viewport, query = _SCALES[scale]
    ctx = pw_browser.new_context(viewport=viewport)
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    mock_server._store["data"] = {}
    page.route(
        "**/data/ui_mock/tft_compbook.json",
        lambda route: route.fulfill(status=200, content_type="application/json",
                                    body=json.dumps(book)),
    )
    page.goto(mock_server.url + "/?ui_mock=1&mode=tft&overlay=1" + query,
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function(_WAIT_TFT_FIELD, timeout=10_000)
    page.wait_for_function(
        "(sel) => { const w = document.querySelector(sel);"
        " const c = w && w.querySelector('.ovc-card');"
        " return !!c && !c.hidden; }",
        arg=_PLANNER, timeout=10_000)
    page.evaluate("() => document.fonts.ready.then(() => true)")
    page.wait_for_timeout(120)
    return ctx, page, errors


@pytest.mark.parametrize("src", sorted(_SOURCES))
@pytest.mark.parametrize("scale", sorted(_SCALES))
def test_worst_card_carry_row_is_one_whole_line(scale, src, mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, scale, _worst_book(src))
    try:
        m = page.evaluate(_READ, _PLANNER)
    finally:
        page.close()
        ctx.close()
    tag = f"[{scale} {src}]"
    assert not errors, f"JS errors {tag}: {errors[:3]}"
    assert m["cardHidden"] is False, f"{tag} no pick card painted: {m}"
    assert m["clip"] <= 0, f"{tag} the planner clips by {m['clip']}px: {m}"
    # the carry row: one line, and its name and cost each whole on one line
    assert m["nameText"] == "Aurelion Sol" and m["costText"] == "5-cost", f"{tag} {m}"
    for key in ("carry", "name", "cost"):
        assert m[key]["h"] <= m[key]["max"], (
            f"{tag} the carry {key} breaks over two lines: {m[key]['h']:.1f}px "
            f"> {m[key]['max']:.1f}px"
        )
    assert m["nameTitle"] == "Aurelion Sol", f"{tag} the carry name lost its title: {m}"
    # the "*calc" key: shown, after the last starred item, whole inside the
    # items row and the card, and no longer on the carry row
    assert m["carryHasNote"] is False, f"{tag} the *calc key is back on the carry row"
    assert m["noteShown"] and m["noteText"] == "*calc", f"{tag} {m}"
    assert m["noteParent"] == "ovc-items" and m["noteAfterLast"], f"{tag} {m}"
    assert m["lastItemText"].endswith("*"), f"{tag} the key explains no starred item: {m}"
    assert m["noteOne"]["h"] <= m["noteOne"]["max"], f"{tag} the *calc key wraps: {m}"
    assert _inside(m["note"], m["itemsBox"]) and _inside(m["note"], m["cardBox"]), (
        f"{tag} the *calc key is cut: note {m['note']} items {m['itemsBox']} card {m['cardBox']}"
    )
    # the sample: its exact words, one line, inside the card
    assert m["sampleText"] == _SOURCES[src], f"{tag} {m['sampleText']!r}"
    assert m["sample"]["h"] <= m["sample"]["max"], f"{tag} the sample wraps inside itself"
    assert _inside(m["sampleBox"], m["cardBox"]), f"{tag} the sample is cut: {m}"


def test_observed_carry_shows_no_calc_key(mock_server, pw_browser):
    """NEGATIVE control: items seen on a board are not starred, so no key."""
    book = _worst_book("own_thin")
    carry = book["book"]["comps"][0]["carry"]
    carry["items_source"] = "observed"
    carry["item_sources"] = ["observed", "observed", "observed"]
    ctx, page, errors = _open(pw_browser, mock_server, "1080p", book)
    try:
        m = page.evaluate(_READ, _PLANNER)
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"
    assert m["noteShown"] is False, f"an observed carry painted the *calc key: {m}"
    assert not m["lastItemText"].endswith("*"), m
    assert m["clip"] <= 0, f"the planner clips by {m['clip']}px: {m}"
