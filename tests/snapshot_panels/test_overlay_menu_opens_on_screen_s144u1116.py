"""
tests/snapshot_panels/test_overlay_menu_opens_on_screen_s144u1116.py
The overlay menu opens inside the window wherever its square was dragged, and
the square stays on screen when the window shrinks (s144 lane uiux,
S144-U-1116).

Why: the square can be dragged anywhere, but the menu always hung under it and
to its right. Measured headless before the fix: with the square at the right or
the bottom edge every control of the menu was off the window (32 of 32 in SR,
14 of 14 in TFT) at 1366x768, 1920x1080 and 2560x1440. The menu is the only
in-game way back to a panel that was hidden. A window that shrank left the
square itself off the screen, because the resize pass skipped it.

The fix: web/js/lib/overlay_layout.js _placeMenu, run on every repaint of the
menu, every move of the square and every resize.
"""
import json

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

SIZES = [(1920, 1080, "1"), (2560, 1440, "1.333"), (1366, 768, "0.8")]
SPOTS = ["top-left", "top-right", "mid-left", "mid-right", "bottom-left",
         "bottom-right"]

# Every control is scrolled to inside the menu, then must sit whole in the
# window and be what a click at its centre lands on.
_READ = """() => {
  const m = document.querySelector('.ovx-launcher-menu');
  const box = (e) => {
    const r = e.getBoundingClientRect();
    return {l: r.left, t: r.top, r: r.right, b: r.bottom};
  };
  const inside = (b) => b.l >= -0.5 && b.t >= -0.5 && b.r <= innerWidth + 0.5
    && b.b <= innerHeight + 0.5;
  const menu = box(m);
  const bad = [];
  const ctl = [...m.querySelectorAll('button, input')];
  for (const e of ctl) {
    e.scrollIntoView({block: 'nearest'});
    const b = box(e);
    const hit = document.elementFromPoint((b.l + b.r) / 2, (b.t + b.b) / 2);
    if (!inside(b) || !hit || !(hit === e || e.contains(hit))) {
      bad.push([e.getAttribute('data-ovx-ctl'), b]);
    }
  }
  return {open: m.classList.contains('ovx-menu-open'), menu, inside: inside(menu),
          n: ctl.length, bad, square: box(document.getElementById('w-launcher')),
          win: [innerWidth, innerHeight]};
}"""


def _spot(name, w, h, scale):
    W, H = w / float(scale), h / float(scale)
    vert, horiz = name.split("-")
    return {"x": 24 if horiz == "left" else round(W - 48),
            "y": {"top": 24, "mid": round(H / 2), "bottom": round(H - 48)}[vert]}


