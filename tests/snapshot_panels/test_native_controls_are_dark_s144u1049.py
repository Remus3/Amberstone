"""
tests/snapshot_panels/test_native_controls_are_dark_s144u1049.py
The parts the browser draws itself are dark, like the page (s144 lane uiux,
S144-U-1049).

Every theme is dark, but no page said so, and a browser then draws its own
parts in their light form: a white scrollbar gutter down the side of every
view that scrolls, and white wells in an unticked checkbox and a slider.

Contract: every scrollbar and native control on the dashboard, the overlay,
the Ops page and the vision calibrator is drawn dark, and a checkbox or a
slider still stands out from the card it sits on in all six themes. The
overlay's page stays see-through.
"""
import io

import pytest

from tests.snapshot_panels._webfont_stub import OfflineWebfontBrowser
from tests.snapshot_panels.test_bars_and_marks_in_high_contrast_s144u1048 import _case
from tests.snapshot_panels.test_focus_ring_in_high_contrast_s144u1045 import _SETTLED

Image = pytest.importorskip("PIL.Image")

_THEMES = ("hextech", "terminal", "ember", "bloodmoon", "moonlit", "arcane")
_VIEWS = ("home", "lobby", "champ-select", "am-sr", "tft-comps", "last-match",
          "history", "user-builds", "bi-items", "settings", "replay")

_NOT_DARK = """() => [...document.querySelectorAll('select, input, textarea, button')]
  .filter((e) => getComputedStyle(e).colorScheme !== 'dark')
  .map((e) => e.tagName + '#' + e.id + '.' + e.className)"""

# The on-screen part of every scrollbar the page draws.
_BARS = """() => {
  const out = [];
  for (const e of document.querySelectorAll('body, body *')) {
    const c = getComputedStyle(e);
    if (!/auto|scroll/.test(c.overflowX + c.overflowY) || !e.checkVisibility()) continue;
    const b = e.getBoundingClientRect();
    const px = (v) => parseFloat(v) || 0;
    const v = e.offsetWidth - e.clientWidth - px(c.borderLeftWidth) - px(c.borderRightWidth);
    const h = e.offsetHeight - e.clientHeight - px(c.borderTopWidth) - px(c.borderBottomWidth);
    const add = (x0, y0, x1, y1) => {
      x0 = Math.ceil(Math.max(0, x0)); y0 = Math.ceil(Math.max(0, y0));
      x1 = Math.floor(Math.min(innerWidth, x1)); y1 = Math.floor(Math.min(innerHeight, y1));
      const top = document.elementFromPoint((x0 + x1) / 2, (y0 + y1) / 2);
      if (x1 - x0 > 2 && y1 - y0 > 2 && top === e) {
        out.push({who: e.tagName + '#' + e.id + '.' + e.className,
                  clip: {x: x0, y: y0, width: x1 - x0, height: y1 - y0}});
      }
    };
    const r = b.right - px(c.borderRightWidth), d = b.bottom - px(c.borderBottomWidth);
    if (v > 2) add(r - v, b.top + px(c.borderTopWidth), r, d);
    if (h > 2) add(b.left + px(c.borderLeftWidth), d - h, r, d);
  }
  return out;
}"""


def _lum(px):
    part = [v / 255 for v in px[:3]]
    part = [v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4 for v in part]
    return 0.2126 * part[0] + 0.7152 * part[1] + 0.0722 * part[2]


def _ratio(a, b):
    hi, lo = max(_lum(a), _lum(b)), min(_lum(a), _lum(b))
    return (hi + 0.05) / (lo + 0.05)


def _shot(page, clip):
    return Image.open(io.BytesIO(page.screenshot(clip=clip, animations="disabled"))).convert("RGB")


@pytest.fixture(scope="module")
def with_scrollbars(pw_browser):
    """Headless Chromium hides scrollbars by default; this one draws them."""
    b = pw_browser.browser_type.launch(
        headless=True,
        args=["--no-sandbox", "--disable-dev-shm-usage"],
        ignore_default_args=["--hide-scrollbars"],
    )
    yield OfflineWebfontBrowser(b)
    b.close()


