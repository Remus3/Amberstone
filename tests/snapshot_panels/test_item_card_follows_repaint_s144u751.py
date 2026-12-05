"""
tests/snapshot_panels/test_item_card_follows_repaint_s144u751.py
S144-U-751 (s144 uiux): a WP-D1 item card (#rc-item-tip,
web/js/lib/overlay_tooltip.js) that is up when the BUILD pane repaints
(web/js/panels/active_match.js _renderAmBuildBody) is handed to the icon the
repaint built in its icon's place, in real headless Chromium.

WHY. S144-U-607 repaints every BUILD pane on rc:recipes-ready, the event
S144-U-447 repaints a shown card on. The pane repaint wipes and rebuilds
every icon, so the card stayed up over an icon that had left the page: no
icon named it in aria-describedby (MEASURED: described None, 0 icons naming
the card, 200 ms after the dictionary landed) until the pointer's next move
re-armed the rebuilt icon 350 ms later. That turned
test_item_card_repaint_on_dict_land.py red at the lane tip. Any other BUILD
repaint under a shown card (a new pick, a buy) did the same.

Drive path: /?ui_mock=1&mode=sr#active-match (the committed SR fixture),
dashboard and overlay shell. The repaint is driven by dispatching
rc:recipes-ready (the S144-U-607 path) and the card is read in the SAME
task, so no pointer move and no re-arm can stand in for the hand-over. Each
case first proves the icon really was rebuilt (the old node left the page).

Cases:
- pointer: the card stays visible with its item, beside the rebuilt icon at
  the same slot, which is the one icon naming it.
- keyboard: focus comes back to the rebuilt icon, which names the card.
- pointer left before the repaint: the hide grace still hides the card and
  no icon names it.
- the item left the pane: the card hides at once, never stranded (the old
  icon's key is re-tagged before the repaint, so no rebuilt icon matches it).
"""
import json

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

ICON = "#view-active-match .bm-live .bm-strip [data-radial-item]"

_SHAPE_OK = {
    "ok": True,
    "baseline_pct": {"damage": 40, "survivability": 30, "utility": 30},
    "shaped_pct": {"damage": 50, "survivability": 25, "utility": 25},
}

# Rebuild the BUILD pane and read the card in the same task.
_REPAINT = """([sel, n, gone]) => {
  const before = document.querySelectorAll(sel)[n];
  if (gone) before.setAttribute('data-item-tip', 's144u751-gone');
  const t = document.querySelector('#rc-item-tip');
  const at = t ? [t.style.left, t.style.top] : null;
  document.dispatchEvent(new CustomEvent('rc:recipes-ready'));
  const icons = Array.from(document.querySelectorAll(sel));
  return {
    rebuilt: !before.isConnected && icons.length > n && icons[n] !== before,
    vis: t ? getComputedStyle(t).visibility : null,
    first: t && t.firstElementChild ? t.firstElementChild.textContent : null,
    at: at,
    // The card's top in screen px against the rebuilt icon's top (the card
    // carries the body zoom, overlay_tooltip.js _place).
    gap: (t && icons[n]) ? Math.abs(parseFloat(t.style.top)
      * (parseFloat(getComputedStyle(document.body).zoom) || 1)
      - icons[n].getBoundingClientRect().top) : null,
    described: icons.map((e) => e.getAttribute('aria-describedby')),
    naming: document.querySelectorAll('[aria-describedby="rc-item-tip"]').length,
    active: icons.indexOf(document.activeElement),
  };
}"""

_STATE = """(sel) => {
  const t = document.querySelector('#rc-item-tip');
  return {
    vis: t ? getComputedStyle(t).visibility : null,
    naming: document.querySelectorAll('[aria-describedby="rc-item-tip"]').length,
  };
}"""


def _settle(page):
    last = None
    for _ in range(30):
        box = page.locator(ICON).nth(0).bounding_box()
        if box is not None and box == last:
            return
        last = box
        page.wait_for_timeout(300)
    raise AssertionError(f"the icon strip never settled: {last}")


@pytest.fixture(params=["", "&overlay=1"], ids=["dashboard", "overlay"])
def am(request, mock_server, pw_browser):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route("**/api/ds-shape*", lambda r: r.fulfill(
        status=200, content_type="application/json",
        body=json.dumps(_SHAPE_OK)))
    try:
        page.goto(mock_server.url
                  + f"/?ui_mock=1&mode=sr{request.param}#active-match",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_selector(ICON, timeout=10_000)
        _settle(page)
        page.mouse.move(0, 0)
        yield page, errors
    finally:
        page.close()
        ctx.close()


def _name(page, n):
    return page.locator(ICON).nth(n).evaluate(
        "el => (el.querySelector('img') || {}).alt || ''")


def _wait_shown(page, name):
    page.wait_for_function(
        "(nm) => { const t = document.querySelector('#rc-item-tip');"
        " return !!t && getComputedStyle(t).visibility === 'visible'"
        " && !!t.firstElementChild && t.firstElementChild.textContent === nm; }",
        arg=name, timeout=2_000)


def _hover(page, n):
    icon = page.locator(ICON).nth(n)
    icon.hover()
    assert icon.evaluate("el => el.matches(':hover')"), "pointer not on icon"
    _wait_shown(page, _name(page, n))


def test_a_shown_card_moves_to_the_rebuilt_icon(am):
    page, errors = am
    name = _name(page, 0)
    _hover(page, 0)
    out = page.evaluate(_REPAINT, [ICON, 0, False])
    assert out["rebuilt"], out
    assert out["vis"] == "visible", out
    assert out["first"] == name, out
    # The card sits beside the rebuilt icon (within 1 px of its top).
    assert out["gap"] is not None and out["gap"] <= 1, out
    assert out["described"][0] == "rc-item-tip", out
    assert out["naming"] == 1, out
    assert not errors, errors[:3]


def test_a_keyboard_card_follows_focus_to_the_rebuilt_icon(am):
    page, errors = am
    name = _name(page, 1)
    page.locator(ICON).nth(0).focus()
    page.keyboard.press("Tab")
    _wait_shown(page, name)
    out = page.evaluate(_REPAINT, [ICON, 1, False])
    assert out["rebuilt"], out
    assert out["active"] == 1, out
    assert out["vis"] == "visible", out
    assert out["first"] == name, out
    assert out["described"][1] == "rc-item-tip", out
    assert out["naming"] == 1, out
    assert not errors, errors[:3]


def test_a_card_the_pointer_left_still_hides_after_the_repaint(am):
    page, errors = am
    _hover(page, 0)
    page.mouse.move(0, 0)
    out = page.evaluate(_REPAINT, [ICON, 0, False])
    assert out["rebuilt"], out
    page.wait_for_function(
        "() => getComputedStyle(document.querySelector('#rc-item-tip'))"
        ".visibility === 'hidden'", timeout=2_000)
    page.wait_for_timeout(600)
    state = page.evaluate(_STATE, ICON)
    assert state == {"vis": "hidden", "naming": 0}, state
    assert not errors, errors[:3]


def test_a_card_whose_item_left_the_pane_hides(am):
    page, errors = am
    _hover(page, 0)
    out = page.evaluate(_REPAINT, [ICON, 0, True])
    assert out["rebuilt"], out
    assert out["vis"] == "hidden", out
    assert out["naming"] == 0, out
    assert not errors, errors[:3]
