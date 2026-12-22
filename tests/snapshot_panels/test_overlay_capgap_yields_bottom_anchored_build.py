"""
S144-U-377 (s144 uiux; S144-U-376 FUTURE 1) - in a BOTTOM-anchored overlay
BUILD widget at its cap, the late capability-gap chip yields (it is the FIRST
section dropped), so its landing no longer moves the Daemon Slayer LIVE row.

THE DEFECT. The default placement on a 1080-tall design field (1920x1080, or
2560x1440 at ovscale 1.333) pins the tall w-build widget by its BOTTOM
(web/js/lib/overlay_layout.js _applyPos, y > H / 2) and caps it 12 design px
under w-call (S144-U-283 _tallFloorTop). The plain sr fixture fills it to
within 5 px of that cap. The GAP chip (#am-sugg-capability-gap, web/index.html)
is mounted ABOVE #am-build-body and paints only when its own fetch lands
(web/js/panels/active_match.js _amFetchCapabilityGap: the fixture under
?ui_mock=1, POST /api/ds-preview live, RC_CAPGAP_SURFACE default ON), after
the build body. The S144-U-283 fit dropped the chip LAST, so it evicted
THREATS from the bottom and, the top being held at the cap, the LIVE row moved
down by the chip's height: measured headless under
?ui_mock=1&mode=sr&overlay=1#active-match, the first LIVE icon 475 -> 590 at
1920x1080 and 634 -> 788 at 2560x1440 ovscale 1.333.

THE RULING (adjudicated, docs/qa/UI_UX_PROGRAM_QA_2026-07-22.md, S144-U-377).
The drop order depends on the pinned edge. The chip carries
data-ovx-drop-first="bottom", and _fitDropGroups drops a section marked for
the widget's data-ovx-anchor FIRST (_dropOrder). In a bottom-pinned widget the
chip is the only droppable section above the LIVE row, so dropping it is the
only motion-free fit; with free room it shows above the body and the widget
grows upward. Top-pinned (S144-U-376 orders the chip under the body) the
S144-U-283 order stands: THREATS first, the chip last.

WHAT IS MEASURED (headless Chromium, layout boxes every animation frame, never
a grep): the first LIVE icon's top from its first draw through the chip
landing; the data-ovx-drop sections shown before and after; the chip's box,
computed display and dropped mark; the widget's data-ovx-anchor.
"""

import json

import pytest

from tests.snapshot_panels._repaint_clock import RepaintClock
from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_overlay_build_grown_fit import _BUILD_PLAN, _DS_PREVIEW

PANE = "#view-active-match .am-pane-build"
BODY = "#view-active-match #am-build-body"
CHIP = "#am-sugg-capability-gap"
ICON = "#view-active-match .bm-live .bm-strip [data-radial-item]"

# The chip has LANDED once its renderer un-hid it with a verdict, whether or
# not the fit then dropped it.
_LANDED_JS = (
    "() => { const c = document.querySelector('@CHIP@');"
    " return !!c && !c.hidden && !!c.querySelector('.capability-gap-verdict'); }"
).replace("@CHIP@", CHIP)

# From the first script on the page: per animation frame, the first LIVE
# icon's top, whether the chip has landed, and the data-ovx-drop keys shown.
_SAMPLER = (
    """
window.__u377 = [];
window.__u377_run = function (ms) {
    const t0 = performance.now();
    function tick() {
        const el = document.querySelector('@ICON@');
        const c = document.querySelector('@CHIP@');
        if (el) {
            const landed = !!c && !c.hidden && !!c.querySelector('.capability-gap-verdict');
            const shown = new Set();
            for (const n of document.querySelectorAll('@PANE@ [data-ovx-drop]')) {
                if (n.getBoundingClientRect().height > 0) shown.add(n.dataset.ovxDrop);
            }
            window.__u377.push([el.getBoundingClientRect().top, landed, [...shown].sort().join(',')]);
        }
        if (performance.now() - t0 < ms) requestAnimationFrame(tick);
    }
    requestAnimationFrame(tick);
};
window.__u377_run(4000);
""".replace("@ICON@", ICON)
    .replace("@CHIP@", CHIP)
    .replace("@PANE@", PANE)
)

