"""
tests/snapshot_panels/test_build_plan_tile_s144u606.py
S144-U-606 (s144 uiux): the Daemon Slayer fallback tile carries the
build-plan channels an icon does.

THE DEFECTS (S144-U-605 FUTURE (a) and (b)).
(a) web/js/panels/active_match.js _dsIcon dims a `future`-state pick's icon
to 0.45 opacity inline. Its fallback tile (no item id, or both icon paths
404, S144-U-604) is not dimmed: a planned-for-later pick reads like an
unplanned one.
(b) _dsIcon draws a next / swap / partial pick's icon with a 2px border in
the plan colour (_BUILD_PLAN_BADGE.color) inline. Its fallback tile keeps
the 1px --border of web/css/panels/build_module.css .bm-fb, so the only
plan cue left on the tile is the band word.

THE FIX. A banded plan tile draws the icon's 2px stroke in the same plan
colour (inline, from _BUILD_PLAN_BADGE, the one source): its 1px border
in the plan colour plus a 1px inset ring. A 2px border shrinks the
content box and lifts the bottom-row monogram 1px into the band's row
(measured on the first build of this slice). A future tile
(.bm-future) draws a dashed border and drops its monogram to --text-dim:
dimmer than an unplanned tile's monogram, yet AA on the tile in every
theme (the icon's 0.45 opacity would take the tile's only visible name
under 4.5:1). The monogram keeps its S144-U-604 row clear of the band.

Headless: the S144-U-605 setup (the sr ui_mock fixture, real DDragon
recipes, /api/build-plan, Infinity Edge owned), so the live row reads
Infinity Edge owned, Phantom Dancer swap (and the next buy), Lord
Dominik's Regards partial, Bloodthirster future and Rapid Firecannon
unplanned. Icons served (the mock server's stand-in PNG) and every icon
answered 404.
"""
from pathlib import Path

import pytest

import tests.snapshot_panels.test_build_owned_next_s144u605 as m605
from tests.snapshot_panels.test_build_owned_next_s144u605 import (
    _CASES,
    _IDS,
    _THEMES,
)
from tests.snapshot_panels.test_build_owned_next_s144u605 import (
    _measure as _measure605,
)
from tests.snapshot_panels.test_build_recipe_pip_s144u603 import (
    _lum,
    _overlap,
)

_REPO = Path(__file__).resolve().parents[2]
_JS = _REPO / "web" / "js" / "panels" / "active_match.js"
_CSS = _REPO / "web" / "css" / "panels" / "build_module.css"

# _BUILD_PLAN_BADGE colours (active_match.js) as sRGB.
_PLAN_RGB = {"next": [102, 204, 255], "swap": [245, 158, 11],
             "partial": [154, 160, 181]}
# Expected live-row plan state per item (S144-U-603 _PLAN; IE is owned,
# so it carries no plan badge).
_STATE = {"Infinity Edge": "owned", "Phantom Dancer": "swap",
          "Lord Dominik's Regards": "partial", "Bloodthirster": "future",
          "Rapid Firecannon": ""}

_FALLBACK = [c for c in _CASES if not c[3]]
_FALLBACK_IDS = [i for c, i in zip(_CASES, _IDS) if not c[3]]

