"""
tests/snapshot_panels/test_active_match_defense_owned_badge_s144u601.py
S144-U-601 (s144 uiux): the Active Match DEFENSE tile's OWNED badge reads at
the type floor.

THE DEFECT. web/js/panels/active_match.js _defIcon (s171.6) paints an OWNED
band across a DEFENSE tile whose pick is already in your inventory. The band
was an inline `font-size:9px`, under --fs-xs (web/css/tokens.css, 16 px)
with no documented exception (S144-U-597 FUTURE (2)). core/defensive_picks.py
recommend_defensive_items skips owned items, so the band shows in the window
between a purchase and the next /api/ds-preview answer: the pick you just
bought is still on the row, and the band is the one thing saying so.

THE FIX. The band carries the class .bm-own-badge (web/css/panels/
build_module.css, font-size var(--fs-xs), nowrap), centred on the 44 px icon.
The DEFENSE tile is at least 62 px wide (S144-U-597), so "OWNED" at 16 px
fits the band on one line. _dsIcon's own inline 9px OWNED band was reachable
only from a caller without opts.bm; its one caller always passes bm, so that
dead branch is gone and an owned build-row icon keeps the check glyph.

The "just bought" state is the sr ui_mock fixture with Maw of Malmortius
(3156, the first defensive pick) added to the active player's items, and the
S144-U-283 /api/ds-preview payload still listing it.
"""
import json
import re
from pathlib import Path

import pytest

from tests.snapshot_panels._repaint_clock import RepaintClock
from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_overlay_build_grown_fit import (
    _BUILD_PLAN,
    _DS_PREVIEW,
)

_REPO = Path(__file__).resolve().parents[2]
_JS = _REPO / "web" / "js" / "panels" / "active_match.js"
_FIXTURE = _REPO / "web" / "data" / "ui_mock" / "active_match_sr.json"
_SHEET = "*, *::before, *::after { transition: none !important; }"
_BOUGHT = {"itemID": 3156, "displayName": "Maw of Malmortius", "slot": 3,
           "count": 1, "canUse": False, "consumable": False,
           "price": 1100, "rawDescription": "", "rawDisplayName": ""}

# (surface, viewport, query)
_CASES = [
    ("dash", (1920, 920), "/?ui_mock=1&mode=sr#active-match"),
    ("dash", (923, 1280), "/?ui_mock=1&mode=sr#active-match"),
    ("overlay", (1920, 1080), "/?ui_mock=1&mode=sr&overlay=1"),
    ("overlay", (2560, 1440), "/?ui_mock=1&mode=sr&overlay=1&ovscale=1.333"),
]
_IDS = [f"{s}-{v[0]}x{v[1]}" for s, v, _ in _CASES]

_READ = """() => {
  const fsxs = parseFloat(getComputedStyle(document.documentElement)
    .getPropertyValue('--fs-xs')) || 0;
  const box = (r) => ({left: r.left, right: r.right, top: r.top,
                       bottom: r.bottom, width: r.width, height: r.height});
  for (const b of document.querySelectorAll('#am-build-body')) {
    const kids = [...b.children];
    const i = kids.findIndex(
      (k) => (k.textContent || '').trim().startsWith('DEFENSE'));
    if (i < 0) continue;
    const strip = kids[i + 1];
    const tiles = [...strip.children].map((t) => {
      const band = [...t.children].find(
        (c) => (c.textContent || '').trim() === 'OWNED') || null;
      const icon = t.firstElementChild;
      const out = {box: box(t.getBoundingClientRect()),
                   icon: box(icon.getBoundingClientRect()),
                   aria: t.getAttribute('aria-label') || '',
                   band: null};
      if (band) {
        const cs = getComputedStyle(band);
        const rg = document.createRange();
        rg.selectNodeContents(band);
        out.band = {box: box(band.getBoundingClientRect()),
                    cls: String(band.className || ''),
                    inline: band.getAttribute('style') || '',
                    fs: parseFloat(cs.fontSize), color: cs.color,
                    bg: cs.backgroundColor, ws: cs.whiteSpace,
                    pe: cs.pointerEvents, sw: band.scrollWidth,
                    tw: rg.getBoundingClientRect().width,
                    cw: band.clientWidth};
      }
      return out;
    });
    return {fsxs: fsxs, dropped: strip.hasAttribute('data-ovx-dropped'),
            tiles: tiles};
  }
  return null;
}"""


def _fulfil_with(body, status=200, ctype="application/json"):
    # Playwright calls a route handler with (route, request).
    def handler(route, _request):
        route.fulfill(status=status, content_type=ctype, body=body)
    return handler


def _bought_fixture():
    d = json.loads(_FIXTURE.read_text(encoding="utf-8"))
    lc = d["liveclient"]
    me = lc["activePlayer"].get("riotIdGameName")
    hits = [p for p in lc["allPlayers"] if p.get("riotIdGameName") == me]
    assert len(hits) == 1, "the active player is not in allPlayers once"
    hits[0]["items"] = list(hits[0]["items"]) + [_BOUGHT]
    # The summarized block's server-authoritative id list wins over the
    # roster row (_amLiveclientOwnedIds), so the purchase lands there too.
    assert isinstance(lc.get("owned_item_ids"), list)
    lc["owned_item_ids"] = list(lc["owned_item_ids"]) + ["3156"]
    return json.dumps(d)


@pytest.fixture(scope="module")
def measured():
    return {}


