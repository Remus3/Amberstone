"""
tests/snapshot_panels/test_item_radial_type_floor_s144u600.py
S144-U-600 (s144 uiux): the build-order ring (WP-D2) reads its five labels
at the dashboard type floor on the dashboard, and keeps the documented
overlay chip scale and its 210x160 geometry on the overlay.

THE DEFECT. web/js/lib/overlay_item_radial.js _wedgeCss sized every wedge
label (EARLY / LATE / DEFER / KEEP and the MUTE hub) with
``var(--fs-ov-chip,13px)``. RM-139 declares --fs-ov-chip only under the
overlay shell (web/css/overlay.css), so on the DASHBOARD the literal 13px
fallback applied: the ring opened on every Active Match LIVE build icon drew
its labels under the 16px --fs-xs floor (web/css/tokens.css), with no
dashboard exception documented. Measured headless on HEAD (sr, 1920x920,
ring opened from the keyboard): all five labels 13px. A bare token swap is
not enough: at 16px "MUTE" measures 45px wide, more than the 42px content
box of the fixed 44px hub circle, so the label would spill past its round
border (scrollWidth 45 > clientWidth 42, measured).

THE RULING (docs/qa/UI_UX_PROGRAM_QA_2026-07-22.md, S144-U-600). The ring
and its wedges read ``var(--fs-ov-chip,var(--fs-xs,16px))`` and the ring
geometry scales with that size from a px floor: ring max(210px,14em) x
max(160px,11em), hub max(44px,3.375em). On the overlay (13px) every max()
resolves to its px floor, so the ring is the same 210x160 with a 44px hub;
on the dashboard (16px) it is 224x176 with a 54px hub and every label fits.

WHAT IS MEASURED (headless Chromium, computed style + boxes, never a grep):
every label's computed size against --fs-xs (dashboard) or --fs-ov-chip
(overlay); a --fs-xs re-tune is tracked; no label overflows its wedge and
MUTE's text fits the hub circle's chord; no two wedges overlap, the hub
keeps a gap to each neighbour, each wedge clears --hit-min; the ring sits
inside the viewport; the overlay ring keeps its 210x160 / 44px geometry.
"""
from pathlib import Path

import pytest

from tests.snapshot_panels.test_item_radial_keyboard import _focus_icon, _open

_REPO = Path(__file__).resolve().parents[2]
_SRC = _REPO / "web" / "js" / "lib" / "overlay_item_radial.js"

# The open ring: per wedge its label size, box (relative to the ring), the
# label's own text width / height (a Range over its text node) and whether
# the label overflows the wedge's content box.
_RING = """() => {
  const r = document.querySelector('#rc-item-radial');
  if (!r || getComputedStyle(r).visibility !== 'visible') return null;
  const rr = r.getBoundingClientRect();
  const root = getComputedStyle(document.documentElement);
  const out = {
    ring: {w: rr.width, h: rr.height, l: rr.left, t: rr.top, r: rr.right, b: rr.bottom},
    vw: innerWidth, vh: innerHeight,
    floor: parseFloat(root.getPropertyValue('--fs-xs')),
    chip: root.getPropertyValue('--fs-ov-chip').trim(),
    hit: parseFloat(root.getPropertyValue('--hit-min')) || 42,
    wedges: {},
  };
  r.querySelectorAll('.rc-radial-wedge').forEach((b) => {
    const x = b.getBoundingClientRect();
    const rng = document.createRange();
    rng.selectNodeContents(b);
    const t = rng.getBoundingClientRect();
    const cs = getComputedStyle(b);
    out.wedges[b.getAttribute('data-action')] = {
      label: b.textContent, fs: parseFloat(cs.fontSize),
      x: x.left - rr.left, y: x.top - rr.top, w: x.width, h: x.height,
      tw: t.width, th: t.height,
      sw: b.scrollWidth, cw: b.clientWidth,
      border: parseFloat(cs.borderLeftWidth) || 0,
    };
  });
  return out;
}"""

_SURFACES = [((1920, 920), ""), ((923, 1280), ""), ((1920, 1080), "&overlay=1")]
_IDS = ["dashboard-1920", "companion-923", "overlay-1920"]


def _ring(pw_browser, mock_server, size, query, retune=None):
    ctx, page, errors = _open(pw_browser, mock_server, size=size, query=query)
    try:
        if retune:
            page.evaluate(
                "(v) => document.documentElement.style.setProperty('--fs-xs', v)",
                retune)
        _focus_icon(page, 1)
        page.keyboard.press("Enter")
        ring = page.evaluate(_RING)
    finally:
        page.close()
        ctx.close()
    assert ring is not None, "the ring did not open from the keyboard"
    assert set(ring["wedges"]) == {"earlier", "later", "defer", "keep", "silence"}, ring
    return ring, errors


