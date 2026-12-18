"""
tests/snapshot_panels/test_build_pane_in_short_window_s144u1036.py
In a short window the Active Match BUILD pane still shows the control that has
keyboard focus, whole and clear of the pane's head (s144 lane uiux, S144-U-1036
and S144-U-1038).

Two causes. Side by side, the rows share the window's height, so the pane was
too short for its 40 px pinned head and one item tile (ARAM at 960x460, 200%
zoom). Stacked at 320x256 (400% zoom) the view itself was too short for the head
and a 42 px control. WCAG 2.4.11 (Focus Not Obscured) and 1.4.10 (Reflow).

Contract: a window 560 px high or less stacks the panes in one column, and at
360 px or less the head is not pinned. At every size, walking the pane with Tab
or Shift+Tab, each focused control starts at least 2 px (the focus ring) below
the head and is whole inside the part of the page that shows.
"""
import pytest

from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_build_pane_focus_clears_head_s144u1035 import (
    _FOCUS_LAST,
    _PANE,
    _SETTLE,
)

_FOCUS_FIRST = """(sel) => {
  const e = [...document.querySelectorAll(
    sel + ' :is(button, input, select, [tabindex="0"])')]
    .find((e) => e.checkVisibility({visibilityProperty: true})
                 && !e.disabled && e.tabIndex >= 0);
  e.focus();
  return document.activeElement === e;
}"""

# `cut` is how much of the control is outside the scrollers that hold it.
_AT = """(sel) => {
  const pane = document.querySelector(sel);
  const e = document.activeElement;
  if (!pane.contains(e)) return null;
  const head = pane.querySelector(':scope > .am-pane-head');
  const view = document.querySelector('#view-active-match');
  const b = e.getBoundingClientRect();
  let top = 0, bottom = innerHeight;
  for (const s of [pane, view]) {
    if (getComputedStyle(s).overflowY === 'visible') continue;
    const r = s.getBoundingClientRect();
    top = Math.max(top, r.top + s.clientTop);
    bottom = Math.min(bottom, r.top + s.clientTop + s.clientHeight);
  }
  return {name: e.id || (e.getAttribute('aria-label') || e.textContent || '')
                          .trim().slice(0, 40),
          pos: getComputedStyle(head).position,
          cols: getComputedStyle(document.querySelector(
            '#view-active-match .am-grid')).gridTemplateColumns.split(' ').length,
          gap: b.top - head.getBoundingClientRect().bottom,
          cut: Math.max(0, top - b.top) + Math.max(0, b.bottom - bottom),
          h: b.height};
}"""


def _walk(pw_browser, mock_server, w, h, mode, key):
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
        assert page.evaluate(
            _FOCUS_FIRST if key == "Tab" else _FOCUS_LAST, _PANE)
        rows = []
        for _ in range(80):
            row = page.evaluate(_AT, _PANE)
            if row is None:
                break
            rows.append(row)
            page.keyboard.press(key)
        else:
            pytest.fail("the walk never left the pane")
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    return rows


@pytest.mark.parametrize("key", ["Tab", "Shift+Tab"])
@pytest.mark.parametrize(("w", "h", "mode", "cols", "pos"), [
    (320, 256, "sr", 1, "static"), (320, 256, "aram", 1, "static"),
    (320, 256, "arena", 1, "static"), (320, 256, "brawl", 1, "static"),
    (480, 230, "sr", 1, "static"), (640, 307, "sr", 1, "static"),
    (1280, 360, "aram", 1, "static"), (1280, 361, "aram", 1, "sticky"),
    (360, 361, "sr", 1, "sticky"), (768, 368, "aram", 1, "sticky"),
    (960, 460, "sr", 1, "sticky"), (960, 460, "aram", 1, "sticky"),
    (722, 560, "aram", 1, "sticky"), (722, 561, "aram", 2, "sticky"),
    (640, 600, "sr", 1, "sticky"), (1920, 920, "aram", 2, "sticky"),
])
def test_the_focused_control_shows_whole(
        w, h, mode, cols, pos, key, mock_server, pw_browser):
    rows = _walk(pw_browser, mock_server, w, h, mode, key)
    assert len(rows) >= 10, rows
    bad = [r for r in rows if r["gap"] < 2.0 or r["cut"] > 0.5]
    assert not bad, (len(bad), bad[:6])
    assert {(r["cols"], r["pos"]) for r in rows} == {(cols, pos)}
