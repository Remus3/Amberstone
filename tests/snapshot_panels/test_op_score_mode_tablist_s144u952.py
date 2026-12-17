"""
tests/snapshot_panels/test_op_score_mode_tablist_s144u952.py
S144-U-952 (s144 uiux): the Build Insights OP Score tab (web/js/panels/
op_score.js) paints a "Mode" role="tablist" of ARAM / SR / ARENA buttons.
S144-U-404 gave the three sibling chart tablists (Game Length, Game Flow,
Benchmarks) the WAI-ARIA tabs contract; OP Score was left out because the
true-audit lane held an unlanded rewrite of op_score.js (cycles 400-412).
That rewrite is on main, and before this slice the OP Score strip still had:
  - no tab id or aria-controls, and no tabpanel round the chart, so the tabs
    controlled nothing a screen reader could reach;
  - all three tabs as Tab stops, and the arrow keys did nothing;
  - a repaint by innerHTML after a selection, which destroyed the focused
    tab: a keyboard user who pressed Enter on SR was dropped to <body>.

Contract pinned here (the S144-U-404 one, MANUAL activation: a selection
fetches its route, so arrowing across must not fetch per tab passed):
  - mode tab <m> is id="bi-opscore-tab-<m>" with
    aria-controls="bi-opscore-panel"; everything under the strip (chart,
    legend, tags, caption, or the empty / unavailable line) sits in
    div#bi-opscore-panel role="tabpanel" aria-labelledby the selected tab;
  - roving tabindex: the selected tab is tabIndex 0, the other two -1;
  - Left / Right move focus with wrap, Home / End to the ends, selection
    unchanged; Enter or Space selects; a modified or vertical arrow is left
    to the browser;
  - after the repaint a selection causes, focus is on the selected tab,
    never on <body>, including when the new mode's answer is the
    "unavailable" line.
"""
import pytest

from tests.snapshot_panels.conftest import _WS_STUB

VIEWPORTS = [{"width": 1920, "height": 920}, {"width": 1920, "height": 1080}]
MOUNT = "bi-opscore-mount"
PANE = "bi-opscore"
MODES = ["aram", "sr", "arena"]
DEFAULT = "aram"

_STATE = """(mount) => {
  const root = document.getElementById(mount);
  const tabs = Array.from(root.querySelectorAll('.op-mode-btn'));
  const ae = document.activeElement;
  return {
    sel: tabs.filter((t) => t.getAttribute('aria-selected') === 'true')
      .map((t) => t.getAttribute('data-op-mode')),
    zero: tabs.filter((t) => t.tabIndex === 0).map((t) => t.getAttribute('data-op-mode')),
    minus: tabs.filter((t) => t.tabIndex === -1).length,
    focus: ae ? (ae.getAttribute('data-op-mode') || ae.id || ae.tagName) : null,
    inMount: !!(ae && root.contains(ae)),
  };
}"""


