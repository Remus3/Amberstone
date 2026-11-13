"""
tests/snapshot_panels/test_build_insights_tablist_keyboard.py
S144-U-403 (s144 uiux): the Build Insights tab strip (#bi-tabs, nine tabs:
Items / Skills / Runes / Spells / Game Length / Snowball / Game Flow /
OP Score / Benchmarks) was a role="tablist" with no name, its tabs had no
id or aria-controls, and the nine .bi-tab-pane boxes were plain divs, so a
screen reader heard a nameless tab list over content that belonged to no
tab. Every tab sat in the Tab sequence (nine stops before the Min buys box)
and the arrow keys did nothing.

Contract pinned here (WAI-ARIA APG tabs, horizontal, MANUAL activation,
the same choice as the rune-page tree tabs in web/js/main.js: activating a
Build Insights tab fetches that tab's route, so arrowing across the strip
must not fire a fetch per tab it passes):
  - the tablist is named "Build Insights";
  - tab <key> is id="bi-tab-<key>" with aria-controls="bi-pane-<key>", and
    that pane is role="tabpanel" aria-labelledby="bi-tab-<key>";
  - roving tabindex: the selected tab is tabIndex 0, every other -1, and
    it follows a click;
  - Left / Right move focus with wrap, Home / End to the ends, selection
    unchanged; Enter or Space (the native button) selects the focused tab;
    a modified arrow is left to the browser.
"""
import pytest

from tests.snapshot_panels.conftest import _WS_STUB

VIEWPORT = {"width": 1920, "height": 920}

_KEYS = ["items", "skills", "runes", "spells", "duration", "snowball",
         "flow", "opscore", "bench"]
_LABELS = ["Items", "Skills", "Runes", "Spells", "Game Length", "Snowball",
           "Game Flow", "OP Score", "Benchmarks"]

_STATE = """() => {
  const tabs = Array.from(document.querySelectorAll('#bi-tabs .bi-tab'));
  const ae = document.activeElement;
  return {
    sel: tabs.filter((t) => t.getAttribute('aria-selected') === 'true')
      .map((t) => t.dataset.biTab),
    zero: tabs.filter((t) => t.tabIndex === 0).map((t) => t.dataset.biTab),
    minus: tabs.filter((t) => t.tabIndex === -1).length,
    focus: ae && ae.dataset ? (ae.dataset.biTab || ae.id || ae.tagName)
                            : null,
    shown: Array.from(document.querySelectorAll('[data-bi-pane]'))
      .filter((p) => !p.hidden).map((p) => p.dataset.biPane),
  };
}"""


@pytest.fixture
def bi_page(mock_server, pw_browser):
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
    try:
        yield page
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"


def _state(page):
    return page.evaluate(_STATE)


def test_tablist_is_named_and_every_tab_owns_its_tabpanel(bi_page):
    rows = bi_page.evaluate("""() => {
      const bar = document.getElementById('bi-tabs');
      return {
        role: bar.getAttribute('role'),
        name: bar.getAttribute('aria-label'),
        tabs: Array.from(bar.querySelectorAll('.bi-tab')).map((t) => {
          const pid = t.getAttribute('aria-controls');
          const p = pid ? document.getElementById(pid) : null;
          return {key: t.dataset.biTab, id: t.id, text: t.textContent.trim(),
                  pid, pane: p ? p.dataset.biPane : null,
                  prole: p ? p.getAttribute('role') : null,
                  plab: p ? p.getAttribute('aria-labelledby') : null};
        }),
      };
    }""")
    assert rows["role"] == "tablist"
    assert rows["name"] == "Build Insights"
    assert [t["key"] for t in rows["tabs"]] == _KEYS
    assert [t["text"] for t in rows["tabs"]] == _LABELS
    for t in rows["tabs"]:
        k = t["key"]
        assert t["id"] == f"bi-tab-{k}", t
        assert t["pid"] == f"bi-pane-{k}", t
        assert t["pane"] == k, t
        assert t["prole"] == "tabpanel", t
        assert t["plab"] == f"bi-tab-{k}", t


def test_accessibility_tree_reads_the_named_tablist_and_tabpanel(bi_page):
    snap = bi_page.locator("#view-build-insights").aria_snapshot()
    assert 'tablist "Build Insights"' in snap, snap[:600]
    assert 'tab "Items" [selected]' in snap, snap[:600]
    assert 'tabpanel "Items"' in snap, snap[:1200]
    # A hidden pane is not in the tree: only the selected one is read.
    assert 'tabpanel "Skills"' not in snap


def test_roving_tabindex_follows_the_selection(bi_page):
    s = _state(bi_page)
    assert s["sel"] == ["items"] and s["zero"] == ["items"], s
    assert s["minus"] == 8, s
    bi_page.click('#bi-tabs [data-bi-tab="duration"]')
    s = _state(bi_page)
    assert s["sel"] == ["duration"] and s["zero"] == ["duration"], s
    assert s["minus"] == 8, s
    assert s["shown"] == ["duration"], s


def test_arrows_move_focus_with_wrap_and_do_not_select(bi_page):
    bi_page.focus('#bi-tabs [data-bi-tab="items"]')
    bi_page.keyboard.press("ArrowRight")
    s = _state(bi_page)
    assert s["focus"] == "skills", s
    assert s["sel"] == ["items"] and s["shown"] == ["items"], s
    assert s["zero"] == ["items"], s
    bi_page.keyboard.press("ArrowLeft")
    bi_page.keyboard.press("ArrowLeft")
    s = _state(bi_page)
    assert s["focus"] == "bench", s  # wrapped from the first tab
    bi_page.keyboard.press("ArrowRight")
    assert _state(bi_page)["focus"] == "items"  # wrapped from the last
    bi_page.keyboard.press("End")
    assert _state(bi_page)["focus"] == "bench"
    bi_page.keyboard.press("Home")
    s = _state(bi_page)
    assert s["focus"] == "items", s
    assert s["sel"] == ["items"] and s["shown"] == ["items"], s


def test_enter_and_space_select_the_focused_tab(bi_page):
    bi_page.focus('#bi-tabs [data-bi-tab="items"]')
    bi_page.keyboard.press("End")
    bi_page.keyboard.press("Enter")
    s = _state(bi_page)
    assert s["sel"] == ["bench"] and s["zero"] == ["bench"], s
    assert s["shown"] == ["bench"] and s["focus"] == "bench", s
    bi_page.keyboard.press("Home")
    bi_page.keyboard.press(" ")
    s = _state(bi_page)
    assert s["sel"] == ["items"] and s["zero"] == ["items"], s
    assert s["shown"] == ["items"], s


def test_modified_arrows_are_left_to_the_browser(bi_page):
    bi_page.focus('#bi-tabs [data-bi-tab="items"]')
    bi_page.keyboard.press("Alt+ArrowRight")
    bi_page.keyboard.press("Control+ArrowRight")
    assert _state(bi_page)["focus"] == "items"
    bi_page.keyboard.press("ArrowDown")
    assert _state(bi_page)["focus"] == "items"


def test_tab_key_leaves_the_strip_after_one_stop(bi_page):
    # Only the selected tab is in the Tab sequence: Tab from it lands on
    # the next control past the strip, never on a sibling tab.
    bi_page.focus('#bi-tabs [data-bi-tab="items"]')
    bi_page.keyboard.press("Tab")
    s = _state(bi_page)
    assert s["focus"] not in _KEYS, s
    assert s["focus"] == "bi-min-n", s
    bi_page.keyboard.press("Shift+Tab")
    assert _state(bi_page)["focus"] == "items"
