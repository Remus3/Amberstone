"""
tests/snapshot_panels/test_build_next_tile_s144u611.py
S144-U-611 (s144 uiux): the Daemon Slayer row's unowned `next`-state pick
draws the plan stroke and the next-buy outline on a fallback tile as its
icon does (S144-U-606 FUTURE (a)).

S144-U-606 pinned the tile's plan-colour stroke for swap and partial only:
its setup owns Infinity Edge, so no pick is in the `next` state. `next`
takes the same _BUILD_PLAN_BADGE path in web/js/panels/active_match.js
_dsIcon (planTile), and the same cell is also the row's next buy
(.bm-next, the S144-U-605 #6cf outline). Both channels share the hue, so
this pins that they stack on the tile as on the icon: the 2px stroke
(tile: 1px border plus a 1px inset ring, S144-U-606), then the 1px offset,
then the 2px outline, inside the 8px strip gap, on the next pick only.

Headless, two owned sets on the sr ui_mock fixture with the real DDragon
recipes and /api/build-plan marking the picks next / swap / partial /
future (the S144-U-603 plan):
- "counted": B. F. Sword and Last Whisper owned (the S144-U-603 setup).
  Infinity Edge is the next pick with a 1/3 count, so its tile's monogram
  is hidden (band and count fill both rows, S144-U-604).
- "plain": Last Whisper only. Infinity Edge has no owned component, so its
  tile's monogram shows on the bottom row under the NEXT band and must sit
  inside the stroke, clear of the band.
Icons served (the mock server's stand-in PNG) and every icon answered 404.
"""
import json
from pathlib import Path

import pytest

from tests.snapshot_panels._repaint_clock import RepaintClock
from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_build_recipe_pip_s144u603 import (
    _FIXTURE,
    _ITEMS,
    _PLAN,
    _fulfil_with,
    _overlap,
)
from tests.snapshot_panels.test_overlay_build_grown_fit import _DS_PREVIEW

_REPO = Path(__file__).resolve().parents[2]
_JS = _REPO / "web" / "js" / "panels" / "active_match.js"
_CSS = _REPO / "web" / "css" / "panels" / "build_module.css"
_SHEET = "*, *::before, *::after { transition: none !important; }"

_NEXT_RGB = [102, 204, 255]  # _BUILD_PLAN_BADGE.next.color, and .bm-next #6cf
_NEXT = "Infinity Edge"

_OWNED = {
    "counted": (("1038", "B. F. Sword"), ("3035", "Last Whisper")),
    "plain": (("3035", "Last Whisper"),),
}
# Owned-component counts the row must show per setup (the wait condition).
_PIPS = {"counted": 3, "plain": 1}

_SURFACES = (
    ("dash", (1920, 920), "/?ui_mock=1&mode=sr#active-match"),
    ("dash", (923, 1280), "/?ui_mock=1&mode=sr#active-match"),
    ("overlay", (1920, 1080), "/?ui_mock=1&mode=sr&overlay=1"),
    ("overlay", (2560, 1440), "/?ui_mock=1&mode=sr&overlay=1&ovscale=1.333"),
)
# (setup, surface, viewport, query, icons served)
_CASES = []
for _setup in ("counted", "plain"):
    for _icons in (True, False):
        for _s, _vp, _q in _SURFACES:
            _CASES.append((_setup, _s, _vp, _q, _icons))
_IDS = [f"{st}-{'icon' if i else 'fallback'}-{s}-{v[0]}x{v[1]}"
        for st, s, v, _q, i in _CASES]


def _fixture_body(setup):
    # Every inventory channel of the fixture gains the owned items, as in
    # the S144-U-603 setup.
    owned = _OWNED[setup]
    data = json.loads(_FIXTURE.read_text(encoding="utf-8"))
    lc = data["liveclient"]
    lc["owned_item_ids"] = list(lc["owned_item_ids"]) + [i for i, _n in owned]
    lc["owned_items"] = list(lc["owned_items"]) + [n for _i, n in owned]
    data["coach"]["items"] = list(data["coach"]["items"]) + [
        n for _i, n in owned]
    me = lc["activePlayer"]["summonerName"]
    player = next(p for p in lc["allPlayers"] if p["summonerName"] == me)
    slot = max((i.get("slot", 0) for i in player["items"]), default=-1)
    for n, (iid, _name) in enumerate(owned):
        player["items"].append({"itemID": int(iid), "slot": slot + 1 + n})
    return json.dumps(data)


