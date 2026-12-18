"""
tests/snapshot_panels/test_page_scrolls_whole_in_short_window_s144u1043.py
In a window 360 px high or less the dashboard scrolls as one page (s144 lane
uiux, S144-U-1043).

The header (97 to 139 px there) and the 42 px footer stayed on screen, and each
view scrolled between them: 87 px of it showed at 480x230 and 71 px of Active
Match at 320x256 (400% zoom). WCAG 1.4.10 (Reflow).

Contract, at 360 px high or less: the header, the view and the footer are one
page the wheel scrolls from end to end, so a view can fill the window; a view
change starts at the top; a control that Tab reaches is whole in the window; the
view-switch banner stays in the window. Above 360 px, and in the overlay,
nothing changes: the view scrolls and the page does not.
"""
import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_VIEWS = ["home", "lobby", "champ-select", "active-match", "last-match",
          "session", "history", "historical-pgr", "user-builds",
          "build-insights", "settings", "replay"]
_SHORT = [(1280, 360), (640, 307), (480, 230), (320, 256)]

_READY = """async (v) => {
  const raf = () => new Promise((r) => requestAnimationFrame(r));
  const root = () => document.getElementById(v === 'home' ? 'home-overlay' : 'view-' + v);
  await document.fonts.ready;
  let last = '', same = 0;
  for (let i = 0; i < 600 && same < 12; i++) {
    await raf();
    const e = root();
    const now = e ? e.scrollHeight + '/' + e.querySelectorAll('*').length : '';
    same = now && now === last ? same + 1 : 0;
    last = now;
  }
  return same >= 12;
}"""

_STATE = """(v) => {
  const de = document.documentElement;
  const root = document.getElementById(v === 'home' ? 'home-overlay' : 'view-' + v);
  const box = (e) => { const b = e.getBoundingClientRect();
                       return {t: b.top, b: b.bottom, h: b.height}; };
  const r = root.getBoundingClientRect();
  return {ih: innerHeight, y: scrollY, end: de.scrollHeight - innerHeight,
          wide: de.scrollWidth - de.clientWidth,
          own: root.scrollHeight - root.clientHeight,
          ovY: getComputedStyle(root).overflowY,
          seen: Math.min(r.bottom, innerHeight) - Math.max(r.top, 0),
          head: box(document.querySelector('body > header')), view: box(root),
          foot: box(document.querySelector('body > footer'))};
}"""


def _open(pw_browser, mock_server, w, h, view, extra=""):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": w, "height": h})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    page.goto(f"{mock_server.url}/?ui_mock=1&mode=sr{extra}#{view}",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function("(v) => document.body.dataset.view === v",
                           arg=view, timeout=10_000)
    assert page.evaluate(_READY, view), f"{view} never settled"
    return ctx, page


@pytest.mark.parametrize(("w", "h"), _SHORT)
@pytest.mark.parametrize("view", _VIEWS)
def test_the_page_scrolls_from_the_header_to_the_footer(
        view, w, h, mock_server, pw_browser):
    ctx, page = _open(pw_browser, mock_server, w, h, view)
    try:
        top = page.evaluate(_STATE, view)
        assert top["own"] <= 1, top
        assert top["wide"] <= 0, top
        # The three parts follow each other with nothing over anything.
        assert top["head"]["t"] == 0, top
        assert top["view"]["t"] >= top["head"]["b"] - 0.5, top
        assert top["foot"]["t"] >= top["view"]["b"] - 0.5, top
        assert abs(top["foot"]["b"] - (top["end"] + h)) <= 1, top
        page.evaluate("(y) => scrollTo(0, y)", top["view"]["t"])
        mid = page.evaluate(_STATE, view)
        assert mid["seen"] >= min(h, top["view"]["h"]) - 4 or mid["y"] >= mid["end"] - 1, mid
        page.evaluate("scrollTo(0, document.documentElement.scrollHeight)")
        end = page.evaluate(_STATE, view)
        assert abs(end["foot"]["b"] - h) <= 1, end
        # The header kept its height, so nothing jumped on the way.
        assert end["head"]["h"] == top["head"]["h"], (top, end)
        assert end["end"] == top["end"], (top, end)
    finally:
        ctx.close()


@pytest.mark.parametrize("view", ["home", "lobby", "active-match", "settings"])
def test_the_wheel_scrolls_the_page(view, mock_server, pw_browser):
    ctx, page = _open(pw_browser, mock_server, 480, 230, view)
    try:
        page.mouse.move(240, 150)
        page.mouse.wheel(0, 160)
        page.wait_for_function("() => scrollY >= 150", timeout=3_000)
        assert page.evaluate(_STATE, view)["seen"] >= 226
    finally:
        ctx.close()


