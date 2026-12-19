"""
tests/snapshot_panels/test_tft_board_names_never_split_s144u1056.py
S144-U-1056 (s144 uiux): a TFT Active Match BOARD chip never splits a unit
name inside a word while the chips beside it have room to give.

THE DEFECT. The board's columns were all the same width, so a name one or two
letters wider than its chip broke anywhere (S144-U-300): "Fiddlesticks", in
the recorded tft_round board, read "Fiddlestic" / "ks" at 1440, 1366, 1280,
1201, 923, 480 and 360 px, next to chips holding "Vi" and "Karma".

THE FIX (active_match.js _amTftFitColumns, active_match.css
[data-fit]). The
column count stays the one the width gives (RM-1766), so the fix drops no
column. Each column is at least as wide as its longest word and the rest of
the width is shared equally. When the words do not all fit, item words may
break and names still may not; when the names alone do not fit, the board
goes back to equal columns, where a name breaks as before.

Pinned here: names whole (a joined name breaks at its joints only), nothing
past the board's edge and the column count unchanged, at eleven sizes and for
two boards; equal 160 px columns at 1920; the equal-column fallback; the
refit on a resize with no new round; and the scroll position across it.

The playwright browser hides scrollbars, the app does not, and the board's
own scrollbar takes width from its columns. So the resize cases also run in a
browser that shows them (classic, 15 px): stepping the window to a width gives
the layout of a fresh page at that width, and no "ResizeObserver loop" error.
"""
import json
from pathlib import Path

import pytest

from tests.snapshot_panels._webfont_stub import OfflineWebfontBrowser
from tests.snapshot_panels.conftest import _WS_STUB

_FIXTURE = (Path(__file__).resolve().parents[2]
            / "web" / "data" / "ui_mock" / "active_match_tft_round.json")


def _u(name, star=1, *items):
    return {"name": name, "star": star, "items": list(items)}


# Unit names of data/meta/tft_set18_champion_codes.json (and the recorded
# "CrimsonRaptor"): two of the three longest side by side, next to an item
# word as long as they are.
_LONG = [
    _u("Fiddlesticks", 3, "Bloodthirster", "Guinsoo's Rageblade"),
    _u("Brambleback", 2, "Bloodthirster"),
    _u("Vi", 2, "Bloodthirster"),
    _u("Scuttlecrab", 1),
    _u("CrimsonRaptor", 1),
    _u("Karma", 1, "Infinity Edge", "Last Whisper"),
    _u("Ashe", 2),
    _u("Ornn", 1),
]
# The three longest side by side: wider than three columns at 923 px.
_TOO_LONG = [_u("Fiddlesticks"), _u("Brambleback"), _u("Scuttlecrab"),
             _u("Vi")]
_JOINTS = {"CrimsonRaptor": {7}}
_FLOOR, _GAP = 108, 6

_SIZES = [(1920, 920), (1600, 900), (1440, 900), (1366, 768), (1280, 800),
          (1201, 920), (1024, 768), (923, 1280), (721, 900), (480, 800),
          (360, 800)]
# "Fiddlesticks" was split at these sizes on the recorded board.
_SPLIT_BEFORE = {(1440, 900), (1366, 768), (1280, 800), (1201, 920),
                 (923, 1280), (480, 800), (360, 800)}

_WIDE = ("* { letter-spacing: 0.12em !important;"
         " word-spacing: 0.16em !important; }")

_SETTLE = r"""
async () => {
  await document.fonts.ready;
  for (let i = 0; i < 3; i++) await new Promise(r => requestAnimationFrame(r));
}
"""

