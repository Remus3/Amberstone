"""
S144-U-376 (s144 uiux; S144-U-374 FUTURE 2) - in a TOP-anchored overlay BUILD
widget the capability-gap chip lands UNDER the build body, so its late arrival
no longer pushes the Daemon Slayer LIVE row down.

THE DEFECT. The GAP chip (#am-sugg-capability-gap, web/index.html) is a static
mount ABOVE #am-build-body in the BUILD pane, painted only when its own fetch
lands (web/js/panels/active_match.js _amFetchCapabilityGap: the fixture under
?ui_mock=1, a POST /api/ds-preview live, RC_CAPGAP_SURFACE default ON). The
build body paints first. web/js/lib/overlay_layout.js _applyPos anchors the
tall w-build widget by its TOP whenever it sits in the upper half of the
overlay (y <= H / 2: a 923x1280 window, or an operator who drags BUILD up), so
the chip landing ~20 ms later (fixture) or a fetch round trip later (live)
pushed everything under it down: measured headless under
?ui_mock=1&mode=sr&overlay=1#active-match at 923x1280, the first LIVE icon
655 -> 776 (layout-shift entry: #am-build-body 619 -> 740), and the same
121 px at 2560x1440 without ovscale; with BUILD dragged into the upper half
of the production field (2560x1440 at ovscale 1.333) 339.8 -> 499.5.

THE RULING (docs/qa/UI_UX_PROGRAM_QA_2026-07-22.md, S144-U-376). Late content
grows AWAY from the edge a widget is anchored at. _applyPos stamps the edge it
pinned on the widget (data-ovx-anchor="top" | "bottom"), and web/css/overlay.css
orders the chip after the build body in a top-anchored widget. A
bottom-anchored widget keeps the chip above the body (it grows upward there),
the dashboard is untouched, and the document order - so the S144-U-283 drop
priority, the chip dropped LAST - is unchanged.

WHAT IS MEASURED (headless Chromium, layout boxes every animation frame from
the first script on the page, never a grep): the first LIVE icon's top from
the frame it is drawn through the chip landing; the chip's box against the
build body's; the widget's data-ovx-anchor.
"""

import json

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

PANE = "#view-active-match .am-pane-build"
BODY = "#view-active-match #am-build-body"
CHIP = "#am-sugg-capability-gap"
ICON = "#view-active-match .bm-live .bm-strip [data-radial-item]"


def _shape_ok(route):
    body = {
        "ok": True,
        "baseline_pct": {"damage": 40, "survivability": 30, "utility": 30},
        "shaped_pct": {"damage": 50, "survivability": 25, "utility": 25},
    }
    route.fulfill(status=200, content_type="application/json", body=json.dumps(body))


# From the first script on the page: per animation frame, the first LIVE
# icon's top and whether the chip paints a box.
_SAMPLER = """
window.__u376 = [];
(function () {
    const t0 = performance.now();
    function tick() {
        const el = document.querySelector('@ICON@');
        const c = document.querySelector('@CHIP@');
        if (el) {
            const shown = !!(c && c.getBoundingClientRect().height > 0);
            window.__u376.push([el.getBoundingClientRect().top, shown]);
        }
        if (performance.now() - t0 < 4000) requestAnimationFrame(tick);
    }
    requestAnimationFrame(tick);
})();
""".replace("@ICON@", ICON).replace("@CHIP@", CHIP)

_BOXES_JS = (
    """() => {
    const r = (s) => { const e = document.querySelector(s); if (!e) return null;
        const b = e.getBoundingClientRect(); return {top: b.top, bottom: b.bottom, height: b.height}; };
    const pane = document.querySelector('@PANE@');
    return {
        anchor: pane ? (pane.dataset.ovxAnchor || null) : null,
        pane: r('@PANE@'), body: r('@BODY@'), chip: r('@CHIP@'),
        verdict: (document.querySelector('@CHIP@ .capability-gap-verdict') || {}).textContent || '',
    };
}""".replace("@PANE@", PANE)
    .replace("@BODY@", BODY)
    .replace("@CHIP@", CHIP)
)


def _layout_init(layout):
    return f"localStorage.setItem('rc-overlay-layout', {json.dumps(json.dumps(layout))});"


