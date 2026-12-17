"""
tests/snapshot_panels/test_overlay_tft_panels_named_s144u818.py
Every TFT overlay panel is a group with a name, the Comp Book included, and
the Comp Book is named once (s144 lane uiux, S144-U-818).

Why: the built-in TFT panels (vitals / board / lobby) name their role="group"
mount on every render ("TFT vitals" / "TFT board" / "TFT lobby HP"), but a
panel added through the planner hook (overlay_tft.js registerTftOverlayPanel)
got the same role="group" mount with NO name. Measured before the fix (s144
cycle 764, headless, ?ui_mock=1&mode=tft|tft_round|tft_live&overlay=1, at
1920x1080 and at 2560x1440 with ovscale 1.333): #ovt-planner, the Comp Book
card, was the one unnamed group on the TFT overlay at every size, wrapping a
second group (.ovc-root) the card named "Comp Book" itself. A screen reader
met an anonymous group and then the named one; and on a window short enough
that overlay_layout clamps the panel (--ovx-maxh floor 140, overflow-y auto,
e.g. 1920x920) Chromium makes the clamped panel a scrolling Tab stop, so a
keyboard user landed on a box with no name at all.

Contract, headless Chromium, the real overlay page on the ui_mock TFT
fixtures, once the Comp Book card is shown:
  1. no displayed role="group" / role="region" element on the overlay is
     without an aria-label or aria-labelledby;
  2. exactly one group is named "Comp Book" (the accessible-name computation
     Playwright's role locator runs), and it is the #ovt-planner mount - the
     frame the drag handle and the hotkey reminder sit in;
  3. on a clamped window (1920x920, the board and Comp Book dropped low by
     the operator - S144-U-819 fits the defaults there), every Tab stop that
     is not a native control or a role'd control (the scrolling panel stops)
     carries a name.

The clamped-panel Tab stop itself is kept on purpose: a panel whose content
runs past its bound has to be keyboard-scrollable (the axe rule
scrollable-region-focusable), so the fix names it rather than removing it.

Non-vacuity: the sweep must see the three displayed TFT panel mounts as
groups (#ovt-hud, #ovt-board, #ovt-planner; the lobby is data-gated) and the
Tab walk at 1920x920 must reach at least one scrolling panel stop.

Measured on this branch after the fix (s144 cycle 764): 0 unnamed groups and
one "Comp Book" group on all three fixtures at both sizes; at 1920x920 the two
clamped stops are named "TFT board" and "Comp Book". Before: 9 of 9 red.
"""
import json

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

SIZES = [(1920, 1080, ""), (2560, 1440, "&ovscale=1.333")]
MODES = ["tft", "tft_round", "tft_live"]

_UNNAMED = """() => {
  const out = {unnamed: [], mounts: []};
  for (const el of document.querySelectorAll('[role="group"], [role="region"]')) {
    if (!el.checkVisibility || !el.checkVisibility()) continue;
    if (/^ovt-/.test(el.id)) out.mounts.push(el.id);
    const lab = (el.getAttribute('aria-label') || '').trim();
    const by = (el.getAttribute('aria-labelledby') || '').trim();
    if (!lab && !by) out.unnamed.push(el.id || String(el.className));
  }
  return out;
}"""

_STOP = """() => { const a = document.activeElement;
  if (!a || a === document.body) return null;
  return {tag: a.tagName, id: a.id, role: a.getAttribute('role'),
          label: (a.getAttribute('aria-label') || '').trim(),
          scroller: a.scrollHeight > a.clientHeight
            && /auto|scroll/.test(getComputedStyle(a).overflowY)}; }"""

# S144-U-819: on a 1920x920 field the TFT DEFAULTS now keep their gap to the
# bottom edge and fit unclamped, so the clamp is reached the way an operator
# reaches it: panels dropped low (the old default places, stored as drops).
_DROPPED_LOW = {"w-tft-board": {"x": 1476, "y": 864},
                "w-tft-planner": {"x": 12, "y": 836}}

_NATIVE = {"BUTTON", "INPUT", "SELECT", "A", "TEXTAREA", "SUMMARY"}


def _open(pw_browser, mock_server, mode, w, h, q, layout=None):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(ignore_https_errors=True,
                                 viewport={"width": w, "height": h})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    if layout is not None:
        page.add_init_script(
            "localStorage.setItem('rc-overlay-layout', "
            + json.dumps(json.dumps(layout)) + ");")
    page.goto(f"{mock_server.url}/?ui_mock=1&mode={mode}&overlay=1{q}",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function(
        "() => document.body.classList.contains('ovx-ready')", timeout=15_000)
    page.wait_for_selector("#ovt-hud", state="visible", timeout=10_000)
    # RM-2129: the Comp Book card is un-hidden one fetch after the TFT stamp.
    page.wait_for_selector("#ovt-planner .ovc-root", state="visible",
                           timeout=10_000)
    return ctx, page


CASES = [(m, s) for m in MODES for s in SIZES]


@pytest.mark.parametrize(("mode", "size"), CASES,
                         ids=[f"{m}-{s[0]}x{s[1]}" for m, s in CASES])
def test_every_tft_overlay_group_is_named_and_the_comp_book_once(
        mode, size, mock_server, pw_browser):
    w, h, q = size
    ctx, page = _open(pw_browser, mock_server, mode, w, h, q)
    try:
        res = page.evaluate(_UNNAMED)
        assert {"ovt-hud", "ovt-board", "ovt-planner"} <= set(res["mounts"]), res
        assert res["unnamed"] == [], f"unnamed groups at {w}x{h}: {res}"
        books = page.get_by_role("group", name="Comp Book", exact=True)
        assert books.count() == 1, "the Comp Book is named once"
        assert books.first.evaluate("e => e.id") == "ovt-planner"
    finally:
        ctx.close()


@pytest.mark.parametrize("mode", MODES)
def test_a_clamped_tft_panel_tab_stop_has_a_name(mode, mock_server, pw_browser):
    ctx, page = _open(pw_browser, mock_server, mode, 1920, 920, "", _DROPPED_LOW)
    try:
        page.keyboard.press("Shift")
        stops = []
        for _ in range(80):
            page.keyboard.press("Tab")
            s = page.evaluate(_STOP)
            if s is None or (stops and s == stops[0]):
                break
            stops.append(s)
        odd = [s for s in stops if s["tag"] not in _NATIVE and s["role"] not in
               ("button", "slider", "checkbox", "tab", "menuitem", "option")]
        assert any(s["scroller"] for s in odd), stops
        assert [s for s in odd if not s["label"]] == [], odd
    finally:
        ctx.close()