def _measure(mock_server, pw_browser, case):
    _surface, vp, query = case
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": vp[0], "height": vp[1]})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    clock = RepaintClock(page)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    # String-glob matchers, one call each (RM-1506).
    page.route("**/api/ds-preview", _fulfil_with(json.dumps(_DS_PREVIEW)))
    page.route("**/api/build-plan", _fulfil_with(json.dumps(_BUILD_PLAN)))
    page.route("**/ui_mock/active_match_sr.json",
               _fulfil_with(_bought_fixture()))
    try:
        page.goto(mock_server.url + query, wait_until="domcontentloaded",
                  timeout=15_000)
        clock.wait(
            """() => [...document.querySelectorAll('#am-build-body > *')]
                 .some((k) => (k.textContent || '').trim()
                   .startsWith('DEFENSE'))""", timeout=20_000)
        page.add_style_tag(content=_SHEET)
        # The overlay layout observer re-places the field 150 ms after a render.
        page.wait_for_timeout(500)
        got = page.evaluate(_READ)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    assert got, "no DEFENSE row rendered"
    return got


def _get(measured, mock_server, pw_browser, case):
    if case not in measured:
        measured[case] = _measure(mock_server, pw_browser, case)
    return measured[case]


def _owned_tiles(got):
    out = [t for t in got["tiles"] if t["band"]]
    # Never vacuous: the bought pick is on the row and carries its band.
    assert len(out) == 1, got["tiles"]
    return out


@pytest.mark.parametrize("case", _CASES, ids=_IDS)
def test_premise_only_the_bought_pick_carries_the_band(
        case, measured, mock_server, pw_browser):
    got = _get(measured, mock_server, pw_browser, case)
    assert not got["dropped"], "the DEFENSE row was dropped; case is moot"
    assert len(got["tiles"]) == 3, got["tiles"]
    flags = [bool(t["band"]) for t in got["tiles"]]
    assert flags == [True, False, False], flags
    assert got["tiles"][0]["aria"].endswith(", owned"), got["tiles"][0]


@pytest.mark.parametrize("case", _CASES, ids=_IDS)
def test_the_owned_band_reads_at_the_type_floor(
        case, measured, mock_server, pw_browser):
    got = _get(measured, mock_server, pw_browser, case)
    assert got["fsxs"] >= 16, got["fsxs"]
    for t in _owned_tiles(got):
        band = t["band"]
        assert "bm-own-badge" in band["cls"].split(), band
        assert "font-size" not in band["inline"], band["inline"]
        assert band["fs"] >= got["fsxs"] - 0.01, (
            f"{case[0]} {case[1]}: OWNED computes {band['fs']}px under"
            f" --fs-xs {got['fsxs']}px")


@pytest.mark.parametrize("case", _CASES, ids=_IDS)
def test_the_band_reads_whole_on_one_line_inside_its_tile(
        case, measured, mock_server, pw_browser):
    got = _get(measured, mock_server, pw_browser, case)
    for t in _owned_tiles(got):
        band, tile, icon = t["band"], t["box"], t["icon"]
        assert band["ws"] == "nowrap", band
        assert band["sw"] <= band["cw"], band
        # The word itself (42 px at 16 px Lato) sits inside the icon's width.
        assert band["tw"] <= icon["width"] + 0.5, (band, icon)
        assert band["box"]["left"] >= tile["left"] - 0.5, (band, tile)
        assert band["box"]["right"] <= tile["right"] + 0.5, (band, tile)
        # One line, inside the icon's height, centred on it within 1 px.
        assert band["box"]["height"] <= 2 * band["fs"], band
        assert band["box"]["top"] >= icon["top"] - 0.5, (band, icon)
        assert band["box"]["bottom"] <= icon["bottom"] + 0.5, (band, icon)
        mid_band = (band["box"]["top"] + band["box"]["bottom"]) / 2
        mid_icon = (icon["top"] + icon["bottom"]) / 2
        assert abs(mid_band - mid_icon) <= 1.0, (band, icon)


def _lum(rgb):
    def ch(c):
        c = c / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = rgb
    return 0.2126 * ch(r) + 0.7152 * ch(g) + 0.0722 * ch(b)


def _rgba(s):
    nums = [float(x) for x in re.findall(r"[\d.]+", s)]
    return nums[:3], (nums[3] if len(nums) > 3 else 1.0)


@pytest.mark.parametrize("case", _CASES[:1] + _CASES[2:3],
                         ids=[_IDS[0], _IDS[2]])
def test_the_band_keeps_its_ink_and_backing(
        case, measured, mock_server, pw_browser):
    got = _get(measured, mock_server, pw_browser, case)
    for t in _owned_tiles(got):
        band = t["band"]
        assert band["pe"] == "none", band
        ink, ink_a = _rgba(band["color"])
        bg, bg_a = _rgba(band["bg"])
        assert ink_a == 1.0 and bg_a >= 0.7, band
        # Worst case: the 0.7 black backing over a WHITE icon pixel.
        under = [bg_a * c + (1 - bg_a) * 255 for c in bg]
        hi, lo = sorted([_lum(ink), _lum(under)], reverse=True)
        assert (hi + 0.05) / (lo + 0.05) >= 4.5, (band, under)


def test_the_dead_inline_owned_band_left_ds_icon():
    src = _JS.read_text(encoding="utf-8")
    start = src.index("function _dsIcon(")
    body = src[start:src.index("\nfunction ", start + 1)]
    assert "font-size:9px;font-weight:700;letter-spacing:0.08em" not in body
    assert '"OWNED"' not in body
    defi = src.index("function _defIcon(")
    dbody = src[defi:src.index("\nfunction ", defi + 1)]
    assert '"bm-own-badge"' in dbody
    assert "font-size:9px" not in dbody
    # The build rows' one caller passes opts.bm; the check glyph stays.
    assert re.search(r"_dsIcon\(r, ownedSet, planState, opts\)", src)
    assert len(re.findall(r"\b_dsIcon\(", src)) == 2  # the def + one caller
    assert 'bm: true' in src
