"""
tests/snapshot_panels/test_spike_markers_view.py
Power-spike markers strip VISUAL snapshot + grid-compliance coverage (R28,
2026-06-23).

The spike-markers strip (competitor lift #4, docs/_archive/COMPETITOR_LIFT_2026-05-30.md)
shipped as web/js/panels/spike_markers.js (#am-spike-markers, in the Active
Match BUILD pane) with backend (dashboard/routes_spike_markers.py) +
panel-smoke (tests/test_spike_markers_panel_dom.py) coverage, but NO dedicated
view-snapshot test - the ds_relscore-shaped gap. The R28 UI-audit cycle
swept its hardcoded off-grid spacing + raw 4px radii onto the
docs/UI_SCALE_SPEC_V2.md 8-px grid + --panel-radius-sm token; this test is the
RED-first guard for that sweep (it asserts the computed radius == 10px and the
head gap == 8px, which fail RED at the pre-sweep 4px / 6px) plus the durable
visual capture, mirroring the C1/C2/C3 + ds_relscore view-snapshot strategy.

renderSpikeMarkers(blockEl, payload) takes the backend payload directly (no
fetch), so we drive the real renderer into its live #am-spike-markers mount
with a deterministic payload (3 level + 3 item marks, the level-11 mark NEXT),
then assert the strip structure + grid tokens + screenshot it.

RM-2193: the page renders its own strip into that mount too, on its 2 s state
poll and whenever item costs or an answer land, and the mock server's {}
answer hid ours. Paint and read are one synchronous step now.
"""
import json
from pathlib import Path

from tests.snapshot_panels._page_rerender import rerender_every_frame

SCREENSHOTS = Path(__file__).parent / "screenshots"

# Deterministic /api/spike-markers-shaped payload: 3 level marks (6 crossed /
# 11 next / 16 future) + 3 item marks (1 crossed / 2,3 future), next = level 11.
_SPM_PAYLOAD = {
    "ok": True,
    "champion": "Caitlyn",
    "level": 11,
    "markers": [
        {"kind": "level", "threshold": 6, "label": "R unlock", "crossed": True, "next": False, "dps_at": 410},
        {"kind": "level", "threshold": 11, "label": "R rank 2", "crossed": False, "next": True, "dps_at": 560},
        {"kind": "level", "threshold": 16, "label": "R rank 3", "crossed": False, "next": False, "dps_at": 720},
        {"kind": "item", "threshold": 1, "label": "1st item", "crossed": True, "next": False},
        {"kind": "item", "threshold": 2, "label": "2nd item", "crossed": False, "next": False},
        {"kind": "item", "threshold": 3, "label": "3rd item", "crossed": False, "next": False},
    ],
    "next": {"kind": "level", "threshold": 11, "label": "R rank 2"},
    "count": 6,
}


# No await after the render: nothing else can paint before the read.
_PAINT_AND_READ = """async (payload) => {
  const m = await import('/js/panels/spike_markers.js');
  const el = document.getElementById('am-spike-markers');
  m._resetSpikeMarkers();
  // Clear any inline display:none the page's own hide path stamped.
  el.style.display = '';
  m.renderSpikeMarkers(el, payload);
  const css = (n) => getComputedStyle(n);
  const cell = el.querySelector('.spm-cell');
  return {
    visible: el.checkVisibility() && el.getBoundingClientRect().height > 0,
    cells: el.querySelectorAll('.spm-cell').length,
    nexts: el.querySelectorAll(".spm-cell[data-spm-state='next']").length,
    next: el.querySelector('.spm-next').textContent.trim(),
    cardRadius: css(el).borderTopLeftRadius,
    cardToken: css(el).getPropertyValue('--radius').trim(),
    cellRadius: css(cell).borderTopLeftRadius,
    cellToken: css(cell).getPropertyValue('--panel-radius-sm').trim(),
    headGap: css(el.querySelector('.spm-head')).columnGap,
  };
}"""


def test_spike_markers_strip_renders(mock_server, pw_browser):
    from tests.snapshot_panels.conftest import _WS_STUB

    mock_server._store["data"] = {}

    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": 1080}
    )
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    page.route("**/api/spike-markers*", lambda r: r.fulfill(
        status=200, content_type="application/json",
        body=json.dumps(_SPM_PAYLOAD)))
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))

    # #active-match makes #view-active-match (the strip's host view) visible so
    # the rendered strip is screenshot-able.
    page.goto(
        mock_server.url + "/?ui_mock=1&mode=sr#active-match",
        wait_until="domcontentloaded", timeout=15_000,
    )
    # The fixture has landed and the strip's host view is painted.
    page.wait_for_function(
        "document.querySelector('#am-sub') && "
        "document.querySelector('#am-sub').dataset.amState === 'live'",
        timeout=10_000,
    )

    rerender_every_frame(page)

    try:
        got = page.evaluate(_PAINT_AND_READ, _SPM_PAYLOAD)
        assert got["visible"], "#am-spike-markers not visible after render"

        # Structure: 3 level + 3 item = 6 cells; exactly one NEXT cell.
        assert got["cells"] == 6, f"expected 6 spike cells, got {got['cells']}"
        assert got["nexts"] == 1, (
            f"expected exactly 1 NEXT cell, got {got['nexts']}")
        assert "NEXT SPIKE" in got["next"], (
            f"spm-next missing caption: {got['next']!r}")

        # Grid-compliance teeth (RED before the R28 sweep, GREEN after): both radii
        # must CONSUME a grid token, not a raw px. The card root uses --radius (the
        # unified panel-chrome radius since the 2026-07-22 chrome sweep), the cell uses
        # --panel-radius-sm. Assert each equals its own token's resolved value so the
        # test stays correct across theme swaps (Terminal default = 8px, Hextech = 16px)
        # instead of pinning one theme's literal.
        assert got["cardRadius"] == got["cardToken"], (
            f"card radius should consume --radius ({got['cardToken']}): "
            f"{got['cardRadius']}")
        assert got["cellRadius"] == got["cellToken"], (
            f"cell radius should consume --panel-radius-sm "
            f"({got['cellToken']}): {got['cellRadius']}")
        assert got["headGap"] == "8px", (
            f"head gap != 8px (--space-2 on-grid): {got['headGap']}")

        # The page's own strip paints the same payload (routed above), so the
        # capture shows it whoever painted last.
        SCREENSHOTS.mkdir(exist_ok=True)
        page.locator("#am-spike-markers").screenshot(
            path=str(SCREENSHOTS / "spike-markers_strip.png"))
    finally:
        page.close()
        ctx.close()

    assert not errors, f"JS errors: {errors[:3]}"


def test_no_em_dashes_or_smart_quotes():
    """Hard rule: ASCII-only authored text - 0 bytes above 0x7F."""
    raw = Path(__file__).read_bytes()
    offenders = [b for b in raw if b > 0x7F]
    assert not offenders, f"non-ASCII byte(s): {offenders[:5]}"