def _open_page(pw_browser, mock_server, size, mode, launcher=None):
    w, h, scale = size
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(ignore_https_errors=True,
                                 viewport={"width": w, "height": h})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    if launcher:
        page.add_init_script(
            "localStorage.setItem('rc-overlay-layout', "
            + json.dumps(json.dumps({"w-launcher": launcher})) + ");")
    page.goto(f"{mock_server.url}/?ui_mock=1&mode={mode}&overlay=1&ovscale={scale}",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function(
        "() => document.body.classList.contains('ovx-ready')", timeout=15_000)
    if mode == "tft":
        page.wait_for_function(
            "() => document.body.dataset.ovxGame === 'tft'", timeout=15_000)
    return ctx, page


def _open_menu(page):
    page.locator(".ovx-launcher-icon").focus()
    page.keyboard.press("Enter")
    page.wait_for_selector(".ovx-launcher-menu.ovx-menu-open", state="attached",
                           timeout=5_000)


def _clear_of_square(res):
    m, s = res["menu"], res["square"]
    return m["b"] <= s["t"] or m["t"] >= s["b"] or m["r"] <= s["l"] or m["l"] >= s["r"]


def _assert_on_screen(res):
    assert res["open"], res
    assert res["n"] >= 10, res
    assert res["inside"], f"menu {res['menu']} in a window of {res['win']}"
    assert res["bad"] == [], f"controls out of reach: {res['bad']}"
    assert _clear_of_square(res), f"the menu covers its own square: {res}"


@pytest.mark.parametrize("mode", ["sr", "tft"])
@pytest.mark.parametrize("spot", SPOTS)
@pytest.mark.parametrize("size", SIZES, ids="{0[0]}x{0[1]}".format)
def test_every_menu_control_is_on_screen(size, spot, mode, mock_server, pw_browser):
    ctx, page = _open_page(pw_browser, mock_server, size, mode,
                           _spot(spot, *size))
    try:
        _open_menu(page)
        res = page.evaluate(_READ)
    finally:
        ctx.close()
    _assert_on_screen(res)


@pytest.mark.parametrize("scale", [0.5, 1.6])
def test_a_square_with_its_own_size_keeps_its_menu_on_screen(
        scale, mock_server, pw_browser):
    """No menu row sets the square's size, but a hand-edited layout can."""
    size = SIZES[0]
    ctx, page = _open_page(pw_browser, mock_server, size, "sr",
                           {**_spot("bottom-right", *size), "scale": scale})
    try:
        _open_menu(page)
        res = page.evaluate(_READ)
    finally:
        ctx.close()
    assert res["inside"], res
    assert res["bad"] == [], res


@pytest.mark.parametrize("size", SIZES, ids="{0[0]}x{0[1]}".format)
def test_the_default_corner_keeps_its_place(size, mock_server, pw_browser):
    """The menu still hangs 40 px under the square, level with its left edge."""
    ctx, page = _open_page(pw_browser, mock_server, size, "sr")
    try:
        _open_menu(page)
        res = page.evaluate(_READ)
    finally:
        ctx.close()
    z = float(size[2])
    assert res["menu"]["l"] - res["square"]["l"] == pytest.approx(z, abs=0.6), res
    assert res["menu"]["t"] - res["square"]["t"] == pytest.approx(41 * z, abs=0.6), res


def test_dragging_the_square_keeps_an_open_menu_on_screen(mock_server, pw_browser):
    ctx, page = _open_page(pw_browser, mock_server, SIZES[0], "sr")
    try:
        _open_menu(page)
        page.mouse.move(41, 41)
        page.mouse.down()
        page.mouse.move(1000, 600, steps=3)
        page.mouse.move(1889, 1049, steps=3)
        held = page.evaluate(_READ)
        page.mouse.up()
        dropped = page.evaluate(_READ)
        page.mouse.move(1889, 1049)
        page.mouse.down()
        page.mouse.move(41, 41, steps=4)
        page.mouse.up()
        home = page.evaluate(_READ)
    finally:
        ctx.close()
    for res in (held, dropped, home):
        _assert_on_screen(res)
    assert dropped["square"]["l"] > 1800 and dropped["square"]["t"] > 1000, dropped
    assert home["menu"]["t"] > home["square"]["b"], home


def test_a_smaller_window_keeps_the_square_and_its_menu_on_screen(
        mock_server, pw_browser):
    size = SIZES[0]
    ctx, page = _open_page(pw_browser, mock_server, size, "sr",
                           _spot("bottom-right", *size))
    try:
        _open_menu(page)
        page.evaluate("() => { window.__rsz = 0;"
                      " addEventListener('resize', () => { window.__rsz += 1; }); }")
        page.set_viewport_size({"width": 1366, "height": 768})
        page.wait_for_function("() => window.__rsz > 0 && innerWidth === 1366",
                               timeout=5_000)
        res = page.evaluate(_READ)
    finally:
        ctx.close()
    sq = res["square"]
    assert 0 <= sq["l"] and sq["r"] <= 1366 and 0 <= sq["t"] and sq["b"] <= 768, sq
    _assert_on_screen(res)


def test_a_repaint_keeps_the_menu_on_screen_and_the_list_where_it_was(
        mock_server, pw_browser):
    """A panel toggle rebuilds the menu: same place, same scroll, same focus."""
    size = SIZES[0]
    ctx, page = _open_page(pw_browser, mock_server, size, "sr",
                           _spot("bottom-right", *size))
    try:
        _open_menu(page)
        key = '[data-ovx-ctl="toggle:w-nextbuy"]'
        page.locator(key).focus()
        read = """() => { const m = document.querySelector('.ovx-launcher-menu');
          const r = m.getBoundingClientRect();
          return {box: [r.left, r.top, r.right, r.bottom].map(Math.round),
                  top: m.scrollTop, ctl: document.activeElement.dataset.ovxCtl}; }"""
        before = page.evaluate(read)
        page.keyboard.press("Space")
        page.wait_for_function(
            f"() => document.querySelector('{key}').getAttribute('aria-pressed') === 'false'",
            timeout=5_000)
        after = page.evaluate(read)
        res = page.evaluate(_READ)
    finally:
        ctx.close()
    assert before["top"] > 0, before
    assert after == before
    _assert_on_screen(res)