@pytest.mark.parametrize("case", _VIEWS)
def test_every_scrollbar_and_control_is_dark(case, mock_server, with_scrollbars):
    ctx, page = _case(with_scrollbars, mock_server, case, "none")
    try:
        assert not page.evaluate(_NOT_DARK)
        page.set_viewport_size({"width": 768, "height": 368})
        assert page.evaluate(_SETTLED)
        bars = page.evaluate(_BARS)
        assert bars, "nothing scrolls at 768x368"
        light = []
        for bar in bars:
            im = _shot(page, bar["clip"])
            share = sum(n for n, px in im.getcolors(1 << 24) if _lum(px) > 0.5)
            if share:
                light.append((bar["who"], share / (im.width * im.height)))
        assert not light, light
    finally:
        ctx.close()


@pytest.mark.parametrize("theme", _THEMES)
def test_checkbox_and_slider_stand_out_from_their_card(theme, mock_server, pw_browser):
    ctx, page = _case(pw_browser, mock_server, "settings", "none")
    try:
        page.evaluate("""(t) => {
          document.documentElement.dataset.theme = t;
          document.querySelector('#set-push-runes').checked = false;
          document.querySelector('#set-pgr-baseline').value = 5;
        }""", theme)
        assert page.evaluate(_SETTLED)
        for sel in ("#set-push-runes", "#set-pgr-baseline"):
            el = page.locator(sel)
            el.scroll_into_view_if_needed()
            b = el.bounding_box()
            # The slider sits at its low end, so its right half is empty track.
            x = b["x"] + (b["width"] * 0.6 if "baseline" in sel else 0)
            w = b["width"] * 0.3 if "baseline" in sel else b["width"]
            im = _shot(page, {"x": x, "y": b["y"], "width": w, "height": b["height"]})
            side = _shot(page, {"x": b["x"] - 6, "y": b["y"], "width": 3, "height": 3})
            card = side.getpixel((1, 1))
            col = [im.getpixel((im.width // 2, y)) for y in range(im.height)]
            assert max(_lum(px) for px in col) < 0.5, (sel, "is light")
            edge = max(_ratio(px, card) for px in col)
            assert edge >= 3, (sel, theme, round(edge, 2))
    finally:
        ctx.close()


def test_overlay_controls_are_dark_and_its_page_is_see_through(mock_server, pw_browser):
    ctx, page = _case(pw_browser, mock_server, "ov-sr", "none")
    try:
        assert page.locator(".ovset-sel > select").count() > 0
        assert not page.evaluate(_NOT_DARK)
        assert page.evaluate("getComputedStyle(document.documentElement).colorScheme") == "normal"
        page.add_style_tag(content="body { visibility: hidden !important; }"
                                   " body * { visibility: hidden !important; }")
        # Hiding the page starts its own visibility transitions; the shot is
        # of the page once they end, not mid-fade (red 6 in 10 runs, s203).
        im = Image.open(io.BytesIO(page.screenshot(
            omit_background=True, animations="disabled"))).convert("RGBA")
        assert im.getchannel("A").getextrema() == (0, 0)
    finally:
        ctx.close()


@pytest.mark.parametrize("path", ["ops.html", "vision_calibrator.html"])
def test_the_other_pages_are_dark(path, mock_server, with_scrollbars):
    page = with_scrollbars.new_page(viewport={"width": 768, "height": 240})
    try:
        page.goto(f"{mock_server.url}/{path}", wait_until="load", timeout=15_000)
        page.add_style_tag(content="html { min-height: 400px; overflow-y: scroll; }")
        assert page.evaluate("getComputedStyle(document.documentElement).colorScheme") == "dark"
        width = page.evaluate("innerWidth - document.documentElement.clientWidth")
        assert width > 2, "no scrollbar"
        im = _shot(page, {"x": 768 - width, "y": 0, "width": width, "height": 240})
        assert max(_lum(px) for _, px in im.getcolors(1 << 24)) < 0.5
    finally:
        page.close()