_MEASURE = r"""
() => {
  const wrap = document.querySelector('#am-build-body .am-tft-board-wrap');
  const list = wrap.querySelector('.am-tft-board');
  const lr = list.getBoundingClientRect();
  const breaks = (el) => {
    const out = [];
    let i = 0, top = null;
    const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
    for (let t = walker.nextNode(); t; t = walker.nextNode()) {
      for (let k = 0; k < t.length; k++, i++) {
        const r = document.createRange();
        r.setStart(t, k); r.setEnd(t, k + 1);
        const y = r.getBoundingClientRect().top;
        if (top !== null && y > top + 2) out.push(i);
        top = y;
      }
    }
    return out;
  };
  const units = Array.from(list.querySelectorAll('.am-tft-unit')).map(u => {
    const r = u.getBoundingClientRect();
    const cs = getComputedStyle(u);
    const inR = r.right - parseFloat(cs.borderRightWidth)
                - parseFloat(cs.paddingRight);
    const past = [];
    for (const el of u.querySelectorAll(
        '.am-tft-unit-name, .am-tft-unit-star, .am-tft-unit-item')) {
      const g = document.createRange();
      g.selectNodeContents(el);
      for (const q of g.getClientRects()) {
        if (q.right > inR + 0.5) past.push([el.textContent, q.right - inR]);
      }
    }
    return {name: u.querySelector('.am-tft-unit-name').textContent,
            breaks: breaks(u.querySelector('.am-tft-unit-name')),
            left: r.left - lr.left, right: lr.right - r.right, past};
  });
  return {cols: getComputedStyle(list).gridTemplateColumns.trim()
            .split(/\s+/).map(parseFloat),
          width: lr.width, units, scrollTop: wrap.scrollTop,
          wrapH: wrap.clientHeight, client: wrap.clientWidth,
          bar: wrap.offsetWidth - wrap.clientWidth,
          below: Array.from(list.children).filter(u =>
            u.getBoundingClientRect().bottom
              > wrap.getBoundingClientRect().top + wrap.clientHeight + 0.5)
            .length,
          cue: wrap.querySelector('.am-tft-more').textContent,
          sideways: wrap.scrollWidth - wrap.clientWidth,
          docSideways: document.documentElement.scrollWidth
                       - document.documentElement.clientWidth};
}
"""


class _Page:
    def __init__(self, browser, server, size, board, css=""):
        data = json.loads(_FIXTURE.read_text(encoding="utf-8"))
        if board is not None:
            data["coach"]["tft_board"] = board
        self.names = [u["name"] for u in data["coach"]["tft_board"]]
        body = json.dumps(data)
        server._store["data"] = {}
        self.ctx = browser.new_context(
            viewport={"width": size[0], "height": size[1]})
        self.page = self.ctx.new_page()
        self.page.add_init_script(_WS_STUB)
        self.page.add_init_script(
            "window.__err = []; window.addEventListener('error',"
            " e => window.__err.push(String(e.message)));")
        self.page.route(
            "**/ui_mock/active_match_tft_round.json*",
            lambda r: r.fulfill(status=200, content_type="application/json",
                                body=body))
        if css:
            self.page.add_init_script(
                "document.addEventListener('DOMContentLoaded', () => {"
                " const s = document.createElement('style');"
                f" s.textContent = {json.dumps(css)};"
                " document.head.appendChild(s); });")
        self.page.goto(
            server.url + "/?ui_mock=1&mode=tft_round#active-match",
            wait_until="domcontentloaded", timeout=15_000)
        self.page.wait_for_function(
            "n => document.querySelectorAll("
            "'#am-build-body .am-tft-unit').length === n",
            arg=len(self.names), timeout=10_000)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.ctx.close()

    def measure(self):
        self.page.evaluate(_SETTLE)
        m = self.page.evaluate(_MEASURE)
        assert [u["name"] for u in m["units"]] == self.names, m["units"]
        errors = self.page.evaluate("window.__err")
        assert not errors, errors[:3]
        return m


@pytest.fixture(scope="module")
def scrollbar_browser(pw_browser):
    """A browser that draws scrollbars, as the app's window does."""
    real = pw_browser.browser_type.launch(
        headless=True, ignore_default_args=["--hide-scrollbars"])
    try:
        yield OfflineWebfontBrowser(real)
    finally:
        real.close()


def _layout(m):
    return {"cols": [round(c, 1) for c in m["cols"]], "client": m["client"],
            "below": m["below"], "cue": m["cue"],
            "breaks": [u["breaks"] for u in m["units"]]}


