"""RM-2239: the UI Fixture Ritual over the three TFT surfaces, as measurements.

History's TFT tab, the review card a row opens, and Home's strip, each at
1920x920 and at the narrow widths the suite uses, with the recorded games and
with very long names: a phrase, and one word with nowhere to break. The five phases are
STRUCTURE, TYPOGRAPHY, HIT-TARGETS, ASCII and HIERARCHY.
"""
from __future__ import annotations

import copy
import json

import pytest

from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_tft_history_tab_rm2239 import FULL, GAMES, ROW, TAB
from tests.snapshot_panels.test_tft_postmatch_blocks_rm2240 import _detail, _pairs

SIZES = [(1920, 920), (1280, 720), (923, 1280), (768, 1024), (640, 900), (480, 800),
         (360, 740), (320, 640)]
_WORD = "Unbreakablechampionnamewithnospacesatallinanylanguage" * 2
_PHRASE = "The Extraordinarily Long Named Champion Of The Far Northern Reaches"
_HOSTS = {"tab": "#history-tft", "review": "#hpgr-tft", "strip": "#home-tft-strip"}


def _long_games():
    games = copy.deepcopy(GAMES)
    for m in games["matches"]:
        m["board"] = [{"name": _WORD, "star": 3, "cost": 5}, {"name": _PHRASE, "star": 2, "cost": 4},
                      *[{"name": f"{_PHRASE} {i}", "star": 1, "cost": 1} for i in range(8)]]
    return games


def _long_review():
    review = copy.deepcopy(FULL)
    unit = {"star": 3, "cost": 5, "items": [{"name": _WORD}, {"name": _PHRASE}, {"name": _PHRASE}]}
    review["board"] = [{**u, **unit, "name": _PHRASE if i else _WORD}
                       for i, u in enumerate(review["board"])]
    review["traits"] = [{"name": _WORD, "units": 9, "active": True},
                        *[{"name": f"{_PHRASE} {i}", "units": 2, "active": i % 2 == 0}
                          for i in range(9)]]
    review.update(traits_from_board=True, level=None, gold_left=None, last_round=None)
    review["traits_note"] = f"Partial count, so real numbers can be higher. RC has no traits for {_WORD}."
    review["missing_note"] = ("Some values are missing: Riot refused RC's API key for TFT games."
                              " To fill them in, add TFT access to that key.")
    review["lobby"] = [{"placement": i + 1, "is_local": i == 2, "level": 9,
                        "units": [{"name": _WORD}, *[{"name": _PHRASE}] * 8]} for i in range(8)]
    return review


# Every number of the five phases for one host element.
_MEASURE = r"""(sel) => {
  const host = document.querySelector(sel);
  const all = [host, ...host.querySelectorAll('*')].filter((e) => e.getClientRects().length
    && !e.closest('.lm-tft-sr'));
  const say = (e) => (e.id ? '#' + e.id : e.tagName.toLowerCase() + '.' + String(e.className).split(' ')[0]);
  const uniq = (a) => [...new Set(a)];
  const texts = all.filter((e) => [...e.childNodes].some((n) => n.nodeType === 3 && n.data.trim()));
  // A canvas pixel reads any colour syntax, color-mix() results included.
  const pen = Object.assign(document.createElement('canvas'), { width: 1, height: 1 }).getContext('2d');
  const rgba = (c) => { pen.clearRect(0, 0, 1, 1); pen.fillStyle = c; pen.fillRect(0, 0, 1, 1);
    const d = pen.getImageData(0, 0, 1, 1).data; return [d[0], d[1], d[2], d[3] / 255]; };
  const over = (top, under) => top.slice(0, 3).map((v, i) => v * top[3] + under[i] * (1 - top[3]));
  const ground = (e) => {
    const stack = [];
    for (let n = e; n; n = n.parentElement) {
      const c = rgba(getComputedStyle(n).backgroundColor);
      if (c[3] > 0) stack.push(c);
      if (c[3] === 1) break;
    }
    return stack.reverse().reduce((under, c) => over(c, under), [0, 0, 0]);
  };
  const lum = (c) => { const [r, g, b] = c.map((v) => { v /= 255;
    return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; });
    return 0.2126 * r + 0.7152 * g + 0.0722 * b; };
  const contrast = (e) => { const bg = ground(e); const fg = over(rgba(getComputedStyle(e).color), bg);
    const [a, b] = [lum(fg), lum(bg)].sort((x, y) => y - x); return (a + 0.05) / (b + 0.05); };
  const controls = all.filter((e) => e.matches('button, a[href], summary, [role="button"], input, select'));
  const box = (e) => { const r = e.getBoundingClientRect(); return [r.width, r.height]; };
  const size = (e) => parseFloat(getComputedStyle(e).fontSize);
  const outside = (e) => { const r = e.getBoundingClientRect();
    if (r.right <= innerWidth + 0.5 && r.left >= -0.5) return false;
    for (let n = e.parentElement; n; n = n.parentElement) {
      if (/auto|scroll/.test(getComputedStyle(n).overflowX)) return false; }
    return true; };
  const leak = (e) => { const p = e.parentElement.getBoundingClientRect(); const r = e.getBoundingClientRect();
    return e !== host && r.right > p.right + 0.5 && getComputedStyle(e.parentElement).overflowX === 'visible'; };
  return {
    page_overflow: document.documentElement.scrollWidth - innerWidth,
    outside: uniq(all.filter(outside).map(say)), leaks: uniq(all.filter(leak).map(say)),
    clipped: uniq(all.filter((e) => e.scrollWidth > e.clientWidth + 1
      && getComputedStyle(e).overflowX === 'hidden').map(say)),
    text_spills: uniq(texts.filter((e) => e.clientWidth && e.scrollWidth > e.clientWidth + 1
      && getComputedStyle(e).display !== 'inline').map(say)),
    min_font: Math.min(...texts.map(size)),
    fonts: uniq(texts.map(size)).sort((a, b) => a - b),
    min_contrast: +Math.min(...texts.map(contrast)).toFixed(2),
    low: uniq(texts.filter((e) => contrast(e) < 4.5).map((e) => say(e) + ' ' + contrast(e).toFixed(2))),
    controls: controls.length,
    small: uniq(controls.filter((e) => box(e)[0] < 43.95 || box(e)[1] < 43.95)
      .map((e) => say(e) + ' ' + box(e).map((v) => v.toFixed(0)).join('x'))),
    min_hit: controls.length ? [0, 1].map((i) => +Math.min(...controls.map((e) => box(e)[i])).toFixed(1)) : null,
    unnamed: controls.filter((e) => !(e.getAttribute('aria-label') || e.textContent).trim()).map(say),
    non_ascii: uniq([...host.textContent].filter((c) => c.codePointAt(0) > 126)),
    headings: [...host.querySelectorAll('h1,h2,h3,h4')].map((h) => h.tagName),
    place_font: Math.max(0, ...[...host.querySelectorAll('.lm-tft-place, .tft-match-place, .home-tft-chip')].map(size)),
    height: Math.round(host.getBoundingClientRect().height),
    top: Math.round(host.getBoundingClientRect().top),
  }; }"""


