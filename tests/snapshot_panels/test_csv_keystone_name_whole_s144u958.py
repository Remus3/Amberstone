"""
tests/snapshot_panels/test_csv_keystone_name_whole_s144u958.py
S144-U-958 (s144 lane uiux, cycle 895): the Champ Select build row reads
every live keystone name whole, in two lines, beside its disc.

THE DEFECT. web/css/panels/champ_select_view.css `.csv-build-rune-main`
(the keystone disc + name strip under each build row's badge) kept the
130 px width of the s214 v3 badge after the operator widened the badge
130 -> 200 px (2026-05-23 round 2). The badge rule still says the strip
"uses the same --csv-badge-w width, so its right edge aligns with the
badge's"; it did not. With the 30 px disc and the 8 px gap the name
column was 92 px, and `.csv-build-rune-tree-name` clips at two lines
(`height: 2.3em; overflow: hidden`). MEASURED headless before the fix
(?ui_mock=1&mode=aram#champ-select, every DDragon keystone, host face
Segoe UI, at 1920x920, 923x1280, 1440x900 and 1280x720 alike):
  - "Grasp of the Undying" wrapped to three lines, so "Undying" was cut
    whole (511 px of ink lost, text range 19 px under the clip edge);
  - "Stormraider's Surge": the word "Stormraider's" is 109 px in the
    92 px column (overflow-wrap normal), so its tail was cut sideways;
  - every two-line name lost 1-2 px of its last line's descenders (text
    range 0.6 px under the clip edge: "Glacial Augment", "Lethal Tempo").
The other 15 keystones read whole.

THE FIX. The strip takes the badge's 200 px (never more than its
column), so the name column is 162 px; and the name's clip box gains
0.15 em under the second line, given back by an equal negative margin
(the S144-U-957 pattern), so the two-line slot and the row keep their
size.

WHAT IS MEASURED, one build row per DDragon keystone
(data/meta/ddragon_runes.json, slot 0 of each tree), at the 1920x920
baseline and the 923x1280 companion window:
  - face-agnostic (the harness stub face, deterministic everywhere): the
    strip shares the 200 px badge's left and right edges; the name's
    margin box is the 2.3 em slot it was; a third line drawn in magenta
    paints nothing with the name's own overflow and does paint without
    it (the probe is not vacuous);
  - in the host face (a context on the unwrapped browser, so the host's
    own face draws real widths and descenders; web/ fetches no webfont
    since RM-2182, so no byte leaves the box): every name is at most two
    lines, no word runs past the column (scrollWidth <= clientWidth),
    every line's text range ends at or above the clip edge, and the name
    with its own overflow paints exactly what it paints with overflow
    visible, over its own columns from above it to under it (see _shot).
Every name here is a public rune name, never a player id (RM-906).
"""

from __future__ import annotations

import io

import pytest
from PIL import Image, ImageChops

from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_champ_select_bench_keyboard import _NO_MOTION
from tests.snapshot_panels.test_csv_keystone_name_column_s144u878 import (
    _ROW,
    _fixture,
    _keystones,
)

_VIEWPORTS = [(1920, 920), (923, 1280)]
_VP_IDS = [f"{w}x{h}" for w, h in _VIEWPORTS]
_NAME = ".csv-build-rune-tree-name"

_SETTLE = (
    "document.fonts.ready.then(() => new Promise((ok) =>"
    " requestAnimationFrame(() => requestAnimationFrame(ok))))"
)

