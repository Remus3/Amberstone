"""
tests/snapshot_panels/test_build_owned_next_s144u605.py
S144-U-605 (s144 uiux): the Daemon Slayer build rows' owned check reads at
the type floor, and the fallback tile carries the owned and next-buy
channels an icon does.

THE DEFECTS (S144-U-604 FUTURE (a) and (b)).
(a) web/js/panels/active_match.js _dsIcon marks an owned pick with a check
glyph (.bm-check, web/css/panels/build_module.css) at `font-size: 11px`,
under --fs-xs (web/css/tokens.css, 16 px) with no documented exception, at
top 14 px on a 0.6 black backing (the green ink holds under 4.5:1 there
over a white icon pixel). On a fallback tile (no item id, or both icon
paths 404, S144-U-604) the check sits on the centred monogram.
(b) The owned greying (.bm-owned img: opacity + grayscale) and the next-buy
outline (.bm-next img: 2px #6cf) both target `img`, so a fallback tile
shows neither: the next buy and an owned item read like any other pick.

THE FIX. The check reads at --fs-xs on a 24 px band centred on the 44 px
icon (top 10 px, as the S144-U-602 state band and the S144-U-601 OWNED
band), on a 0.8 black backing. An owned cell is banded (.bm-banded), so on
a fallback tile the check takes the top row and the monogram the bottom
row (S144-U-604 layout). The fallback tile of the next buy draws the same
2 px #6cf outline as an icon; an owned tile's monogram drops to --text-dim,
dimmer than an unowned one yet AA on the tile in every theme.

Headless: the S144-U-603 / U-604 setup (the sr ui_mock fixture, the real
DDragon recipes, /api/build-plan marking the picks), with Infinity Edge
(3031) also owned, so the live row reads IE owned, Phantom Dancer the next
buy. Two icon modes: icons served (the mock server's stand-in PNG) and
every icon request answered 404 (every pick draws the fallback tile).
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
    _lum,
    _overlap,
    _rgba,
)
from tests.snapshot_panels.test_overlay_build_grown_fit import _DS_PREVIEW

_REPO = Path(__file__).resolve().parents[2]
_JS = _REPO / "web" / "js" / "panels" / "active_match.js"
_CSS = _REPO / "web" / "css" / "panels" / "build_module.css"
_SHEET = "*, *::before, *::after { transition: none !important; }"
_THEMES = ["", "terminal", "ember", "bloodmoon", "moonlit", "arcane"]

_OWNED = (("1038", "B. F. Sword"), ("3035", "Last Whisper"),
          ("3031", "Infinity Edge"))

# (surface, viewport, query, icons served)
_CASES = []
for _icons in (True, False):
    for _s, _vp, _q in (
            ("dash", (1920, 920), "/?ui_mock=1&mode=sr#active-match"),
            ("dash", (923, 1280), "/?ui_mock=1&mode=sr#active-match"),
            ("overlay", (1920, 1080), "/?ui_mock=1&mode=sr&overlay=1"),
            ("overlay", (2560, 1440),
             "/?ui_mock=1&mode=sr&overlay=1&ovscale=1.333")):
        _CASES.append((_s, _vp, _q, _icons))
_IDS = [f"{'icon' if i else 'fallback'}-{s}-{v[0]}x{v[1]}"
        for s, v, _q, i in _CASES]


def _fixture_body():
    # Every inventory channel of the fixture gains the owned items, as in
    # the S144-U-603 setup, plus Infinity Edge (a live pick).
    data = json.loads(_FIXTURE.read_text(encoding="utf-8"))
    lc = data["liveclient"]
    lc["owned_item_ids"] = list(lc["owned_item_ids"]) + [i for i, _n in _OWNED]
    lc["owned_items"] = list(lc["owned_items"]) + [n for _i, n in _OWNED]
    data["coach"]["items"] = list(data["coach"]["items"]) + [
        n for _i, n in _OWNED]
    me = lc["activePlayer"]["summonerName"]
    player = next(p for p in lc["allPlayers"] if p["summonerName"] == me)
    slot = max((i.get("slot", 0) for i in player["items"]), default=-1)
    for n, (iid, _name) in enumerate(_OWNED):
        player["items"].append({"itemID": int(iid), "slot": slot + 1 + n})
    return json.dumps(data)


_READ = """(themes) => {
  const fsxs = parseFloat(getComputedStyle(document.documentElement)
    .getPropertyValue('--fs-xs')) || 0;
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
  const strips = [...document.querySelectorAll('#am-build-body .bm-strip')];
  const cells = [];
  strips.forEach((s, si) => {
    const live = !!s.closest('.bm-live');
    [...s.children].forEach((c) => {
      const img = c.querySelector('img');
      const tile = c.querySelector('.bm-fb');
      const mono = tile ? tile.querySelector('.bm-fb-name') : null;
      const ck = c.querySelector('.bm-check');
      const band = c.querySelector('.bm-state');
      const face = img || tile;
      const fcs = face ? getComputedStyle(face) : null;
      const out = {
        strip: si, live: live,
        owned: c.classList.contains('bm-owned'),
        next: c.classList.contains('bm-next'),
        imgs: c.querySelectorAll('img').length,
        face: face ? box(face.getBoundingClientRect()) : null,
        face_outline: fcs ? [fcs.outlineStyle, parseFloat(fcs.outlineWidth),
                             srgb(fcs.outlineColor)] : null,
        name: tile ? (tile.getAttribute('aria-label') || '')
                   : (img ? img.alt : ''),
        mono: null, check: null,
        band: band ? box(band.getBoundingClientRect()) : null,
      };
      if (mono) {
        const mcs = getComputedStyle(mono);
        out.mono = {text: (mono.textContent || '').trim(), box: txt(mono),
                    vis: mcs.visibility, fs: parseFloat(mcs.fontSize)};
      }
      if (ck) {
        const cs = getComputedStyle(ck);
        out.check = {box: box(ck.getBoundingClientRect()), text_box: txt(ck),
                     inline: ck.getAttribute('style') || '',
                     fs: parseFloat(cs.fontSize), fw: cs.fontWeight,
                     color: srgb(cs.color), bg: cs.backgroundColor,
                     sw: ck.scrollWidth, cw: ck.clientWidth,
                     text: ck.textContent};
      }
      cells.push(out);
    });
  });
  // Monogram ink per theme: the owned tile against an unowned one.
  const ownedMono = document.querySelector(
    '#am-build-body .bm-owned .bm-fb-name');
  const plainMono = document.querySelector(
    '#am-build-body .bm-strip > :not(.bm-owned) .bm-fb-name');
  const root = document.documentElement;
  const keep = root.getAttribute('data-theme');
  const ink = [];
  if (ownedMono && plainMono) {
    for (const t of themes) {
      if (t) root.setAttribute('data-theme', t);
      else root.removeAttribute('data-theme');
      ink.push({theme: t || 'hextech',
                owned: srgb(getComputedStyle(ownedMono).color),
                plain: srgb(getComputedStyle(plainMono).color),
                tile: srgb(getComputedStyle(
                  ownedMono.closest('.bm-fb')).backgroundColor)});
    }
    if (keep === null) root.removeAttribute('data-theme');
    else root.setAttribute('data-theme', keep);
  }
  return {fsxs: fsxs, cells: cells, ink: ink};
}"""


def _measure(mock_server, pw_browser, case):
    _surface, vp, query, icons = case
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
               _fulfil_with(_fixture_body()))
    wait_icons = "true" if icons else (
        "document.querySelectorAll('#am-build-body .bm-strip img')"
        ".length === 0")
    try:
        page.goto(mock_server.url + query, wait_until="domcontentloaded",
                  timeout=15_000)
        # Wait for the SWAP band, the two counts, the owned check and (in
        # fallback mode) no icon left.
        clock.wait(
            """() => {
              const s = document.querySelector(
                '#am-build-body .bm-live .bm-strip');
              if (!s || s.children.length < 5) return false;
              const kids = [...s.querySelectorAll(':scope > * > *')];
              return kids.some((k) => (k.textContent || '').trim() === 'SWAP')
                && s.querySelectorAll('.bm-pip').length >= 2
                && s.querySelectorAll('.bm-check').length >= 1
                && (""" + wait_icons + """);
            }""",
            timeout=20_000)
        page.add_style_tag(content=_SHEET)
        # The overlay layout observer re-places the field 150 ms after a render.
        page.wait_for_timeout(500)
        got = page.evaluate(_READ, _THEMES)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    assert got and got["cells"], "no build row rendered"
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


def _live(got):
    return [c for c in got["cells"] if c["live"]]


def _owned(got):
    out = [c for c in got["cells"] if c["owned"]]
    # Never vacuous: the live row's Infinity Edge at least.
    assert any(c["live"] for c in out), got["cells"]
    return out


@pytest.mark.parametrize("case", _CASES, ids=_IDS)
def test_premise_ie_owned_and_pd_the_next_buy(
        case, measured, mock_server, pw_browser):
    got = _get(measured, mock_server, pw_browser, case)
    live = _live(got)
    assert len(live) == 5, live
    assert live[0]["name"] == "Infinity Edge" and live[0]["owned"], live[0]
    assert live[1]["name"] == "Phantom Dancer" and live[1]["next"], live[1]
    assert sum(1 for c in live if c["next"]) == 1, live
    for c in got["cells"]:
        assert bool(c["check"]) == c["owned"], c
        assert (c["imgs"] > 0) == case[3], c


@pytest.mark.parametrize("case", _CASES, ids=_IDS)
def test_the_owned_check_reads_at_the_type_floor(
        case, measured, mock_server, pw_browser):
    got = _get(measured, mock_server, pw_browser, case)
    assert got["fsxs"] >= 16, got["fsxs"]
    for c in _owned(got):
        ck = c["check"]
        assert "font-size" not in ck["inline"], ck
        assert ck["fs"] >= got["fsxs"] - 0.01, (
            f"{case[0]} {case[1]}: the check computes {ck['fs']}px"
            f" under --fs-xs {got['fsxs']}px")
        assert int(ck["fw"]) >= 700, ck
        assert ck["sw"] <= ck["cw"], ck
        # The glyph and its band stay on the icon face (the band spans the
        # 48px cell, 2px either side of the 44px face, scaled by ovscale).
        side = 2 * c["face"]["width"] / 44 + 0.5
        for part in (ck["box"], ck["text_box"]):
            assert part["top"] >= c["face"]["top"] - 0.5, (part, c)
            assert part["bottom"] <= c["face"]["bottom"] + 0.5, (part, c)
            assert part["left"] >= c["face"]["left"] - side, (part, c)
            assert part["right"] <= c["face"]["right"] + side, (part, c)


@pytest.mark.parametrize("case", _CASES, ids=_IDS)
def test_the_owned_check_holds_aa_over_a_white_icon_pixel(
        case, measured, mock_server, pw_browser):
    got = _get(measured, mock_server, pw_browser, case)
    for c in _owned(got):
        ck = c["check"]
        r, gr, b, a = _rgba(ck["bg"])
        # The backing composited over a white icon pixel, the worst case.
        bg = [v * a + 255 * (1 - a) for v in (r, gr, b)]
        lf, lb = _lum(ck["color"]), _lum(bg)
        ratio = (max(lf, lb) + 0.05) / (min(lf, lb) + 0.05)
        assert ratio >= 4.5, f"check {ck['color']} on {ck['bg']}: {ratio:.2f}"


@pytest.mark.parametrize("case", [c for c in _CASES if not c[3]],
                         ids=[i for c, i in zip(_CASES, _IDS) if not c[3]])
def test_the_owned_tile_monogram_clears_the_check(
        case, measured, mock_server, pw_browser):
    got = _get(measured, mock_server, pw_browser, case)
    for c in _owned(got):
        m = c["mono"]
        assert m and m["vis"] == "visible" and m["text"], c
        assert m["fs"] >= got["fsxs"] - 0.01, m
        assert not _overlap(m["box"], c["check"]["box"]), c
        assert m["box"]["bottom"] <= c["face"]["bottom"] + 0.5, c


@pytest.mark.parametrize("case", _CASES, ids=_IDS)
def test_the_next_buy_is_outlined_on_an_icon_and_a_tile_alike(
        case, measured, mock_server, pw_browser):
    got = _get(measured, mock_server, pw_browser, case)
    nexts = [c for c in got["cells"] if c["next"]]
    assert nexts, got["cells"]
    for c in nexts:
        style, width, color = c["face_outline"]
        # 2px authored; the overlay's ovscale zoom computes it at 1.5px.
        assert style == "solid" and width >= 1.5, c
        assert color[:3] == [102, 204, 255], c
    # Only the next buy is outlined.
    for c in got["cells"]:
        if not c["next"]:
            assert c["face_outline"][0] == "none", c


@pytest.mark.parametrize("case", [c for c in _CASES if not c[3]][:1],
                         ids=[i for c, i in zip(_CASES, _IDS) if not c[3]][:1])
def test_the_owned_tile_ink_dims_yet_holds_aa_in_every_theme(
        case, measured, mock_server, pw_browser):
    got = _get(measured, mock_server, pw_browser, case)
    assert len(got["ink"]) == len(_THEMES), got["ink"]

    def ratio(fg, bg):
        lf, lb = _lum(fg), _lum(bg)
        return (max(lf, lb) + 0.05) / (min(lf, lb) + 0.05)

    for row in got["ink"]:
        assert row["tile"][3] == 1.0, row
        owned = ratio(row["owned"], row["tile"])
        plain = ratio(row["plain"], row["tile"])
        assert owned >= 4.5, (row, owned)
        # Dimmer than an unowned tile's monogram: the owned channel.
        assert owned < plain - 1.0, (row, owned, plain)


def test_source_rules():
    css = _CSS.read_text(encoding="utf-8")
    rule = css[css.index(".bm-check {"):]
    rule = rule[:rule.index("}")]
    assert "var(--fs-xs)" in rule, rule
    assert "11px" not in rule, rule
    assert ".bm-next .bm-fb" in css
    assert ".bm-owned .bm-fb-name" in css


def test_touched_files_are_ascii_and_lf():
    for path in (_JS, _CSS, Path(__file__)):
        raw = path.read_bytes()
        assert all(b < 0x80 for b in raw), path.name
        assert b"\r" not in raw, path.name