_READ = """(themes) => {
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
    const out = {
      name: tile ? (tile.getAttribute('aria-label') || '') : img.alt,
      tag: face.tagName.toLowerCase(),
      future: c.classList.contains('bm-future'),
      band_state: band ? band.getAttribute('data-bm-state') : '',
      band: band ? box(band.getBoundingClientRect()) : null,
      band_ink: band ? srgb(getComputedStyle(band).color) : null,
      face: box(face.getBoundingClientRect()),
      bw: [fcs.borderTopWidth, fcs.borderRightWidth, fcs.borderBottomWidth,
           fcs.borderLeftWidth].map(parseFloat),
      bs: [fcs.borderTopStyle, fcs.borderRightStyle, fcs.borderBottomStyle,
           fcs.borderLeftStyle],
      bc: srgb(fcs.borderTopColor),
      shadow: null,
      opacity: parseFloat(fcs.opacity),
      mono: null,
    };
    // One computed box-shadow: "<color> <x> <y> <blur> <spread> inset".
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
                  vis: mcs.visibility, ink: srgb(mcs.color),
                  sw: tile.scrollWidth, cw: tile.clientWidth};
    }
    return out;
  });
  // Monogram ink per theme: the future tile against the unplanned one.
  const tileOf = (n) => [...strip.querySelectorAll('.bm-fb')].find(
    (t) => t.getAttribute('aria-label') === n);
  const fut = tileOf('Bloodthirster');
  const plain = tileOf('Rapid Firecannon');
  const root = document.documentElement;
  const keep = root.getAttribute('data-theme');
  const ink = [];
  if (fut && plain) {
    for (const t of themes) {
      if (t) root.setAttribute('data-theme', t);
      else root.removeAttribute('data-theme');
      ink.push({theme: t || 'hextech',
                future: srgb(getComputedStyle(
                  fut.querySelector('.bm-fb-name')).color),
                plain: srgb(getComputedStyle(
                  plain.querySelector('.bm-fb-name')).color),
                tile: srgb(getComputedStyle(fut).backgroundColor)});
    }
    if (keep === null) root.removeAttribute('data-theme');
    else root.setAttribute('data-theme', keep);
  }
  return {cells: cells, ink: ink};
}"""


def _measure(mock_server, pw_browser, case):
    # The S144-U-605 page setup (routes, fixture, waits), with this slice's
    # own read: _measure605 evaluates its module's _READ at call time, so it
    # is swapped in for the call and restored after.
    keep = m605._READ
    m605._READ = _READ
    try:
        got = _measure605(mock_server, pw_browser, case)
    finally:
        m605._READ = keep
    assert got["cells"], "no live build row rendered"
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


def _by_name(got):
    return {c["name"]: c for c in got["cells"]}


@pytest.mark.parametrize("case", _CASES, ids=_IDS)
def test_premise_every_plan_state_is_on_the_live_row(
        case, measured, mock_server, pw_browser):
    got = _get(measured, mock_server, pw_browser, case)
    cells = _by_name(got)
    assert set(cells) == set(_STATE), list(cells)
    want_tag = "img" if case[3] else "div"
    for name, state in _STATE.items():
        c = cells[name]
        assert c["tag"] == want_tag, c
        if state in _PLAN_RGB:
            assert c["band_state"] == state, c
        else:
            assert c["band_state"] == "", c


@pytest.mark.parametrize("case", _CASES, ids=_IDS)
def test_a_banded_pick_draws_the_plan_border_on_an_icon_and_a_tile_alike(
        case, measured, mock_server, pw_browser):
    got = _get(measured, mock_server, pw_browser, case)
    cells = _by_name(got)
    banded = [n for n, s in _STATE.items() if s in _PLAN_RGB]
    assert banded, _STATE
    for name in banded:
        c = cells[name]
        state = _STATE[name]
        assert all(s == "solid" for s in c["bs"]), (case, c)
        assert c["bc"][:3] == _PLAN_RGB[state], (case, c)
        # The visible stroke: the border plus any inset ring in the same
        # colour. 2px authored; the overlay's ovscale zoom computes 1.5px.
        spread = 0.0
        if c["tag"] == "div":
            # The tile keeps a 1px border (its content box, so the
            # monogram's row, does not move) and adds a 1px inset ring.
            assert all(w <= 1.01 for w in c["bw"]), (case, c)
            sh = c["shadow"]
            assert sh["inset"] and sh["rgb"] == _PLAN_RGB[state], (case, c)
            assert sh["offset_blur"] == [0, 0, 0], (case, c)
            spread = sh["spread"]
            assert spread > 0, (case, c)
        assert all(w + spread >= 1.5 for w in c["bw"]), (case, c)
        # The border and the band word share the plan hue.
        assert c["band_ink"][:3] == _PLAN_RGB[state], (case, c)


@pytest.mark.parametrize("case", _FALLBACK, ids=_FALLBACK_IDS)
def test_an_unplanned_tile_keeps_the_plain_border(
        case, measured, mock_server, pw_browser):
    got = _get(measured, mock_server, pw_browser, case)
    for name, state in _STATE.items():
        if state not in ("", "owned"):
            continue
        c = _by_name(got)[name]
        assert all(w <= 1.01 for w in c["bw"]), c
        assert all(s == "solid" for s in c["bs"]), c
        assert c["shadow"] is None, c