# One row's name geometry: clip edge (padding-box bottom), each line's text
# range, scroll vs client width, line-height, margin-box height; plus the
# strip's and the badge's edges.
_GEOM = """([row, name]) => {
  const r = document.querySelectorAll(row)[name.i];
  const e = r.querySelector(name.sel);
  const cs = getComputedStyle(e);
  const b = e.getBoundingClientRect();
  const rg = document.createRange();
  rg.selectNodeContents(e);
  const tops = new Map();
  for (const q of rg.getClientRects()) {
    if (q.width < 1) continue;
    const k = Math.round(q.top);
    const prev = tops.get(k);
    tops.set(k, Math.max(prev === undefined ? -1e9 : prev, q.bottom));
  }
  const lines = [...tops.entries()].sort((a, c) => a[0] - c[0])
    .map(([t, bt]) => ({top: t, bottom: bt}));
  const m = r.querySelector('.csv-build-rune-main').getBoundingClientRect();
  const g = r.querySelector('.csv-build-badge').getBoundingClientRect();
  return {text: e.textContent, clip: b.bottom - parseFloat(cs.borderBottomWidth),
          lines, sw: e.scrollWidth, cw: e.clientWidth, overflow: cs.overflowY,
          fs: parseFloat(cs.fontSize),
          outer: b.height + parseFloat(cs.marginTop) + parseFloat(cs.marginBottom),
          main: {l: m.left, r: m.right, w: m.width},
          badge: {l: g.left, r: g.right, w: g.width}};
}"""

_VISIBLE = (
    "([row, i, on]) => { document.querySelectorAll(row)[i]"
    ".querySelector('" + _NAME + "').style.overflow = on ? 'visible' : ''; }"
)
_INTO_VIEW = "([row, i]) => document.querySelectorAll(row)[i].scrollIntoView({block: 'center'})"


def _shot(page, i, below=30):
    # The box's own columns, from 4 px above it to `below` px under it.
    # Sideways cuts are the scrollWidth check's; the host face's bold "A"
    # foot leaves one faint antialias pixel 1 px LEFT of the box (x = -1,
    # value 65, "Aftershock" / "Arcane Comet", measured before and after
    # the fix alike), a side-bearing overhang this unit does not move.
    r = page.evaluate(
        "([row, i]) => { const q = document.querySelectorAll(row)[i]"
        ".querySelector('" + _NAME + "').getBoundingClientRect();"
        " return {x: q.x, y: q.y, w: q.width, h: q.height}; }",
        [_ROW, i],
    )
    clip = {"x": r["x"], "y": max(0, r["y"] - 4), "width": r["w"], "height": r["h"] + 4 + below}
    return Image.open(io.BytesIO(page.screenshot(clip=clip, animations="disabled"))).convert("RGB")


def _diff_px(a, b):
    d = ImageChops.difference(a, b)
    return sum(1 for px in d.getdata() if max(px) > 40)


def _magenta_px(img):
    return sum(1 for (r, g, b) in img.getdata() if r > 200 and g < 80 and b > 200)


