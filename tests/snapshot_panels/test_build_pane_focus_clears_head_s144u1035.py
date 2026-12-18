"""
tests/snapshot_panels/test_build_pane_focus_clears_head_s144u1035.py
A control in the Active Match BUILD pane that takes keyboard focus is never
left under the pane's sticky head (s144 lane uiux, S144-U-1035).

The pane scrolls its content under a pinned head (RM-1770). Going back through
it with Shift+Tab, the browser scrolls each control just to the edge of the
scroller, which is where the head sits. Which control lands there depends on
where the walk starts, so both starts are walked. Before the fix (ui_mock sr,
headless, 1920x920, back from the end of the page) five build order tiles, next
buy included, started 40 px above the bottom of the head. WCAG 2.4.11 (Focus Not
Obscured).

Contract: walking back through the pane, from the end of the page or from the
pane's last control, every focused control starts at least 2 px (the focus ring)
below the head.
"""
import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_PANE = "#view-active-match .am-pane-build"

# The pane is settled when its tab stops stop changing for 20 frames.
_SETTLE = """(sel) => new Promise((done) => {
  let last = -1, same = 0;
  const step = () => {
    const n = document.querySelectorAll(
      sel + ' :is(button, input, select, [tabindex="0"])').length;
    same = n === last ? same + 1 : 0;
    last = n;
    if (n > 0 && same >= 20) done(n); else requestAnimationFrame(step);
  };
  step();
})"""

# Focus the last stop of the pane, with the pane (or the view) scrolled to it.
_FOCUS_LAST = """(sel) => {
  const stops = [...document.querySelectorAll(
    sel + ' :is(button, input, select, [tabindex="0"])')]
    .filter((e) => e.checkVisibility({visibilityProperty: true})
                   && !e.disabled && e.tabIndex >= 0);
  const e = stops[stops.length - 1];
  e.scrollIntoView({block: 'end'});
  e.focus();
  return document.activeElement === e;
}"""

_AT = """(sel) => {
  const pane = document.querySelector(sel);
  const e = document.activeElement;
  if (!pane.contains(e)) return null;
  const head = pane.querySelector(':scope > .am-pane-head');
  const h = head.getBoundingClientRect(), b = e.getBoundingClientRect();
  return {name: e.id || (e.getAttribute('aria-label') || e.textContent || '')
                          .trim().slice(0, 40),
          pinned: getComputedStyle(head).position === 'sticky',
          gap: b.top - h.bottom, h: b.height};
}"""


def _walk_back(pw_browser, mock_server, w, h, mode, start):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": w, "height": h})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    try:
        page.goto(f"{mock_server.url}/?ui_mock=1&mode={mode}#active-match",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "document.body.dataset.view === 'active-match'", timeout=10_000)
        page.evaluate("document.fonts.ready.then(() => 1)")
        page.evaluate(_SETTLE, _PANE)
        if start == "pane":
            assert page.evaluate(_FOCUS_LAST, _PANE)
        rows = []
        for _ in range(80):
            row = page.evaluate(_AT, _PANE)
            if row is not None:
                rows.append(row)
            elif rows:
                break
            page.keyboard.press("Shift+Tab")
        else:
            pytest.fail("the walk never left the pane")
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    return rows


@pytest.mark.parametrize(("w", "h", "mode", "start"), [
    (1920, 920, "sr", "pane"), (1920, 920, "aram", "pane"),
    (1920, 920, "arena", "pane"), (1920, 920, "brawl", "pane"),
    (1280, 720, "sr", "pane"), (923, 1280, "sr", "pane"),
    (640, 600, "sr", "pane"), (640, 600, "aram", "pane"),
    (360, 640, "sr", "pane"),
    (1920, 920, "sr", "page"), (640, 600, "sr", "page"),
])
def test_shift_tab_never_parks_a_control_under_the_head(
        w, h, mode, start, mock_server, pw_browser):
    rows = _walk_back(pw_browser, mock_server, w, h, mode, start)
    assert len(rows) >= 10, rows
    assert all(r["pinned"] for r in rows), rows[:1]
    under = [r for r in rows if r["gap"] < 2.0]
    assert not under, (len(under), under[:6])