@pytest.mark.parametrize("case", _CASES, ids=_IDS)
def test_a_future_pick_reads_dimmed_on_an_icon_and_a_tile_alike(
        case, measured, mock_server, pw_browser):
    got = _get(measured, mock_server, pw_browser, case)
    cells = _by_name(got)
    fut = cells["Bloodthirster"]
    plain = cells["Rapid Firecannon"]
    assert fut["future"], fut
    assert not plain["future"], plain
    assert not any(c["future"] for n, c in cells.items()
                   if n != "Bloodthirster"), cells
    if case[3]:
        # The icon's own dim (unchanged).
        assert fut["opacity"] == pytest.approx(0.45, abs=0.01), fut
        return
    # The tile stays opaque (its monogram is the only visible name) and
    # dims by a dashed border and a dimmer monogram instead.
    assert fut["opacity"] == 1.0, fut
    assert all(s == "dashed" for s in fut["bs"]), fut
    assert fut["shadow"] is None, fut
    assert all(s == "solid" for s in plain["bs"]), plain
    assert fut["mono"]["ink"] != plain["mono"]["ink"], (fut, plain)


@pytest.mark.parametrize("case", _FALLBACK[:1], ids=_FALLBACK_IDS[:1])
def test_the_future_tile_ink_dims_yet_holds_aa_in_every_theme(
        case, measured, mock_server, pw_browser):
    got = _get(measured, mock_server, pw_browser, case)
    assert len(got["ink"]) == len(_THEMES), got["ink"]

    def ratio(fg, bg):
        lf, lb = _lum(fg), _lum(bg)
        return (max(lf, lb) + 0.05) / (min(lf, lb) + 0.05)

    for row in got["ink"]:
        assert row["tile"][3] == 1.0, row
        fut = ratio(row["future"], row["tile"])
        plain = ratio(row["plain"], row["tile"])
        assert fut >= 4.5, (row, fut)
        # Dimmer than an unplanned tile's monogram: the future channel.
        assert fut < plain - 1.0, (row, fut, plain)


@pytest.mark.parametrize("case", _FALLBACK, ids=_FALLBACK_IDS)
def test_the_monogram_keeps_its_row_inside_the_wider_border(
        case, measured, mock_server, pw_browser):
    got = _get(measured, mock_server, pw_browser, case)
    for c in got["cells"]:
        m = c["mono"]
        assert m, c
        assert m["sw"] <= m["cw"], c
        if m["vis"] != "visible":
            continue
        assert m["text"], c
        f = c["face"]
        assert m["box"]["top"] >= f["top"] - 0.5, c
        assert m["box"]["bottom"] <= f["bottom"] + 0.5, c
        assert m["box"]["left"] >= f["left"] - 0.5, c
        assert m["box"]["right"] <= f["right"] + 0.5, c
        if c["band"]:
            assert not _overlap(m["box"], c["band"]), c


def test_source_rules():
    js = _JS.read_text(encoding="utf-8")
    body = js[js.index("function _dsIcon("):]
    body = body[:body.index("\nfunction ")]
    assert 'classList.add("bm-future")' in body, "no .bm-future in _dsIcon"
    # Both fallback paths pass the tile through planTile, and its border
    # comes from the one colour source (_BUILD_PLAN_BADGE).
    assert body.count("planTile(_dsIconFallback(") == 2, body
    helper = body[body.index("const planTile"):]
    helper = helper[:helper.index("};")]
    assert "badge.color" in helper, helper
    css = _CSS.read_text(encoding="utf-8")
    assert ".bm-future .bm-fb {" in css
    assert ".bm-future .bm-fb-name {" in css
    rule = css[css.index(".bm-future .bm-fb-name {"):]
    rule = rule[:rule.index("}")]
    assert "var(--text-dim)" in rule, rule


def test_touched_files_are_ascii_and_lf():
    for path in (_JS, _CSS, Path(__file__)):
        raw = path.read_bytes()
        assert all(b < 0x80 for b in raw), path.name
        assert b"\r" not in raw, path.name
