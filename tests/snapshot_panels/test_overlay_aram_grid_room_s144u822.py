"""
tests/snapshot_panels/test_overlay_aram_grid_room_s144u822.py
In the overlay, the populated ARAM balance grid grows into the free room
above the bottom-row cues instead of scrolling inside a fixed 320 px box
(s144 lane uiux, S144-U-822).

Why: the grid (#aram-balance-panel, widget w-arambalance) took the
dashboard's `#view-active-match #aram-balance-panel { max-height: 320px;
overflow-y: auto }` (web/css/panels/active_match.css) into the overlay. The
overlay field is click-through outside ACTIVE, so a row scrolled past the
cap is a row the player never sees. Measured headless at HEAD e32168da8f,
1920x1080, ?ui_mock=1&mode=aram&overlay=1: the stock 16.12.1 lobby of
test_aram_balance_view.py has 435 px of content in a 319 px client box
(116 px, about three rows, hidden); the real 16.23.1 roster of
test_aram_balance_display_names_s144u746.py has 580 px (261 px hidden).
The field had 478 px of free room under the grid's top (y 290) before
w-callouts (y 780) less the 12 px floor gap - the 480 px the default-layout
collision test (tests/test_overlay_default_layout_collision.py) already
budgets for the grid.

The fix: web/js/lib/overlay_layout.js _applyRoom writes --ovx-roomh on a
registry entry with an `h` (the grid): the room down to TALL_FLOOR_GAP above
the nearest widget placed below its top in its column (shown or still
data-gated; an operator-hidden one is skipped), never past the screen's
16 px bottom margin, never under `h` (320). web/css/overlay.css reads it as
the overlay grid's max-height. The dashboard keeps 320 px.

Contract, headless Chromium, the real overlay page, the grid populated:
  1. at 1920x1080 a stock 16.12.1 lobby shows every row with no scroll, and
     the grid ends above every bottom-row cue it spans (red at HEAD: 435 >
     319);
  2. on every field (design and the three S144-U-821 short fields) the
     overlay cap is exactly the room above the nearest bottom-row cue it
     spans less 12 px, never under 320, and the heavy roster's box ends
     above that cue with no row left under a scroll (red at HEAD: cap 320,
     room 478 at design; the compact rows of S144-U-1025 made it fit);
  3. a cue the operator drops under the grid re-caps it at once, and a cue
     the operator hides frees its room;
  4. the dashboard grid keeps its 320 px cap.
"""
import json

import pytest

from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_aram_balance_display_names_s144u746 import (
    _BALANCE_MAP as _HEAVY_MAP,
    _fixture as _heavy_fixture,
)
from tests.snapshot_panels.test_aram_balance_view import _BALANCE_MAP as _STOCK_MAP
from tests.snapshot_panels.test_overlay_league_defaults_on_small_field_s144u820 import (
    _STATE,
    _registry,
)

GRID = "w-arambalance"
BOTTOM_ROW = ["w-choices", "w-nextbuy", "w-callouts"]
GAP = 12  # overlay_layout.js TALL_FLOOR_GAP
H_FLOOR = 320  # the registry `h`, the dashboard cap
FIELDS = [
    (1920, 1080, ""),
    (1366, 768, "&ovscale=0.8"),
    (1280, 720, "&ovscale=0.8"),
    (1920, 920, ""),
]

_GRID = """
() => {
  const p = document.getElementById('aram-balance-panel');
  const b = p.getBoundingClientRect();
  const z = parseFloat(getComputedStyle(document.body).zoom) || 1;
  return {maxh: parseFloat(getComputedStyle(p).maxHeight),
          top: b.top / z, bottom: b.bottom / z, height: b.height / z,
          sh: p.scrollHeight, ch: p.clientHeight,
          rows: p.querySelectorAll('.ab-row').length};
}
"""


def _open(pw_browser, mock_server, w, h, q, *, heavy, overlay=True,
          layout=None):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(ignore_https_errors=True,
                                 viewport={"width": w, "height": h})
    if heavy:
        body = _heavy_fixture(True)
        ctx.route("**/data/ui_mock/active_match_aram.json",
                  lambda route: route.fulfill(
                      status=200, content_type="application/json", body=body))
    bmap = _HEAVY_MAP if heavy else _STOCK_MAP
    ctx.route("**/api/aram-balance", lambda route: route.fulfill(
        status=200, content_type="application/json", body=json.dumps(bmap)))
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    if layout is not None:
        page.add_init_script(
            "localStorage.setItem('rc-overlay-layout', "
            + json.dumps(json.dumps(layout)) + ");")
    suffix = "&overlay=1" if overlay else "#active-match"
    page.goto(f"{mock_server.url}/?ui_mock=1&mode=aram{q}{suffix}",
              wait_until="domcontentloaded", timeout=15_000)
    if overlay:
        page.wait_for_function(
            "() => document.body.classList.contains('ovx-ready')",
            timeout=15_000)
    page.wait_for_function(
        "document.querySelectorAll('#aram-balance-panel .ab-row').length >= 9"
        " && document.querySelectorAll('#aram-balance-panel .ab-chip').length > 0",
        timeout=10_000)
    page.wait_for_timeout(300)
    return ctx, page


