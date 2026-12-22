"""
tests/snapshot_panels/test_build_state_band_s144u602.py
S144-U-602 (s144 uiux): the Daemon Slayer row's build-plan state band reads
at the type floor.

THE DEFECT. web/js/panels/active_match.js _dsIcon (WP-C5) paints the
/api/build-plan state of a LIVE-row item (next / swap / partial) as a band
across the icon. The band was an inline `font-size:9px`, under --fs-xs
(web/css/tokens.css, 16 px) with no documented exception (S144-U-597
FUTURE (2) (a)). It sat at bottom:18px, half on the icon and half on the
+Ndps line under it.

THE FIX. The band carries the class .bm-state and data-bm-state (web/css/
panels/build_module.css: --fs-xs, weight 700, nowrap, the state ink per
data-bm-state, a 0.8 black backing), centred on the 44 px icon like the
DEFENSE tile's OWNED band (S144-U-601). Measured headless at 16 px Lato
700 / 0.04em: NEXT, SWAP and PART 33.9 px each, inside the icon; PARTIAL is
59.4 px (54.9 px at 0 spacing), wider than the 48 px cell, so the band word
for partial is PART and the full word stays in the icon's accessible name.
The old 0.7 backing left swap at 3.97:1 and partial at 3.27:1 over a white
icon pixel; the 0.8 one holds 5.88 and 4.86 (next 7.01).

Headless: the sr ui_mock fixture, /api/build-plan live[] marking the first
three coach picks next / swap / partial and the fourth future.
"""
import json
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
_SHEET = "*, *::before, *::after { transition: none !important; }"

