"""
tests/snapshot_panels/test_overlay_aram_grid_on_short_field_s144u821.py
A POPULATED ARAM balance grid at its default place ends above the bottom row
of overlay cues on a field shorter than the 1080 design px (s144 lane uiux,
S144-U-821).

Why: S144-U-820 fits every League default to a field smaller than design by
thirds of the field (web/js/lib/overlay_layout.js _fitDefault). The x axis
is classed by the box centre (registry `w`), but every y was classed by its
TOP edge alone, so the bottom row (w-choices y 815, w-nextbuy 790,
w-callouts 780; far third) rises the whole height shift while the ARAM grid
w-arambalance (y 290, near third) never moved. Populated, the grid paints
320 design px tall (the #view-active-match #aram-balance-panel max-height in
web/css/panels/active_match.css, which applies in the overlay too; past it
the grid self-scrolls). The S144-U-820 contract did not see it: the snapshot
server serves no /api/aram-balance, so there the grid paints its 62 px
failure line.

Measured headless at HEAD 5b27bf22f5 (?ui_mock=1&mode=aram&overlay=1, the
real 16.12.1 map of tests/snapshot_panels/test_aram_balance_view.py
stubbed; the heavier 16.23.1 roster of test_aram_balance_display_names_
s144u746.py paints the same 320 px box): at 1280x720 with ovscale 0.8
(field 1600 x 900) the grid ran y 290..610, 10 px into the data-gated
w-callouts (placed y 600) and edge to edge with w-nextbuy (610). 1366x768
(H 960) and 1920x920 (H 920) still cleared next buy, by 60 and 20 px.

The fix: the grid's registry entry carries `h` 320, and _posFor classes the
y of an entry with an `h` by its box centre (450, middle third), so on a
short field the grid keeps its offset from the field's centre: 200..520 at
H 900, 230..550 at H 960, 210..530 at H 920.

Contract, headless Chromium, the real overlay page, the grid populated:
  1. at each short field the grid lies wholly inside the window and
     overlaps no displayed widget (on a 1600 px wide field the grid over
     w-ovds is the one S144-U-820 geometric exception, NARROW_OVERLAP_OK);
  2. at each short field the grid's bottom edge is above the placed top of
     every bottom-row cue whose span crosses the grid's span - w-choices,
     w-nextbuy and w-callouts, data-gated ones included (their place is the
     inline left / top _applyPos wrote, their width the registry `w`);
     red at HEAD at 1280x720;
  3. at 1920x1080 the grid is at its registry default (x 1050, y 290) and
     clears next buy;
  4. the registry `h` is the floor of the painted cap: the overlay grid's
     computed max-height is at least `h` (S144-U-822 grows it into the room
     above the bottom row), and the populated box is no taller than it.
"""
import json
import re

import pytest

from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_aram_balance_view import _BALANCE_MAP
from tests.snapshot_panels.test_overlay_league_defaults_on_small_field_s144u820 import (
    LAYOUT_JS,
    _STATE,
    NARROW_OVERLAP_OK,
    NOT_REGISTRY,
    _overlap,
    _registry,
)

# (width, height, query): fields shorter than design. 1366x768 and 1280x720
# are the shell's ovscale floor (0.8); 1920x920 is the dashboard baseline
# viewport at ovscale 1 (field 1920 x 920).
SHORT = [
    (1366, 768, "&ovscale=0.8"),
    (1280, 720, "&ovscale=0.8"),
    (1920, 920, ""),
]
BOTTOM_ROW = ["w-choices", "w-nextbuy", "w-callouts"]
GRID = "w-arambalance"


