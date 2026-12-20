"""The browser half of the escape_layers true-audit.

S144-T-3129..3134 (s144 true-audit) - web/js/lib/escape_layers.js, the half
that needs a real browser. Every case was measured in headless Chromium 147
before the fix:

- 3129: one open layer whose el() throws stopped the Escape for every layer:
  nothing closed and the press was not consumed, so the page's own Escape
  chain (zen) took it.
- 3130: Tab in a modal stuck on the control before one that cannot take focus
  (visibility: hidden, inert, a disabled fieldset): the press was consumed and
  focus() did nothing.
- 3131: an Escape or Tab that belongs to an IME composition (key "Process",
  code "Escape") closed the layer and was consumed.
- 3132: a keyboard close whose opener could no longer take focus (disabled or
  visibility: hidden while the modal was up) left focus inside the modal that
  was about to be hidden.
- 3133: stacking-context creators the ranking did not know.
- 3134: the scroll-away clip of a scroller under a CSS zoom used its unzoomed
  size, so a layer scrolled into plain view could be closed.

The module is served alone to an intercepted page; no RC server is reached.
"""
from pathlib import Path

import pytest

_SRC = Path(__file__).resolve().parents[2] / "web" / "js" / "lib" / "escape_layers.js"

_HTML = """<!doctype html><body>
<button id="opener">o</button><input id="inp">
<div id="modal" style="position:fixed;inset:0;z-index:200;display:none">
<button id="a">a</button>
<button id="v" style="visibility:hidden">v</button>
<span inert><button id="i">i</button></span>
<button id="c">c</button></div>
<div id="menu" style="position:fixed;top:0;z-index:300;display:none">m</div>
</body>"""

_SETUP = """async () => {
  window.L = await import('/escape_layers.js');
  window.$ = (id) => document.getElementById(id);
  window.reg = (id, extra) => L.registerEscapeLayer({
    name: id, el: () => $(id), isOpen: () => $(id).style.display !== 'none',
    close: () => { $(id).style.display = 'none'; }, ...(extra || {}) });
  window.keys = [];
  document.addEventListener('keydown', (e) => keys.push(
    { key: e.key, code: e.code, composing: e.isComposing, consumed: e.defaultPrevented }));
}"""


@pytest.fixture
def page(pw_browser):
    ctx = pw_browser.new_context(viewport={"width": 1000, "height": 600})
    pg = ctx.new_page()
    src = _SRC.read_text(encoding="utf-8")

    def _serve(route):
        if route.request.url.endswith("/escape_layers.js"):
            route.fulfill(body=src, content_type="text/javascript")
        else:
            route.fulfill(body=_HTML, content_type="text/html")

    pg.route("**/*", _serve)
    pg.goto("http://escape-layers.test/")
    pg.evaluate(_SETUP)
    yield pg
    ctx.close()


_BAD = """(modal) => L.registerEscapeLayer({ name: 'bad', modal, close() {},
  isOpen: () => true, el: () => { throw new Error('el'); } })"""


def test_a_layer_whose_el_throws_never_costs_another_layer_its_escape(page):
    page.evaluate(_BAD, False)
    page.evaluate("() => { reg('menu'); $('menu').style.display = 'block'; }")
    page.keyboard.press("Escape")
    assert page.evaluate("() => $('menu').style.display") == "none"
    assert [k["consumed"] for k in page.evaluate("() => keys")] == [True]


def test_a_layer_whose_el_throws_never_breaks_the_other_entry_points(page):
    page.evaluate(_BAD, True)
    got = page.evaluate("""() => {
      let left = 0;
      L.registerEscapeLayer({ name: 'left-behind', el: () => $('menu'),
        isOpen: () => true, close: () => { left += 1; } });
      L.armScrollAway('bad');
      return { modal: L.modalLayerRendered(), done: L.dismissStrandedLayers(), left };
    }""")
    assert got == {"modal": False, "done": ["left-behind"], "left": 1}


