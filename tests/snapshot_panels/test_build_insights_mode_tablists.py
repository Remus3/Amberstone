"""
tests/snapshot_panels/test_build_insights_mode_tablists.py
S144-U-404 (s144 uiux): three Build Insights charts - Game Length
(duration_winrate.js), Game Flow (perf_curve.js) and Benchmarks
(champ_benchmarks.js) - each paint a "Mode" role="tablist" of ARAM / SR /
ARENA buttons. Before this slice:
  - no mode tab had an id or aria-controls, and the chart under it sat in
    no tabpanel, so the tabs controlled nothing a screen reader could reach;
  - all three tabs were Tab stops and the arrow keys did nothing;
  - selecting a mode repaints the mount with innerHTML, which destroyed the
    focused tab, so a keyboard user who pressed Enter on SR was dropped to
    <body> and had to Tab back in from the page top. The Game Flow metric
    buttons (Gold / CS) lost focus the same way.

Contract pinned here (WAI-ARIA APG tabs, horizontal, MANUAL activation, the
S144-U-403 choice for the outer strip: selecting a mode fetches its route,
so arrowing across must not fire a fetch per tab passed):
  - mode tab <m> is id="<pane>-tab-<m>" with aria-controls="<pane>-panel";
    the chart sits in div#<pane>-panel role="tabpanel" aria-labelledby the
    selected tab, outside the tablist;
  - roving tabindex: the selected tab is tabIndex 0, the other two -1;
  - Left / Right move focus with wrap, Home / End to the ends, selection
    unchanged; Enter or Space selects the focused tab; a modified arrow is
    left to the browser;
  - after the repaint that a selection causes, focus is on the selected tab
    (and on the pressed metric button for Game Flow), never on <body>.
"""
import pytest

from tests.snapshot_panels.conftest import _WS_STUB

VIEWPORT = {"width": 1920, "height": 920}

# pane key, mount id, button class prefix, modes in order, default, ready
_CHARTS = {
    "duration": ("bi-duration-mount", "dw", ["aram", "sr", "arena"], "aram",
                 ".dw-chart"),
    "flow": ("bi-flow-mount", "pf", ["aram", "sr", "arena"], "aram",
             ".pf-chart"),
    "bench": ("bi-bench-mount", "cb", ["sr", "aram", "arena"], "sr",
              ".cb-table"),
}

_STATE = """([mount, pre]) => {
  const root = document.getElementById(mount);
  const tabs = Array.from(root.querySelectorAll('.' + pre + '-mode-btn'));
  const ae = document.activeElement;
  const attr = 'data-' + pre + '-mode';
  return {
    sel: tabs.filter((t) => t.getAttribute('aria-selected') === 'true')
      .map((t) => t.getAttribute(attr)),
    zero: tabs.filter((t) => t.tabIndex === 0).map((t) => t.getAttribute(attr)),
    minus: tabs.filter((t) => t.tabIndex === -1).length,
    focus: ae ? (ae.getAttribute(attr) || ae.getAttribute('data-pf-metric')
                 || ae.id || ae.tagName) : null,
    inMount: !!(ae && root.contains(ae)),
  };
}"""


