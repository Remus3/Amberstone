"""Pin the Lobby YOUR MAINS / PARTY MAINS pair as a tablist that owns its panel.

tests/snapshot_panels/test_lobby_mains_tablist_s144u775.py
S144-U-775 (s144 uiux): the Lobby Mains card's tab pair (web/index.html
div.lv-mainchamps-tabs, toggled by web/js/main.js _renderMains) was a
role="tablist" with no name, its two tabs controlled nothing, the rows they
switch belonged to no tab, BOTH tabs sat in the Tab sequence and the arrow
keys did nothing. Measured on the parent (headless Chromium,
?ui_mock=1#lobby, 1920x920, CDP Accessibility): the tablist was unnamed and
no tabpanel existed. A screen reader heard "tab list" with no name, and
nothing tied "PARTY MAINS, selected" to the rows below it (WCAG 1.3.1,
4.1.2).

Contract pinned here (WAI-ARIA APG tabs, horizontal, MANUAL activation, the
S144-U-403 / S144-U-771 choice, so every tab strip on the dashboard behaves
the same):
  - one tablist named "Mains" holds exactly the two tabs, YOUR MAINS then
    PARTY MAINS;
  - the two tabs share ONE panel (the same rows re-render per tab):
    each tab's aria-controls is "lv-mc-panel", that element is
    role="tabpanel", holds the category heads and #lv-mainchamps-list, and
    is labelled by the SELECTED tab;
  - exactly one tab is selected and the accessibility tree says so; on
    a solo ui_mock lobby it is YOUR MAINS (S144-U-798: _mainsTabState
    reads the mock page's lobby.json, a party of 3 that opens PARTY MAINS,
    so this file serves it cut to a solo lobby), and the selection follows
    a click;
  - roving tabindex: the selected tab is tabIndex 0, the other -1, so one
    Tab press leaves the tablist;
  - Left / Right move focus with wrap, Home / End to the ends, selection
    unchanged; Enter or Space (the native button) selects the focused tab;
    a modified arrow is left to the browser; a tab reached by an arrow key
    draws the system focus ring (--focus-ring box-shadow);
  - the panel wrapper is display: contents, so the card's flex gap between
    the category heads and the rows is unchanged.
"""
from __future__ import annotations

import pytest

from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_lobby_party_mains_ui_mock_fixture_s144u798 import (
    route_solo_mock_lobby,
)

VIEWPORT = {"width": 1920, "height": 920}
_TABS = ["you", "party"]

_STATE = """() => {
  const tabs = [...document.querySelectorAll('.lv-mainchamps-tabs .lv-mc-tab')];
  const ae = document.activeElement;
  const panel = document.getElementById('lv-mc-panel');
  const list = document.getElementById('lv-mainchamps-list');
  return {
    sel: tabs.filter((t) => t.getAttribute('aria-selected') === 'true')
      .map((t) => t.dataset.tab),
    zero: tabs.filter((t) => t.tabIndex === 0).map((t) => t.dataset.tab),
    minus: tabs.filter((t) => t.tabIndex === -1).length,
    focus: ae && ae.dataset ? (ae.dataset.tab || ae.id || ae.tagName) : null,
    onTab: !!(ae && ae.classList && ae.classList.contains('lv-mc-tab')),
    labelledby: panel ? panel.getAttribute('aria-labelledby') : null,
    listTab: list ? list.dataset.tab : null,
  };
}"""

_WIRING = """() => {
  const panel = document.getElementById('lv-mc-panel');
  return {
    tablist: (() => {
      const l = document.querySelector('.lv-mainchamps-tabs');
      return l ? [l.getAttribute('role'), l.getAttribute('aria-label')] : null;
    })(),
    tabs: [...document.querySelectorAll('.lv-mainchamps-tabs .lv-mc-tab')]
      .map((t) => ({key: t.dataset.tab, id: t.id, role: t.getAttribute('role'),
                    controls: t.getAttribute('aria-controls')})),
    panelRole: panel ? panel.getAttribute('role') : null,
    holdsList: !!(panel && panel.querySelector('#lv-mainchamps-list')),
    holdsCats: !!(panel && panel.querySelector('.lv-mainchamps-categories')),
    holdsTabs: !!(panel && panel.querySelector('.lv-mc-tab')),
    display: panel ? getComputedStyle(panel).display : null,
  };
}"""

_RING = """() => {
  const ae = document.activeElement;
  const cs = getComputedStyle(ae);
  return [ae.matches(':focus-visible'), cs.boxShadow !== 'none',
          cs.outlineStyle];
}"""

_GAP = """() => {
  const block = document.querySelector('.lv-mainchamps-block');
  const cats = document.querySelector('.lv-mainchamps-categories');
  const list = document.getElementById('lv-mainchamps-list');
  return [parseFloat(getComputedStyle(block).rowGap),
          list.getBoundingClientRect().top - cats.getBoundingClientRect().bottom];
}"""