_READ = """() => {
  const box = (r) => ({left: r.left, right: r.right, top: r.top,
                       bottom: r.bottom, width: r.width, height: r.height});
  const txt = (el) => {
    const rg = document.createRange();
    rg.selectNodeContents(el);
    return box(rg.getBoundingClientRect());
  };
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
  const strip = document.querySelector('#am-build-body .bm-live .bm-strip');
  const cells = [...strip.children].map((c) => {
    const img = c.querySelector('img');
    const tile = c.querySelector('.bm-fb');
    const face = img || tile;
    const fcs = getComputedStyle(face);
    const mono = tile ? tile.querySelector('.bm-fb-name') : null;
    const band = c.querySelector('.bm-state');
    const pip = c.querySelector('.bm-pip');
    const radial = c.matches('[data-radial-item]') ? c
      : c.querySelector('[data-radial-item]');
    const out = {
      name: tile ? (tile.getAttribute('aria-label') || '') : img.alt,
      tag: face.tagName.toLowerCase(),
      next: c.classList.contains('bm-next'),
      owned: c.classList.contains('bm-owned'),
      cell: box(c.getBoundingClientRect()),
      band_state: band ? band.getAttribute('data-bm-state') : '',
      band: band ? box(band.getBoundingClientRect()) : null,
      band_ink: band ? srgb(getComputedStyle(band).color) : null,
      pip: pip ? (pip.textContent || '').trim() : '',
      face: box(face.getBoundingClientRect()),
      bw: [fcs.borderTopWidth, fcs.borderRightWidth, fcs.borderBottomWidth,
           fcs.borderLeftWidth].map(parseFloat),
      bs: [fcs.borderTopStyle, fcs.borderRightStyle, fcs.borderBottomStyle,
           fcs.borderLeftStyle],
      bc: srgb(fcs.borderTopColor),
      outline: [fcs.outlineStyle, parseFloat(fcs.outlineWidth),
                parseFloat(fcs.outlineOffset), srgb(fcs.outlineColor)],
      shadow: null,
      label: radial ? (radial.getAttribute('aria-label') || '') : '',
      mono: null,
    };
    const bsh = fcs.boxShadow;
    if (bsh && bsh !== 'none') {
      const m = bsh.match(/^(rgba?\\([^)]*\\))\\s+(.*)$/);
      const lens = m ? m[2].replace('inset', '').trim().split(/\\s+/)
        .map(parseFloat) : [];
      out.shadow = {raw: bsh, inset: / inset$/.test(bsh),
                    rgb: m ? srgb(m[1]).slice(0, 3) : null,
                    offset_blur: lens.slice(0, 3),
                    spread: lens.length > 3 ? lens[3] : 0};
    }
    if (mono) {
      const mcs = getComputedStyle(mono);
      out.mono = {text: (mono.textContent || '').trim(), box: txt(mono),
                  vis: mcs.visibility, sw: tile.scrollWidth,
                  cw: tile.clientWidth};
    }
    return out;
  });
  // The overlay's ovscale zoom (set on an ancestor): authored px to
  // layout px. null when the engine lacks currentCSSZoom.
  const zoom = typeof strip.currentCSSZoom === 'number'
    ? strip.currentCSSZoom : null;
  return {cells: cells, gap: parseFloat(getComputedStyle(strip).columnGap),
          zoom: zoom};
}"""