def _open(mock_server, pw_browser, viewport, fail_mode=None):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(ignore_https_errors=True, viewport=viewport)
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    if fail_mode:
        page.route(f"**/data/ui_mock/op_score_{fail_mode}.json",
                   lambda route: route.fulfill(status=500, body="boom"))
    page.goto(mock_server.url + "/?ui_mock=1#build-insights",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function(
        "document.querySelector('#bi-table-mount table.bi-table') !== null",
        timeout=10_000)
    page.click('#bi-tabs [data-bi-tab="opscore"]')
    page.wait_for_selector(f"#{MOUNT} .op-chart", timeout=10_000)
    return ctx, page, errors


@pytest.fixture(params=VIEWPORTS, ids=lambda v: f"{v['width']}x{v['height']}")
def opscore(request, mock_server, pw_browser):
    ctx, page, errors = _open(mock_server, pw_browser, request.param)
    try:
        yield page
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"


def _state(page):
    return page.evaluate(_STATE, MOUNT)


def _tab(mode):
    return f'#{MOUNT} [data-op-mode="{mode}"]'


def _wait_selected(page, mode):
    page.wait_for_function(
        "(sel) => { const b = document.querySelector(sel);"
        " return !!b && b.getAttribute('aria-selected') === 'true'; }",
        arg=_tab(mode), timeout=10_000)


_PANEL = """(mount) => {
  const root = document.getElementById(mount);
  const bar = root.querySelector('[role="tablist"]');
  const tabs = Array.from(bar.querySelectorAll('.op-mode-btn'));
  const panels = root.querySelectorAll('[role="tabpanel"]');
  const p = panels[0] || null;
  // Everything in the mount but the strip's own row sits in the panel.
  const outside = Array.from(root.children).filter(
    (c) => !c.contains(bar) && c !== p).map((c) => c.className || c.tagName);
  return {
    name: bar.getAttribute('aria-label'),
    npanels: panels.length,
    pid: p ? p.id : null,
    plab: p ? p.getAttribute('aria-labelledby') : null,
    chartIn: !!(p && p.querySelector('.op-chart')),
    captionIn: !!(p && p.querySelector('.op-caption')),
    emptyIn: !!(p && p.querySelector('.op-empty')),
    barIn: !!(p && p.contains(bar)),
    outside,
    tabs: tabs.map((t) => ({id: t.id, ctl: t.getAttribute('aria-controls'),
                            text: t.textContent.trim()})),
  };
}"""


def test_every_mode_tab_owns_the_chart_tabpanel(opscore):
    got = opscore.evaluate(_PANEL, MOUNT)
    assert got["name"] == "Mode", got
    assert got["npanels"] == 1, got
    assert got["pid"] == f"{PANE}-panel", got
    assert got["plab"] == f"{PANE}-tab-{DEFAULT}", got
    assert got["chartIn"] and got["captionIn"] and not got["barIn"], got
    assert got["outside"] == [], got
    assert [t["id"] for t in got["tabs"]] == [f"{PANE}-tab-{m}" for m in MODES]
    assert all(t["ctl"] == f"{PANE}-panel" for t in got["tabs"]), got
    assert [t["text"] for t in got["tabs"]] == [m.upper() for m in MODES]


def test_accessibility_tree_reads_the_mode_tabpanel(opscore):
    snap = opscore.locator(f"#{MOUNT}").aria_snapshot()
    assert 'tablist "Mode"' in snap, snap[:600]
    assert f'tab "{DEFAULT.upper()}" [selected]' in snap, snap[:600]
    assert f'tabpanel "{DEFAULT.upper()}"' in snap, snap[:1200]


def test_roving_tabindex_marks_only_the_selected_mode(opscore):
    s = _state(opscore)
    assert s["sel"] == [DEFAULT] and s["zero"] == [DEFAULT], s
    assert s["minus"] == 2, s


def test_arrows_move_focus_with_wrap_and_do_not_select(opscore):
    page = opscore
    page.focus(_tab(MODES[0]))
    page.keyboard.press("ArrowRight")
    s = _state(page)
    assert s["focus"] == MODES[1], s
    assert s["sel"] == [DEFAULT] and s["zero"] == [DEFAULT], s
    page.keyboard.press("ArrowLeft")
    page.keyboard.press("ArrowLeft")
    assert _state(page)["focus"] == MODES[2]  # wrapped from the first
    page.keyboard.press("ArrowRight")
    assert _state(page)["focus"] == MODES[0]  # wrapped from the last
    page.keyboard.press("End")
    assert _state(page)["focus"] == MODES[2]
    page.keyboard.press("Home")
    s = _state(page)
    assert s["focus"] == MODES[0], s
    assert s["sel"] == [DEFAULT], s


def test_modified_and_vertical_arrows_are_left_to_the_browser(opscore):
    page = opscore
    page.focus(_tab(MODES[0]))
    page.keyboard.press("Alt+ArrowRight")
    page.keyboard.press("Control+ArrowRight")
    page.keyboard.press("ArrowDown")
    assert _state(page)["focus"] == MODES[0]


def test_enter_and_space_select_and_focus_survives_the_repaint(opscore):
    page = opscore
    page.focus(_tab(DEFAULT))
    page.keyboard.press("End")
    page.keyboard.press("Enter")
    _wait_selected(page, MODES[2])
    s = _state(page)
    assert s["sel"] == [MODES[2]] and s["zero"] == [MODES[2]], s
    assert s["focus"] == MODES[2] and s["inMount"], s
    page.keyboard.press("Home")
    page.keyboard.press(" ")
    _wait_selected(page, MODES[0])
    s = _state(page)
    assert s["sel"] == [MODES[0]] and s["focus"] == MODES[0], s
    lab = page.get_attribute(f"#{PANE}-panel", "aria-labelledby")
    assert lab == f"{PANE}-tab-{MODES[0]}"


def test_a_mouse_selected_mode_keeps_focus_after_the_repaint(opscore):
    page = opscore
    page.click(_tab("sr"))
    _wait_selected(page, "sr")
    s = _state(page)
    assert s["focus"] == "sr" and s["inMount"], s


def test_tab_key_leaves_the_mode_strip_after_one_stop(opscore):
    page = opscore
    page.focus(_tab(DEFAULT))
    page.keyboard.press("Tab")
    s = _state(page)
    assert s["focus"] not in MODES, s
    page.keyboard.press("Shift+Tab")
    assert _state(page)["focus"] == DEFAULT


def test_unavailable_answer_sits_in_the_panel_and_keeps_focus(
        mock_server, pw_browser):
    ctx, page, errors = _open(mock_server, pw_browser, VIEWPORTS[0],
                              fail_mode="sr")
    try:
        page.focus(_tab(DEFAULT))
        page.keyboard.press("ArrowRight")
        page.keyboard.press("Enter")
        _wait_selected(page, "sr")
        page.wait_for_function(
            "(m) => (document.getElementById(m).textContent || '')"
            ".includes('OP-Score stats unavailable.')", arg=MOUNT,
            timeout=10_000)
        got = page.evaluate(_PANEL, MOUNT)
        assert got["npanels"] == 1 and got["emptyIn"], got
        assert got["plab"] == f"{PANE}-tab-sr" and got["outside"] == [], got
        s = _state(page)
        assert s["focus"] == "sr" and s["inMount"], s
        assert s["zero"] == ["sr"], s
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"
