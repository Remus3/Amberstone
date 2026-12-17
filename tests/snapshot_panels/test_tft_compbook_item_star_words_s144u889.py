"""
tests/snapshot_panels/test_tft_compbook_item_star_words_s144u889.py
S144-U-889 (s144 uiux): on the dashboard TFT Comp Book, a computed carry
item says "computed" in words to a screen reader, never the bare star the
eye reads ("Gargoyle Stoneplate*"). The dashboard twin of S144-U-888 (the
in-game overlay card), filed as a FUTURE row by that cycle.

THE DEFECT. MEASURED headless on the prior tree (?ui_mock=1&mode=tft
#active-match, 1920x920, web/data/ui_mock/tft_compbook.json with the
computed pick s-92d4a6c801 selected so its detail is open): the row's
accessibility tree read "Gargoyle Stoneplate*, Warmog's Armor*, - (*
computed from component data, not seen yet)". web/js/panels/tft_comps.js
_carryItems wrote the star into each item's text, so a screen reader read
the symbol name ("star") or nothing, and the item itself never said it was
computed; the note's own leading star was read the same way.

THE FIX. The Items value is built once per row: each item is a .tcb-item
holding a .tcb-item-name and an aria-hidden .tcb-item-mark ("*" on a
computed item, empty and hidden otherwise), then a 1x1 clipped
.tcb-sr .tcb-item-words span (" computed" on a computed item, empty and
hidden otherwise); the note's leading star is an aria-hidden
.tcb-items-note-mark. The eye's text is unchanged.

WHAT IS MEASURED (headless Chromium, the painted row):
  - computed pick: the visible text (text outside .tcb-sr and [hidden]) is
    unchanged; the row's tree holds no "Stoneplate*" / "Armor*" and no
    "(*", and reads each computed name followed by "computed"; each star is
    aria-hidden; each words span is out of flow and clipped (1x1, absolute);
    the empty slot ("-") gets no star and no words;
  - observed pick (NEGATIVE control, op-ahri-line): no star painted, every
    words span hidden and empty, no "computed" in the row's tree;
  - 5-phase: the Items value is >= 16 px and the page has no horizontal
    overflow at 1920x920.
"""
import json
import re
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_REPO = Path(__file__).resolve().parents[2]
_BOOK = json.loads((_REPO / "web/data/ui_mock/tft_compbook.json").read_text(encoding="utf-8"))
_CARD = "#view-active-match section.tft-compbook"
_COMPS = {c["comp_id"]: c for c in _BOOK["book"]["comps"]}
_CALC = "s-92d4a6c801"
_SEEN = "op-ahri-line"
_CALC_NAMES = ["Gargoyle Stoneplate", "Warmog's Armor"]
_CALC_EYE = ("Gargoyle Stoneplate*, Warmog's Armor*, - "
             "(* computed from component data, not seen yet)")

# Anchors: one pick's carry is computed (two named items, third slot empty),
# the other's is observed. An empty fixture would pass the loops below.
assert _COMPS[_CALC]["carry"]["items_source"] == "computed"
assert _COMPS[_CALC]["carry"]["item_names"][:2] == _CALC_NAMES
assert "computed" not in _COMPS[_SEEN]["carry"]["item_sources"]

