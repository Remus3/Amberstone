"""
tests/snapshot_panels/test_overlay_league_defaults_on_small_field_s144u820.py
A League overlay widget at its default place is whole on the screen when the
overlay field is smaller than the 1920x1080 design field (s144 lane uiux,
S144-U-820; the League half of S144-U-819).

Why: the League defaults (web/js/lib/overlay_layout.js WIDGETS) are authored
in 1920x1080 design px and the body zoom (ovscale) scales them with the
window. The shell clamps ovscale at 0.8 (rc-shell/src/overlay_state.js
OVERLAY_SCALE_MIN), so a display under 1536x864 DIP gets a field smaller than
design (1366x768 at 0.8 is 1707.5 x 960 design px; 1280x720 is 1600 x 900).
_applyPos only keeps 48 px of a panel grabbable. Measured headless before the
fix (s144 cycle 766, ?ui_mock=1&mode=<m>&overlay=1&ovscale=0.8):
  - 1366x768: #am-statspanel (w-stats) painted to x 1520 on a 1366 window
    (154 px off the right), #am-obj-gauges (w-objgauges) to x 1536 (170 off);
  - 1280x720: w-stats 154 px off, w-objgauges 192 off, and the ARAM grid
    #aram-balance-panel (w-arambalance) 56 px off the right.

The fix (overlay_layout _fitDefault, shared with the TFT set): one axis of a
DEFAULT place on a small field is fitted by where the box sits on the design
field. Near third (left / top): unchanged. Far third (right / bottom): keeps
its gap to the far edge. Middle third: keeps its offset from the field's
centre (half the shift). A TALL widget's y is never fitted (_applyPos
bottom-anchors it).
Every field at or above design and every operator drop are untouched.

Why three zones and not the TFT two-half rule: the bottom row is three cues
side by side (w-choices x 760, w-nextbuy 1010, w-callouts 1486; S144-U-1018
since moved w-nextbuy to 990, 350 px wide). The two-half
rule moved w-nextbuy (centre 1175) the whole 212.5 px and left w-choices
(centre 865) in place, laying next buy over the A/B choices on a 1366x768
screen (modelled from the registry and the overlay.css widths).

Contract, headless Chromium, the real overlay page on the ui_mock fixtures:
  1. at each small shell field, in sr / aram / arena, every displayed League
     widget lies wholly inside the window, and no two overlap (on a 1600 px
     field the ARAM grid over w-ovds is the one geometric exception, see
     NARROW_OVERLAP_OK);
  2. at each small field every League registry widget - displayed or
     data-gated (w-lead, w-choices, w-callouts paint only on live data) - is
     placed so its CSS width lies inside the field, the A/B choices and next
     buy keep their design gap (20 px since S144-U-1018, 40 before), and next
     buy clears the callouts on fields 1707.5 px and wider;
  3. at 1920x1080 and 2560x1440 (ovscale 1.333) every League widget is placed
     at its registry default (nothing moves at or above design);
  4. a place the operator dropped (rc-overlay-layout in localStorage) is kept
     as stored on a small field;
  5. each League registry `w` is the width overlay.css gives that widget, so
     the fit and the painted box cannot drift apart.
"""
import json
import re

import pytest

from tests.snapshot_panels.conftest import _WS_STUB
from tests.test_overlay_default_layout_collision import (
    INDEX_HTML,
    LAYOUT_JS,
    OVERLAY_CSS,
    _parse_widgets,
    _parse_widths,
)

# (width, height, query): real shell fields, ovscale clamped at 0.8.
SMALL = [
    (1366, 768, "&ovscale=0.8"),
    (1280, 720, "&ovscale=0.8"),
    (1440, 900, "&ovscale=0.8"),
    (1280, 1024, "&ovscale=0.8"),
]
MODES = ["sr", "aram", "arena"]

# A 1600 px wide field (1280x720, 1280x1024 at 0.8) cannot hold the ARAM row
# without an overlap under ANY placement rule: w-ovds starts at x 490 (right
# of w-build, 70..482) and w-ovds 260 + w-arambalance 620 + w-stats 240 is
# 1120 px, past the 1110 px left of the field. That one pair is the measured,
# expected overlap there (a FUTURE row: it needs a vertical move, not a fit);
# any OTHER overlap fails. Fields 1707.5 px and wider allow none.
NARROW_OVERLAP_OK = {("w-arambalance", "w-ovds")}

