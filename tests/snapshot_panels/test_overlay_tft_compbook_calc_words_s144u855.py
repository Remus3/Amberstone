"""
tests/snapshot_panels/test_overlay_tft_compbook_calc_words_s144u855.py
S144-U-855 (s144 uiux): the in-game TFT Comp Book pick card's "*calc" key
says what it means in words to a screen reader, "starred items computed
from component data, not seen on a board", never the bare key "*calc".

THE DEFECT. MEASURED headless on the prior tree (?ui_mock=1&mode=tft&overlay=1,
1920x1080, the overlay PASSIVE, web/data/ui_mock/tft_compbook.json with the
computed pick s-92d4a6c801 selected), from the planner widget's
accessibility tree (Playwright aria_snapshot): the items row read
"Gargoyle Stoneplate* Warmog's Armor* - *calc". The key is a plain span
(not a focus stop), so browse mode reads its text; its aria-label
("* items computed ...") is a name on a generic span, and that never
reaches the tree (the S144-U-854 shape).

THE FIX. The visible key is aria-hidden (the eye still reads "*calc") and
a 1x1 clipped .ovc-sr words span right after it says the meaning; the two
are shown and hidden together, only for a computed carry.

WHAT IS MEASURED (headless Chromium, the painted PASSIVE pick card):
  - computed pick: the planner's tree holds the words exactly once and no
    "*calc"; the visible key still reads "*calc" and is shown; the words
    span is out of flow and clipped (1x1, position absolute);
  - observed pick (NEGATIVE control, op-ahri-line): no key shown, no words
    in the tree, the words span sits under [hidden].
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

_READ = """(sel) => {
  const w = document.querySelector(sel);
  const card = w.querySelector('.ovc-card');
  const note = card.querySelector('.ovc-carry-note');
  const words = card.querySelector('.ovc-calc-words');
  const out = {
    cardShown: !!card.offsetParent,
    noteShown: !!note.offsetParent, noteText: note.textContent,
    noteAriaHidden: note.getAttribute('aria-hidden'),
    words: null,
    items: [...card.querySelectorAll('.ovc-item')].map((e) => e.textContent),
  };
  if (words) {
    const cs = getComputedStyle(words), r = words.getBoundingClientRect();
    out.words = {text: words.textContent, hiddenUp: !!words.closest('[hidden]'),
      sr: words.classList.contains('ovc-sr'), pos: cs.position, w: r.width, h: r.height,
      afterNote: (note.compareDocumentPosition(words) & 4) === 4};
  }
  return out;
}"""


def _paint(mock_server, pw_browser, pick):
    book = json.loads(json.dumps(_BOOK))
    book["book"]["selected_comp_id"] = pick
    errors: list[str] = []
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 1080})
    try:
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
        page.wait_for_function(
            "(sel) => { const w = document.querySelector(sel);"
            " const n = w && !w.hidden && w.querySelector('.ovc-card');"
            " return !!n && !!n.offsetParent; }",
            arg=_PLANNER, timeout=10_000)
        page.wait_for_timeout(120)
        got = page.evaluate(_READ, _PLANNER)
        got["ax"] = page.locator(_PLANNER).aria_snapshot()
    finally:
        ctx.close()
    assert not errors, f"page errors: {errors[:3]}"
    return got


@pytest.fixture(scope="module")
def painted(mock_server, pw_browser):
    return {p: _paint(mock_server, pw_browser, p) for p in (_CALC, _SEEN)}


def test_computed_carry_key_is_heard_in_words(painted):
    got = painted[_CALC]
    assert got["cardShown"], got
    # the eye's text is unchanged: starred items and the visible key
    assert got["items"][:2] == ["Gargoyle Stoneplate*", "Warmog's Armor*"], got
    assert got["noteShown"] and got["noteText"] == "*calc", got
    ax = got["ax"]
    assert "*calc" not in ax, ax
    assert ax.count(_WORDS) == 1, ax


def test_computed_words_move_no_box_and_follow_the_key(painted):
    got = painted[_CALC]
    assert got["noteAriaHidden"] == "true", got
    w = got["words"]
    assert w and w["text"] == _WORDS and not w["hiddenUp"] and w["sr"], got
    assert w["afterNote"], got
    assert w["pos"] == "absolute" and w["w"] <= 1 and w["h"] <= 1, got


def test_observed_carry_has_no_key_and_no_words(painted):
    got = painted[_SEEN]
    assert got["cardShown"], got
    assert not got["noteShown"], got
    assert "computed" not in got["ax"] and "*calc" not in got["ax"], got["ax"]
    w = got["words"]
    assert w and w["hiddenUp"], got