_STATE_JS = (
    """() => {
    const r = (s) => { const e = document.querySelector(s); if (!e) return null;
        const b = e.getBoundingClientRect(); return {top: b.top, bottom: b.bottom, height: b.height}; };
    const pane = document.querySelector('@PANE@');
    const chip = document.querySelector('@CHIP@');
    const shown = new Set();
    for (const n of document.querySelectorAll('@PANE@ [data-ovx-drop]')) {
        if (n.getBoundingClientRect().height > 0) shown.add(n.dataset.ovxDrop);
    }
    return {
        anchor: pane ? (pane.dataset.ovxAnchor || null) : null,
        pane: r('@PANE@'), body: r('@BODY@'), chip: r('@CHIP@'),
        chipDropped: !!chip && chip.hasAttribute('data-ovx-dropped'),
        chipDisplay: chip ? getComputedStyle(chip).display : null,
        shown: [...shown].sort(),
    };
}""".replace("@PANE@", PANE)
    .replace("@BODY@", BODY)
    .replace("@CHIP@", CHIP)
)


def _shape_ok(route):
    body = {
        "ok": True,
        "baseline_pct": {"damage": 40, "survivability": 30, "utility": 30},
        "shaped_pct": {"damage": 50, "survivability": 25, "utility": 25},
    }
    route.fulfill(status=200, content_type="application/json", body=json.dumps(body))


def _fulfil_with(payload):
    def handler(route):
        route.fulfill(status=200, content_type="application/json", body=json.dumps(payload))

    return handler


def _open(pw_browser, mock_server, size, query, layout=None, sections=False):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": size[0], "height": size[1]})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    if layout is not None:
        page.add_init_script(f"localStorage.setItem('rc-overlay-layout', {json.dumps(json.dumps(layout))});")
    page.add_init_script(_SAMPLER)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route("**/api/ds-shape*", _shape_ok)
    if sections:
        clock = RepaintClock(page)
        # The two data-gated build sections (DEFENSE, COUNTER), real producer
        # payloads (see test_overlay_build_grown_fit.py).
        page.route("**/api/ds-preview", _fulfil_with(_DS_PREVIEW))
        page.route("**/api/build-plan", _fulfil_with(_BUILD_PLAN))
    try:
        page.goto(
            mock_server.url + f"/?ui_mock=1&mode=sr{query}#active-match", wait_until="domcontentloaded", timeout=15_000
        )
        page.wait_for_selector(ICON, timeout=10_000)
        page.wait_for_function(_LANDED_JS, timeout=10_000)
        page.wait_for_timeout(600)
        if sections:
            # After the LIVE row's first frames were sampled in real time.
            clock.wait("() => !!document.querySelector('" + PANE + ' [data-ovx-drop="defense"]' + "')", timeout=10_000)
    except Exception:
        page.close()
        ctx.close()
        raise
    return ctx, page, errors


def _assert_still(rows, label):
    before = [r for r in rows if not r[1]]
    after = [r for r in rows if r[1]]
    # Not vacuous: the LIVE row was drawn before the chip landed, and sampled
    # again after.
    assert before, f"{label}: no frame caught the LIVE row before the chip landed"
    assert after, f"{label}: no frame after the chip landed"
    ref = before[-1]
    moved = sorted({round(r[0], 1) for r in after if abs(r[0] - ref[0]) > 0.5})
    assert not moved, f"{label}: the LIVE icon moved when the GAP chip landed: {round(ref[0], 1)} -> {moved}"
    changed = sorted({r[2] for r in after if r[2] != ref[2]})
    assert not changed, f"{label}: the chip landing changed the shown sections: {ref[2]!r} -> {changed}"
    return before, after


# The default placement on a 1080-tall design field: bottom-pinned at the cap.
_CAPPED = [
    ((1920, 1080), "&overlay=1"),
    ((2560, 1440), "&overlay=1&ovscale=1.333"),
]
_CAPPED_IDS = ["1920x1080", "2560x1440-ovscale"]


@pytest.mark.parametrize("size,query", _CAPPED, ids=_CAPPED_IDS)
def test_chip_landing_leaves_the_capped_bottom_anchored_live_row_still(mock_server, pw_browser, size, query):
    ctx, page, errors = _open(pw_browser, mock_server, size, query)
    try:
        rows = page.evaluate("window.__u377")
        before, _after = _assert_still(rows, "load")
        # The first LIVE icon never moved from its first draw either.
        first = before[0][0]
        moved = sorted({round(r[0], 1) for r in rows if abs(r[0] - first) > 0.5})
        assert not moved, f"the LIVE icon moved after its first draw: {round(first, 1)} -> {moved}"
        s = page.evaluate(_STATE_JS)
        assert s["anchor"] == "bottom", s
        # The chip yielded whole; THREATS, painted first, kept its place.
        assert s["chipDropped"] and s["chipDisplay"] == "none", s
        assert "threats" in s["shown"] and "capgap" not in s["shown"], s
        assert errors == []
    finally:
        page.close()
        ctx.close()