def _tabs(page, key, n):
    out = []
    for _ in range(n):
        page.keyboard.press(key)
        out.append(page.evaluate("() => document.activeElement.id"))
    return out


def _open_modal(page):
    page.evaluate("""() => { reg('modal', { modal: true }); $('opener').focus();
      $('modal').style.display = 'block'; L.modalOpened($('modal'), $('a')); }""")
    assert page.evaluate("() => document.activeElement.id") == "a"


@pytest.mark.parametrize("key", ["Tab", "Shift+Tab"])
def test_tab_in_a_modal_steps_over_controls_that_take_no_focus(page, key):
    _open_modal(page)
    assert _tabs(page, key, 4) == ["c", "a", "c", "a"]


def test_tab_in_a_modal_with_nothing_focusable_stays_put_and_ends(page):
    _open_modal(page)
    page.evaluate("() => { $('a').remove(); $('c').remove(); $('inp').focus(); }")
    page.keyboard.press("Tab")
    assert page.evaluate("() => document.activeElement.tagName") == "BODY"


def _ime_key(page, code):
    page.evaluate("() => $('inp').focus()")
    cdp = page.context.new_cdp_session(page)
    cdp.send("Input.imeSetComposition",
             {"text": "ka", "selectionStart": 2, "selectionEnd": 2})
    cdp.send("Input.dispatchKeyEvent", {
        "type": "rawKeyDown", "key": "Process" if code == "Escape" else code,
        "code": code, "windowsVirtualKeyCode": 229})
    page.wait_for_function("() => keys.length > 0")
    got = page.evaluate("() => keys")
    assert len(got) == 1 and got[0]["composing"] is True, f"anchor: {got}"
    return got[0]


def test_an_escape_that_cancels_a_composition_is_left_to_the_ime(page):
    page.evaluate("() => { reg('menu'); $('menu').style.display = 'block'; }")
    assert _ime_key(page, "Escape")["consumed"] is False
    assert page.evaluate("() => $('menu').style.display") == "block"


def test_a_tab_inside_a_composition_is_left_to_the_ime(page):
    page.evaluate("() => { reg('modal', { modal: true }); $('modal').style.display = 'block'; }")
    assert _ime_key(page, "Tab")["consumed"] is False


@pytest.mark.parametrize("lost", [
    "$('opener').disabled = true", "$('opener').style.visibility = 'hidden'"])
def test_an_opener_that_takes_no_focus_never_leaves_it_in_the_closing_modal(page, lost):
    _open_modal(page)
    got = page.evaluate("() => { " + lost + "; L.modalClosing($('modal'), true);"
                        " return $('modal').contains(document.activeElement); }")
    assert got is False


def test_a_focusable_opener_still_gets_focus_back(page):
    _open_modal(page)
    page.evaluate("() => L.modalClosing($('modal'), true)")
    assert page.evaluate("() => document.activeElement.id") == "opener"


# A z 999 child of a wrapper carrying one declaration, over a z 50 sibling: the
# sibling paints on top exactly when the wrapper is a stacking context.
_PAINT = """(decls) => {
  const bad = [];
  let contexts = 0;
  for (const css of decls || Array.from(new Set(Array.from(getComputedStyle(document.body))
      .concat(['-webkit-transform', '-webkit-filter', '-webkit-mask', 'mask', 'offset',
               '-webkit-opacity', '-webkit-perspective', '-webkit-clip-path',
               '-webkit-mask-image', '-webkit-mask-box-image', 'all'])))
      .map((p) => 'will-change:' + p)) {
    const w = document.createElement('div');
    w.style.cssText = css;
    const kid = document.createElement('div');
    kid.style.cssText = 'position:absolute;left:0;top:300px;width:50px;height:50px;z-index:999';
    const sib = document.createElement('div');
    document.body.append(w, sib);
    w.append(kid);
    const r = kid.getBoundingClientRect();
    sib.style.cssText = 'position:fixed;width:50px;height:50px;z-index:50;left:'
      + r.left + 'px;top:' + r.top + 'px';
    const hit = document.elementFromPoint(r.left + 25, r.top + 25);
    const painted = hit === sib;
    if (painted) contexts += 1;
    const ranked = L.stackingZ(getComputedStyle(w), getComputedStyle(document.body)) !== null;
    if ((hit !== sib && hit !== kid) || painted !== ranked) bad.push([css, painted, ranked]);
    w.remove();
    sib.remove();
  }
  return { bad, contexts };
}"""


