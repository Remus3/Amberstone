"""
tests/snapshot_panels/test_overlay_tft_compbook_item_star_words_s144u888.py
S144-U-888 (s144 uiux): on the in-game TFT Comp Book pick card, a computed
carry item says "computed" in words to a screen reader, never the bare
star the eye reads ("Gargoyle Stoneplate*").

THE DEFECT. MEASURED headless on the prior tree (?ui_mock=1&mode=tft&overlay=1,
1920x1080, the overlay PASSIVE, web/data/ui_mock/tft_compbook.json with the
computed pick s-92d4a6c801 selected), from the planner widget's
accessibility tree (Playwright aria_snapshot): the items row read
"Gargoyle Stoneplate*" and "Warmog's Armor*". The star was part of each
item's text node, so a screen reader read the symbol name ("star") or
nothing, and the item never said it was computed. The S144-U-855 key words
("starred items computed ...") then point at stars the listener never got.
Carried as a FUTURE row since S144-U-855.

THE FIX. Each item holds its name in a .ovc-item-name span and the star in
an aria-hidden .ovc-item-mark span, so the eye's text is unchanged; a 1x1
clipped .ovc-sr .ovc-item-words span right after the item says "computed".
Mark and words are shown and hidden together, per item, only for a
computed item.

WHAT IS MEASURED (headless Chromium, the painted PASSIVE pick card):
  - computed pick: every item's textContent and painted text is unchanged
    ("Gargoyle Stoneplate*", "Warmog's Armor*", "-"); the planner's tree
    holds no "Stoneplate*" / "Armor*" and reads each computed name followed
    by "computed"; the empty slot ("-") gets no words; each star is
    aria-hidden; each words span is out of flow and clipped (1x1, absolute);
  - observed pick (NEGATIVE control, op-ahri-line): no star painted, every
    words span sits under [hidden], no "computed" in the tree.
"""
import json
import re
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_REPO = Path(__file__).resolve().parents[2]
_BOOK = json.loads((_REPO / "web/data/ui_mock/tft_compbook.json").read_text(encoding="utf-8"))
_PLANNER = ".ovx-widget[data-ovx-id='w-tft-planner']"
_COMPS = {c["comp_id"]: c for c in _BOOK["book"]["comps"]}
_CALC = "s-92d4a6c801"
_SEEN = "op-ahri-line"
_CALC_NAMES = ["Gargoyle Stoneplate", "Warmog's Armor"]

# Anchors: one pick's carry is computed (two named items, third slot empty),
# the other's is observed. An empty fixture would pass the loops below.
assert _COMPS[_CALC]["carry"]["items_source"] == "computed"
assert _COMPS[_CALC]["carry"]["item_names"][:2] == _CALC_NAMES
assert "computed" not in _COMPS[_SEEN]["carry"]["item_sources"]

_READ = """(sel) => {
  const w = document.querySelector(sel);
  const card = w.querySelector('.ovc-card');
  const items = [...card.querySelectorAll('.ovc-items .ovc-item')];
  return {
    cardShown: !!card.offsetParent,
    items: items.map((e) => e.textContent),
    painted: items.map((e) => e.innerText),
    slots: items.map((e) => {
      const mark = e.querySelector('.ovc-item-mark');
      const nx = e.nextElementSibling;
      const words = nx && nx.classList.contains('ovc-item-words') ? nx : null;
      const o = {
        mark: mark ? {text: mark.textContent, ariaHidden: mark.getAttribute('aria-hidden'),
          shown: !mark.closest('[hidden]')} : null,
        words: null,
      };
      if (words) {
        const cs = getComputedStyle(words), r = words.getBoundingClientRect();
        o.words = {text: words.textContent, shown: !words.closest('[hidden]'),
          sr: words.classList.contains('ovc-sr'), pos: cs.position, w: r.width, h: r.height};
      }
      return o;
    }),
  };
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


def test_computed_items_read_the_same_to_the_eye(painted):
    got = painted[_CALC]
    assert got["cardShown"], got
    want = [n + "*" for n in _CALC_NAMES] + ["-"]
    assert got["items"] == want, got
    assert got["painted"] == want, got


def test_computed_items_are_heard_as_computed_not_star(painted):
    ax = painted[_CALC]["ax"]
    for name in _CALC_NAMES:
        assert name + "*" not in ax, ax
        # the name, then only whitespace, then the word (no star between)
        assert re.search(re.escape(name) + r"\s+computed\b", ax), ax
    # the key's sentence ("starred items computed ...") plus one word per item
    assert ax.count("computed") == len(_CALC_NAMES) + 1, ax


def test_each_star_is_aria_hidden_and_each_word_moves_no_box(painted):
    slots = painted[_CALC]["slots"]
    assert len(slots) == 3, slots
    for s in slots[:2]:
        assert s["mark"] == {"text": "*", "ariaHidden": "true", "shown": True}, slots
        w = s["words"]
        assert w and w["shown"] and w["sr"] and w["text"].strip() == "computed", slots
        assert w["pos"] == "absolute" and w["w"] <= 1 and w["h"] <= 1, slots
    # the empty slot paints "-" with no star and says nothing extra
    empty = slots[2]
    assert empty["mark"] and not empty["mark"]["shown"], slots
    assert empty["words"] and not empty["words"]["shown"], slots


def test_observed_items_have_no_star_and_no_words(painted):
    got = painted[_SEEN]
    assert got["cardShown"], got
    assert got["items"] and all(not t.endswith("*") for t in got["items"]), got
    assert all(s["mark"] and not s["mark"]["shown"] for s in got["slots"]), got
    assert all(s["words"] and not s["words"]["shown"] for s in got["slots"]), got
    assert "computed" not in got["ax"], got["ax"]