def _open(mock_server, pw_browser, key):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(ignore_https_errors=True, viewport=VIEWPORT)
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.goto(mock_server.url + "/?ui_mock=1#build-insights",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function(
        "document.querySelector('#bi-table-mount table.bi-table') !== null",
        timeout=10_000)
    mount, _pre, _modes, _dflt, ready = _CHARTS[key]
    page.click(f'#bi-tabs [data-bi-tab="{key}"]')
    page.wait_for_selector(f"#{mount} {ready}", timeout=10_000)
    return ctx, page, errors


@pytest.fixture(params=sorted(_CHARTS))
def chart(request, mock_server, pw_browser):
    key = request.param
    ctx, page, errors = _open(mock_server, pw_browser, key)
    try:
        yield key, page
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"


def _state(page, key):
    mount, pre = _CHARTS[key][0], _CHARTS[key][1]
    return page.evaluate(_STATE, [mount, pre])


def _tab(key, mode):
    mount, pre = _CHARTS[key][0], _CHARTS[key][1]
    return f'#{mount} [data-{pre}-mode="{mode}"]'


def _wait_selected(page, key, mode):
    page.wait_for_function(
        "(sel) => { const b = document.querySelector(sel);"
        " return !!b && b.getAttribute('aria-selected') === 'true'; }",
        arg=_tab(key, mode), timeout=10_000)


def test_every_mode_tab_owns_the_chart_tabpanel(chart):
    key, page = chart
    mount, pre, modes, dflt, ready = _CHARTS[key]
    got = page.evaluate("""([mount, pre, ready]) => {
      const root = document.getElementById(mount);
      const bar = root.querySelector('[role="tablist"]');
      const tabs = Array.from(bar.querySelectorAll('.' + pre + '-mode-btn'));
      const panels = root.querySelectorAll('[role="tabpanel"]');
      const p = panels[0] || null;
      return {
        name: bar.getAttribute('aria-label'),
        npanels: panels.length,
        pid: p ? p.id : null,
        plab: p ? p.getAttribute('aria-labelledby') : null,
        chartIn: !!(p && p.querySelector(ready)),
        barIn: !!(p && p.contains(bar)),
        tabs: tabs.map((t) => ({id: t.id, ctl: t.getAttribute('aria-controls'),
                                text: t.textContent.trim()})),
      };
    }""", [mount, pre, ready])
    pane = mount.replace("-mount", "")
    assert got["name"] == "Mode", got
    assert got["npanels"] == 1, got
    assert got["pid"] == f"{pane}-panel", got
    assert got["plab"] == f"{pane}-tab-{dflt}", got
    assert got["chartIn"] and not got["barIn"], got
    assert [t["id"] for t in got["tabs"]] == [f"{pane}-tab-{m}" for m in modes]
    assert all(t["ctl"] == f"{pane}-panel" for t in got["tabs"]), got
    assert [t["text"] for t in got["tabs"]] == [m.upper() for m in modes]


def test_accessibility_tree_reads_the_mode_tabpanel(chart):
    key, page = chart
    mount, _pre, _modes, dflt, _ready = _CHARTS[key]
    snap = page.locator(f"#{mount}").aria_snapshot()
    assert 'tablist "Mode"' in snap, snap[:600]
    assert f'tab "{dflt.upper()}" [selected]' in snap, snap[:600]
    assert f'tabpanel "{dflt.upper()}"' in snap, snap[:1200]


def test_roving_tabindex_marks_only_the_selected_mode(chart):
    key, page = chart
    dflt = _CHARTS[key][3]
    s = _state(page, key)
    assert s["sel"] == [dflt] and s["zero"] == [dflt], s
    assert s["minus"] == 2, s


def test_arrows_move_focus_with_wrap_and_do_not_select(chart):
    key, page = chart
    modes, dflt = _CHARTS[key][2], _CHARTS[key][3]
    page.focus(_tab(key, modes[0]))
    page.keyboard.press("ArrowRight")
    s = _state(page, key)
    assert s["focus"] == modes[1], s
    assert s["sel"] == [dflt] and s["zero"] == [dflt], s
    page.keyboard.press("ArrowLeft")
    page.keyboard.press("ArrowLeft")
    assert _state(page, key)["focus"] == modes[2]  # wrapped from the first
    page.keyboard.press("ArrowRight")
    assert _state(page, key)["focus"] == modes[0]  # wrapped from the last
    page.keyboard.press("End")
    assert _state(page, key)["focus"] == modes[2]
    page.keyboard.press("Home")
    s = _state(page, key)
    assert s["focus"] == modes[0], s
    assert s["sel"] == [dflt], s


def test_modified_and_vertical_arrows_are_left_to_the_browser(chart):
    key, page = chart
    modes = _CHARTS[key][2]
    page.focus(_tab(key, modes[0]))
    page.keyboard.press("Alt+ArrowRight")
    page.keyboard.press("Control+ArrowRight")
    page.keyboard.press("ArrowDown")
    assert _state(page, key)["focus"] == modes[0]


def test_enter_and_space_select_and_focus_survives_the_repaint(chart):
    key, page = chart
    modes, dflt = _CHARTS[key][2], _CHARTS[key][3]
    page.focus(_tab(key, dflt))
    page.keyboard.press("End")
    page.keyboard.press("Enter")
    _wait_selected(page, key, modes[2])
    s = _state(page, key)
    assert s["sel"] == [modes[2]] and s["zero"] == [modes[2]], s
    assert s["focus"] == modes[2] and s["inMount"], s
    page.keyboard.press("Home")
    page.keyboard.press(" ")
    _wait_selected(page, key, modes[0])
    s = _state(page, key)
    assert s["sel"] == [modes[0]] and s["focus"] == modes[0], s
    # The panel is relabelled by the newly selected tab.
    pane = _CHARTS[key][0].replace("-mount", "")
    lab = page.get_attribute(f"#{pane}-panel", "aria-labelledby")
    assert lab == f"{pane}-tab-{modes[0]}"


def test_a_mouse_selected_mode_keeps_focus_after_the_repaint(chart):
    key, page = chart
    modes, dflt = _CHARTS[key][2], _CHARTS[key][3]
    target = next(m for m in modes if m != dflt)
    page.click(_tab(key, target))
    _wait_selected(page, key, target)
    s = _state(page, key)
    assert s["focus"] == target and s["inMount"], s


def test_tab_key_leaves_the_mode_strip_after_one_stop(chart):
    key, page = chart
    modes, dflt = _CHARTS[key][2], _CHARTS[key][3]
    page.focus(_tab(key, dflt))
    page.keyboard.press("Tab")
    s = _state(page, key)
    assert s["focus"] not in modes, s
    page.keyboard.press("Shift+Tab")
    assert _state(page, key)["focus"] == dflt


def test_game_flow_metric_button_keeps_focus_after_the_repaint(
        mock_server, pw_browser):
    ctx, page, errors = _open(mock_server, pw_browser, "flow")
    try:
        page.focus('#bi-flow-mount [data-pf-metric="cs"]')
        page.keyboard.press("Enter")
        page.wait_for_function(
            "document.querySelector('#bi-flow-mount [data-pf-metric=\"cs\"]')"
            ".getAttribute('aria-pressed') === 'true'", timeout=10_000)
        s = _state(page, "flow")
        assert s["focus"] == "cs" and s["inMount"], s
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"
