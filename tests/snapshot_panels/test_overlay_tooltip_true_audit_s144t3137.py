"""The browser half of the overlay_tooltip true-audit.

S144-T-3135, S144-T-3137..3140 (s144 true-audit) - web/js/lib/overlay_tooltip.js,
the item card, in real headless Chromium. Each was reproduced before the fix:

- 3135: an Escape that cancels an IME composition also cancelled a card that
  was about to show.
- 3137: the card was measured where the last one stood. Near the right edge a
  fixed box shrinks, so a long card read 200 px instead of 302 px and was
  placed over its own icon.
- 3138: the card stayed put while its icon scrolled away, even off screen.
- 3139: a card whose icon was removed with no hand-over stayed up for good.
- 3140: a card closed with Escape came back when the pane was rebuilt, though
  neither the pointer nor the focus had moved.

Most cases serve the modules alone to an intercepted page; the last two drive
the real BUILD pane on the mock server.
"""
import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_LIB = Path(__file__).resolve().parents[2] / "web" / "js" / "lib"

# SHOW_DELAY is 350 ms and HIDE_GRACE 500 ms (overlay_tooltip.js).
_PAST_SETTLE_MS = 700

_LONG = (
    "<mainText><stats>55 Attack Damage<br>25% Critical Strike Chance</stats><br>"
    "<br><passive>Spellblade</passive><br>After using an Ability, your next basic "
    "attack within ten seconds deals bonus physical damage.</mainText>"
)
_ITEMS = {"data": {"1": {"name": "Axe", "description": "", "from": []},
                   "2": {"name": "Longitem", "description": _LONG, "from": []}}}

_HTML = """<!doctype html><body style="margin:0;height:3000px">
<button id="before">b</button>
<div id="box" style="position:absolute;top:100px;left:0;width:100%;height:300px;overflow:auto">
<div style="height:2000px"><div id="root" style="position:absolute;top:60px;left:0;width:100%"></div></div></div>
<div id="other" style="position:absolute;top:450px;left:0;width:90px;height:60px;overflow:auto">
<div style="height:500px">x</div></div></body>"""

_SETUP = """async () => {
  window.T = await import('/overlay_tooltip.js');
  window.I = await import('/items_index.js');
  window.$ = (id) => document.getElementById(id);
  window.mk = (id, left, item) => {
    const d = document.createElement('div');
    d.id = id; d.tabIndex = 0;
    d.style.cssText = 'position:absolute;width:44px;height:44px;left:' + left + 'px';
    $('root').appendChild(d);
    T.installItemTooltip(d, item, 'n' + item);
    return d;
  };
  // What active_match.js _renderAmBuildBody does: key, wipe, rebuild, focus, hand over.
  window.repaint = () => {
    const root = $('root');
    const was = Array.from(root.children).map((e) => [e.id, parseInt(e.style.left, 10),
      e.getAttribute('data-item-tip')]);
    const focused = root.contains(document.activeElement) ? document.activeElement.id : null;
    const key = T.itemTipKey(root);
    root.innerHTML = '';
    was.forEach((w) => mk(...w));
    if (focused) $(focused).focus();
    if (key) T.syncItemTipAnchor(root, key);
  };
}"""

_CARD = """() => {
  const t = document.getElementById('rc-item-tip');
  if (!t || t.style.visibility !== 'visible') return null;
  const r = t.getBoundingClientRect();
  return { name: t.firstElementChild.textContent, left: r.left, top: r.top,
           right: r.right, width: r.width };
}"""


@pytest.fixture
def page(pw_browser):
    ctx = pw_browser.new_context(viewport={"width": 1000, "height": 600})
    pg = ctx.new_page()

    def _serve(route):
        path = route.request.url.split("?")[0]
        src = _LIB / path.rsplit("/", 1)[-1]
        if "dictionary/items" in path:
            route.fulfill(body=json.dumps(_ITEMS), content_type="application/json")
        elif src.suffix == ".js" and src.is_file():
            route.fulfill(body=src.read_text(encoding="utf-8"), content_type="text/javascript")
        elif path.endswith("/"):
            route.fulfill(body=_HTML, content_type="text/html")
        else:
            route.fulfill(status=404, body="")

    pg.route("**/*", _serve)
    pg.goto("http://item-card.test/")
    pg.evaluate(_SETUP)
    pg.wait_for_function("() => I.ITEM_DETAILS.ready")
    yield pg
    ctx.close()