def _open(pw_browser, mock_server):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(ignore_https_errors=True, viewport=VIEWPORT)
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    route_solo_mock_lobby(page)
    page.goto(mock_server.url + "/?ui_mock=1#lobby",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function("document.body.dataset.view === 'lobby'",
                           timeout=10_000)
    page.add_style_tag(
        content="*, *::before, *::after { transition: none !important; }")
    # _renderMains has run once the list carries its tab.
    page.wait_for_function(
        "(() => { const l = document.getElementById('lv-mainchamps-list');"
        " return l && !!l.dataset.tab; })()", timeout=10_000)
    return ctx, page, errors


def _ax_lobby(ctx, page):
    """Chromium's own accessibility tree under the Mains card: every
    tablist (name, its tab names + selected flags) and every tabpanel name."""
    cdp = ctx.new_cdp_session(page)
    full = cdp.send("Accessibility.getFullAXTree")["nodes"]
    cdp.detach()

    def role(n):
        return (n.get("role") or {}).get("value")

    def name(n):
        return ((n.get("name") or {}).get("value") or "").strip()

    def selected(n):
        for p in n.get("properties") or []:
            if p.get("name") == "selected":
                return bool((p.get("value") or {}).get("value"))
        return False

    by_id = {n["nodeId"]: n for n in full}
    lists, panels = [], []
    for n in full:
        if n.get("ignored"):
            continue
        if role(n) == "tablist":
            tabs = []
            stack = list(n.get("childIds") or [])
            while stack:
                c = by_id.get(stack.pop(0))
                if c is None:
                    continue
                if not c.get("ignored") and role(c) == "tab":
                    tabs.append((name(c), selected(c)))
                    continue
                stack[:0] = list(c.get("childIds") or [])
            lists.append({"name": name(n), "tabs": tabs})
        elif role(n) == "tabpanel":
            panels.append(name(n))
    return lists, panels


def _mains(lists):
    return [x for x in lists
            if [t[0].casefold() for t in x["tabs"]] == [
                "your mains", "party mains"]]


def test_one_named_tablist_holds_the_two_tabs(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server)
    try:
        lists, panels = _ax_lobby(ctx, page)
    finally:
        ctx.close()
    assert errors == [], errors
    mains = _mains(lists)
    assert len(mains) == 1, lists
    assert mains[0]["name"] == "Mains", mains
    assert [t[1] for t in mains[0]["tabs"]] == [True, False], mains
    assert [p.casefold() for p in panels].count("your mains") == 1, panels


def test_the_tabs_own_one_panel_that_holds_the_rows(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server)
    try:
        wiring = page.evaluate(_WIRING)
        state = page.evaluate(_STATE)
        gap = page.evaluate(_GAP)
    finally:
        ctx.close()
    assert errors == [], errors
    assert wiring["tablist"] == ["tablist", "Mains"], wiring
    assert [t["key"] for t in wiring["tabs"]] == _TABS, wiring
    for t in wiring["tabs"]:
        assert t["role"] == "tab", t
        assert t["id"] == f"lv-mc-tab-{t['key']}", t
        assert t["controls"] == "lv-mc-panel", t
    assert wiring["panelRole"] == "tabpanel", wiring
    assert wiring["holdsList"] and wiring["holdsCats"], wiring
    assert not wiring["holdsTabs"], wiring
    assert wiring["display"] == "contents", wiring
    assert state["sel"] == ["you"], state
    assert state["zero"] == ["you"], state
    assert state["minus"] == 1, state
    assert state["labelledby"] == "lv-mc-tab-you", state
    assert state["listTab"] == "you", state
    # The wrapper adds no box: the card's flex gap still sits between the
    # category heads and the rows.
    assert abs(gap[1] - gap[0]) < 0.5, gap


def test_selection_follows_a_click(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server)
    try:
        page.click("#lv-mc-tab-party")
        state = page.evaluate(_STATE)
        lists, panels = _ax_lobby(ctx, page)
    finally:
        ctx.close()
    assert errors == [], errors
    assert state["sel"] == ["party"], state
    assert state["zero"] == ["party"], state
    assert state["minus"] == 1, state
    assert state["labelledby"] == "lv-mc-tab-party", state
    assert state["listTab"] == "party", state
    assert [t[1] for t in _mains(lists)[0]["tabs"]] == [False, True], lists
    assert [p.casefold() for p in panels].count("party mains") == 1, panels


def test_one_tab_press_leaves_the_tablist(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server)
    try:
        # From the selected (first) tab, one Tab press must leave the
        # tablist, not land on PARTY MAINS.
        page.focus("#lv-mc-tab-you")
        page.keyboard.press("Tab")
        after_tab = page.evaluate(_STATE)
        page.keyboard.press("Shift+Tab")
        back = page.evaluate(_STATE)
    finally:
        ctx.close()
    assert errors == [], errors
    assert not after_tab["onTab"], after_tab
    assert back["focus"] == "you", back


def test_arrow_keys_move_focus_and_enter_selects(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server)
    try:
        page.focus("#lv-mc-tab-you")
        seen = []
        ring = []
        for key in ("ArrowRight", "ArrowRight", "ArrowLeft", "Home", "End"):
            page.keyboard.press(key)
            s = page.evaluate(_STATE)
            seen.append((key, s["focus"], s["sel"]))
            ring.append(page.evaluate(_RING))
        page.keyboard.press("Control+ArrowRight")
        ctrl = page.evaluate(_STATE)
        page.keyboard.press("Enter")
        after_enter = page.evaluate(_STATE)
        page.keyboard.press("ArrowLeft")
        page.keyboard.press(" ")
        after_space = page.evaluate(_STATE)
    finally:
        ctx.close()
    assert errors == [], errors
    assert all(r == [True, True, "none"] for r in ring), ring
    assert seen == [
        ("ArrowRight", "party", ["you"]),
        ("ArrowRight", "you", ["you"]),
        ("ArrowLeft", "party", ["you"]),
        ("Home", "you", ["you"]),
        ("End", "party", ["you"]),
    ], seen
    assert ctrl["focus"] == "party", ctrl
    assert after_enter["sel"] == ["party"], after_enter
    assert after_enter["zero"] == ["party"], after_enter
    assert after_enter["labelledby"] == "lv-mc-tab-party", after_enter
    assert after_enter["listTab"] == "party", after_enter
    assert after_space["sel"] == ["you"], after_space
    assert after_space["zero"] == ["you"], after_space
    assert after_space["labelledby"] == "lv-mc-tab-you", after_space
    assert after_space["listTab"] == "you", after_space