def test_a_view_change_starts_at_the_top(mock_server, pw_browser):
    ctx, page = _open(pw_browser, mock_server, 480, 230, "settings")
    try:
        page.evaluate("scrollTo(0, 900)")
        assert page.evaluate("scrollY") == 900
        page.evaluate("location.hash = '#history'")
        page.wait_for_function("() => document.body.dataset.view === 'history'",
                               timeout=5_000)
        assert page.evaluate("scrollY") == 0
    finally:
        ctx.close()


_FOCUS = """() => {
  const e = document.activeElement;
  if (!e || e === document.body) return null;
  const b = e.getBoundingClientRect();
  return {name: e.id || String(e.className).slice(0, 40) || e.tagName,
          t: b.top, b: b.bottom, h: b.height, ih: innerHeight};
}"""


@pytest.mark.parametrize("key", ["Tab", "Shift+Tab"])
@pytest.mark.parametrize("view", ["home", "lobby", "history", "user-builds"])
def test_a_focused_control_is_whole_in_the_window(
        view, key, mock_server, pw_browser):
    ctx, page = _open(pw_browser, mock_server, 320, 256, view)
    try:
        seen = []
        for _ in range(60):
            page.keyboard.press(key)
            st = page.evaluate(_FOCUS)
            if st is None:
                break
            seen.append(st)
        assert len(seen) >= 8, seen
        # A control taller than the window less its ring cannot be whole.
        cut = [s for s in seen if s["h"] <= s["ih"] - 8
               and (s["t"] < -0.5 or s["b"] > s["ih"] + 0.5)]
        assert not cut, cut[:5]
    finally:
        ctx.close()


def test_the_switch_banner_stays_in_the_window(mock_server, pw_browser):
    ctx, page = _open(pw_browser, mock_server, 480, 230, "settings")
    try:
        page.evaluate("""() => {
          document.getElementById('view-banner-text').textContent = 'Game started';
          document.getElementById('view-banner').classList.remove('hidden');
        }""")
        for y in (0, 900):
            page.evaluate("(y) => scrollTo(0, y)", y)
            b = page.evaluate("""() => {
              const b = document.getElementById('view-banner').getBoundingClientRect();
              const t = document.getElementById('view-trigger').getBoundingClientRect();
              return {t: b.top, b: b.bottom, l: b.left, r: b.right, trig: t.bottom};
            }""")
            assert b["t"] >= 0 and b["b"] <= 230 and b["l"] >= 0 and b["r"] <= 480, (y, b)
            assert b["t"] >= b["trig"], (y, b)
    finally:
        ctx.close()


def test_the_replay_scoreboard_head_pins_to_the_window(mock_server, pw_browser):
    ctx, page = _open(pw_browser, mock_server, 640, 307, "replay")
    try:
        page.locator(".replay-match-row").first.click()
        page.wait_for_function(
            "() => document.querySelectorAll('.replay-grid tbody tr').length >= 8",
            timeout=10_000)
        st = page.evaluate("""async () => {
          const raf = () => new Promise((r) => requestAnimationFrame(r));
          const t = document.querySelector('.replay-grid');
          scrollTo(0, scrollY + t.getBoundingClientRect().top + 120);
          await raf(); await raf(); await raf();
          return {table: t.getBoundingClientRect().top,
                  th: t.querySelector('th').getBoundingClientRect().top};
        }""")
        assert st["table"] < -100, st
        assert abs(st["th"]) <= 1, st
    finally:
        ctx.close()


@pytest.mark.parametrize(("w", "h"), [(1280, 361), (768, 368), (1920, 920)])
@pytest.mark.parametrize("view", ["home", "settings", "active-match"])
def test_a_taller_window_keeps_the_header_and_footer_on_screen(
        view, w, h, mock_server, pw_browser):
    ctx, page = _open(pw_browser, mock_server, w, h, view)
    try:
        page.mouse.move(w // 2, h // 2)
        page.mouse.wheel(0, 400)
        st = page.evaluate(_STATE, view)
        assert st["y"] == 0 and st["ovY"] == "auto", st
        assert st["head"]["t"] == 0 and abs(st["foot"]["b"] - h) <= 0.5, st
    finally:
        ctx.close()


def test_the_overlay_never_scrolls(mock_server, pw_browser):
    ctx, page = _open(pw_browser, mock_server, 640, 307, "active-match",
                      "&overlay=1")
    try:
        assert page.evaluate("document.body.dataset.shell") == "overlay"
        st = page.evaluate("""() => { scrollTo(0, 500); return {
          y: scrollY, ov: getComputedStyle(document.body).overflowY}; }""")
        assert st == {"y": 0, "ov": "hidden"}, st
    finally:
        ctx.close()