@pytest.fixture(params=list(zip(_SURFACES, _IDS)), ids=_IDS)
def surface(request, mock_server, pw_browser):
    (size, query), sid = request.param
    ring, errors = _ring(pw_browser, mock_server, size, query)
    return sid, ring, errors


def test_labels_read_the_floor_on_the_dashboard_and_the_chip_on_the_overlay(surface):
    sid, ring, errors = surface
    sizes = {a: w["fs"] for a, w in ring["wedges"].items()}
    if sid.startswith("overlay"):
        # The documented item-184 chip scale, unchanged.
        assert ring["chip"] == "13px", ring["chip"]
        assert set(sizes.values()) == {13.0}, sizes
    else:
        assert ring["chip"] == "", ring["chip"]
        assert ring["floor"] == 16.0, ring["floor"]
        assert all(v >= ring["floor"] for v in sizes.values()), sizes
    assert not errors, errors


def test_every_label_fits_its_wedge_and_mute_fits_the_hub(surface):
    sid, ring, _ = surface
    for a, w in ring["wedges"].items():
        assert w["sw"] <= w["cw"], (sid, a, w)
    hub = ring["wedges"]["silence"]
    # The hub is a circle: the label must fit the chord across the circle's
    # inner edge at the label's half height, not just its bounding box.
    radius = hub["w"] / 2 - hub["border"]
    half = hub["th"] / 2
    chord = 2 * (radius * radius - half * half) ** 0.5
    assert hub["tw"] <= chord, (sid, hub, chord)


def test_wedges_never_overlap_and_each_clears_the_hit_floor(surface):
    sid, ring, _ = surface
    w = ring["wedges"]

    def gap(a, b):
        gx = max(a["x"], b["x"]) - min(a["x"] + a["w"], b["x"] + b["w"])
        gy = max(a["y"], b["y"]) - min(a["y"] + a["h"], b["y"] + b["h"])
        return max(gx, gy)

    keys = list(w)
    for i, ka in enumerate(keys):
        for kb in keys[i + 1:]:
            assert gap(w[ka], w[kb]) > 0, (sid, ka, kb, w)
    # The hub keeps a visible gap to each of its four neighbours.
    for k in ("earlier", "later", "defer", "keep"):
        assert gap(w["silence"], w[k]) >= 6, (sid, k, w)
    for a, r in w.items():
        assert r["w"] >= ring["hit"] and r["h"] >= ring["hit"], (sid, a, r)
    # Cardinal layout kept: MUTE dead centre, the most compact wedge.
    c = w["silence"]
    assert abs(c["x"] + c["w"] / 2 - ring["ring"]["w"] / 2) <= 1, (sid, c)
    assert abs(c["y"] + c["h"] / 2 - ring["ring"]["h"] / 2) <= 1, (sid, c)
    assert c["w"] <= min(w[k]["w"] for k in ("earlier", "later", "defer", "keep")), w


def test_ring_sits_inside_the_viewport(surface):
    sid, ring, _ = surface
    rg = ring["ring"]
    assert rg["l"] >= 0 and rg["t"] >= 0, (sid, rg)
    assert rg["r"] <= ring["vw"] and rg["b"] <= ring["vh"], (sid, rg)


def test_overlay_ring_keeps_its_geometry(mock_server, pw_browser):
    ring, errors = _ring(pw_browser, mock_server, (1920, 1080), "&overlay=1")
    assert (ring["ring"]["w"], ring["ring"]["h"]) == (210, 160), ring["ring"]
    hub = ring["wedges"]["silence"]
    assert (hub["w"], hub["h"]) == (44, 44), hub
    assert not errors, errors


def test_dashboard_labels_track_a_floor_retune(mock_server, pw_browser):
    ring, errors = _ring(pw_browser, mock_server, (1920, 920), "", retune="20px")
    sizes = {a: w["fs"] for a, w in ring["wedges"].items()}
    assert set(sizes.values()) == {20.0}, sizes
    hub = ring["wedges"]["silence"]
    assert hub["sw"] <= hub["cw"], hub
    assert ring["ring"]["r"] <= ring["vw"] and ring["ring"]["b"] <= ring["vh"], ring["ring"]
    assert not errors, errors


def test_no_literal_sub_floor_fallback_left_in_the_ring():
    src = _SRC.read_text(encoding="utf-8")
    assert "var(--fs-ov-chip,13px)" not in src.replace(" ", "")
    assert "var(--fs-ov-chip" in src  # RM-139 premise kept


@pytest.mark.parametrize("path", [
    "web/js/lib/overlay_item_radial.js",
    "tests/snapshot_panels/test_item_radial_type_floor_s144u600.py",
])
def test_touched_files_are_ascii_lf(path):
    data = (_REPO / path).read_bytes()
    assert all(b < 128 for b in data), path
    assert b"\r" not in data, path
