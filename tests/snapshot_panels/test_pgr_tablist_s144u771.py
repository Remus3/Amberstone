"""Pin the Post Game Review tab strip as a tablist that says which tab is picked.

tests/snapshot_panels/test_pgr_tablist_s144u771.py
S144-U-771 (s144 uiux): the SR / ARAM / Arena Post Game Review tab strip
(AI Analysis / Graph / Build, then the Review button that leaves the view)
said which tab was picked by colour and border only (.lm-tab.is-active).
Measured on the parent (headless Chromium, ?ui_mock=1&mode=<sr|aram|arena>
#last-match, 1920x920, CDP Accessibility): the three tabs were plain
buttons with no selected state, no tab list held them, the three
.lm-tab-panel boxes belonged to no tab, every tab sat in the Tab sequence
and the arrow keys did nothing. A screen reader heard "AI Analysis,
button; Graph, button; Build, button" with nothing saying which panel was
on screen (WCAG 1.3.1, 4.1.2).

Contract pinned here (WAI-ARIA APG tabs, horizontal, MANUAL activation,
the S144-U-403 Build Insights choice, so both tab strips on the dashboard
behave the same):
  - one tablist named "Post Game Review" holds exactly the three tabs, in
    order AI Analysis, Graph, Build; Review is a button OUTSIDE it (it
    opens Replay, it shows no panel);
  - tab <key> is id="lm-tab-<key>" with aria-controls="lm-panel-<key>", and
    that panel is role="tabpanel" aria-labelledby="lm-tab-<key>";
  - exactly one tab is selected, it is the one whose panel shows, and the
    accessibility tree says so; it follows a click and the saved tab
    (localStorage rc-pgr-tab) restored on load;
  - roving tabindex: the selected tab is tabIndex 0, the other two -1,
    so Shift+Tab back from Review lands on the selected tab;
  - a tab reached by an arrow key draws its 2 px :focus-visible ring;
  - Left / Right move focus with wrap, Home / End to the ends, selection
    unchanged; Enter or Space (the native button) selects the focused tab;
    a modified arrow is left to the browser.
The strip's geometry is pinned by test_last_match_tabs_narrow.py (the
tablist wrapper is display: contents, so every tab keeps its box).
"""
from __future__ import annotations

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

VIEWPORT = {"width": 1920, "height": 920}
_KEYS = ["ai-analysis", "graph", "build"]
_LABELS = ["AI Analysis", "Graph", "Build"]

_STATE = """() => {
  const tabs = [...document.querySelectorAll('#lm-tabbed-section .lm-tab[data-tab]')];
  const ae = document.activeElement;
  return {
    sel: tabs.filter((t) => t.getAttribute('aria-selected') === 'true')
      .map((t) => t.dataset.tab),
    zero: tabs.filter((t) => t.tabIndex === 0).map((t) => t.dataset.tab),
    minus: tabs.filter((t) => t.tabIndex === -1).length,
    focus: ae && ae.dataset ? (ae.dataset.tab || ae.id || ae.tagName) : null,
    shown: [...document.querySelectorAll('#lm-tabbed-section .lm-tab-panel')]
      .filter((p) => !p.hidden && getComputedStyle(p).display !== 'none')
      .map((p) => p.dataset.tabPanel),
  };
}"""

_RING = """() => {
  const ae = document.activeElement;
  const cs = getComputedStyle(ae);
  return [ae.matches(':focus-visible'), cs.outlineStyle,
          parseFloat(cs.outlineWidth)];
}"""

_WIRING = """() => {
  return [...document.querySelectorAll('#lm-tabbed-section .lm-tab[data-tab]')]
    .map((t) => {
      const p = document.getElementById(t.getAttribute('aria-controls') || '');
      return {key: t.dataset.tab, id: t.id, role: t.getAttribute('role'),
              controls: t.getAttribute('aria-controls'),
              panelKey: p ? p.dataset.tabPanel : null,
              panelRole: p ? p.getAttribute('role') : null,
              labelledby: p ? p.getAttribute('aria-labelledby') : null};
    });
}"""


