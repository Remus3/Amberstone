"""S144-U-1024: the ARAM balance grid never paints on the DS Controls pane.

tests/snapshot_panels/test_overlay_aram_grid_clears_ds_controls_s144u1024.py

On a 1600 px overlay field (a 1280 px wide screen at the shell's 0.8 scale
floor) w-ovds ends at x 750 and w-stats starts at 1350, so 600 px are left for
the 620 px grid: it painted over the pane's right 20 px. The grid may now give
up to 20 px of its width there (registry `minX` 750, `minW` 600): its right
edge stays on w-stats and its left edge stops at the pane. Every wider field
keeps the 620 px box, and so does a grid the operator dropped.
"""
import pytest

from tests.snapshot_panels.test_overlay_aram_grid_room_s144u822 import _open
from tests.snapshot_panels.test_overlay_league_defaults_on_small_field_s144u820 import (
    _overlap,
    _registry,
)

GRID = "w-arambalance"
NARROW = [(1280, 720, "&ovscale=0.8"), (1280, 1024, "&ovscale=0.8")]
WIDE = [(1366, 768, "&ovscale=0.8"), (1440, 900, "&ovscale=0.8"), (1920, 1080, "")]

# Every painted League widget in design px, and what the grid's rows do inside
# it. `phase` is stamped in the same turn as the read.
_READ = """async (phase) => {
  const L = await import('/js/lib/overlay_layout.js');
  if (phase !== null) document.body.dataset.ovxPhase = phase;
  L.placeOverlayField();
  const z = parseFloat(getComputedStyle(document.body).zoom) || 1;
  const out = {fw: innerWidth / z, w: {}};
  for (const el of document.querySelectorAll('[data-ovx-id]')) {
    const id = el.dataset.ovxId;
    if (id.startsWith('w-tft') || id === 'w-mmrect') continue;
    const r = el.getBoundingClientRect();
    if (!el.checkVisibility() || !(r.width > 0 && r.height > 0)) continue;
    out.w[id] = {l: r.left / z, t: r.top / z, r: r.right / z, b: r.bottom / z};
  }
  const g = document.getElementById('aram-balance-panel');
  const right = g.getBoundingClientRect().right;
  out.over = g.scrollWidth - g.clientWidth;
  out.chips = g.querySelectorAll('.ab-chip').length;
  out.spill = [...g.querySelectorAll('.ab-chip, .ab-name')]
    .filter((e) => e.getBoundingClientRect().right > right).map((e) => e.textContent);
  return out;
}"""


def _read(pw_browser, mock_server, size, *, phase=None, layout=None, heavy=True):
    ctx, page = _open(pw_browser, mock_server, *size, heavy=heavy, layout=layout)
    try:
        return page.evaluate(_READ, phase)
    finally:
        ctx.close()


def _id(v):
    return f"{v[0]}x{v[1]}" if isinstance(v, tuple) else (v or "unknown")


@pytest.mark.parametrize("phase", ["", "champ-select", "in-game"], ids=_id)
@pytest.mark.parametrize("size", NARROW, ids=_id)
def test_the_grid_fills_the_slot_between_ds_controls_and_stats(
        size, phase, mock_server, pw_browser):
    res = _read(pw_browser, mock_server, size, phase=phase)
    boxes, reg = res["w"], _registry()
    assert res["fw"] == pytest.approx(1600), res
    assert {GRID, "w-ovds"} <= set(boxes), boxes
    grid = boxes[GRID]
    hits = [k for k, b in boxes.items() if k != GRID and _overlap(grid, b)]
    assert hits == [], {k: boxes[k] for k in [GRID, *hits]}
    assert grid["l"] == pytest.approx(reg["w-ovds"]["x"] + reg["w-ovds"]["w"], abs=0.6)
    assert grid["r"] == pytest.approx(
        reg["w-stats"]["x"] - (1920 - res["fw"]), abs=0.6)
    if phase != "champ-select":
        assert grid["r"] == pytest.approx(boxes["w-stats"]["l"], abs=0.6)


@pytest.mark.parametrize("heavy", [False, True], ids=["stock", "heavy"])
def test_no_row_spills_out_of_the_narrower_grid(heavy, mock_server, pw_browser):
    res = _read(pw_browser, mock_server, NARROW[0], heavy=heavy)
    assert res["w"][GRID]["r"] - res["w"][GRID]["l"] == pytest.approx(600, abs=0.6)
    assert res["chips"] > 10, res
    assert (res["over"], res["spill"]) == (0, [])


@pytest.mark.parametrize("size", WIDE, ids=_id)
def test_a_wider_field_keeps_the_full_grid(size, mock_server, pw_browser):
    res = _read(pw_browser, mock_server, size)
    grid, reg = res["w"][GRID], _registry()
    assert grid["r"] - grid["l"] == pytest.approx(reg[GRID]["w"], abs=0.6)
    assert grid["r"] == pytest.approx(res["w"]["w-stats"]["l"], abs=0.6)
    assert not _overlap(grid, res["w"]["w-ovds"])


def test_an_operator_drop_keeps_its_place_and_the_full_width(
        mock_server, pw_browser):
    res = _read(pw_browser, mock_server, NARROW[0],
                layout={GRID: {"x": 700, "y": 240}})
    grid = res["w"][GRID]
    assert grid["l"] == pytest.approx(700, abs=0.6)
    assert grid["r"] - grid["l"] == pytest.approx(620, abs=0.6)