_READ = """async (sel) => {
  await document.fonts.ready;
  const row = document.querySelector(sel);
  const v = [...row.querySelectorAll('.tcb-carry .tcb-v')][1];
  // hidden / clipped between a node and the Items value (bounded: never
  // an ancestor of the value itself)
  const off = (el, cls) => {
    for (let e = el; e && e !== v.parentElement; e = e.parentElement) {
      if (e.hidden || (cls && e.classList.contains(cls))) return true;
    }
    return false;
  };
  const walk = document.createTreeWalker(v, NodeFilter.SHOW_TEXT);
  let eye = '';
  for (let n = walk.nextNode(); n; n = walk.nextNode()) {
    if (off(n.parentElement, 'tcb-sr')) continue;
    eye += n.data;
  }
  const items = [...v.querySelectorAll('.tcb-item')];
  return {
    detailShown: !!v.offsetParent,
    eye,
    fs: parseFloat(getComputedStyle(v).fontSize),
    overflowX: document.documentElement.scrollWidth > innerWidth,
    noteMark: (() => {
      const m = v.querySelector('.tcb-items-note-mark');
      return m ? {text: m.textContent, ariaHidden: m.getAttribute('aria-hidden')} : null;
    })(),
    slots: items.map((e) => {
      const mark = e.querySelector('.tcb-item-mark');
      const nx = e.nextElementSibling;
      const words = nx && nx.classList.contains('tcb-item-words') ? nx : null;
      const o = {
        name: (e.querySelector('.tcb-item-name') || {}).textContent,
        mark: mark ? {text: mark.textContent, ariaHidden: mark.getAttribute('aria-hidden'),
          shown: !off(mark)} : null,
        words: null,
      };
      if (words) {
        const cs = getComputedStyle(words), r = words.getBoundingClientRect();
        o.words = {text: words.textContent, shown: !off(words),
          sr: words.classList.contains('tcb-sr'), pos: cs.position, w: r.width, h: r.height};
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
    row = f"{_CARD} .tcb-row[data-comp-id='{pick}']"
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    try:
        page = ctx.new_page()
        page.add_init_script(_WS_STUB)
        page.on("pageerror", lambda err: errors.append(str(err)))
        page.route(
            "**/data/ui_mock/tft_compbook.json",
            lambda route: route.fulfill(status=200, content_type="application/json",
                                        body=json.dumps(book)),
        )
        page.goto(mock_server.url + "/?ui_mock=1&mode=tft#active-match",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "(sel) => { const r = document.querySelector(sel);"
            " const d = r && r.querySelector('.tcb-detail');"
            " return !!d && !d.hidden && !!d.offsetParent; }",
            arg=row, timeout=10_000)
        page.wait_for_timeout(120)
        got = page.evaluate(_READ, row)
        got["ax"] = page.locator(row + " .tcb-carry").aria_snapshot()
    finally:
        ctx.close()
    assert not errors, f"page errors: {errors[:3]}"
    return got


@pytest.fixture(scope="module")
def painted(mock_server, pw_browser):
    return {p: _paint(mock_server, pw_browser, p) for p in (_CALC, _SEEN)}


def test_computed_items_read_the_same_to_the_eye(painted):
    got = painted[_CALC]
    assert got["detailShown"], got
    assert got["eye"] == _CALC_EYE, got


def test_computed_items_are_heard_as_computed_not_star(painted):
    ax = painted[_CALC]["ax"]
    for name in _CALC_NAMES:
        assert name + "*" not in ax, ax
        # the name, then only whitespace, then the word (no star between)
        assert re.search(re.escape(name) + r"\s+computed\b", ax), ax
    # the note's own star is not read either
    assert "(*" not in ax and "* computed" not in ax, ax
    # one word per computed item plus the note's sentence
    assert ax.count("computed") == len(_CALC_NAMES) + 1, ax


def test_each_star_is_aria_hidden_and_each_word_moves_no_box(painted):
    got = painted[_CALC]
    slots = got["slots"]
    assert len(slots) == 3, got
    assert [s["name"] for s in slots] == _CALC_NAMES + ["-"], slots
    for s in slots[:2]:
        assert s["mark"] == {"text": "*", "ariaHidden": "true", "shown": True}, slots
        w = s["words"]
        assert w and w["shown"] and w["sr"] and w["text"].strip() == "computed", slots
        assert w["pos"] == "absolute" and w["w"] <= 1 and w["h"] <= 1, slots
    # the empty slot paints "-" with no star and says nothing extra
    empty = slots[2]
    assert empty["mark"] and not empty["mark"]["shown"], slots
    assert empty["words"] and not empty["words"]["shown"], slots
    assert got["noteMark"] == {"text": "*", "ariaHidden": "true"}, got


def test_observed_items_have_no_star_and_no_words(painted):
    got = painted[_SEEN]
    assert got["detailShown"], got
    assert got["eye"] == ("Rabadon's Deathcap, Blue Buff, Jeweled Gauntlet "
                          "(set by you)"), got
    assert len(got["slots"]) == 3, got
    for s in got["slots"]:
        assert s["mark"] and not s["mark"]["shown"] and s["mark"]["text"] == "", got
        assert s["words"] and not s["words"]["shown"] and s["words"]["text"] == "", got
    assert "computed" not in got["ax"], got["ax"]


@pytest.mark.parametrize("pick", [_CALC, _SEEN])
def test_items_value_reads_and_fits(painted, pick):
    got = painted[pick]
    assert got["fs"] >= 16, got
    assert not got["overflowX"], got