def _shown(page, name):
    page.wait_for_function(
        "(n) => { const t = document.getElementById('rc-item-tip');"
        " return !!t && t.style.visibility === 'visible' && t.firstElementChild.textContent === n; }",
        arg=name, timeout=3_000)
    return page.evaluate(_CARD)


def _hidden(page):
    page.wait_for_function(
        "() => document.getElementById('rc-item-tip').style.visibility === 'hidden'", timeout=3_000)


def _stays_down(page):
    page.wait_for_timeout(_PAST_SETTLE_MS)
    assert page.evaluate(_CARD) is None
    assert page.evaluate("() => document.querySelectorAll('[aria-describedby]').length") == 0


def _tab_to(page):
    page.focus("#before")
    page.evaluate("() => { $('box').tabIndex = -1; }")
    page.keyboard.press("Tab")


# --- S144-T-3135 -----------------------------------------------------------

_KEY = """(init) => document.dispatchEvent(new KeyboardEvent('keydown',
  { key: 'Process', code: 'Escape', bubbles: true, cancelable: true, ...init }))"""


@pytest.mark.parametrize("init", [{"isComposing": True}, {"keyCode": 229}], ids=["composing", "229"])
def test_an_ime_escape_leaves_a_pending_card_to_show(page, init):
    page.evaluate("() => mk('a', 400, 2)")
    page.hover("#a")
    page.evaluate(_KEY, init)
    _shown(page, "Longitem")


def test_a_plain_escape_still_cancels_a_pending_card(page):
    page.evaluate("() => mk('a', 400, 2)")
    page.hover("#a")
    page.evaluate(_KEY, {"key": "Escape"})
    _stays_down(page)


# --- S144-T-3137 -----------------------------------------------------------

def test_a_long_card_after_a_short_one_never_covers_its_icon(page):
    page.evaluate("() => { mk('short', 850, 1); mk('long', 900, 2); mk('free', 400, 2); }")
    page.hover("#free")
    full = _shown(page, "Longitem")["width"]
    page.hover("#short")
    assert _shown(page, "Axe")["left"] > 890
    page.hover("#long")
    card = _shown(page, "Longitem")
    assert card["width"] == pytest.approx(full, abs=1)
    assert card["right"] <= 900


# --- S144-T-3138 -----------------------------------------------------------

def _top(page):
    return page.evaluate("() => $('a').getBoundingClientRect().top")


@pytest.mark.parametrize("scroll", ["window.scrollTo(0, 40)", "$('box').scrollTo(0, 40)"],
                         ids=["page", "inner"])
def test_a_shown_card_follows_its_icon_through_a_scroll(page, scroll):
    page.evaluate("() => mk('a', 400, 2)")
    _tab_to(page)
    before = _shown(page, "Longitem")["top"]
    page.evaluate(f"() => {{ {scroll}; }}")
    page.wait_for_function(
        "(t) => document.getElementById('rc-item-tip').getBoundingClientRect().top < t - 30",
        arg=before, timeout=3_000)
    assert page.evaluate(_CARD)["top"] == pytest.approx(_top(page), abs=1)


@pytest.mark.parametrize("scroll", ["window.scrollTo(0, 900)", "$('box').scrollTo(0, 120)"],
                         ids=["page", "inner"])
def test_a_card_whose_icon_scrolled_out_of_sight_hides(page, scroll):
    page.evaluate("() => mk('a', 400, 2)")
    _tab_to(page)
    _shown(page, "Longitem")
    page.evaluate(f"() => {{ {scroll}; }}")
    _hidden(page)
    _stays_down(page)


def test_a_card_that_scrolls_away_leaves_a_pending_one_to_show(page):
    page.evaluate("() => { mk('a', 400, 2); mk('b', 500, 1).style.top = '150px'; }")
    page.hover("#a")
    _shown(page, "Longitem")
    page.evaluate("() => { $('b').dispatchEvent(new MouseEvent('mouseenter')); $('box').scrollTo(0, 120); }")
    _hidden(page)
    _shown(page, "Axe")