def _measure(mock_server, pw_browser, case):
    setup, _surface, vp, query, icons = case
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": vp[0], "height": vp[1]})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    clock = RepaintClock(page)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    # String-glob matchers, one call each (RM-1506).
    if not icons:
        page.route("**/data/ddragon/**",
                   _fulfil_with("", status=404, ctype="text/plain"))
        page.route("https://ddragon.leagueoflegends.com/**",
                   _fulfil_with("", status=404, ctype="text/plain"))
    page.route("**/api/ds-preview", _fulfil_with(json.dumps(_DS_PREVIEW)))
    page.route("**/api/build-plan", _fulfil_with(json.dumps(_PLAN)))
    page.route("**/api/dictionary/items", _fulfil_with(json.dumps(_ITEMS)))
    page.route("**/data/ui_mock/active_match_sr.json*",
               _fulfil_with(_fixture_body(setup)))
    wait_icons = "true" if icons else (
        "document.querySelectorAll('#am-build-body .bm-strip img')"
        ".length === 0")
    try:
        page.goto(mock_server.url + query, wait_until="domcontentloaded",
                  timeout=15_000)
        # Wait for the NEXT and SWAP bands, the setup's counts and (in
        # fallback mode) no icon left.
        clock.wait(
            """(pips) => {
              const s = document.querySelector(
                '#am-build-body .bm-live .bm-strip');
              if (!s || s.children.length < 5) return false;
              const words = [...s.querySelectorAll('.bm-state')]
                .map((k) => (k.textContent || '').trim());
              return words.includes('NEXT') && words.includes('SWAP')
                && s.querySelectorAll('.bm-pip').length >= pips
                && (""" + wait_icons + """);
            }""",
            arg=_PIPS[setup], timeout=20_000)
        page.add_style_tag(content=_SHEET)
        # The overlay layout observer re-places the field 150 ms after a render.
        page.wait_for_timeout(500)
        got = page.evaluate(_READ)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    assert got and got["cells"], "no live build row rendered"
    assert got["zoom"], "no currentCSSZoom in this engine"
    if "ovscale" in query:
        assert got["zoom"] > 1.2, got["zoom"]
    else:
        assert got["zoom"] == pytest.approx(1.0), got["zoom"]
    return got


@pytest.fixture(scope="module")
def measured():
    return {}


def _get(measured, mock_server, pw_browser, case):
    # A failed measurement is kept too, so a red case costs one page load.
    if case not in measured:
        try:
            measured[case] = _measure(mock_server, pw_browser, case)
        except Exception as exc:  # noqa: BLE001 - re-raised per test below
            measured[case] = exc
    if isinstance(measured[case], Exception):
        raise measured[case]
    return measured[case]


def _cells(got):
    return {c["name"]: c for c in got["cells"]}


@pytest.mark.parametrize("case", _CASES, ids=_IDS)
def test_premise_ie_is_the_unowned_next_pick_and_the_next_buy(
        case, measured, mock_server, pw_browser):
    got = _get(measured, mock_server, pw_browser, case)
    cells = _cells(got)
    assert _NEXT in cells, list(cells)
    ie = cells[_NEXT]
    want_tag = "img" if case[4] else "div"
    assert all(c["tag"] == want_tag for c in got["cells"]), got["cells"]
    assert ie["band_state"] == "next", ie
    assert not ie["owned"], ie
    assert ie["next"], ie
    # One next-state pick and one next buy on the row, the same cell.
    assert [c["name"] for c in got["cells"] if c["band_state"] == "next"] \
        == [_NEXT], got["cells"]
    assert [c["name"] for c in got["cells"] if c["next"]] == [_NEXT], \
        got["cells"]
    # The setup's count channel on IE: 1/3 counted, none plain.
    assert ie["pip"] == ("1/3" if case[0] == "counted" else ""), ie
    # The radial names the next buy.
    assert "next buy" in ie["label"], ie


@pytest.mark.parametrize("case", _CASES, ids=_IDS)
def test_the_next_pick_draws_the_next_hue_stroke_on_an_icon_and_a_tile(
        case, measured, mock_server, pw_browser):
    got = _get(measured, mock_server, pw_browser, case)
    ie = _cells(got)[_NEXT]
    assert all(s == "solid" for s in ie["bs"]), ie
    assert ie["bc"][:3] == _NEXT_RGB, ie
    spread = 0.0
    if ie["tag"] == "div":
        # The tile keeps a 1px border and adds a 1px inset ring (S144-U-606).
        assert all(w <= 1.01 for w in ie["bw"]), ie
        sh = ie["shadow"]
        assert sh and sh["inset"] and sh["rgb"] == _NEXT_RGB, ie
        assert sh["offset_blur"] == [0, 0, 0], ie
        spread = sh["spread"]
        assert spread > 0, ie
    # 2px authored; the overlay's ovscale zoom computes 1.5px.
    assert all(w + spread >= 1.5 for w in ie["bw"]), ie
    # The band word shares the hue.
    assert ie["band_ink"][:3] == _NEXT_RGB, ie


