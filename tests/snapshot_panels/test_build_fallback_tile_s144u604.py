"""
tests/snapshot_panels/test_build_fallback_tile_s144u604.py
S144-U-604 (s144 uiux): the Daemon Slayer row's fallback tile names its item
at the type floor, clear of the state band and the recipe count.

THE DEFECT. web/js/panels/active_match.js _dsIconFallback draws the labelled
44 px tile a pick shows when it has no item id, or when both icon paths (the
local DDragon cache and the DDragon CDN) 404. It painted the first 8
characters of the name ("Infinity", "Lord Dom") at an inline 9 px in
--text-faint, under --fs-xs (web/css/tokens.css, 16 px) with no documented
exception (S144-U-603 FUTURE (c)). At 16 px an 8-character slice is wider
than the tile. The tile sits in the same cell as the S144-U-602 state band
(centred, y 10-34; top row y 0-24 on a counted cell) and the S144-U-603
progress row (ring left, count right, y 24-44), so a centred name is covered
by the band.

THE FIX. The tile is the class .bm-fb (web/css/panels/build_module.css) and
shows a monogram of the name at --fs-xs, weight 700, in --text: the initials
of up to three words, skipping the joining words (of, the, a, an, and) after
the first ("Lord Dominik's Regards" LDR, "Blade of The Ruined King" BRK), or
the first three letters of a one-word name ("Bloodthirster" Blo). The
monogram takes the row the cell leaves free: centred alone, the bottom row
under a band, the top row over a count. A cell with both a band and a count
has no free row, so the monogram is hidden there and the name is carried by
the tile's accessible name (role img, aria-label = the full name) and its
title. The cell (.bm-fb-cell) marks a band with .bm-banded, which moves the
band to the top row as on a counted cell.

Headless: the S144-U-603 setup (the sr ui_mock fixture plus B. F. Sword and
Last Whisper owned, the real DDragon recipes, /api/build-plan marking the
picks next / swap / partial / future) with every item icon request answered
404, so all five picks draw the fallback tile. The monogram fit is measured
over every item name in data/meta/ddragon_items.json.
"""
import json
from pathlib import Path

import pytest

from tests.snapshot_panels._repaint_clock import RepaintClock
from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_build_recipe_pip_s144u603 import (
    _CASES,
    _IDS,
    _ITEMS,
    _PLAN,
    _fixture_body,
    _fulfil_with,
    _lum,
    _overlap,
)
from tests.snapshot_panels.test_overlay_build_grown_fit import _DS_PREVIEW

_REPO = Path(__file__).resolve().parents[2]
_JS = _REPO / "web" / "js" / "panels" / "active_match.js"
_CSS = _REPO / "web" / "css" / "panels" / "build_module.css"
_DDRAGON = _REPO / "data" / "meta" / "ddragon_items.json"
_SHEET = "*, *::before, *::after { transition: none !important; }"

# (monogram, band word, count) per cell; the sr fixture's picks are
# Infinity Edge, Phantom Dancer, Lord Dominik's Regards, Bloodthirster,
# Rapid Firecannon.
_EXPECT = [("IE", "NEXT", "1/3"),
           ("PD", "SWAP", None),
           ("LDR", "PART", "1/2"),
           ("Blo", None, "1/3"),
           ("RF", None, None)]
_NAMES = ["Infinity Edge", "Phantom Dancer", "Lord Dominik's Regards",
          "Bloodthirster", "Rapid Firecannon"]