def _count(width):
    """The RM-1766 column count for a board this wide."""
    return max(1, min(5, int((width + _GAP + 0.01) // (_FLOOR + _GAP))))


def _assert_contained(m, where):
    assert len(m["cols"]) == _count(m["width"]), (where, m["cols"], m["width"])
    assert m["sideways"] <= 0, (where, "board scrolls sideways", m["sideways"])
    assert m["docSideways"] <= 0, (where, "page scrolls sideways")
    for u in m["units"]:
        assert u["left"] >= -0.5 and u["right"] >= -0.5, (where, u)
        assert not u["past"], (where, u)


def _split(m):
    return [(u["name"], u["breaks"]) for u in m["units"]
            if not set(u["breaks"]) <= _JOINTS.get(u["name"], set())]


@pytest.mark.parametrize("size", _SIZES, ids=lambda s: f"{s[0]}x{s[1]}")
@pytest.mark.parametrize("board", [None, _LONG], ids=["recorded", "long"])
def test_no_unit_name_is_split(size, board, mock_server, pw_browser):
    with _Page(pw_browser, mock_server, size, board) as p:
        m = p.measure()
    assert not _split(m), (size, m["cols"], _split(m))
    _assert_contained(m, size)
    assert m["wrapH"] == 252, m["wrapH"]


def test_the_baseline_columns_stay_equal(mock_server, pw_browser):
    with _Page(pw_browser, mock_server, (1920, 920), None) as p:
        m = p.measure()
    assert len(m["cols"]) == 5
    assert all(abs(c - 160.2) < 1.0 for c in m["cols"]), m["cols"]


def test_names_that_cannot_fit_fall_back_to_equal_columns(
        mock_server, pw_browser):
    with _Page(pw_browser, mock_server, (923, 1280), _TOO_LONG) as p:
        m = p.measure()
    assert _split(m), "anchor: these names were expected not to fit"
    assert max(m["cols"]) - min(m["cols"]) < 1.0, m["cols"]
    _assert_contained(m, "too long")


@pytest.mark.parametrize("size", [(1600, 900), (1366, 768), (923, 1280)],
                         ids=lambda s: f"{s[0]}x{s[1]}")
def test_wide_text_spacing_keeps_the_names_whole(
        size, mock_server, pw_browser):
    # WCAG 1.4.12 letter and word spacing.
    with _Page(pw_browser, mock_server, size, None, _WIDE) as p:
        m = p.measure()
    assert not _split(m), (size, m["cols"], _split(m))
    _assert_contained(m, size)


def test_a_resize_refits_without_a_new_round(mock_server, pw_browser):
    with _Page(pw_browser, mock_server, (1920, 920), None) as p:
        assert not _split(p.measure())
        for size in sorted(_SPLIT_BEFORE, reverse=True):
            p.page.set_viewport_size({"width": size[0], "height": size[1]})
            m = p.measure()
            assert not _split(m), (size, _split(m))
            _assert_contained(m, size)
        p.page.set_viewport_size({"width": 1920, "height": 920})
        m = p.measure()
    assert all(abs(c - 160.2) < 1.0 for c in m["cols"]), m["cols"]


def test_a_refit_keeps_the_scroll_position(mock_server, pw_browser):
    with _Page(pw_browser, mock_server, (923, 1280), _LONG) as p:
        p.measure()
        p.page.evaluate(
            "document.querySelector('#am-build-body .am-tft-board-wrap')"
            ".scrollTop = 60")
        assert p.measure()["scrollTop"] == 60
        p.page.set_viewport_size({"width": 925, "height": 1280})
        assert p.measure()["scrollTop"] == 60


# 1813, 1638 and 1635 px once kept a scrollbar that a fresh page did not have.
_STEPS = [1920, 1813, 1638, 1635, 1440, 1366, 1201, 1024, 923, 760, 721, 640,
          480, 360, 480, 721, 923, 1201, 1366, 1635, 1813, 1920]


@pytest.mark.parametrize("board", [None, _LONG, _TOO_LONG],
                         ids=["recorded", "long", "too-long"])
def test_with_scrollbars_a_resize_lands_on_the_fresh_layout(
        board, mock_server, scrollbar_browser):
    fresh = {}
    bars = set()
    for w in sorted(set(_STEPS)):
        with _Page(scrollbar_browser, mock_server, (w, 900), board) as p:
            m = p.measure()
        _assert_contained(m, w)
        assert m["cue"] == (f"+{m['below']} BELOW" if m["below"] else ""), m
        # A bar can also stay with nothing below: its 15 px cost a column and
        # the shorter rows then fit (the stylesheet alone did the same).
        assert m["bar"] or not m["below"], (w, m["bar"], m["below"])
        bars.add(m["bar"])
        fresh[w] = _layout(m)
    assert bars == {0, 15} or board is _TOO_LONG, bars
    with _Page(scrollbar_browser, mock_server, (1920, 900), board) as p:
        for w in _STEPS:
            p.page.set_viewport_size({"width": w, "height": 900})
            assert _layout(p.measure()) == fresh[w], w
