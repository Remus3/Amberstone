"""
tests/snapshot_panels/test_keybinds_toast_s144u1039.py
The shortcuts toast (? or H) is readable, whole, spoken, and lists only keys
that do something (s144 lane uiux, S144-U-1039).

Before: 14 px rows with a 12 px heading and 12 px keys (the floor is 16 px);
at 480x230 and 320x256 (400% zoom) the heading and the first rows sat above the
window, out of reach; nothing told a screen reader it had opened; and it listed
three things no view does (1-9, the arrow keys, Z).
"""
import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_VIEWS = ["home", "lobby", "champ-select", "active-match", "last-match",
          "session", "history", "replay", "user-builds", "build-insights",
          "settings"]

_SHOWN = """() => {
  const t = document.getElementById('keybinds-toast');
  return !!t && t.classList.contains('show')
    && getComputedStyle(t).opacity === '1';
}"""

# `out` is how far the toast's words reach past the window, on the worst side.
_READ = """() => {
  const t = document.getElementById('keybinds-toast');
  const q = document.createRange();
  q.selectNodeContents(t);
  const rs = [...q.getClientRects(), t.getBoundingClientRect()];
  const own = [t, ...t.querySelectorAll('*')].filter((e) => e.checkVisibility()
    && [...e.childNodes].some((n) => n.nodeType === 3 && n.data.trim()));
  return {
    out: Math.max(...rs.map((r) => Math.max(
      -r.top, -r.left, r.bottom - innerHeight, r.right - innerWidth))),
    small: own.filter((e) => parseFloat(getComputedStyle(e).fontSize) < 16)
              .map((e) => e.textContent),
    rows: [...t.querySelectorAll('div')].filter((e) => e.checkVisibility())
            .map((e) => e.textContent.replace(/\\s+/g, ' ').trim()),
    heading: t.querySelector('b').textContent,
  };
}"""


@pytest.fixture
def open_page(pw_browser, mock_server):
    ctxs, errors = [], []

    def _open(view, w=1920, h=920):
        ctx = pw_browser.new_context(viewport={"width": w, "height": h})
        ctxs.append(ctx)
        page = ctx.new_page()
        page.add_init_script(_WS_STUB)
        page.on("pageerror", lambda err: errors.append(str(err)))
        page.goto(f"{mock_server.url}/?ui_mock=1#{view}",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "(v) => document.body.dataset.view === v", arg=view, timeout=10_000)
        page.evaluate("document.fonts.ready.then(() => 1)")
        return page

    yield _open
    for ctx in ctxs:
        ctx.close()
    assert not errors, errors[:3]


@pytest.mark.parametrize(("w", "h"), [
    (1920, 920), (923, 1280), (960, 460), (768, 368), (640, 361), (640, 307),
    (480, 230), (360, 640), (320, 256),
])
def test_the_toast_is_whole_and_at_the_text_floor(w, h, open_page):
    page = open_page("home", w, h)
    page.keyboard.press("?")
    page.wait_for_function(_SHOWN, timeout=5_000)
    got = page.evaluate(_READ)
    assert got["out"] <= 0, got
    assert got["small"] == []
    assert got["heading"] == "Keybinds"


@pytest.mark.parametrize("view", _VIEWS)
def test_it_lists_only_keys_that_act_here(view, open_page):
    page = open_page(view)
    page.keyboard.press("h")
    page.wait_for_function(_SHOWN, timeout=5_000)
    assert page.evaluate(_READ)["rows"] == [
        "Esc close menu or pop-up",
        "F toggle fullscreen",
        "A run Analyze Now",
        "Shift+R reset saved prefs",
        "? or H show or hide this",
    ]


def test_the_zen_row_shows_where_zen_has_a_grid_to_rearrange(open_page):
    page = open_page("home")
    page.evaluate("""() => {
      const g = document.querySelector('.coaching-grid');
      document.body.prepend(g);
      g.style.setProperty('display', 'grid', 'important');
    }""")
    page.keyboard.press("?")
    page.wait_for_function(_SHOWN, timeout=5_000)
    assert "Z toggle Zen (hide side panels)" in page.evaluate(_READ)["rows"]


def test_it_is_a_status_region_that_is_empty_unless_shown(open_page):
    """A live region speaks only what lands in it once it is on the page, and
    a faded-out toast that kept its words could still be read."""
    page = open_page("home")
    toast = page.locator("#keybinds-toast")
    assert toast.count() == 1
    assert toast.get_attribute("role") == "status"
    assert toast.text_content() == ""
    for _ in range(2):
        page.keyboard.press("?")
        page.wait_for_function(_SHOWN, timeout=5_000)
        assert "Keybinds" in toast.text_content()
        page.keyboard.press("?")
        page.wait_for_function(
            "document.getElementById('keybinds-toast').textContent === ''",
            timeout=10_000)
        assert "show" not in toast.get_attribute("class")


def test_a_held_key_does_not_write_the_words_again(open_page):
    page = open_page("home")
    page.keyboard.down("?")
    page.wait_for_function(_SHOWN, timeout=5_000)
    page.evaluate("""() => { window.__head =
      document.querySelector('#keybinds-toast b'); }""")
    page.keyboard.down("?")
    assert page.evaluate(
        "window.__head === document.querySelector('#keybinds-toast b')")