# The minimap rect (w-mmrect) is placed from game.cfg, not from the registry,
# so it is not a default this contract covers.
NOT_REGISTRY = {"w-mmrect"}

# Every placed League mount: its id, whether it is displayed, its painted box,
# and the design-px place _applyPos wrote (inline left / top, divided by the
# panel scale it applied - 1 for every default here).
_STATE = """() => {
  const z = parseFloat(getComputedStyle(document.body).zoom) || 1;
  const out = {iw: innerWidth, ih: innerHeight, z, fw: innerWidth / z,
               fh: innerHeight / z, w: {}};
  for (const el of document.querySelectorAll('[data-ovx-id]')) {
    const id = el.dataset.ovxId;
    if (id.startsWith('w-tft')) continue;
    const r = el.getBoundingClientRect();
    out.w[id] = {
      vis: !!(el.checkVisibility && el.checkVisibility()) && r.width > 0 && r.height > 0,
      l: r.left, t: r.top, r: r.right, b: r.bottom,
      x: parseFloat(el.style.left), y: parseFloat(el.style.top),
      anchor: el.dataset.ovxAnchor || '',
    };
  }
  return out;
}"""


def _registry():
    """League registry + launcher defaults, each with the width overlay.css
    paints it at (the launcher's fixed .ovx-launcher width included)."""
    js = LAYOUT_JS.read_text(encoding="utf-8")
    ws = _parse_widgets(js)
    widths = _parse_widths(OVERLAY_CSS.read_text(encoding="utf-8"),
                           INDEX_HTML.read_text(encoding="utf-8"), ws)
    return {w["id"]: {**w, "w": widths[w["id"]]} for w in ws}


