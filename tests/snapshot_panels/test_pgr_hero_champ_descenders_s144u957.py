"""
tests/snapshot_panels/test_pgr_hero_champ_descenders_s144u957.py
S144-U-957 (s144 lane uiux, cycle 894): the Post Game Review hero
champion name draws its descenders whole.

THE DEFECT. web/css/panels/last_match.css `.lm-hero-champ` sets the
37 px hero name on `line-height: 1.12` (41.44 px) and clips it with
`overflow: hidden` (the s-PGR-S2 two-line clamp). The font's content
area is taller than that line box, so the clip edge sat ABOVE the bottom
of every descender on the last visible line. MEASURED headless before
the fix (?ui_mock=1&mode=sr#last-match, 1920x920, pixel sampling of the
name with its own overflow against the same name with overflow visible):
"Gragas" lost 43 px of ink, "Jayce" 27, "Nunu & Willump" 21, all in the
3 px rows just under the clip edge (the bottoms of g, y and p); names
with no descender ("Ahri", "Fiddlesticks") lost 0. The text range's
bottom sat 4 px under the clip edge (45 vs 41).

THE FIX. The clip box gains room below the last line without moving
anything: `padding-bottom: 0.15em` grows the overflow-clip box,
`margin-bottom: -0.15em` gives the same length back, so the name's
margin box, and the hero row around it, keep their size.

WHAT IS MEASURED, on the live name (#lm-champion-name) and the
historical one (#hpgr-champion-name, same class), at the 1920x920
baseline and the 923x1280 companion window, in two faces:
  - "stub": the harness face every snapshot context gets (RM-1080 /
    RM-2182, _webfont_stub.py: registered as "Segoe UI", ascent +
    descent 1.2 em, every glyph a box sitting ON the baseline). It is
    deterministic on every host, so its geometry check is the red/green
    gate everywhere, but it has NO descenders, so pixels alone would
    never see this defect in it;
  - "host": a context made on the unwrapped browser (pw_browser._browser),
    so the host's own face draws real g / y / p descenders (Segoe UI on
    Windows, measured red there before the fix; the host's sans
    elsewhere). web/ fetches no webfont since RM-2182, so no byte leaves
    the box without the stub's routes;
  - geometry, font-agnostic: every visible line's text range ends at or
    above the clip edge (the name's padding-box bottom);
  - pixels: the name with its own overflow paints exactly what it
    paints with overflow visible (no ink is clipped);
  - the two-line clamp still holds: a third line drawn in magenta
    paints NOTHING with the name's own overflow, and does paint with
    overflow visible (so the check is not vacuous);
  - the name's margin box is the height it was (one line box, or two):
    the fix moves no layout.
Every name here is a public champion name, never a player id (RM-906).
"""
from __future__ import annotations

import io

import pytest
from PIL import Image, ImageChops

from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_historical_pgr_view import (
    HIST_CHAMP,
    _install_routes,
)

_VIEWPORTS = [(1920, 920), (923, 1280)]
_VP_IDS = [f"{w}x{h}" for w, h in _VIEWPORTS]
_DESC_NAMES = ["Gragas", "Jayce", "Nunu & Willump"]

_SETTLE = (
    "document.fonts.ready.then(() => new Promise((ok) =>"
    " requestAnimationFrame(() => requestAnimationFrame(ok))))"
)

# The name's own geometry: its clip edge (padding-box bottom), the text
# range of each line, the line-height and the margin-box height.
_GEOM = """(sel) => {
  const e = document.querySelector(sel);
  const cs = getComputedStyle(e);
  const r = e.getBoundingClientRect();
  const clip = r.bottom - parseFloat(cs.borderBottomWidth);
  const rg = document.createRange();
  rg.selectNodeContents(e);
  const tops = new Map();
  for (const q of rg.getClientRects()) {
    if (q.width < 1) continue;
    const k = Math.round(q.top);
    const prev = tops.get(k);
    tops.set(k, Math.max(prev === undefined ? -1e9 : prev, q.bottom));
  }
  const lines = [...tops.entries()].sort((a, b) => a[0] - b[0])
    .map(([t, b]) => ({top: t, bottom: b}));
  return {clip, top: r.top, lines, overflow: cs.overflowY,
          lh: parseFloat(cs.lineHeight),
          outer: r.height + parseFloat(cs.marginTop)
                 + parseFloat(cs.marginBottom)};
}"""

_SET_TEXT = "([s, t]) => { document.querySelector(s).textContent = t; }"
_SET_HTML = "([s, h]) => { document.querySelector(s).innerHTML = h; }"
_VISIBLE = ("([s, on]) => { document.querySelector(s).style.overflow ="
            " on ? 'visible' : ''; }")


def _shot(page, sel, below=24):
    r = page.evaluate(
        "(s) => { const q = document.querySelector(s).getBoundingClientRect();"
        " return {x: q.x, y: q.y, w: q.width, h: q.height}; }", sel)
    clip = {"x": max(0, r["x"] - 4), "y": max(0, r["y"] - 4),
            "width": r["w"] + 8, "height": r["h"] + 8 + below}
    return Image.open(io.BytesIO(page.screenshot(clip=clip, animations="disabled"))).convert("RGB")


def _diff_px(a, b):
    d = ImageChops.difference(a, b)
    return sum(1 for px in d.getdata() if max(px) > 40)


