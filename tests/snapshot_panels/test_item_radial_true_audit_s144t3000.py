"""S144-T-3000 .. S144-T-3002 (s144 true-audit) - the build-order ring
(web/js/lib/overlay_item_radial.js), measured in headless Chromium.

S144-T-3000. The ring copies the body zoom (overlay ``ovscale``, 0.8 to 1.6)
and is position:fixed, so its own zoom multiplies its left / top. It wrote
screen px without dividing by the zoom, so at any scale but 1 the ring opened
away from the cursor, and past the window edge near the right or bottom.

S144-T-3001. Opening the ring with a held Enter or Space moved focus to EARLY
and the key's auto-repeat then pressed it, so a long press changed the build
order nobody chose (and a held Enter reopened the ring and did it again).

S144-T-3002. A repaint hook that threw left the ring open over the page.
"""

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

# A wired icon of our own at a known place, with its actions counted.
_WIRE = """async ([x, y, boom]) => {
    const m = await import('/js/lib/overlay_item_radial.js');
    const el = document.createElement('div');
    el.id = 't3000';
    el.style.cssText = `position:fixed;left:${x}px;top:${y}px;width:44px;height:44px;`;
    document.documentElement.appendChild(el);
    window.__acts = [];
    m.installItemRadial(el, 3031, (a) => {
        window.__acts.push(a);
        if (boom) throw new Error('t3002 hook');
    }, 'Infinity Edge', 'Infinity Edge');
}"""

_BOX = """() => {
    const r = document.querySelector('#rc-item-radial');
    const b = r.getBoundingClientRect();
    return {cx: b.left + b.width / 2, cy: b.top + b.height / 2, l: b.left, t: b.top,
            r: b.right, b: b.bottom, w: b.width, vw: innerWidth, vh: innerHeight,
            vis: r.style.visibility, zoom: parseFloat(getComputedStyle(document.body).zoom)};
}"""

_STATE = """() => {
    const r = document.querySelector('#rc-item-radial');
    const a = document.activeElement;
    return {acts: window.__acts, vis: r ? r.style.visibility : null,
            focus: a ? (a.getAttribute('data-action') || a.id) : null};
}"""


@pytest.fixture
def opened(mock_server, pw_browser):
    made = []

    def go(scale=None, at=(600, 400), boom=False):
        mock_server._store["data"] = {}
        ctx = pw_browser.new_context(viewport={"width": 1920, "height": 1080})
        made.append(ctx)
        page = ctx.new_page()
        page.add_init_script(_WS_STUB)
        errors: list[str] = []
        page.on("pageerror", lambda err: errors.append(str(err)))
        query = "&overlay=1" + (f"&ovscale={scale}" if scale else "")
        page.goto(mock_server.url + f"/?ui_mock=1&mode=sr{query}#active-match",
                  wait_until="domcontentloaded", timeout=15_000)
        want = scale or 1
        page.wait_for_function(
            "z => document.body.dataset.shell === 'overlay'"
            " && Math.abs(parseFloat(getComputedStyle(document.body).zoom) - z) < 0.001",
            arg=want, timeout=10_000)
        page.evaluate(_WIRE, [at[0], at[1], boom])
        return page, errors

    yield go
    for ctx in made:
        ctx.close()


def _right_click(page, x, y):
    # A real MouseEvent: locator.dispatch_event("contextmenu", ...) was measured
    # dropping clientX / clientY (the ring opened at 0, 0).
    page.evaluate(
        "([x, y]) => document.getElementById('t3000').dispatchEvent(new MouseEvent("
        "'contextmenu', {clientX: x, clientY: y, bubbles: true, cancelable: true}))", [x, y])


@pytest.mark.parametrize("scale", [None, 0.8, 1.25, 1.6])
def test_ring_is_centred_on_the_cursor_at_every_overlay_scale(opened, scale):
    page, errors = opened(scale)
    _right_click(page, 900, 600)
    b = page.evaluate(_BOX)
    assert b["vis"] == "visible", b
    # The ring still grows with the overlay (210px wide at scale 1).
    assert abs(b["w"] - 210 * (scale or 1)) < 2, b
    assert abs(b["cx"] - 900) <= 2 and abs(b["cy"] - 600) <= 2, b
    assert not errors, errors


@pytest.mark.parametrize("scale", [0.8, 1.6])
@pytest.mark.parametrize("at", [(1915, 1075), (2, 2)], ids=["bottom-right", "top-left"])
def test_ring_stays_inside_the_window_at_every_overlay_scale(opened, scale, at):
    page, errors = opened(scale)
    _right_click(page, *at)
    b = page.evaluate(_BOX)
    assert b["l"] >= 4 and b["t"] >= 4, b
    assert b["r"] <= b["vw"] - 4 and b["b"] <= b["vh"] - 4, b
    # Clamped to the 6px gap, not just somewhere inside.
    near = (b["vw"] - b["r"], b["vh"] - b["b"]) if at[0] > 100 else (b["l"], b["t"])
    assert max(near) <= 8, b
    assert not errors, errors


def test_keyboard_ring_is_centred_on_its_icon_when_scaled(opened):
    page, errors = opened(1.6)
    page.locator("#t3000").focus()
    page.keyboard.press("Enter")
    b = page.evaluate(_BOX)
    assert abs(b["cx"] - 622) <= 2 and abs(b["cy"] - 422) <= 2, b
    assert not errors, errors


@pytest.mark.parametrize("key", ["Enter", " "], ids=["enter", "space"])
def test_a_held_opening_key_never_presses_a_wedge(opened, key):
    page, errors = opened()
    page.locator("#t3000").focus()
    for _ in range(4):  # the 2nd and later downs carry repeat = true
        page.keyboard.down(key)
    page.keyboard.up(key)
    assert page.evaluate(_STATE) == {"acts": [], "vis": "visible", "focus": "earlier"}
    # A fresh press still works the wedge, once, and closes the ring.
    page.keyboard.press(key)
    assert page.evaluate(_STATE) == {"acts": ["earlier"], "vis": "hidden", "focus": "t3000"}
    assert not errors, errors


def test_a_held_enter_on_a_wedge_acts_once_and_does_not_reopen(opened):
    page, errors = opened()
    page.locator("#t3000").focus()
    page.keyboard.press("Enter")
    page.keyboard.press("ArrowRight")
    for _ in range(4):
        page.keyboard.down("Enter")
    page.keyboard.up("Enter")
    assert page.evaluate(_STATE) == {"acts": ["later"], "vis": "hidden", "focus": "t3000"}
    assert not errors, errors


def test_a_held_tab_still_walks_the_ring(opened):
    page, errors = opened()
    page.locator("#t3000").focus()
    page.keyboard.press("Enter")
    for _ in range(3):  # later, then (repeats) defer, keep
        page.keyboard.down("Tab")
    page.keyboard.up("Tab")
    assert page.evaluate(_STATE) == {"acts": [], "vis": "visible", "focus": "keep"}
    assert not errors, errors


def test_a_throwing_repaint_hook_still_closes_the_ring(opened):
    page, errors = opened(boom=True)
    page.locator("#t3000").focus()
    page.keyboard.press("Enter")
    page.keyboard.press("Enter")
    s = page.evaluate(_STATE)
    assert s == {"acts": ["earlier"], "vis": "hidden", "focus": "t3000"}, s
    assert page.locator("#t3000").get_attribute("aria-expanded") == "false"
    # The error is not swallowed.
    assert any("t3002 hook" in e for e in errors), errors