def _open(pw_browser, mock_server, body, n_rows, vp, face):
    mock_server._store["data"] = {}
    # "host" skips the stub face on purpose (module docstring).
    maker = pw_browser._browser if face == "host" else pw_browser
    ctx = maker.new_context(ignore_https_errors=True, viewport={"width": vp[0], "height": vp[1]})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    page.add_init_script(_NO_MOTION)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route(
        "**/data/ui_mock/champ_select_aram.json*",
        lambda route: route.fulfill(status=200, content_type="application/json", body=body),
    )
    page.goto(mock_server.url + "/?ui_mock=1&mode=aram#champ-select", wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function(f"document.querySelectorAll('{_ROW}').length === {n_rows}", timeout=10_000)
    page.evaluate("document.body.classList.remove('cursor-hidden')")
    page.mouse.move(2, vp[1] - 2)
    page.evaluate(_SETTLE)
    return ctx, page, errors


def _geom(page, i):
    return page.evaluate(_GEOM, [_ROW, {"i": i, "sel": _NAME}])


@pytest.mark.parametrize("vp", _VIEWPORTS, ids=_VP_IDS)
def test_keystone_strip_shares_the_badge_edges(vp, mock_server, pw_browser):
    names = _keystones()
    body = _fixture([("Crit", n) for n in names])
    ctx, page, errors = _open(pw_browser, mock_server, body, len(names), vp, "stub")
    try:
        got = [_geom(page, i) for i in range(len(names))]
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    assert [g["text"] for g in got] == names, got
    for g in got:
        # Anchor: a short label holds the badge at its 200 px minimum.
        assert abs(g["badge"]["w"] - 200) <= 0.5, g
        assert abs(g["main"]["l"] - g["badge"]["l"]) <= 0.5, g
        assert abs(g["main"]["r"] - g["badge"]["r"]) <= 0.5, (
            f"{vp}: the keystone strip ends {g['badge']['r'] - g['main']['r']:.1f}px"
            f" short of the badge's right edge: {g}"
        )
        # The two-line slot keeps its size (2.3 em), so the row does too.
        assert abs(g["outer"] - 2.3 * g["fs"]) <= 0.5, g


@pytest.mark.parametrize("vp", _VIEWPORTS, ids=_VP_IDS)
@pytest.mark.parametrize("face", ["stub", "host"])
def test_every_keystone_name_reads_whole(face, vp, mock_server, pw_browser):
    names = _keystones()
    body = _fixture([("Crit", n) for n in names])
    ctx, page, errors = _open(pw_browser, mock_server, body, len(names), vp, face)
    results = []
    try:
        for i in range(len(names)):
            page.evaluate(_INTO_VIEW, [_ROW, i])
            page.evaluate(_SETTLE)
            geom = _geom(page, i)
            own = _shot(page, i)
            page.evaluate(_VISIBLE, [_ROW, i, True])
            page.evaluate(_SETTLE)
            free = _shot(page, i)
            page.evaluate(_VISIBLE, [_ROW, i, False])
            page.evaluate(_SETTLE)
            results.append((geom, _diff_px(own, free)))
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    assert [g["text"] for g, _ in results] == names
    bad = []
    for geom, lost in results:
        # Anchor: the name is clipped by its own box and draws a line.
        assert geom["overflow"] == "hidden", geom
        assert geom["lines"], geom
        under = max(line["bottom"] for line in geom["lines"]) - geom["clip"]
        if len(geom["lines"]) > 2 or geom["sw"] > geom["cw"] or under > 0.5 or lost:
            bad.append(
                f"{geom['text']!r}: lines={len(geom['lines'])} sw={geom['sw']} cw={geom['cw']}"
                f" under={under:.1f}px lost={lost}px"
            )
    assert not bad, f"{face} {vp}: keystone names cut in the build row: {bad}"


@pytest.mark.parametrize("vp", _VIEWPORTS, ids=_VP_IDS)
@pytest.mark.parametrize("face", ["stub", "host"])
def test_two_line_slot_still_hides_a_third_line(face, vp, mock_server, pw_browser):
    body = _fixture([("Crit", "Conqueror")])
    ctx, page, errors = _open(pw_browser, mock_server, body, 1, vp, face)
    try:
        page.evaluate(
            "([row, h]) => { document.querySelector(row).querySelector('" + _NAME + "').innerHTML = h; }",
            [_ROW, 'Grasp<br>Jayce<br><span style="color: rgb(255, 0, 255)">WMWMWM</span>'],
        )
        page.evaluate(_SETTLE)
        three = _geom(page, 0)
        own = _shot(page, 0, below=60)
        page.evaluate(_VISIBLE, [_ROW, 0, True])
        page.evaluate(_SETTLE)
        free = _shot(page, 0, below=60)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    assert len(three["lines"]) == 3, three
    assert abs(three["outer"] - 2.3 * three["fs"]) <= 0.5, three
    for line in three["lines"][:2]:
        assert line["bottom"] <= three["clip"] + 0.5, (line, three)
    assert _magenta_px(free) > 20, "the third-line probe never painted"
    assert _magenta_px(own) == 0, f"{face} {vp}: the clipped third line shows {_magenta_px(own)} px"