# The controls whose keyboard focus draws nothing.
_NO_RING = """(sel) => [...document.querySelectorAll(
    `${sel} button, ${sel} summary, ${sel} [role="button"]`)].filter((e) => {
  e.focus();
  const s = getComputedStyle(e);
  return !(s.outlineStyle !== 'none' && parseFloat(s.outlineWidth) >= 1) && s.boxShadow === 'none';
}).map((e) => e.className || e.tagName)"""


class Surfaces:
    """One page whose TFT answers are the long payload; opens each surface."""

    def __init__(self, browser, server, size, long_names):
        server._store["data"] = {}
        self.ctx = browser.new_context(viewport={"width": size[0], "height": size[1]})
        self.page = self.ctx.new_page()
        self.page.add_init_script(_WS_STUB)
        games, detail = (_long_games() if long_names else GAMES), _detail()
        if long_names:
            detail["review"] = _long_review()
        self.page.route("**/api/tft/matches**", lambda r: r.fulfill(
            content_type="application/json", body=json.dumps(games)))
        self.page.route("**/api/tft/match/**", lambda r: r.fulfill(
            content_type="application/json", body=json.dumps(detail)))
        self.page.route("**/api/tft/engine/pairs**", lambda r: r.fulfill(
            content_type="application/json", body=json.dumps(_pairs())))
        self.url = server.url

    def open(self, name):
        view = "home" if name == "strip" else "history"
        self.page.goto(f"{self.url}/#{view}")
        self.page.wait_for_function("(v) => document.body.dataset.view === v", arg=view)
        if name == "strip":
            self.page.wait_for_selector(".home-tft-chip")
            return
        self.page.click(TAB)
        self.page.wait_for_selector(ROW)
        if name == "review":
            self.page.locator(ROW).first.click()
            self.page.wait_for_selector('#hpgr-tft [data-block="pairs"] .tftpm-line')
            self.page.click("#hpgr-tft .tftpm-more summary")

    def measure(self, name):
        self.open(name)
        got = self.page.evaluate(_MEASURE, _HOSTS[name])
        self.page.keyboard.press("Tab")   # the next focus() is a keyboard one
        got["no_ring"] = self.page.evaluate(_NO_RING, _HOSTS[name])
        return got


@pytest.fixture(params=SIZES, ids=lambda s: f"{s[0]}x{s[1]}")
def size(request):
    return request.param


@pytest.fixture(params=[False, True], ids=["recorded", "long_names"])
def surfaces(request, size, mock_server, pw_browser):
    made = Surfaces(pw_browser, mock_server, size, request.param)
    made.long_names = request.param
    yield made
    made.ctx.close()


@pytest.mark.parametrize("name", _HOSTS)
def test_the_five_phases_hold(surfaces, name):
    got = surfaces.measure(name)
    print("RITUAL", name, surfaces.long_names, surfaces.page.viewport_size["width"], json.dumps(got))
    # STRUCTURE
    assert got["page_overflow"] <= 0
    assert got["outside"] == got["leaks"] == got["clipped"] == got["text_spills"] == []
    # TYPOGRAPHY
    assert got["min_font"] >= 12 and got["low"] == []
    # HIT-TARGETS
    assert got["controls"] and got["small"] == got["unnamed"] == got["no_ring"] == []
    # ASCII
    assert got["non_ascii"] == []
    # HIERARCHY: the placement is the largest text there is.
    assert got["place_font"] == max(got["fonts"])
