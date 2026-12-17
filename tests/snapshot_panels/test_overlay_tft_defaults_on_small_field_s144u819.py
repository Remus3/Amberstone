"""
tests/snapshot_panels/test_overlay_tft_defaults_on_small_field_s144u819.py
A TFT overlay panel at its default place is whole on the screen when the
overlay field is smaller than the 1920x1080 design field (s144 lane uiux,
S144-U-819).

Why: the TFT defaults (web/js/lib/overlay_layout.js TFT_WIDGETS and the
planner slot, overlay_tft.js TFT_PLANNER_SLOT) are authored in 1920x1080
design px, and the body zoom (ovscale) scales them with the window. The shell
clamps ovscale at 0.8 (rc-shell/src/overlay_state.js OVERLAY_SCALE_MIN), so on
a display under 1536x864 DIP - a 1366x768 laptop, a 1080p laptop at 150 percent
(1280x720 DIP), a 1440x900 or a 1280x1024 screen - the field is SMALLER than
design (1366x768 at 0.8 is 1707.5 x 960 design px). _applyPos only clamps a
panel to keep 48 px grabbable, so a bottom / right default ran off the screen.
Measured headless before the fix (s144 cycle 765, ?ui_mock=1&mode=tft&overlay=1,
1366x768 &ovscale=0.8): #ovt-board painted at x 1181-1523, y 691-803 on a
1366x768 window (157 px off the right, 35 off the bottom), and the Comp Book
(#ovt-planner) bottom at 781, 13 px off the bottom and clamped to a 138 px
scroll box.

The fix: a TFT panel at its DEFAULT place whose box sits in the right / bottom
half of the design field keeps its gap to the right / bottom edge of the real
field. Left / top defaults, every field at or above 1920x1080, and every place
the operator dropped a panel are untouched.

Contract, headless Chromium, the real overlay page on the ui_mock TFT fixture:
  1. at each small shell field, every displayed TFT panel mount (#ovt-*) and
     the launcher lie wholly inside the window, and no two overlap;
  2. at 1920x1080 and 2560x1440 (ovscale 1.333) each mount paints at its
     registry default times the zoom (nothing moves at or above design);
  3. a place the operator dropped (rc-overlay-layout in localStorage) is kept
     as stored on a small field.
"""
import json

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

# (width, height, query): real shell fields, ovscale clamped at 0.8.
SMALL = [
    (1366, 768, "&ovscale=0.8"),
    (1280, 720, "&ovscale=0.8"),
    (1440, 900, "&ovscale=0.8"),
    (1280, 1024, "&ovscale=0.8"),
]

# Registry defaults (design px): overlay_layout.js TFT_WIDGETS + the planner.
DEFAULTS = {"ovt-hud": (70, 10), "ovt-board": (1476, 864), "ovt-planner": (12, 836)}

_BOXES = """() => {
  const out = {iw: innerWidth, ih: innerHeight, boxes: {}};
  const sel = '[id^="ovt-"], #w-launcher';
  for (const el of document.querySelectorAll(sel)) {
    if (!el.checkVisibility || !el.checkVisibility()) continue;
    if (el.parentElement && el.parentElement.closest(sel)) continue;
    const r = el.getBoundingClientRect();
    if (!r.width || !r.height) continue;
    out.boxes[el.id] = {l: r.left, t: r.top, r: r.right, b: r.bottom};
  }
  return out;
}"""


def _open(pw_browser, mock_server, w, h, q, layout=None):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(ignore_https_errors=True,
                                 viewport={"width": w, "height": h})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    if layout is not None:
        page.add_init_script(
            "localStorage.setItem('rc-overlay-layout', "
            + json.dumps(json.dumps(layout)) + ");")
    page.goto(f"{mock_server.url}/?ui_mock=1&mode=tft&overlay=1{q}",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function(
        "() => document.body.classList.contains('ovx-ready')", timeout=15_000)
    page.wait_for_selector("#ovt-hud", state="visible", timeout=10_000)
    page.wait_for_selector("#ovt-planner .ovc-root", state="visible",
                           timeout=10_000)
    return ctx, page


def _overlap(a, b):
    return a["l"] < b["r"] - 0.5 and b["l"] < a["r"] - 0.5 \
        and a["t"] < b["b"] - 0.5 and b["t"] < a["b"] - 0.5


@pytest.mark.parametrize("size", SMALL, ids=[f"{s[0]}x{s[1]}" for s in SMALL])
def test_every_tft_default_panel_is_whole_on_a_small_field(
        size, mock_server, pw_browser):
    w, h, q = size
    ctx, page = _open(pw_browser, mock_server, w, h, q)
    try:
        res = page.evaluate(_BOXES)
        boxes = res["boxes"]
        assert {"ovt-hud", "ovt-board", "ovt-planner", "w-launcher"} <= set(boxes), res
        off = {k: b for k, b in boxes.items()
               if b["l"] < -0.5 or b["t"] < -0.5
               or b["r"] > res["iw"] + 0.5 or b["b"] > res["ih"] + 0.5}
        assert off == {}, f"off the {w}x{h} window: {off}"
        ids = sorted(boxes)
        hits = [(a, b) for i, a in enumerate(ids) for b in ids[i + 1:]
                if _overlap(boxes[a], boxes[b])]
        assert hits == [], f"overlapping at {w}x{h}: {hits} {boxes}"
    finally:
        ctx.close()


@pytest.mark.parametrize(("w", "h", "q", "z"),
                         [(1920, 1080, "", 1.0),
                          (2560, 1440, "&ovscale=1.333", 1.333)],
                         ids=["1920x1080", "2560x1440"])
def test_tft_defaults_do_not_move_at_or_above_design(
        w, h, q, z, mock_server, pw_browser):
    ctx, page = _open(pw_browser, mock_server, w, h, q)
    try:
        boxes = page.evaluate(_BOXES)["boxes"]
        for mid, (x, y) in DEFAULTS.items():
            assert boxes[mid]["l"] == pytest.approx(x * z, abs=1.5), (mid, boxes[mid])
            assert boxes[mid]["t"] == pytest.approx(y * z, abs=1.5), (mid, boxes[mid])
    finally:
        ctx.close()


def test_an_operator_drop_is_kept_on_a_small_field(mock_server, pw_browser):
    layout = {"w-tft-board": {"x": 1200, "y": 700}}
    ctx, page = _open(pw_browser, mock_server, 1366, 768, "&ovscale=0.8", layout)
    try:
        b = page.evaluate(_BOXES)["boxes"]["ovt-board"]
        assert b["l"] == pytest.approx(1200 * 0.8, abs=1.5), b
        assert b["t"] == pytest.approx(700 * 0.8, abs=1.5), b
    finally:
        ctx.close()
