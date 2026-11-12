"""
S144-U-358 (s144 uiux) - a SHAPER step is announced. After a press on one
of the Active Match DMG / SURV / UTIL steppers, a screen reader hears the
axis and its new level ("Damage 1") instead of nothing.

THE DEFECT. web/js/panels/ds_shaper.js _buildAxis writes the new level into
the axis value span (.bm-shaper-val) on every click, but that span is plain
text with no live-region semantics and focus stays on the pressed button,
so the change was silent: a screen-reader user pressing "Increase damage"
heard nothing about the level it reached, or that the clamp at +2 / -2 had
stopped the press. S144-U-348 named the buttons; this is the other half
(the FUTURE row filed by cycle 344).

THE RULING (docs/qa/UI_UX_PROGRAM_QA_2026-07-22.md, S144-U-358). One polite,
atomic status region per strip (.bm-shaper-status, role="status"), visually
hidden, holding ONE sentence for the last press:
  - a step that moves the level: "<Axis> <n>", plus ", maximum" /
    ", minimum" when it lands on the bound ("Damage 2, maximum");
  - a press the clamp stops: "<Axis> already at maximum, <n>" (or minimum),
    so the stopped press is not silent.
The region is empty on every (re)render, so painting the strip announces
nothing; the emphasis preview lines (.bm-shaper-out) stay silent (three
lines per press would be noise; they remain readable in browse mode). One
region for three axes, not one per axis, so a press never queues a
neighbour's stale value.

WHAT IS MEASURED (headless Chromium, aria snapshot + DOM, never a grep):
  - exactly one status region in the strip, role status, aria-live polite,
    aria-atomic true, empty after the render;
  - it is visually hidden (rect at most 1 x 1 px, out of flow), and the
    three axes sit where they sit without it;
  - keyboard steps write the sentences above, into the SAME node (a
    replaced node is not announced);
  - the six button names and the value spans are unchanged.
"""

import json

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

STRIP = "#view-active-match .bm-shaper .bm-shaper-strip"
BTN = STRIP + " .bm-shaper-btn"
STATUS = STRIP + " .bm-shaper-status"

_SHAPE_OK = {
    "ok": True,
    "baseline_pct": {"damage": 40, "survivability": 30, "utility": 30},
    "shaped_pct": {"damage": 50, "survivability": 25, "utility": 25},
}


def _open(pw_browser, mock_server, size=(1920, 920)):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": size[0], "height": size[1]})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route(
        "**/api/ds-shape*", lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps(_SHAPE_OK))
    )
    try:
        page.goto(mock_server.url + "/?ui_mock=1&mode=sr#active-match", wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_selector(BTN, timeout=10_000)
        page.mouse.move(0, 0)
    except Exception:
        page.close()
        ctx.close()
        raise
    return ctx, page, errors


def _press(page, name, times=1):
    btn = page.get_by_role("button", name=name, exact=True)
    btn.focus()
    for _ in range(times):
        page.keyboard.press("Enter")


def _status_text(page):
    return page.locator(STATUS).evaluate("el => el.textContent")


def _value(page, field):
    return page.locator(f'{STRIP} .bm-shaper-axis[data-axis="{field}"] .bm-shaper-val').inner_text().strip()


@pytest.fixture()
def shaper(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server)
    yield page, errors
    page.close()
    ctx.close()


def test_one_polite_atomic_status_region_empty_at_render(shaper):
    page, errors = shaper
    assert not errors, errors
    loc = page.locator(STATUS)
    assert loc.count() == 1
    attrs = loc.evaluate(
        "el => [el.getAttribute('role'), el.getAttribute('aria-live'), el.getAttribute('aria-atomic'), el.textContent]"
    )
    assert attrs == ["status", "polite", "true", ""]
    # One region for the whole strip, none per axis.
    assert page.locator("#view-active-match .bm-shaper [aria-live]").count() == 1


def test_region_is_visually_hidden_and_out_of_flow(shaper):
    page, _ = shaper
    box = page.locator(STATUS).evaluate(
        "el => { const r = el.getBoundingClientRect();"
        " const cs = getComputedStyle(el);"
        " return [r.width, r.height, cs.position, cs.overflow]; }"
    )
    assert box[0] <= 1 and box[1] <= 1, box
    assert box[2] == "absolute", box
    assert box[3] == "hidden", box
    # Out of flow: the three axes keep one row at the 1920 baseline, and
    # the strip is no wider than its three axes plus their two 16px gaps.
    geo = page.locator(STRIP).evaluate(
        "s => { const ax = [...s.querySelectorAll('.bm-shaper-axis')]"
        ".map(a => a.getBoundingClientRect());"
        " return [ax.map(r => Math.round(r.top)),"
        " Math.round(ax[2].right - ax[0].left),"
        " Math.round(ax.reduce((t, r) => t + r.width, 0) + 32)]; }"
    )
    tops, span, expect = geo
    assert len(set(tops)) == 1, tops
    assert abs(span - expect) <= 1, geo


def test_step_announces_axis_and_level(shaper):
    page, errors = shaper
    page.locator(STATUS).evaluate("el => { el.__u358 = 1; }")
    _press(page, "Increase damage")
    assert _status_text(page) == "Damage 1"
    _press(page, "Increase damage")
    assert _status_text(page) == "Damage 2, maximum"
    _press(page, "Increase damage")
    assert _status_text(page) == "Damage already at maximum, 2"
    assert _value(page, "damage") == "2"
    # Same node all along: a replaced region is not announced.
    assert page.locator(STATUS).evaluate("el => el.__u358") == 1
    assert not errors, errors


def test_minimum_and_axis_switch(shaper):
    page, _ = shaper
    _press(page, "Decrease utility")
    assert _status_text(page) == "Utility -1"
    _press(page, "Decrease utility")
    assert _status_text(page) == "Utility -2, minimum"
    _press(page, "Decrease utility")
    assert _status_text(page) == "Utility already at minimum, -2"
    _press(page, "Increase survivability")
    assert _status_text(page) == "Survivability 1"
    _press(page, "Decrease survivability")
    assert _status_text(page) == "Survivability 0"
    assert [_value(page, f) for f in ("damage", "survivability", "utility")] == ["0", "0", "-2"]


def test_status_region_in_accessibility_tree(shaper):
    page, _ = shaper
    _press(page, "Increase damage")
    snap = page.locator(STRIP).aria_snapshot()
    assert "status: Damage 1" in snap, snap