def test_a_resize_places_the_card_again(page):
    page.evaluate("() => { const d = mk('a', 0, 2); d.style.left = 'auto'; d.style.right = '10px'; }")
    _tab_to(page)
    assert _shown(page, "Longitem")["left"] > 500
    page.set_viewport_size({"width": 700, "height": 600})
    page.wait_for_function("() => document.getElementById('rc-item-tip').getBoundingClientRect().right < 660",
                           timeout=3_000)
    icon = page.evaluate("() => $('a').getBoundingClientRect().left")
    assert page.evaluate(_CARD)["right"] == pytest.approx(icon - 10, abs=1.5)


def test_a_scroll_elsewhere_leaves_the_card_alone(page):
    page.evaluate("() => mk('a', 400, 2)")
    _tab_to(page)
    _shown(page, "Longitem")
    moved = page.evaluate("""() => new Promise((done) => {
      const t = document.getElementById('rc-item-tip');
      t.style.top = '333px';
      $('other').addEventListener('scroll', () => done(t.style.top), { once: true });
      $('other').scrollTo(0, 50);
    })""")
    assert moved == "333px"


# --- S144-T-3139 -----------------------------------------------------------

def test_a_card_whose_icon_is_removed_without_a_hand_over_hides(page):
    page.evaluate("() => mk('a', 400, 2)")
    page.hover("#a")
    _shown(page, "Longitem")
    page.evaluate("() => { $('root').innerHTML = ''; }")
    _hidden(page)
    page.evaluate("() => mk('a', 400, 2)")
    _shown(page, "Longitem")  # the watch works for the next card too
    page.evaluate("() => { $('root').innerHTML = ''; }")
    _hidden(page)


# --- S144-T-3140 -----------------------------------------------------------

def _close_then_repaint(page):
    page.keyboard.press("Escape")
    _hidden(page)
    for _ in range(2):
        page.evaluate("() => repaint()")
        _stays_down(page)


def test_a_pointer_card_closed_with_escape_stays_closed_over_repaints(page):
    page.evaluate("() => { mk('a', 400, 2); mk('b', 500, 1); }")
    page.hover("#a")
    _shown(page, "Longitem")
    _close_then_repaint(page)
    page.mouse.move(5, 5)
    page.hover("#a")
    _shown(page, "Longitem")


def test_a_keyboard_card_closed_with_escape_stays_closed_over_repaints(page):
    page.evaluate("() => { mk('a', 400, 2); mk('b', 500, 1); }")
    _tab_to(page)
    _shown(page, "Longitem")
    _close_then_repaint(page)
    assert page.evaluate("() => document.activeElement.id") == "a"
    page.keyboard.press("Tab")
    _shown(page, "Axe")
    page.keyboard.press("Shift+Tab")
    _shown(page, "Longitem")


def test_a_new_trigger_ends_the_quiet_for_the_next_repaint(page):
    page.evaluate("() => { mk('a', 400, 2); mk('b', 500, 1); }")
    _tab_to(page)
    _shown(page, "Longitem")
    page.keyboard.press("Escape")
    page.keyboard.press("Tab")
    page.keyboard.press("Shift+Tab")
    _shown(page, "Longitem")
    assert page.evaluate(f"() => {{ repaint(); return ({_CARD})(); }}")["name"] == "Longitem"
    # The same with the pointer: the focus stays, a hover brings the card back.
    page.keyboard.press("Escape")
    page.hover("#a")
    _shown(page, "Longitem")
    assert page.evaluate(f"() => {{ repaint(); return ({_CARD})(); }}")["name"] == "Longitem"


def test_a_move_inside_the_icon_is_not_a_new_hover(page):
    page.evaluate("() => mk('a', 400, 2)")
    page.hover("#a")
    _shown(page, "Longitem")
    page.keyboard.press("Escape")
    page.hover("#a", position={"x": 10, "y": 10})
    page.evaluate("() => repaint()")
    _stays_down(page)