def test_will_change_ranks_as_it_paints_for_every_property(page):
    got = page.evaluate(_PAINT, None)
    assert got["contexts"] >= 15, f"anchor: {got}"
    assert got["bad"] == []


def test_preserve_3d_and_mask_box_image_rank_as_they_paint(page):
    got = page.evaluate(_PAINT, [
        "transform-style:preserve-3d", "transform-style:flat",
        "-webkit-mask-box-image:linear-gradient(red,red)",
        "-webkit-mask-box-image:none"])
    assert got == {"bad": [], "contexts": 2}


_SCROLLER = """(opt) => {
  const x = opt.axis === 'x';
  // s201 landing merge: the zoom sits on a wrapper div, not the body (S144-U-789 bans a body zoom).
  document.body.style.cssText = 'margin:0';
  document.body.innerHTML = '<div style="zoom:' + opt.zoom + '"><div id="sc" style="position:relative;width:300px;'
    + 'height:300px;overflow:auto;scrollbar-width:none;border:' + opt.border
    + 'px solid"><div style="width:900px;height:900px"></div><div id="q" style="'
    + 'position:absolute;width:60px;height:60px;' + (x ? 'left:' : 'top:') + opt.at
    + 'px;' + (x ? 'top:' : 'left:') + '100px"></div></div></div>';
  window.shut = false;
  L.registerEscapeLayer({ name: 'q', el: () => $('q'), isOpen: () => !shut,
    close() {}, scrollAway() { shut = true; } });
  window.go = async (v) => {
    const seen = new Promise((r) => $('sc').addEventListener('scroll', r, { once: true }));
    $('sc')[x ? 'scrollLeft' : 'scrollTop'] = v;
    await seen;
    return shut;
  };
}"""

_AXES = pytest.mark.parametrize("axis", ["x", "y"])
_ZOOMS = pytest.mark.parametrize("zoom", ["1", "1.5", "0.5"])


@_AXES
@_ZOOMS
def test_the_scroll_away_clip_reaches_the_far_edge_under_a_css_zoom(page, zoom, axis):
    """Scrolling back keeps the whole layer in view near the far edge: it stays
    open. Scrolling it out of view closes it."""
    page.evaluate(_SCROLLER, {"axis": axis, "zoom": zoom, "at": 210, "border": 10})
    got = page.evaluate("""async () => {
      await go(60);
      L.armScrollAway('q');
      const back = [await go(30), await go(1)];
      return { back, away: await go(500) };
    }""")
    assert got == {"back": [False, False], "away": True}


@_AXES
@_ZOOMS
def test_the_scroll_away_clip_starts_inside_the_border_under_a_css_zoom(page, zoom, axis):
    """A layer flush with the near edge loses area to the first few pixels."""
    page.evaluate(_SCROLLER, {"axis": axis, "zoom": zoom, "at": 0, "border": 60})
    got = page.evaluate("async () => { L.armScrollAway('q'); return go(12); }")
    assert got is True


@pytest.mark.parametrize("init", [
    {"key": "Escape", "isComposing": True},
    {"key": "Process", "code": "Escape", "keyCode": 229},
], ids=["composing", "keycode-229"])
def test_either_ime_mark_is_enough(page, init):
    """Engines differ: one sets isComposing with the real key, one only 229."""
    got = page.evaluate("""(init) => {
      reg('menu');
      $('menu').style.display = 'block';
      const e = new KeyboardEvent('keydown', { ...init, bubbles: true, cancelable: true });
      document.body.dispatchEvent(e);
      return [$('menu').style.display, e.defaultPrevented];
    }""", init)
    assert got == ["block", False]