_READ = """() => {
  const fsxs = parseFloat(getComputedStyle(document.documentElement)
    .getPropertyValue('--fs-xs')) || 0;
  const box = (r) => ({left: r.left, right: r.right, top: r.top,
                       bottom: r.bottom, width: r.width, height: r.height});
  const strip = document.querySelector('#am-build-body .bm-live .bm-strip');
  if (!strip) return null;
  const txt = (el) => {
    const rg = document.createRange();
    rg.selectNodeContents(el);
    return box(rg.getBoundingClientRect());
  };
  // The themes compute colours in oklch; a 1x1 canvas resolves them to
  // sRGB bytes ([r, g, b, alpha 0-1]).
  const cv = document.createElement('canvas');
  cv.width = 1;
  cv.height = 1;
  const g = cv.getContext('2d', {willReadFrequently: true});
  const srgb = (c) => {
    g.clearRect(0, 0, 1, 1);
    g.fillStyle = '#000';
    g.fillStyle = c;
    g.fillRect(0, 0, 1, 1);
    const d = g.getImageData(0, 0, 1, 1).data;
    return [d[0], d[1], d[2], d[3] / 255];
  };
  const cells = [...strip.children].map((c) => {
    const tile = c.querySelector('.bm-fb') || c.firstElementChild;
    const mono = tile.querySelector('.bm-fb-name') || tile;
    const tcs = getComputedStyle(tile);
    const mcs = getComputedStyle(mono);
    const band = c.querySelector('.bm-state');
    const pip = c.querySelector('.bm-pip');
    const ring = c.querySelector('.bm-ring');
    return {
      imgs: c.querySelectorAll('img').length,
      box: box(c.getBoundingClientRect()),
      tile: box(tile.getBoundingClientRect()),
      role: tile.getAttribute('role') || '',
      label: tile.getAttribute('aria-label') || '',
      title: tile.title || '',
      tile_inline: tile.getAttribute('style') || '',
      tile_bg: tcs.backgroundColor, tile_bg_rgb: srgb(tcs.backgroundColor),
      tile_cw: tile.clientWidth,
      text: (mono.textContent || '').trim(),
      text_box: txt(mono),
      fs: parseFloat(mcs.fontSize), fw: mcs.fontWeight, color: mcs.color,
      color_rgb: srgb(mcs.color),
      vis: mcs.visibility, ws: mcs.whiteSpace,
      mono_sw: mono.scrollWidth, tile_sw: tile.scrollWidth,
      band: band ? {box: box(band.getBoundingClientRect()),
                    text: (band.textContent || '').trim()} : null,
      pip: pip ? {box: box(pip.getBoundingClientRect()),
                  text: (pip.textContent || '').trim()} : null,
      ring: ring ? {box: box(ring.getBoundingClientRect())} : null,
    };
  });
  return {fsxs: fsxs, cells: cells};
}"""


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
    # String-glob matchers, one call each (RM-1506). Both icon paths 404, so
    # every pick draws its fallback tile.
    page.route("**/data/ddragon/**",
               _fulfil_with("", status=404, ctype="text/plain"))
    page.route("https://ddragon.leagueoflegends.com/**",
               _fulfil_with("", status=404, ctype="text/plain"))
    page.route("**/api/ds-preview", _fulfil_with(json.dumps(_DS_PREVIEW)))
    page.route("**/api/build-plan", _fulfil_with(json.dumps(_PLAN)))
    page.route("**/api/dictionary/items", _fulfil_with(json.dumps(_ITEMS)))
    page.route("**/data/ui_mock/active_match_sr.json*",
               _fulfil_with(_fixture_body()))
    try:
        page.goto(mock_server.url + query, wait_until="domcontentloaded",
                  timeout=15_000)
        # Wait for the SWAP band, all three counts and no icon left.
        clock.wait(
            """() => {
              const s = document.querySelector(
                '#am-build-body .bm-live .bm-strip');
              if (!s || s.children.length < 5) return false;
              const kids = [...s.querySelectorAll(':scope > * > *')];
              return kids.some((k) => (k.textContent || '').trim() === 'SWAP')
                && s.querySelectorAll('.bm-pip').length >= 3
                && s.querySelectorAll('img').length === 0;
            }""",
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


@pytest.fixture(scope="module")
def measured():
    return {}


def _get(measured, mock_server, pw_browser, case):
    # A failed measurement is kept too, so a red case costs one page load,
    # not one wait per test.
    if case not in measured:
        try:
            measured[case] = _measure(mock_server, pw_browser, case)
        except Exception as exc:  # noqa: BLE001 - re-raised per test below
            measured[case] = exc
    if isinstance(measured[case], Exception):
        raise measured[case]
    return measured[case]


def _shown(got):
    out = [c for c in got["cells"] if c["vis"] == "visible"]
    # Never vacuous: three cells leave a row free (band only, count only,
    # neither).
    assert len(out) == 3, got["cells"]
    return out


@pytest.mark.parametrize("case", _CASES, ids=_IDS)
def test_premise_every_pick_draws_the_fallback_tile(
        case, measured, mock_server, pw_browser):
    got = _get(measured, mock_server, pw_browser, case)
    cells = got["cells"]
    assert len(cells) == 5, cells
    assert all(c["imgs"] == 0 for c in cells), cells
    assert [c["band"]["text"] if c["band"] else None for c in cells] == [
        b for _m, b, _p in _EXPECT]
    assert [c["pip"]["text"] if c["pip"] else None for c in cells] == [
        p for _m, _b, p in _EXPECT]


@pytest.mark.parametrize("case", _CASES, ids=_IDS)
def test_the_tile_shows_a_monogram_at_the_type_floor(
        case, measured, mock_server, pw_browser):
    got = _get(measured, mock_server, pw_browser, case)
    assert got["fsxs"] >= 16, got["fsxs"]
    for c, (mono, _b, _p) in zip(got["cells"], _EXPECT):
        assert c["text"] == mono, (c["text"], mono)
        assert "font-size" not in c["tile_inline"], c["tile_inline"]
        assert c["fs"] >= got["fsxs"] - 0.01, (
            f"{case[0]} {case[1]}: {c['text']} computes {c['fs']}px"
            f" under --fs-xs {got['fsxs']}px")
        assert int(c["fw"]) >= 700, c["fw"]
        assert c["ws"] == "nowrap", c
        # The monogram fits the tile: nothing clipped or spilled.
        assert c["tile_sw"] <= c["tile_cw"], c
        assert c["text_box"]["width"] <= c["tile"]["width"] - 2, c


@pytest.mark.parametrize("case", _CASES, ids=_IDS)
def test_the_monogram_takes_the_free_row(
        case, measured, mock_server, pw_browser):
    got = _get(measured, mock_server, pw_browser, case)
    for c in got["cells"]:
        both = bool(c["band"]) and bool(c["pip"])
        # Hidden only where the band and the count fill both rows.
        assert (c["vis"] == "visible") == (not both), c
    for c in _shown(got):
        tb, tile = c["text_box"], c["tile"]
        # On the tile, inside the cell.
        assert tb["left"] >= tile["left"] - 0.5, (tb, tile)
        assert tb["right"] <= tile["right"] + 0.5, (tb, tile)
        assert tb["top"] >= tile["top"] - 0.5, (tb, tile)
        assert tb["bottom"] <= tile["bottom"] + 0.5, (tb, tile)
        for part in ("band", "pip", "ring"):
            if c[part]:
                assert not _overlap(tb, c[part]["box"]), (part, c)


@pytest.mark.parametrize("case", _CASES, ids=_IDS)
def test_the_band_and_count_stay_on_the_tile(
        case, measured, mock_server, pw_browser):
    got = _get(measured, mock_server, pw_browser, case)
    for c in got["cells"]:
        for part in ("band", "pip", "ring"):
            if not c[part]:
                continue
            b = c[part]["box"]
            assert b["top"] >= c["tile"]["top"] - 0.5, (part, c)
            assert b["bottom"] <= c["tile"]["bottom"] + 0.5, (part, c)
        if c["band"] and c["pip"]:
            assert not _overlap(c["band"]["box"], c["pip"]["box"]), c


@pytest.mark.parametrize("case", _CASES, ids=_IDS)
def test_the_monogram_ink_holds_aa_on_the_tile(
        case, measured, mock_server, pw_browser):
    got = _get(measured, mock_server, pw_browser, case)
    for c in _shown(got):
        fg, bg = c["color_rgb"], c["tile_bg_rgb"]
        assert fg[3] == 1.0 and bg[3] == 1.0, c
        lf, lb = _lum(fg), _lum(bg)
        ratio = (max(lf, lb) + 0.05) / (min(lf, lb) + 0.05)
        assert ratio >= 4.5, (
            f"{c['text']} {c['color']} on {c['tile_bg']}: {ratio:.2f}:1")


@pytest.mark.parametrize("case", _CASES, ids=_IDS)
def test_the_tile_names_the_whole_item(
        case, measured, mock_server, pw_browser):
    got = _get(measured, mock_server, pw_browser, case)
    for c, name in zip(got["cells"], _NAMES):
        assert c["role"] == "img", c
        assert c["label"] == name, c
        assert c["title"].startswith(f"{name} (+"), c


_FIT = """async (names) => {
  const m = await import('/js/panels/active_match.js');
  const host = document.createElement('div');
  document.body.appendChild(host);
  const bad = [];
  const seen = {};
  for (const n of names) {
    const tile = m.__test._dsIconFallback(n, 0, 0, 'dps');
    host.appendChild(tile);
    const mono = tile.querySelector('.bm-fb-name');
    const txt = mono ? mono.textContent : '';
    seen[n] = txt;
    if (!mono || !txt || tile.scrollWidth > tile.clientWidth
        || mono.getBoundingClientRect().width > 42) {
      bad.push([n, txt, mono ? mono.getBoundingClientRect().width : -1]);
    }
    tile.remove();
  }
  host.remove();
  return {bad: bad, seen: seen};
}"""


def test_every_ddragon_item_name_fits_its_tile(mock_server, pw_browser):
    data = json.loads(_DDRAGON.read_text(encoding="utf-8"))
    names = sorted({v["name"] for v in data["data"].values()
                    if isinstance(v, dict) and v.get("name")})
    assert len(names) > 200, len(names)
    case = _CASES[0]
    ctx = pw_browser.new_context(ignore_https_errors=True,
                                 viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    try:
        page.goto(mock_server.url + case[2], wait_until="domcontentloaded",
                  timeout=15_000)
        page.wait_for_function("document.fonts.status === 'loaded'",
                               timeout=10_000)
        got = page.evaluate(_FIT, names)
    finally:
        page.close()
        ctx.close()
    assert not got["bad"], got["bad"][:10]
    # Spot values, from real names.
    seen = got["seen"]
    assert seen["Blade of The Ruined King"] == "BRK"
    assert seen["B. F. Sword"] == "BFS"
    assert seen["Bloodthirster"] == "Blo"
    assert seen["Lord Dominik's Regards"] == "LDR"


def test_source_no_sub_floor_inline_tile_text():
    js = _JS.read_text(encoding="utf-8")
    start = js.index("function _dsIconFallback(")
    body = js[start:js.index("\n}\n", start)]
    assert "font-size:9px" not in body, body
    assert "slice(0, 8)" not in body, body
    css = _CSS.read_text(encoding="utf-8")
    rule = css[css.index(".bm-fb-name {"):]
    rule = rule[:rule.index("}")]
    assert "var(--fs-xs)" in rule, rule


def test_touched_files_are_ascii_and_lf():
    for path in (_JS, _CSS, Path(__file__)):
        raw = path.read_bytes()
        assert all(b < 0x80 for b in raw), path.name
        assert b"\r" not in raw, path.name