@pytest.mark.parametrize("size,query", _CAPPED, ids=_CAPPED_IDS)
def test_chip_relanding_with_defense_and_counter_leaves_the_live_row_still(mock_server, pw_browser, size, query):
    """Live games carry DEFENSE and COUNTER too. With both in, the chip is
    hidden, then lands again by the same two writes renderCapabilityGapChip
    makes (un-hide, verdict markup), and the LIVE row and the shown sections
    hold."""
    ctx, page, errors = _open(pw_browser, mock_server, size, query, sections=True)
    try:
        page.wait_for_timeout(400)
        s0 = page.evaluate(
            """async () => {
            const chip = document.querySelector('@CHIP@');
            const html = chip.innerHTML;
            chip.hidden = true;
            chip.innerHTML = '';
            await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
            const st = (@STATE@)();
            window.__u377 = [];
            window.__u377_run(1500);
            await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
            chip.hidden = false;
            chip.innerHTML = html;
            return st;
        }""".replace("@CHIP@", CHIP).replace("@STATE@", _STATE_JS)
        )
        # Not vacuous: before the landing the widget is bottom-pinned and
        # shows DEFENSE.
        assert s0["anchor"] == "bottom", s0
        assert "defense" in s0["shown"], s0
        page.wait_for_timeout(1700)
        rows = page.evaluate("window.__u377")
        _assert_still(rows, "relanding")
        s = page.evaluate(_STATE_JS)
        assert s["chipDropped"] and s["chipDisplay"] == "none", s
        assert s["shown"] == s0["shown"], (s0, s)
        assert errors == []
    finally:
        page.close()
        ctx.close()


def _assert_landed_frame(rows):
    """S144-U-378 (S144-U-377 FUTURE 2): a case that asserts the LIVE row held
    proves the sampler saw it AFTER the chip landed too (it stops at 4000 ms)."""
    after = [r for r in rows if r[1]]
    assert after, "no frame sampled after the chip landed"
    return after


def test_bottom_anchored_with_room_shows_the_chip_above_the_body(mock_server, pw_browser):
    """BUILD dragged out of w-call's column (no floor, cap H - 32): there is
    room, so the chip shows above the body, the widget grows upward and the
    LIVE row holds."""
    layout = {"w-build": {"x": 700, "y": 800}}
    ctx, page, errors = _open(pw_browser, mock_server, (1920, 1080), "&overlay=1", layout)
    try:
        rows = page.evaluate("window.__u377")
        before = [r for r in rows if not r[1]]
        assert before, "no frame caught the LIVE row before the chip landed"
        _assert_landed_frame(rows)
        first = before[0][0]
        moved = sorted({round(r[0], 1) for r in rows if abs(r[0] - first) > 0.5})
        assert not moved, f"the LIVE icon moved: {round(first, 1)} -> {moved}"
        s = page.evaluate(_STATE_JS)
        assert s["anchor"] == "bottom", s
        assert not s["chipDropped"] and s["chip"]["height"] > 0, s
        assert s["chip"]["bottom"] <= s["body"]["top"] + 0.5, s
        assert "threats" in s["shown"] and "capgap" in s["shown"], s
        assert errors == []
    finally:
        page.close()
        ctx.close()


def test_top_anchored_keeps_the_s144u283_order(mock_server, pw_browser):
    """Top-pinned (a 923x1280 window, default y above H / 2): the chip sits
    under the body (S144-U-376), THREATS drops before it, and the LIVE row
    holds."""
    ctx, page, errors = _open(pw_browser, mock_server, (923, 1280), "&overlay=1")
    try:
        rows = page.evaluate("window.__u377")
        before = [r for r in rows if not r[1]]
        assert before
        _assert_landed_frame(rows)
        first = before[0][0]
        moved = sorted({round(r[0], 1) for r in rows if abs(r[0] - first) > 0.5})
        assert not moved, f"the LIVE icon moved: {round(first, 1)} -> {moved}"
        s = page.evaluate(_STATE_JS)
        assert s["anchor"] == "top", s
        assert not s["chipDropped"] and s["chip"]["height"] > 0, s
        assert "capgap" in s["shown"] and "threats" not in s["shown"], s
        assert errors == []
    finally:
        page.close()
        ctx.close()