def _open(pw_browser, mock_server, mode="sr", saved=None):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(ignore_https_errors=True, viewport=VIEWPORT)
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    if saved is not None:
        page.add_init_script(
            f"try {{ localStorage.setItem('rc-pgr-tab', {saved!r}); }}"
            " catch (_) {}")
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.goto(mock_server.url + f"/?ui_mock=1&mode={mode}#last-match",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function(
        "(() => { const t = document.getElementById('lm-mode-tag');"
        " return t && t.textContent.trim() !== '-'; })()",
        timeout=10_000)
    return ctx, page, errors


def _ax_strip(ctx, page):
    """Chromium's own accessibility tree under #lm-tabbed-section: every
    tablist (name, its tab names + selected flags) and every button name
    that is not inside a tablist."""
    cdp = ctx.new_cdp_session(page)
    obj = cdp.send("Runtime.evaluate", {
        "expression": "document.getElementById('lm-tabbed-section')",
    })["result"]
    nodes = cdp.send("Accessibility.getPartialAXTree", {
        "objectId": obj["objectId"], "fetchRelatives": False,
    })["nodes"]
    root = nodes[0]["nodeId"] if nodes else None
    full = cdp.send("Accessibility.getFullAXTree")["nodes"]
    by_id = {n["nodeId"]: n for n in full}

    def role(n):
        return (n.get("role") or {}).get("value")

    def name(n):
        return ((n.get("name") or {}).get("value") or "").strip()

    def selected(n):
        for p in n.get("properties") or []:
            if p.get("name") == "selected":
                return bool((p.get("value") or {}).get("value"))
        return False

    lists, loose = [], []

    def walk(nid, in_list):
        n = by_id.get(nid)
        if n is None:
            return
        r = role(n)
        if not n.get("ignored") and r == "tablist":
            tabs = []
            lists.append({"name": name(n), "tabs": tabs})
            for c in n.get("childIds") or []:
                walk_tabs(c, tabs)
            return
        if not n.get("ignored") and r == "button" and not in_list:
            loose.append(name(n))
        for c in n.get("childIds") or []:
            walk(c, in_list)

    def walk_tabs(nid, tabs):
        n = by_id.get(nid)
        if n is None:
            return
        if not n.get("ignored") and role(n) == "tab":
            tabs.append((name(n), selected(n)))
            return
        for c in n.get("childIds") or []:
            walk_tabs(c, tabs)

    if root is not None:
        walk(root, False)
    cdp.detach()
    return lists, loose


@pytest.mark.parametrize("mode", ["sr", "aram", "arena"])
def test_one_named_tablist_holds_the_three_tabs(mock_server, pw_browser, mode):
    ctx, page, errors = _open(pw_browser, mock_server, mode)
    try:
        lists, loose = _ax_strip(ctx, page)
    finally:
        ctx.close()
    assert errors == [], errors
    assert len(lists) == 1, f"{mode}: tablists {lists}"
    assert lists[0]["name"] == "Post Game Review", lists
    # Chromium names a tab by its RENDERED text, so .lm-tab's
    # text-transform: uppercase reaches the name ("AI ANALYSIS"); compare
    # case-insensitively.
    assert [t[0].casefold() for t in lists[0]["tabs"]] == [
        x.casefold() for x in _LABELS], lists
    assert [t[1] for t in lists[0]["tabs"]] == [True, False, False], lists
    # Review leaves the view: a button, never a tab.
    assert any(n.casefold().startswith("review") for n in loose), loose


def test_every_tab_owns_its_panel(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server)
    try:
        wiring = page.evaluate(_WIRING)
        state = page.evaluate(_STATE)
    finally:
        ctx.close()
    assert errors == [], errors
    assert [w["key"] for w in wiring] == _KEYS, wiring
    for w in wiring:
        k = w["key"]
        assert w["role"] == "tab", w
        assert w["id"] == f"lm-tab-{k}", w
        assert w["controls"] == f"lm-panel-{k}", w
        assert w["panelKey"] == k, w
        assert w["panelRole"] == "tabpanel", w
        assert w["labelledby"] == f"lm-tab-{k}", w
    assert state["sel"] == ["ai-analysis"], state
    assert state["zero"] == ["ai-analysis"], state
    assert state["minus"] == 2, state
    assert state["shown"] == ["ai-analysis"], state


def test_selection_follows_a_click(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server)
    try:
        page.click("#lm-tabbed-section .lm-tab[data-tab='graph']")
        state = page.evaluate(_STATE)
        lists, _loose = _ax_strip(ctx, page)
    finally:
        ctx.close()
    assert errors == [], errors
    assert state["sel"] == ["graph"], state
    assert state["zero"] == ["graph"], state
    assert state["minus"] == 2, state
    assert state["shown"] == ["graph"], state
    assert [t[1] for t in lists[0]["tabs"]] == [False, True, False], lists


def test_saved_tab_is_the_selected_tab_on_load(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, saved="build")
    try:
        state = page.evaluate(_STATE)
    finally:
        ctx.close()
    assert errors == [], errors
    assert state["shown"] == ["build"], state
    assert state["sel"] == ["build"], state
    assert state["zero"] == ["build"], state


def test_arrow_keys_move_focus_and_enter_selects(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server)
    try:
        # Reach the strip from the keyboard, as a person would: Shift+Tab
        # back from Review lands on the one roving Tab stop.
        page.focus("#lm-go-to-review")
        page.keyboard.press("Shift+Tab")
        start = page.evaluate(_STATE)
        seen = []
        ring = []
        for key in ("ArrowRight", "ArrowRight", "ArrowRight", "ArrowLeft",
                    "End", "Home"):
            page.keyboard.press(key)
            s = page.evaluate(_STATE)
            seen.append((key, s["focus"], s["sel"]))
            ring.append(page.evaluate(_RING))
        page.keyboard.press("Control+ArrowRight")
        ctrl = page.evaluate(_STATE)
        page.keyboard.press("ArrowRight")
        page.keyboard.press("Enter")
        after_enter = page.evaluate(_STATE)
        page.keyboard.press("ArrowRight")
        page.keyboard.press(" ")
        after_space = page.evaluate(_STATE)
    finally:
        ctx.close()
    assert errors == [], errors
    assert start["focus"] == "ai-analysis", start
    # A tab reached by an arrow key draws the .lm-tab:focus-visible ring.
    assert all(r == [True, "solid", 2.0] for r in ring), ring
    assert seen == [
        ("ArrowRight", "graph", ["ai-analysis"]),
        ("ArrowRight", "build", ["ai-analysis"]),
        ("ArrowRight", "ai-analysis", ["ai-analysis"]),
        ("ArrowLeft", "build", ["ai-analysis"]),
        ("End", "build", ["ai-analysis"]),
        ("Home", "ai-analysis", ["ai-analysis"]),
    ], seen
    assert ctrl["focus"] == "ai-analysis", ctrl
    assert after_enter["sel"] == ["graph"], after_enter
    assert after_enter["shown"] == ["graph"], after_enter
    assert after_enter["zero"] == ["graph"], after_enter
    assert after_space["sel"] == ["build"], after_space
    assert after_space["shown"] == ["build"], after_space
