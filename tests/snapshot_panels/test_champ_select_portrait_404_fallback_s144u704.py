"""
tests/snapshot_panels/test_champ_select_portrait_404_fallback_s144u704.py
S144-U-704 (s144 uiux): a champion portrait that FAILS to load in a champ
select icon box that draws "?" for a missing portrait URL draws that same
"?" - not an empty tile. Rendered by web/js/panels/champ_select.js: the My
Pick portrait (_csvRenderCentralPane, `.csv-mypick-icon`), the ARAM bench
(_csvBenchHtml, `.csv-bench-cell-icon`), the Arena duo and enemy cells
(`.csv-duo-cell-icon`, `.csv-arena-cell-icon`) and the Pick & Ban grid
(champImg, `.csv-pb168-icon`). Each of those boxes draws the bare text "?"
when _csChampImg returns "" (an id the champion index does not know); the
S144-U-700 / S144-U-703 rulings centre that "?" in its box.

MEASURED headless before the fix (/?ui_mock=1&mode=<sr|aram|arena>
#champ-select, 1920x920, every /img/champion/ request page-routed to 404 -
a portrait missing from the local DDragon mirror, a mirror half-synced
after a patch): every one of those boxes kept its <img>, hidden by the
shared onerror="this.style.display='none'", so the box painted as an
empty tile with no "?". The S144-U-703 FUTURE filed it.

RULING: the five "?" boxes share one onerror (_CSV_PORTRAIT_FALLBACK), which
swaps the failed <img> for the text "?", so the box holds exactly what the
missing-URL template writes and the existing centring rules draw it. The
boxes whose missing-URL template is EMPTY (the team list cells, the
counter picks) keep the hide: a 404 there still matches a missing URL.

Fixtures: the served ui_mock champ select files, unchanged; the only route
is the 404 on champion portraits. No game data.
"""
import pytest

from tests.snapshot_panels.test_champ_select_champ_icon_served_strings import (
    _open,
)
from tests.snapshot_panels.test_champ_select_rune_side_hover_fill import _close

_MODES = ["sr", "aram", "arena"]
_BOXES = (".csv-mypick-icon, .csv-bench-cell-icon, .csv-duo-cell-icon,"
          " .csv-arena-cell-icon, .csv-pb168-icon")
_EMPTY_BOXES = ".csv-team-cell-icon, .csv-counter-hero-icon, .csv-counter-icon"

_READY = """() => {
  const boxes = document.querySelectorAll('#view-champ-select :is(""" + _BOXES + """)');
  if (!boxes.length) return false;
  return [...document.querySelectorAll('#view-champ-select img')]
    .filter((i) => (i.getAttribute('src') || '').includes('/img/champion/'))
    .every((i) => i.complete
                  && (i.naturalWidth > 0 || i.style.display === 'none'));
}"""

_READ = """() => {
  const out = [];
  const boxes = document.querySelectorAll('#view-champ-select :is(""" + _BOXES + """)');
  boxes.forEach((box, i) => {
    const r = box.getBoundingClientRect();
    const b = {l: r.left + box.clientLeft, t: r.top + box.clientTop,
               w: box.clientWidth, h: box.clientHeight};
    let glyph = null;
    const txt = [...box.childNodes].filter(
      (n) => n.nodeType === 3 && n.textContent.trim());
    if (txt.length) {
      const rng = document.createRange();
      rng.selectNodeContents(txt[0]);
      const g = rng.getBoundingClientRect();
      glyph = {l: g.left, t: g.top, w: g.width, h: g.height};
    }
    const img = box.querySelector('img');
    out.push({
      i, cls: box.className, html: box.innerHTML.trim(),
      img: img ? (img.getAttribute('src') || '') : null,
      shown: img ? getComputedStyle(img).display !== 'none' : false,
      box: b, glyph,
    });
  });
  const empty = [...document.querySelectorAll(
    '#view-champ-select :is(""" + _EMPTY_BOXES + """)')].map((box) => ({
      cls: box.className, text: box.textContent.trim(),
      img: !!box.querySelector('img')}));
  return {boxes: out, empty};
}"""


def _route_404(page):
    page.route("**/img/champion/**",
               lambda r: r.fulfill(status=404, body=""))


def _no_route(page):
    return None


@pytest.fixture(scope="module")
def renders():
    return {}


def _render(renders, mock_server, pw_browser, mode, broken):
    key = (mode, broken)
    if key in renders:
        return renders[key]
    ctx, page, errors = _open(mock_server, pw_browser, mode,
                              _route_404 if broken else _no_route, _READY)
    try:
        page.wait_for_timeout(300)
        page.wait_for_function(_READY, timeout=10_000)
        got = page.evaluate(_READ)
    finally:
        _close(ctx, page, errors)
    renders[key] = got
    return got


@pytest.mark.parametrize("mode", _MODES)
def test_portraits_load_in_the_control_render(renders, mock_server,
                                              pw_browser, mode):
    """Anchor: with portraits served, the boxes this pin reads hold a shown
    champion <img> (an all-"?" render would pass the 404 case vacuously)."""
    got = _render(renders, mock_server, pw_browser, mode, False)
    with_img = [b for b in got["boxes"] if b["img"]]
    assert with_img, (mode, got["boxes"])
    assert all(b["shown"] and "/img/champion/" in b["img"]
               for b in with_img), (mode, with_img)


@pytest.mark.parametrize("mode", _MODES)
def test_a_portrait_that_fails_to_load_draws_the_missing_url_question_mark(
        renders, mock_server, pw_browser, mode):
    ok = _render(renders, mock_server, pw_browser, mode, False)
    bad = _render(renders, mock_server, pw_browser, mode, True)
    assert len(bad["boxes"]) == len(ok["boxes"]), (mode, ok, bad)
    loaded = [b["i"] for b in ok["boxes"] if b["img"]]
    assert loaded, (mode, ok["boxes"])
    for b in bad["boxes"]:
        if b["i"] not in loaded:
            continue
        # Exactly what the missing-URL template writes: the bare "?".
        assert b["img"] is None and b["html"] == "?", (mode, b)
        assert b["glyph"] is not None, (mode, b)


@pytest.mark.parametrize("mode", _MODES)
def test_the_fallback_question_mark_is_centred_and_inside_its_box(
        renders, mock_server, pw_browser, mode):
    bad = _render(renders, mock_server, pw_browser, mode, True)
    marks = [b for b in bad["boxes"] if b["glyph"]]
    assert marks, (mode, bad["boxes"])
    for b in marks:
        box, g = b["box"], b["glyph"]
        dx = (g["l"] + g["w"] / 2) - (box["l"] + box["w"] / 2)
        dy = (g["t"] + g["h"] / 2) - (box["t"] + box["h"] / 2)
        assert abs(dx) <= 1 and abs(dy) <= 1, (mode, round(dx, 2),
                                               round(dy, 2), b)
        assert g["t"] >= box["t"] - 0.5, (mode, b)
        assert g["t"] + g["h"] <= box["t"] + box["h"] + 0.5, (mode, b)


@pytest.mark.parametrize("mode", _MODES)
def test_boxes_with_an_empty_missing_url_template_stay_empty(
        renders, mock_server, pw_browser, mode):
    """The team list cells and counter picks write "" for a missing URL, so
    a 404 there still hides the <img> and draws no "?"."""
    bad = _render(renders, mock_server, pw_browser, mode, True)
    assert all(e["text"] == "" for e in bad["empty"]), (mode, bad["empty"])