def _cue_room(res, reg, names=BOTTOM_ROW):
    """The room (design px) from the grid's placed top to GAP above the
    nearest named cue whose placed span crosses the grid's span; plus which
    cues crossed."""
    g = res["w"][GRID]
    gx0, gx1 = g["x"], g["x"] + reg[GRID]["w"]
    crossed = {}
    for k in names:
        p = res["w"].get(k)
        if not p or p["y"] <= g["y"]:
            continue
        x0, x1 = p["x"], p["x"] + reg[k]["w"]
        if x0 < gx1 - 0.5 and gx0 < x1 - 0.5:
            crossed[k] = p["y"]
    room = min(crossed.values()) - GAP - g["y"] if crossed else None
    return room, crossed


def test_a_stock_lobby_shows_every_row_without_scroll_at_design(
        mock_server, pw_browser):
    reg = _registry()
    ctx, page = _open(pw_browser, mock_server, 1920, 1080, "", heavy=False)
    try:
        res = page.evaluate(_STATE)
        g = page.evaluate(_GRID)
        assert g["rows"] == 10, g
        assert g["sh"] <= g["ch"] + 1, (
            f"the overlay ARAM grid hides {g['sh'] - g['ch']} px of a stock "
            f"lobby behind a scroll the click-through field cannot use: {g}")
        room, crossed = _cue_room(res, reg)
        assert crossed, res["w"][GRID]
        assert g["bottom"] <= min(crossed.values()) - GAP + 0.5, (g, crossed)
    finally:
        ctx.close()


@pytest.mark.parametrize("size", FIELDS, ids=[f"{s[0]}x{s[1]}" for s in FIELDS])
def test_the_overlay_cap_is_the_room_above_the_bottom_row(
        size, mock_server, pw_browser):
    w, h, q = size
    reg = _registry()
    ctx, page = _open(pw_browser, mock_server, w, h, q, heavy=True)
    try:
        res = page.evaluate(_STATE)
        g = page.evaluate(_GRID)
        room, crossed = _cue_room(res, reg)
        assert crossed, f"no bottom-row cue under the grid at {w}x{h}"
        want = max(H_FLOOR, min(room, res["ih"] / res["z"] - g["top"] - 16))
        assert g["maxh"] == pytest.approx(int(want), abs=1), (
            f"overlay cap {g['maxh']} != room {want} at {w}x{h}: {crossed}")
        assert g["maxh"] >= H_FLOOR, g
        # S144-U-1025: the heavy roster takes the compact rows and fits.
        assert g["sh"] <= g["ch"] + 1, g
        assert g["bottom"] <= min(crossed.values()) - GAP + 0.5, (g, crossed)
        assert g["bottom"] <= res["ih"] / res["z"] + 0.5, (g, res["ih"])
    finally:
        ctx.close()


def test_a_cue_dropped_under_the_grid_recaps_it(mock_server, pw_browser):
    # Next buy dropped at y 700 under the grid's column (x 1100..1430).
    layout = {"w-nextbuy": {"x": 1100, "y": 700}}
    ctx, page = _open(pw_browser, mock_server, 1920, 1080, "", heavy=True,
                      layout=layout)
    try:
        g = page.evaluate(_GRID)
        assert g["maxh"] == pytest.approx(700 - GAP - 290, abs=1), g
        assert g["bottom"] <= 700 - GAP + 0.5, g
    finally:
        ctx.close()


def test_an_operator_hidden_cue_frees_its_room(mock_server, pw_browser):
    # Callouts (y 780) hidden: the nearest cue left is next buy (y 790).
    layout = {"w-callouts": {"hidden": True}}
    ctx, page = _open(pw_browser, mock_server, 1920, 1080, "", heavy=True,
                      layout=layout)
    try:
        g = page.evaluate(_GRID)
        assert g["maxh"] == pytest.approx(790 - GAP - 290, abs=1), g
    finally:
        ctx.close()


def test_the_dashboard_grid_keeps_its_320_cap(mock_server, pw_browser):
    ctx, page = _open(pw_browser, mock_server, 1920, 1080, "", heavy=True,
                      overlay=False)
    try:
        g = page.evaluate(_GRID)
        assert g["maxh"] == H_FLOOR, g
    finally:
        ctx.close()