@pytest.mark.parametrize("case", _CASES, ids=_IDS)
def test_the_next_buy_outline_stacks_outside_the_stroke_on_the_next_pick_only(
        case, measured, mock_server, pw_browser):
    got = _get(measured, mock_server, pw_browser, case)
    cells = got["cells"]
    for c in cells:
        style, width, offset, rgb = c["outline"]
        if c["name"] != _NEXT:
            assert style == "none" or width == 0, c
            continue
        assert style == "solid", c
        assert width >= 1.5, c
        assert offset > 0, c
        assert rgb[:3] == _NEXT_RGB, c
    # The outline's outer edge stays in this cell's half of the strip gap,
    # so it never paints on a neighbour's face.
    ie = next(c for c in cells if c["name"] == _NEXT)
    style, width, offset, _rgb = ie["outline"]
    reach = (width + offset) * got["zoom"]
    half_gap = got["gap"] * got["zoom"] / 2.0
    f = ie["face"]
    ring = {"left": f["left"] - reach, "right": f["right"] + reach,
            "top": f["top"] - reach, "bottom": f["bottom"] + reach}
    assert ring["left"] >= ie["cell"]["left"] - half_gap - 0.5, (ie, ring)
    assert ring["right"] <= ie["cell"]["right"] + half_gap + 0.5, (ie, ring)
    for c in cells:
        if c["name"] == _NEXT:
            continue
        assert not _overlap(ring, c["face"]), (ie, c)


@pytest.mark.parametrize("case", _CASES, ids=_IDS)
def test_the_next_tile_is_the_icon_size(
        case, measured, mock_server, pw_browser):
    # The 1px border plus inset ring keeps the tile's box the icon's box:
    # no cell or row moves when an icon fails (no reflow on data absence).
    got = _get(measured, mock_server, pw_browser, case)
    ie = _cells(got)[_NEXT]
    side = 44.0 * got["zoom"]
    assert ie["face"]["width"] == pytest.approx(side, abs=0.6), (ie, side)
    assert ie["face"]["height"] == pytest.approx(side, abs=0.6), (ie, side)


_FALLBACK = [c for c in _CASES if not c[4]]
_FALLBACK_IDS = [i for c, i in zip(_CASES, _IDS) if not c[4]]


@pytest.mark.parametrize("case", _FALLBACK, ids=_FALLBACK_IDS)
def test_the_next_tile_monogram_keeps_its_row_inside_the_stroke(
        case, measured, mock_server, pw_browser):
    got = _get(measured, mock_server, pw_browser, case)
    ie = _cells(got)[_NEXT]
    m = ie["mono"]
    assert m, ie
    assert m["sw"] <= m["cw"], ie
    if case[0] == "counted":
        # Band and count fill both rows: the monogram is hidden (S144-U-604);
        # the tile still names the item to assistive tech.
        assert m["vis"] == "hidden", ie
        assert ie["name"] == _NEXT, ie
        return
    assert m["vis"] == "visible", ie
    assert m["text"] == "IE", ie
    # The line box sits inside the tile's 1px border (zoomed) and clear of
    # the band. It may share the 1px inset ring's row: the band's 24px row,
    # the 18px line and the 2px stroke fill the 44px tile exactly
    # (S144-U-606: the monogram paints over the ring; a 2px border would
    # lift it into the band).
    inset = 1.0 * got["zoom"]
    f = ie["face"]
    assert m["box"]["top"] >= f["top"] + inset - 0.5, ie
    assert m["box"]["bottom"] <= f["bottom"] - inset + 0.5, ie
    assert m["box"]["left"] >= f["left"] + inset - 0.5, ie
    assert m["box"]["right"] <= f["right"] - inset + 0.5, ie
    assert not _overlap(m["box"], ie["band"]), ie


def test_source_rules():
    js = _JS.read_text(encoding="utf-8")
    body = js[js.index("function _dsIcon("):]
    body = body[:body.index("\nfunction ")]
    # The next-state stroke comes from the one plan-colour source on both
    # fallback paths, and the next buy is flagged on the cell.
    assert body.count("planTile(_dsIconFallback(") == 2, body
    assert 'classList.add("bm-next")' in body, body
    badge = js[js.index("const _BUILD_PLAN_BADGE = {"):]
    badge = badge[:badge.index("};")]
    assert "next:" in badge and "#6cf" in badge.lower(), badge
    css = _CSS.read_text(encoding="utf-8")
    rule = css[css.index(".bm-next .bm-fb {"):]
    rule = rule[:rule.index("}")]
    assert "#6cf" in rule and "outline:" in rule, rule


def test_touched_files_are_ascii_and_lf():
    raw = Path(__file__).read_bytes()
    assert all(b < 0x80 for b in raw), Path(__file__).name
    assert b"\r" not in raw, Path(__file__).name
