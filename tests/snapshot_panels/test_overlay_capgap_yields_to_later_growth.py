"""
S144-U-378 (s144 uiux; S144-U-377 FUTURE 1) - in a BOTTOM-anchored overlay
BUILD widget, the GAP chip that yielded first comes back when later drops made
room for it.

THE QUESTION. S144-U-377 made the capability-gap chip
(#am-sugg-capability-gap, web/index.html, data-ovx-drop-first="bottom") the
FIRST section web/js/lib/overlay_layout.js _fitDropGroups drops in a
bottom-pinned w-build at its cap, so its late landing no longer evicts THREATS.
Its verifier asked what happens to a chip that already showed (it had room)
when live sections below the LIVE row (DEFENSE, COUNTER) land later and cross
the cap.

MEASURED (headless, ?ui_mock=1&mode=sr&overlay=1, the real DEFENSE / COUNTER
producer payloads of test_overlay_build_grown_fit.py held back by the network
route until the chip had landed; before: chip + THREATS shown):
- 1920x1080, w-call at y 60 (cap 802): the greedy pass dropped the chip, then
  THREATS, then COUNTER, leaving DEFENSE alone in a 628 px pane while chip +
  DEFENSE measured 748. The chip was gone for nothing.
- 1920x1080, w-call at y 20 (cap 842), and 2560x1440 ovscale 1.333: COUNTER +
  DEFENSE remain and the chip does not fit back.

THE RULING (adjudicated, option G, docs/qa/UI_UX_PROGRAM_QA_2026-07-22.md,
S144-U-378): keep the S144-U-377 order and add a give-back pass. A drop-first
section dropped before the last drop comes back if it fits (_giveBackOrder).
Only those: above the LIVE row in a bottom-pinned widget, their return never
moves it. Rejected: B, a painted chip keeps its slot (the layout would depend
on what painted first, and it drops COUNTER to keep an advisory chip).

WHAT IS PINNED: after the late sections land, the y 60 placement shows the chip
again beside DEFENSE; the y 20 placements keep COUNTER + DEFENSE with the chip
dropped (the give-back never trades an action row for the chip); nothing is
sliced; the LIVE row is inside the widget; a refit (resize) changes nothing.
"""

import json

import pytest

from tests.snapshot_panels._repaint_clock import RepaintClock
from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_overlay_build_grown_fit import _BUILD_PLAN, _DS_PREVIEW
from tests.snapshot_panels.test_overlay_capgap_yields_bottom_anchored_build import (
    _LANDED_JS,
    _STATE_JS,
    BODY,
    ICON,
    PANE,
    _shape_ok,
)

_DEFENSE = PANE + ' [data-ovx-drop="defense"]'

# The widget and the build body clip nothing (S144-U-283 all-or-nothing).
_CLIP_JS = (
    """() => {
    const f = (s) => { const e = document.querySelector(s);
        return {sh: e.scrollHeight, ch: e.clientHeight}; };
    const icon = document.querySelector('@ICON@').getBoundingClientRect();
    const pane = document.querySelector('@PANE@').getBoundingClientRect();
    return {pane: f('@PANE@'), body: f('@BODY@'), iconTop: icon.top, iconBottom: icon.bottom,
            paneTop: pane.top, paneBottom: pane.bottom};
}""".replace("@PANE@", PANE)
    .replace("@BODY@", BODY)
    .replace("@ICON@", ICON)
)

_PAYLOADS = {"/api/ds-preview": _DS_PREVIEW, "/api/build-plan": _BUILD_PLAN}


def _fulfil(route):
    path = "/api/ds-preview" if "ds-preview" in route.request.url else "/api/build-plan"
    route.fulfill(status=200, content_type="application/json", body=json.dumps(_PAYLOADS[path]))