def _open(pw_browser, mock_server, size, query, layout=None):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": size[0], "height": size[1]})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    if layout is not None:
        page.add_init_script(_layout_init(layout))
    page.add_init_script(_SAMPLER)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route("**/api/ds-shape*", _shape_ok)
    try:
        page.goto(
            mock_server.url + f"/?ui_mock=1&mode=sr{query}#active-match", wait_until="domcontentloaded", timeout=15_000
        )
        page.wait_for_selector(ICON, timeout=10_000)
        page.wait_for_function(
            f"() => document.querySelector('{CHIP}').getBoundingClientRect().height > 0", timeout=10_000
        )
        page.wait_for_timeout(600)
    except Exception:
        page.close()
        ctx.close()
        raise
    return ctx, page, errors


# Top-anchored placements: a portrait-tall window at the default y 600 (above
# H / 2 = 640), and the production overlay (2560x1440 at ovscale 1.333, a
# 1080-tall design field) with BUILD dragged into the upper half.
_TOP = [
    ((923, 1280), "&overlay=1", None),
    ((2560, 1440), "&overlay=1&ovscale=1.333", {"w-build": {"x": 70, "y": 200}}),
]
_TOP_IDS = ["923x1280-default", "2560x1440-ovscale-dragged-up"]


@pytest.mark.parametrize("size,query,layout", _TOP, ids=_TOP_IDS)
def test_chip_landing_leaves_the_top_anchored_live_row_still(mock_server, pw_browser, size, query, layout):
    ctx, page, errors = _open(pw_browser, mock_server, size, query, layout)
    try:
        rows = page.evaluate("window.__u376")
        before = [r for r in rows if not r[1]]
        after = [r for r in rows if r[1]]
        # Not vacuous: the LIVE row was drawn before the chip landed, and
        # sampled again after.
        assert before, "no frame caught the LIVE row before the chip landed"
        assert after, "no frame after the chip landed"
        first = before[0][0]
        moved = sorted({round(r[0], 1) for r in rows if abs(r[0] - first) > 0.5})
        assert not moved, f"the LIVE icon moved when the GAP chip landed: {round(first, 1)} -> {moved}"
        assert errors == []
    finally:
        page.close()
        ctx.close()


@pytest.mark.parametrize("size,query,layout", _TOP, ids=_TOP_IDS)
def test_top_anchored_chip_sits_under_the_build_body(mock_server, pw_browser, size, query, layout):
    ctx, page, errors = _open(pw_browser, mock_server, size, query, layout)
    try:
        b = page.evaluate(_BOXES_JS)
        assert b["verdict"].strip(), "the chip painted no verdict"
        assert b["chip"]["height"] > 0
        assert b["chip"]["top"] >= b["body"]["bottom"] - 0.5, b
        # Inside the widget, not under its clip.
        assert b["chip"]["bottom"] <= b["pane"]["bottom"] + 0.5, b
        assert b["anchor"] == "top"
        assert errors == []
    finally:
        page.close()
        ctx.close()


# Regression guards: a bottom-anchored widget grows upward, so the chip stays
# ABOVE the body there. The dashboard draws it UNDER the body (S144-U-1110: the
# build list leads its pane, so no late card moves it). The bottom case
# drags BUILD out of w-call's column so it has room: at the default 1080
# placement it sits at its cap, where the chip now yields (S144-U-377,
# tests/snapshot_panels/test_overlay_capgap_yields_bottom_anchored_build.py).
_KEEP = [
    ((1920, 1080), "&overlay=1", "bottom", {"w-build": {"x": 700, "y": 800}}),
    ((1920, 920), "", None, None),
]


def _chip_side(b):
    if b["chip"]["bottom"] <= b["body"]["top"] + 0.5:
        return "above"
    return "under" if b["chip"]["top"] >= b["body"]["bottom"] - 0.5 else "over"


@pytest.mark.parametrize("size,query,anchor,layout", _KEEP, ids=["overlay-1920x1080-bottom", "dashboard-1920x920"])
def test_chip_side_elsewhere(mock_server, pw_browser, size, query, anchor, layout):
    ctx, page, errors = _open(pw_browser, mock_server, size, query, layout)
    try:
        b = page.evaluate(_BOXES_JS)
        assert b["anchor"] == anchor
        assert b["chip"]["height"] > 0
        assert _chip_side(b) == ("above" if anchor == "bottom" else "under"), b
        assert errors == []
    finally:
        page.close()
        ctx.close()