def test_a_keyboard_escape_never_costs_an_icon_the_pointer_already_left_its_hover(page):
    page.evaluate("() => { mk('a', 400, 2); mk('b', 500, 1); }")
    page.hover("#b")
    _shown(page, "Axe")
    page.mouse.move(5, 5)
    _tab_to(page)
    _shown(page, "Longitem")
    page.keyboard.press("Escape")
    page.hover("#b")
    _shown(page, "Axe")


def test_a_pointer_that_left_the_window_and_came_back_is_a_new_hover(page):
    # No mousemove is seen outside the window, only the icon's mouseleave.
    page.evaluate("() => mk('a', 400, 2)")
    page.hover("#a")
    _shown(page, "Longitem")
    page.keyboard.press("Escape")
    page.evaluate("""() => ['mouseleave', 'mouseenter'].forEach(
      (n) => $('a').dispatchEvent(new MouseEvent(n)))""")
    _shown(page, "Longitem")


def test_a_pending_card_cancelled_with_escape_stays_down_over_a_repaint(page):
    page.evaluate("() => mk('a', 400, 2)")
    page.hover("#a")
    page.keyboard.press("Escape")
    page.evaluate("() => repaint()")
    _stays_down(page)


def test_a_hover_on_an_icon_whose_keyboard_card_was_closed_shows_it(page):
    page.evaluate("() => mk('a', 400, 2)")
    _tab_to(page)
    _shown(page, "Longitem")
    _close_then_repaint(page)
    page.hover("#a")
    _shown(page, "Longitem")


def test_a_pointer_that_left_during_the_repaint_does_not_lose_its_next_hover(page):
    page.evaluate("() => mk('a', 400, 2)")
    page.hover("#a")
    _shown(page, "Longitem")
    page.keyboard.press("Escape")
    page.evaluate("() => { repaint(); $('root').style.left = '200px'; }")
    _stays_down(page)
    page.hover("#a")
    _shown(page, "Longitem")


def test_a_rebuilt_icon_that_hears_no_mouseleave_still_takes_the_next_hover(page):
    # Chrome may send the new icon no mouseenter, and then no mouseleave.
    page.evaluate("() => mk('a', 400, 2)")
    page.hover("#a")
    _shown(page, "Longitem")
    page.keyboard.press("Escape")
    page.evaluate("""() => { repaint(); window.deaf = (e) => {
      if (e.target === $('a')) e.stopImmediatePropagation(); };
      document.addEventListener('mouseleave', deaf, true); }""")
    _stays_down(page)
    page.mouse.move(5, 5)
    page.hover("#a")
    _shown(page, "Longitem")


def test_a_brush_never_hands_the_card_back_to_an_icon_escape_closed(page):
    page.evaluate("() => { mk('a', 400, 2); mk('b', 500, 1); }")
    _tab_to(page)
    _shown(page, "Longitem")
    page.keyboard.press("Escape")
    page.hover("#b")
    page.mouse.move(5, 5)
    _stays_down(page)


# --- the real BUILD pane ---------------------------------------------------

_ICON = "#view-active-match .bm-live .bm-strip [data-radial-item]"


@pytest.mark.parametrize("by", ["pointer", "keyboard"])
def test_the_build_pane_repaint_never_reopens_a_closed_card(mock_server, pw_browser, by):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    pg = ctx.new_page()
    pg.add_init_script(_WS_STUB)
    try:
        pg.goto(mock_server.url + "/?ui_mock=1&mode=sr#active-match",
                wait_until="domcontentloaded", timeout=15_000)
        pg.wait_for_selector(_ICON, timeout=10_000)
        icon = pg.locator(_ICON)
        if by == "pointer":
            icon.nth(0).hover()
        else:
            icon.nth(1).focus()
            pg.keyboard.press("Shift+Tab")
        pg.wait_for_function("() => { const t = document.getElementById('rc-item-tip');"
                             " return !!t && t.style.visibility === 'visible'; }", timeout=3_000)
        pg.keyboard.press("Escape")
        rebuilt = pg.evaluate("""(sel) => { const old = document.querySelector(sel);
          document.dispatchEvent(new CustomEvent('rc:recipes-ready'));
          return !old.isConnected && !!document.querySelector(sel); }""", _ICON)
        assert rebuilt
        pg.wait_for_timeout(_PAST_SETTLE_MS)
        assert pg.evaluate(_CARD) is None
    finally:
        ctx.close()