def _open(pw_browser, mock_server, w, h, q, mode="sr", layout=None):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(ignore_https_errors=True,
                                 viewport={"width": w, "height": h})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    if layout is not None:
        page.add_init_script(
            "localStorage.setItem('rc-overlay-layout', "
            + json.dumps(json.dumps(layout)) + ");")
    page.goto(f"{mock_server.url}/?ui_mock=1&mode={mode}&overlay=1{q}",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function(
        "() => document.body.classList.contains('ovx-ready')", timeout=15_000)
    page.wait_for_function(
        "document.querySelector('#am-sub') && "
        "document.querySelector('#am-sub').dataset.amState === 'live'",
        timeout=10_000)
    page.wait_for_selector("#am-statspanel", state="visible", timeout=10_000)
    return ctx, page


def _overlap(a, b):
    return a["l"] < b["r"] - 0.5 and b["l"] < a["r"] - 0.5 \
        and a["t"] < b["b"] - 0.5 and b["t"] < a["b"] - 0.5


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("size", SMALL, ids=[f"{s[0]}x{s[1]}" for s in SMALL])
def test_every_displayed_league_widget_is_whole_on_a_small_field(
        size, mode, mock_server, pw_browser):
    w, h, q = size
    ctx, page = _open(pw_browser, mock_server, w, h, q, mode)
    try:
        res = page.evaluate(_STATE)
        shown = {k: v for k, v in res["w"].items()
                 if v["vis"] and k not in NOT_REGISTRY}
        assert {"w-stats", "w-call", "w-build", "w-launcher"} <= set(shown), res
        off = {k: v for k, v in shown.items()
               if v["l"] < -0.5 or v["t"] < -0.5
               or v["r"] > res["iw"] + 0.5 or v["b"] > res["ih"] + 0.5}
        assert off == {}, f"off the {w}x{h} window ({mode}): {off}"
        ids = sorted(shown)
        hits = [(a, b) for i, a in enumerate(ids) for b in ids[i + 1:]
                if _overlap(shown[a], shown[b])]
        if res["fw"] < 1700:
            hits = [p for p in hits if p not in NARROW_OVERLAP_OK]
        assert hits == [], f"overlapping at {w}x{h} ({mode}): {hits} {shown}"
    finally:
        ctx.close()


@pytest.mark.parametrize("size", SMALL, ids=[f"{s[0]}x{s[1]}" for s in SMALL])
def test_every_league_default_place_fits_its_width_on_a_small_field(
        size, mock_server, pw_browser):
    w, h, q = size
    reg = _registry()
    ctx, page = _open(pw_browser, mock_server, w, h, q, "sr")
    try:
        res = page.evaluate(_STATE)
        fw = res["fw"]
        placed = {k: v for k, v in res["w"].items() if k in reg}
        # Every registry widget is placed, data-gated ones included.
        assert set(placed) == set(reg), (set(reg) - set(placed), res)
        wide = {k: (v["x"], reg[k]["w"]) for k, v in placed.items()
                if not v["x"] + reg[k]["w"] <= fw + 0.5}
        assert wide == {}, f"default runs past the {fw} px field at {w}x{h}: {wide}"
        # The bottom row: the two middle cues keep their design gap (read from
        # the registry, never under 20 px) at every field. Next buy to
        # callouts (middle to far) closes by half the shift, so it is clear
        # on fields 1707.5 px and wider; on a 1600 px field it pinches by
        # 14 px (FUTURE row, same as the ARAM row above).
        row = ["w-choices", "w-nextbuy", "w-callouts"]
        spans = [(placed[k]["x"], placed[k]["x"] + reg[k]["w"]) for k in row]
        where = f"at {w}x{h}: {dict(zip(row, spans))}"
        gap = reg["w-nextbuy"]["x"] - (
            reg["w-choices"]["x"] + reg["w-choices"]["w"])
        assert gap >= 20, reg
        assert spans[1][0] - spans[0][1] == pytest.approx(gap, abs=1), where
        if fw >= 1700:
            assert spans[1][1] <= spans[2][0] + 0.5, where
    finally:
        ctx.close()


@pytest.mark.parametrize(("w", "h", "q", "z"),
                         [(1920, 1080, "", 1.0),
                          (2560, 1440, "&ovscale=1.333", 1.333)],
                         ids=["1920x1080", "2560x1440"])
def test_league_defaults_do_not_move_at_or_above_design(
        w, h, q, z, mock_server, pw_browser):
    reg = _registry()
    ctx, page = _open(pw_browser, mock_server, w, h, q, "sr")
    try:
        placed = page.evaluate(_STATE)["w"]
        for wid, e in reg.items():
            p = placed[wid]
            assert p["x"] == pytest.approx(e["x"], abs=0.5), (wid, p)
            if p["anchor"] == "bottom":
                continue  # a tall widget's y is a lower-half flag (S144-U-282)
            assert p["y"] == pytest.approx(e["y"], abs=0.5), (wid, p)
    finally:
        ctx.close()


def test_an_operator_drop_is_kept_on_a_small_field(mock_server, pw_browser):
    layout = {"w-stats": {"x": 1600, "y": 300}, "w-nextbuy": {"x": 1200, "y": 820}}
    ctx, page = _open(pw_browser, mock_server, 1366, 768, "&ovscale=0.8",
                      "sr", layout)
    try:
        placed = page.evaluate(_STATE)["w"]
        assert placed["w-stats"]["x"] == pytest.approx(1600, abs=0.5), placed["w-stats"]
        assert placed["w-stats"]["y"] == pytest.approx(300, abs=0.5), placed["w-stats"]
        assert placed["w-nextbuy"]["x"] == pytest.approx(1200, abs=0.5), placed["w-nextbuy"]
        assert placed["w-nextbuy"]["y"] == pytest.approx(820, abs=0.5), placed["w-nextbuy"]
    finally:
        ctx.close()


_W_FIELD = re.compile(r'\{\s*id:\s*"(?P<id>[^"]+)"[^{}]*?\bw:\s*(?P<w>\d+)')


def test_every_league_registry_width_is_the_css_width():
    js = LAYOUT_JS.read_text(encoding="utf-8")
    block = re.search(r"const WIDGETS = \[(.*?)^\];", js, re.M | re.S)
    assert block, "WIDGETS array not found"
    declared = {m["id"]: int(m["w"]) for m in _W_FIELD.finditer(block.group(1))}
    widgets = [w for w in _parse_widgets(js) if w["id"] != "w-launcher"]
    css = _parse_widths(OVERLAY_CSS.read_text(encoding="utf-8"),
                        INDEX_HTML.read_text(encoding="utf-8"), widgets)
    want = {w["id"]: css[w["id"]] for w in widgets}
    assert declared == want, f"registry w != overlay.css --ovx-w: {declared} vs {want}"