def _open(pw_browser, mock_server, w, h, q):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(ignore_https_errors=True,
                                 viewport={"width": w, "height": h})
    ctx.route("**/api/aram-balance", lambda route: route.fulfill(
        status=200, content_type="application/json",
        body=json.dumps(_BALANCE_MAP)))
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    page.goto(f"{mock_server.url}/?ui_mock=1&mode=aram&overlay=1{q}",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function(
        "() => document.body.classList.contains('ovx-ready')", timeout=15_000)
    page.wait_for_selector("#am-statspanel", state="visible", timeout=10_000)
    # The populated grid: every roster row has landed (not the failure line).
    page.wait_for_function(
        "document.querySelectorAll('#aram-balance-panel .ab-row').length >= 9"
        " && document.querySelectorAll('#aram-balance-panel .ab-chip').length > 0",
        timeout=10_000)
    return ctx, page


@pytest.mark.parametrize("size", SHORT, ids=[f"{s[0]}x{s[1]}" for s in SHORT])
def test_a_populated_aram_grid_overlaps_no_widget_on_a_short_field(
        size, mock_server, pw_browser):
    w, h, q = size
    ctx, page = _open(pw_browser, mock_server, w, h, q)
    try:
        res = page.evaluate(_STATE)
        shown = {k: v for k, v in res["w"].items()
                 if v["vis"] and k not in NOT_REGISTRY}
        g = shown.get(GRID)
        assert g, f"the ARAM grid is not displayed at {w}x{h}: {res}"
        # A populated grid, not the 62 px failure line.
        assert g["b"] - g["t"] > 300 * res["z"], g
        assert g["l"] >= -0.5 and g["t"] >= -0.5 and g["r"] <= res["iw"] + 0.5 \
            and g["b"] <= res["ih"] + 0.5, f"grid off the {w}x{h} window: {g}"
        hits = sorted(k for k, v in shown.items()
                      if k != GRID and _overlap(g, v))
        if res["fw"] < 1700:
            hits = [k for k in hits
                    if (GRID, k) not in NARROW_OVERLAP_OK
                    and (k, GRID) not in NARROW_OVERLAP_OK]
        assert hits == [], (
            f"the populated ARAM grid overlaps {hits} at {w}x{h}: "
            f"grid {g}, " + ", ".join(f"{k} {shown[k]}" for k in hits))
    finally:
        ctx.close()


@pytest.mark.parametrize("size", SHORT, ids=[f"{s[0]}x{s[1]}" for s in SHORT])
def test_the_populated_grid_ends_above_every_bottom_row_cue_it_spans(
        size, mock_server, pw_browser):
    w, h, q = size
    reg = _registry()
    ctx, page = _open(pw_browser, mock_server, w, h, q)
    try:
        res = page.evaluate(_STATE)
        z = res["z"]
        g = res["w"][GRID]
        gx0, gx1 = g["x"], g["x"] + reg[GRID]["w"]
        g_bottom = g["b"] / z  # design px; the grid sits at panel scale 1
        crossed = {}
        for k in BOTTOM_ROW:
            p = res["w"][k]
            x0, x1 = p["x"], p["x"] + reg[k]["w"]
            if x0 < gx1 - 0.5 and gx0 < x1 - 0.5:
                crossed[k] = p["y"]
        assert crossed, f"no bottom-row cue under the grid at {w}x{h}"
        late = {k: y for k, y in crossed.items() if not g_bottom <= y + 0.5}
        assert late == {}, (
            f"the grid ends at y {g_bottom:.1f} below the top of {late} "
            f"at {w}x{h} (grid x {gx0}..{gx1})")
    finally:
        ctx.close()


_H_FIELD = re.compile(r'\{\s*id:\s*"w-arambalance"[^{}]*?\bh:\s*(?P<h>\d+)')


def test_the_registry_h_is_the_floor_of_the_grids_painted_cap(
        mock_server, pw_browser):
    # S144-U-822: the overlay cap is the room above the bottom row
    # (--ovx-roomh, 478 px at design), never under the registry `h`; the
    # dashboard keeps `h` as its cap
    # (test_overlay_aram_grid_room_s144u822.py pins both).
    js = LAYOUT_JS.read_text(encoding="utf-8")
    m = _H_FIELD.search(js)
    assert m, "w-arambalance carries no registry h"
    ctx, page = _open(pw_browser, mock_server, 1920, 1080, "")
    try:
        cap, height = page.evaluate(
            "(() => { const e = document.getElementById('aram-balance-panel');"
            " return [parseFloat(getComputedStyle(e).maxHeight),"
            " e.getBoundingClientRect().height]; })()")
        assert cap >= int(m["h"]), (cap, m["h"])
        assert height <= cap + 0.5, (height, cap)
    finally:
        ctx.close()


def test_the_grid_keeps_its_default_and_gap_at_design(mock_server, pw_browser):
    reg = _registry()
    ctx, page = _open(pw_browser, mock_server, 1920, 1080, "")
    try:
        res = page.evaluate(_STATE)
        g = res["w"][GRID]
        assert g["x"] == pytest.approx(reg[GRID]["x"], abs=0.5), g
        assert g["y"] == pytest.approx(reg[GRID]["y"], abs=0.5), g
        nb = res["w"]["w-nextbuy"]
        assert g["b"] <= nb["y"] + 0.5, (g, nb)
    finally:
        ctx.close()