# The sr fixture's coach picks are 3031, 3046, 3036, 3072, 3094 (none owned).
_PLAN = dict(_BUILD_PLAN)
_PLAN["live"] = [
    {"item_id": "3031", "item_name": "", "state": "next", "order_idx": 3,
     "component_pips": 0},
    {"item_id": "3046", "item_name": "", "state": "swap", "order_idx": 4,
     "component_pips": 0, "swap_from": "3006"},
    {"item_id": "3036", "item_name": "", "state": "partial", "order_idx": 5,
     "component_pips": 0},
    {"item_id": "3072", "item_name": "", "state": "future", "order_idx": 6,
     "component_pips": 0},
]
_WORDS = [("next", "NEXT"), ("swap", "SWAP"), ("partial", "PART"),
          (None, None), (None, None)]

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
  const strip = document.querySelector('#am-build-body .bm-live .bm-strip');
  if (!strip) return null;
  const cells = [...strip.children].map((c) => {
    const icon = c.querySelector('img');
    const band = c.querySelector('[data-bm-state]')
      || [...c.children].find((k) => /^(NEXT|SWAP|PARTIAL|PART)$/
           .test((k.textContent || '').trim())) || null;
    const out = {box: box(c.getBoundingClientRect()),
                 icon: icon ? box(icon.getBoundingClientRect()) : null,
                 aria: c.getAttribute('aria-label') || '',
                 band: null};
    if (band) {
      const cs = getComputedStyle(band);
      const rg = document.createRange();
      rg.selectNodeContents(band);
      out.band = {box: box(band.getBoundingClientRect()),
                  text: (band.textContent || '').trim(),
                  cls: String(band.className || ''),
                  state: band.getAttribute('data-bm-state'),
                  inline: band.getAttribute('style') || '',
                  fs: parseFloat(cs.fontSize), color: cs.color,
                  bg: cs.backgroundColor, ws: cs.whiteSpace,
                  pe: cs.pointerEvents, sw: band.scrollWidth,
                  cw: band.clientWidth,
                  tw: rg.getBoundingClientRect().width};
    }
    return out;
  });
  return {fsxs: fsxs, dropped: strip.hasAttribute('data-ovx-dropped'),
          cells: cells};
}"""


def _fulfil_with(body, status=200, ctype="application/json"):
    # Playwright calls a route handler with (route, request).
    def handler(route, _request):
        route.fulfill(status=status, content_type=ctype, body=body)
    return handler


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
    page.route("**/api/build-plan", _fulfil_with(json.dumps(_PLAN)))
    try:
        page.goto(mock_server.url + query, wait_until="domcontentloaded",
                  timeout=15_000)
        # The plan lands asynchronously; wait for the SWAP band (the one
        # state with no other channel naming it).
        clock.wait(
            """() => [...document.querySelectorAll(
                 '#am-build-body .bm-live .bm-strip > * > *')]
                 .some((k) => (k.textContent || '').trim() === 'SWAP')""",
            timeout=20_000)
        page.add_style_tag(content=_SHEET)
        # The overlay layout observer re-places the field 150 ms after a render.
        page.wait_for_timeout(500)
        got = page.evaluate(_READ)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    assert got, "no Daemon Slayer row rendered"
    return got


def _get(measured, mock_server, pw_browser, case):
    if case not in measured:
        measured[case] = _measure(mock_server, pw_browser, case)
    return measured[case]


def _banded(got):
    out = [c for c in got["cells"] if c["band"]]
    # Never vacuous: next, swap and partial each carry a band.
    assert len(out) == 3, got["cells"]
    return out


def _rgba(s):
    nums = s[s.index("(") + 1:s.index(")")].replace("/", ",").split(",")
    vals = [float(v) for v in nums if v.strip()]
    if len(vals) == 3:
        vals.append(1.0)
    return vals


def _lum(rgb):
    def ch(v):
        v = v / 255.0
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = (ch(v) for v in rgb[:3])
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


@pytest.mark.parametrize("case", _CASES, ids=_IDS)
def test_premise_each_state_carries_its_band_word(
        case, measured, mock_server, pw_browser):
    got = _get(measured, mock_server, pw_browser, case)
    assert not got["dropped"], "the Daemon Slayer row was dropped"
    assert len(got["cells"]) == 5, got["cells"]
    words = [c["band"]["text"] if c["band"] else None for c in got["cells"]]
    assert words == [w for _s, w in _WORDS], words


@pytest.mark.parametrize("case", _CASES, ids=_IDS)
def test_the_state_band_reads_at_the_type_floor(
        case, measured, mock_server, pw_browser):
    got = _get(measured, mock_server, pw_browser, case)
    assert got["fsxs"] >= 16, got["fsxs"]
    for c, (state, _w) in zip(got["cells"], _WORDS):
        band = c["band"]
        if not band:
            continue
        assert "bm-state" in band["cls"].split(), band
        assert band["state"] == state, band
        assert "font-size" not in band["inline"], band["inline"]
        assert band["fs"] >= got["fsxs"] - 0.01, (
            f"{case[0]} {case[1]}: {band['text']} computes {band['fs']}px"
            f" under --fs-xs {got['fsxs']}px")


@pytest.mark.parametrize("case", _CASES, ids=_IDS)
def test_the_band_word_reads_whole_on_one_line_inside_the_icon(
        case, measured, mock_server, pw_browser):
    got = _get(measured, mock_server, pw_browser, case)
    for c in _banded(got):
        band, cell, icon = c["band"], c["box"], c["icon"]
        assert band["ws"] == "nowrap", band
        assert band["sw"] <= band["cw"], band
        # The word sits inside the 44 px icon's width ...
        assert band["tw"] <= icon["width"] + 0.5, (band, icon)
        # ... and the band inside its own cell (it never paints over the
        # 8 px gap into a neighbour's icon).
        assert band["box"]["left"] >= cell["left"] - 0.5, (band, cell)
        assert band["box"]["right"] <= cell["right"] + 0.5, (band, cell)
        assert band["pe"] == "none", band


@pytest.mark.parametrize("case", _CASES, ids=_IDS)
def test_the_band_is_centred_on_the_icon_and_clear_of_the_delta(
        case, measured, mock_server, pw_browser):
    got = _get(measured, mock_server, pw_browser, case)
    for c in _banded(got):
        band, icon = c["band"]["box"], c["icon"]
        mid_band = (band["top"] + band["bottom"]) / 2
        mid_icon = (icon["top"] + icon["bottom"]) / 2
        assert abs(mid_band - mid_icon) <= 1.0, (band, icon)
        # The band stays on the icon, off the +Ndps line under it.
        assert band["top"] >= icon["top"] - 0.5, (band, icon)
        assert band["bottom"] <= icon["bottom"] + 0.5, (band, icon)


@pytest.mark.parametrize("case", _CASES, ids=_IDS)
def test_the_band_ink_holds_aa_over_a_white_icon_pixel(
        case, measured, mock_server, pw_browser):
    got = _get(measured, mock_server, pw_browser, case)
    for c in _banded(got):
        band = c["band"]
        fg = _rgba(band["color"])
        bg = _rgba(band["bg"])
        assert fg[3] == 1.0, band
        # Worst case: the backing composited over a white icon pixel.
        a = bg[3]
        comp = [bg[i] * a + 255 * (1 - a) for i in range(3)]
        lf, lb = _lum(fg), _lum(comp)
        ratio = (max(lf, lb) + 0.05) / (min(lf, lb) + 0.05)
        assert ratio >= 4.5, (
            f"{band['text']} {band['color']} on {band['bg']} over white:"
            f" {ratio:.2f}:1")


@pytest.mark.parametrize("case", _CASES, ids=_IDS)
def test_the_accessible_name_keeps_the_full_state_word(
        case, measured, mock_server, pw_browser):
    got = _get(measured, mock_server, pw_browser, case)
    cells = got["cells"]
    # The first unowned pick is the next buy (its own channel names it).
    assert "next buy" in cells[0]["aria"], cells[0]["aria"]
    assert ", swap," in cells[1]["aria"], cells[1]["aria"]
    assert ", partial," in cells[2]["aria"], cells[2]["aria"]


def test_source_no_inline_sub_floor_state_band():
    src = _JS.read_text(encoding="utf-8")
    start = src.index("function _dsIcon(")
    end = src.index("\nfunction ", start + 1)
    body = src[start:end]
    assert "font-size:9px" not in body, "an inline 9px label is back in _dsIcon"
    assert "bm-state" in body