def _magenta_px(img):
    return sum(1 for (r, g, b) in img.getdata()
               if r > 200 and g < 80 and b > 200)


def _open(pw_browser, mock_server, view, vp, face):
    mock_server._store["data"] = {}
    # "host" skips the stub face on purpose (module docstring).
    maker = pw_browser._browser if face == "host" else pw_browser
    ctx = maker.new_context(ignore_https_errors=True,
                            viewport={"width": vp[0], "height": vp[1]})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    if view == "live":
        page.goto(mock_server.url + "/?ui_mock=1&mode=sr#last-match",
                  wait_until="domcontentloaded", timeout=15_000)
        sel = "#lm-champion-name"
        page.wait_for_function(
            "(s) => { const e = document.querySelector(s);"
            " return !!e && e.textContent.trim().length > 1; }",
            arg=sel, timeout=12_000)
    else:
        _install_routes(page)
        page.goto(mock_server.url + "/#history",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_selector("#history-session-list .history-session-row",
                               timeout=10_000)
        page.locator("#history-session-list .history-session-row").first.click()
        page.wait_for_selector("#history-match-list .history-match-row",
                               timeout=10_000).click()
        page.wait_for_selector("#view-historical-pgr", state="visible",
                               timeout=10_000)
        sel = "#hpgr-champion-name"
        page.wait_for_function(
            "([s, n]) => { const e = document.querySelector(s);"
            " return !!e && e.textContent.trim() === n; }",
            arg=[sel, HIST_CHAMP], timeout=10_000)
    page.add_style_tag(
        content="*, *::before, *::after { transition: none !important;"
                " animation: none !important; caret-color: transparent; }")
    page.evaluate("document.body.classList.remove('cursor-hidden')")
    page.mouse.move(2, vp[1] - 2)
    page.evaluate(_SETTLE)
    return ctx, page, errors, sel


@pytest.mark.parametrize("vp", _VIEWPORTS, ids=_VP_IDS)
@pytest.mark.parametrize("view", ["live", "historical"])
@pytest.mark.parametrize("face", ["stub", "host"])
def test_hero_name_descenders_are_not_clipped(face, view, vp,
                                              mock_server, pw_browser):
    ctx, page, errors, sel = _open(pw_browser, mock_server, view, vp, face)
    results = []
    try:
        for name in _DESC_NAMES:
            page.evaluate(_SET_TEXT, [sel, name])
            page.evaluate(_SETTLE)
            geom = page.evaluate(_GEOM, sel)
            own = _shot(page, sel)
            page.evaluate(_VISIBLE, [sel, True])
            page.evaluate(_SETTLE)
            free = _shot(page, sel)
            page.evaluate(_VISIBLE, [sel, False])
            page.evaluate(_SETTLE)
            results.append((name, geom, _diff_px(own, free)))
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    for name, geom, lost in results:
        # Anchor: the name is clipped by its own box and draws a line. The
        # stub face is narrow enough that every name is one line here; a
        # host face may wrap the longest name, so a host checks every
        # visible line (the clamp keeps two).
        assert geom["overflow"] == "hidden", (name, geom)
        assert geom["lines"], (name, geom)
        if face == "stub":
            assert len(geom["lines"]) == 1, (name, geom)
        for line in geom["lines"][:2]:
            assert line["bottom"] <= geom["clip"] + 0.5, (
                f"{face} {view} {vp} {name!r}: the text runs"
                f" {line['bottom'] - geom['clip']:.1f}px under the clip edge: {geom}")
        assert lost == 0, (
            f"{face} {view} {vp} {name!r}: {lost} px of ink clipped by the name's own box")


@pytest.mark.parametrize("vp", _VIEWPORTS, ids=_VP_IDS)
@pytest.mark.parametrize("view", ["live", "historical"])
@pytest.mark.parametrize("face", ["stub", "host"])
def test_two_line_clamp_holds_and_layout_does_not_move(face, view, vp,
                                                       mock_server, pw_browser):
    ctx, page, errors, sel = _open(pw_browser, mock_server, view, vp, face)
    try:
        page.evaluate(_SET_TEXT, [sel, "Gragas"])
        page.evaluate(_SETTLE)
        one = page.evaluate(_GEOM, sel)
        page.evaluate(_SET_HTML, [sel, "Gragas<br>Jayce<br>"
                      '<span style="color: rgb(255, 0, 255)">WMWMWM</span>'])
        page.evaluate(_SETTLE)
        three = page.evaluate(_GEOM, sel)
        own = _shot(page, sel, below=60)
        page.evaluate(_VISIBLE, [sel, True])
        page.evaluate(_SETTLE)
        free = _shot(page, sel, below=60)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    # One line: the margin box is exactly one line box.
    assert abs(one["outer"] - one["lh"]) <= 1.5, one
    # Three lines clamp to two: the margin box is two line boxes, and both
    # visible lines end above the clip edge.
    assert len(three["lines"]) == 3, three
    assert abs(three["outer"] - 2 * three["lh"]) <= 1.5, three
    for line in three["lines"][:2]:
        assert line["bottom"] <= three["clip"] + 0.5, (line, three)
    # The third line paints nothing clipped, and does paint unclipped.
    assert _magenta_px(free) > 20, "the third-line probe never painted"
    assert _magenta_px(own) == 0, (
        f"{face} {view} {vp}: the clamped third line shows {_magenta_px(own)} px")