def _land_late_sections(pw_browser, mock_server, size, query, layout):
    """Open the overlay with the DEFENSE / COUNTER producers held back, check
    the chip shows, release them, and return (ctx, page, errors, before)."""
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": size[0], "height": size[1]})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    clock = RepaintClock(page)
    page.add_init_script(f"localStorage.setItem('rc-overlay-layout', {json.dumps(json.dumps(layout))});")
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route("**/api/ds-shape*", _shape_ok)
    held = []

    def _hold(route):
        held.append(route)

    page.route("**/api/ds-preview", _hold)
    page.route("**/api/build-plan", _hold)
    try:
        page.goto(
            mock_server.url + f"/?ui_mock=1&mode=sr{query}#active-match",
            wait_until="domcontentloaded",
            timeout=15_000,
        )
        page.wait_for_selector(ICON, timeout=10_000)
        page.wait_for_function(_LANDED_JS, timeout=10_000)
        page.wait_for_timeout(600)
        s0 = page.evaluate(_STATE_JS)
        # Not vacuous: bottom-pinned, the chip SHOWS (it had room) beside
        # THREATS, and no late section has landed yet.
        assert s0["anchor"] == "bottom", s0
        assert not s0["chipDropped"] and s0["chip"]["height"] > 0, s0
        assert "capgap" in s0["shown"] and "threats" in s0["shown"], s0
        assert page.query_selector(_DEFENSE) is None, "DEFENSE landed before the producers were released"
        assert held, "the page never asked for the DEFENSE / COUNTER producers"
        # Release: every later request is answered at once, then the held ones.
        page.unroute("**/api/ds-preview")
        page.unroute("**/api/build-plan")
        page.route("**/api/ds-preview", _fulfil)
        page.route("**/api/build-plan", _fulfil)
        for route in held:
            _fulfil(route)
        clock.wait("() => !!document.querySelector('" + _DEFENSE + "')", timeout=10_000)
        page.wait_for_timeout(600)
    except Exception:
        page.close()
        ctx.close()
        raise
    return ctx, page, errors, s0


def _assert_fitted(page, s):
    c = page.evaluate(_CLIP_JS)
    assert s["anchor"] == "bottom", s
    # Nothing is sliced, and the LIVE row is inside the widget.
    assert c["pane"]["sh"] <= c["pane"]["ch"] + 1, c
    assert c["body"]["sh"] <= c["body"]["ch"] + 1, c
    assert c["paneTop"] - 0.5 <= c["iconTop"] and c["iconBottom"] <= c["paneBottom"] + 0.5, c


def _assert_refit_stable(page, s):
    """A refit of the same payload shows the same sections (no paint history)."""
    page.evaluate("() => window.dispatchEvent(new Event('resize'))")
    page.wait_for_timeout(500)
    again = page.evaluate(_STATE_JS)
    assert again["shown"] == s["shown"], (s, again)


def test_the_chip_comes_back_when_later_drops_made_room(mock_server, pw_browser):
    """1920x1080, w-call at y 60 (cap 802): DEFENSE alone left the pane at
    628 px; chip + DEFENSE fits, so the chip shows again."""
    ctx, page, errors, _s0 = _land_late_sections(
        pw_browser, mock_server, (1920, 1080), "&overlay=1", {"w-call": {"x": 180, "y": 60}}
    )
    try:
        s = page.evaluate(_STATE_JS)
        assert not s["chipDropped"] and s["chip"]["height"] > 0, s
        assert "capgap" in s["shown"] and "defense" in s["shown"], s
        # The chip comes back ABOVE the body, where its return moves nothing.
        assert s["chip"]["bottom"] <= s["body"]["top"] + 0.5, s
        _assert_fitted(page, s)
        _assert_refit_stable(page, s)
        assert errors == []
    finally:
        page.close()
        ctx.close()


_NO_ROOM = [
    ((1920, 1080), "&overlay=1"),
    ((2560, 1440), "&overlay=1&ovscale=1.333"),
]


@pytest.mark.parametrize("size,query", _NO_ROOM, ids=["1920x1080", "2560x1440-ovscale"])
def test_the_give_back_never_trades_an_action_row_for_the_chip(mock_server, pw_browser, size, query):
    """w-call at y 20 (cap 842 design px): COUNTER + DEFENSE fit and the chip
    does not fit back beside them, so it stays dropped and both action rows
    stay."""
    ctx, page, errors, _s0 = _land_late_sections(pw_browser, mock_server, size, query, {"w-call": {"x": 180, "y": 20}})
    try:
        s = page.evaluate(_STATE_JS)
        assert s["chipDropped"] and s["chipDisplay"] == "none", s
        assert "defense" in s["shown"] and "counter" in s["shown"] and "capgap" not in s["shown"], s
        _assert_fitted(page, s)
        _assert_refit_stable(page, s)
        assert errors == []
    finally:
        page.close()
        ctx.close()
