"""
S144-U-348 (s144 uiux) - the Active Match SHAPER steppers say which axis
they move. Each of the six "-" / "+" buttons in the DMG / SURV / UTIL strip
carries an accessible name naming its direction and its axis.

THE DEFECT. web/js/panels/ds_shaper.js _buildAxis builds every axis as a
"-" button, the value and a "+" button, with the axis caption (DMG / SURV /
UTIL) in a separate span below them. The buttons carried no aria-label, so
their accessible names were the bare glyphs "-" and "+": a screen-reader
user tabbing the strip heard "minus, button" / "plus, button" six times
with nothing saying which of the three emphasis axes each one changes.
MEASURED headless under /?ui_mock=1&mode=sr#active-match at 1920x920
before the fix (Playwright aria snapshot): three `button "-"` and three
`button "+"`.

THE FIX. ds_shaper.js names each button "Decrease <axis>" / "Increase
<axis>" with the axis spelled out (damage, survivability, utility - the
route's own knob names), not the caption abbreviation, which a screen
reader spells letter by letter. The glyphs stay the visible text. WCAG
2.5.3 (label in name) does not bind a symbol-only label, and the W / L
ruling's "start with the visible text" rule is for letters and words.

WHAT IS MEASURED (headless Chromium accessibility snapshot, never a grep):
  - the strip holds exactly six buttons, named in render order
    Decrease / Increase damage, survivability, utility;
  - each name resolves to exactly one button on the page;
  - the visible glyphs are unchanged ("-" then "+" per axis);
  - pressing Enter on "Increase damage" moves the DMG value to 1 and
    "Decrease utility" moves UTIL to -1, and the names survive.
"""

import json
import re

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

STRIP = "#view-active-match .bm-shaper .bm-shaper-strip"
BTN = STRIP + " .bm-shaper-btn"

EXPECTED = [
    "Decrease damage", "Increase damage",
    "Decrease survivability", "Increase survivability",
    "Decrease utility", "Increase utility",
]

_SHAPE_OK = {"ok": True,
             "baseline_pct": {"damage": 40, "survivability": 30, "utility": 30},
             "shaped_pct": {"damage": 50, "survivability": 25, "utility": 25}}


def _open(pw_browser, mock_server, size=(1920, 920)):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": size[0], "height": size[1]})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route("**/api/ds-shape*", lambda r: r.fulfill(
        status=200, content_type="application/json",
        body=json.dumps(_SHAPE_OK)))
    try:
        page.goto(mock_server.url + "/?ui_mock=1&mode=sr#active-match",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_selector(BTN, timeout=10_000)
        page.mouse.move(0, 0)
    except Exception:
        page.close()
        ctx.close()
        raise
    return ctx, page, errors


def _name(loc):
    """The computed accessible name, read from the aria snapshot."""
    snap = loc.aria_snapshot()
    m = re.search(r'button "([^"]*)"', snap)
    if m:
        return m.group(1)
    m = re.search(r"button ([^\s\[:]+)", snap)
    return m.group(1) if m else ""


def _names(page):
    loc = page.locator(BTN)
    return [_name(loc.nth(i)) for i in range(loc.count())]


def _value(page, field):
    return page.locator(
        f'{STRIP} .bm-shaper-axis[data-axis="{field}"] .bm-shaper-val'
    ).inner_text().strip()


@pytest.fixture(scope="module")
def shaper(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server)
    yield page, errors
    page.close()
    ctx.close()


def test_six_steppers_name_their_axis(shaper):
    page, errors = shaper
    assert not errors, errors
    assert page.locator(BTN).count() == 6
    assert _names(page) == EXPECTED


@pytest.mark.parametrize("name", EXPECTED)
def test_each_name_resolves_to_one_button(shaper, name):
    page, _ = shaper
    assert page.get_by_role("button", name=name, exact=True).count() == 1


def test_visible_glyphs_unchanged(shaper):
    page, _ = shaper
    loc = page.locator(BTN)
    assert [loc.nth(i).inner_text().strip() for i in range(loc.count())] == [
        "-", "+"] * 3


def test_keyboard_step_moves_the_named_axis(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server)
    try:
        assert [_value(page, f) for f in
                ("damage", "survivability", "utility")] == ["0", "0", "0"]
        page.get_by_role("button", name="Increase damage", exact=True).focus()
        page.keyboard.press("Enter")
        page.get_by_role("button", name="Decrease utility", exact=True).focus()
        page.keyboard.press("Enter")
        assert [_value(page, f) for f in
                ("damage", "survivability", "utility")] == ["1", "0", "-1"]
        assert _names(page) == EXPECTED
        assert not errors, errors
    finally:
        page.close()
        ctx.close()
