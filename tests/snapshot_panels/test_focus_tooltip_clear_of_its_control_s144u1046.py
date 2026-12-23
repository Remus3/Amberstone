"""
tests/snapshot_panels/test_focus_tooltip_clear_of_its_control_s144u1046.py
The tooltip a keyboard focus opens never covers the control it describes
(s144 lane uiux, S144-U-1046).

In a small window (480x230 is 400% zoom of the baseline) there was often no
room above or below the control, and the tooltip was painted over it: all of a
Settings checkbox, part of a Home match card. Some ran past the window too.

Contract, for every control Tab reaches:
  - a tooltip on screen is whole, inside the window, at 16 px or more, and
    clear of the control and of the words of the label it sits in;
  - with no room at full size it is drawn smaller, and only with no room at
    that size either is it left out;
  - on screen or not, a screen reader is given its words, while the control
    has focus and no longer.
At 1920x920 every tooltip keeps its full size.
"""
import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_SETTLED = """async () => {
  const raf = () => new Promise((r) => requestAnimationFrame(r));
  await document.fonts.ready;
  let last = '', same = 0;
  for (let i = 0; i < 600 && same < 20; i++) {
    await raf();
    const now = document.querySelectorAll('body *').length + '/' + document.body.innerText.length;
    same = now === last ? same + 1 : 0;
    last = now;
  }
  return same >= 20;
}"""

_READ = """async () => {
  const e = document.activeElement;
  if (!e || e === document.body) return null;
  if (e.dataset.seenByGuard) return {again: true};
  e.dataset.seenByGuard = '1';
  const raf = () => new Promise((r) => requestAnimationFrame(r));
  await raf(); await raf(); await raf();
  const t = document.querySelector('.app-tooltip');
  const cs = getComputedStyle(t), b = t.getBoundingClientRect();
  const over = (n) => {
    const r = n.getBoundingClientRect();
    const w = Math.min(r.right, b.right) - Math.max(r.left, b.left);
    const h = Math.min(r.bottom, b.bottom) - Math.max(r.top, b.top);
    return w > 0.5 && h > 0.5;
  };
  const words = t.textContent.split(/\\s+/).filter(Boolean).join(' ');
  return {
    id: e.id, who: e.tagName.toLowerCase() + '#' + e.id + '.' + e.className,
    open: t.classList.contains('show'),
    seen: t.classList.contains('show') && cs.visibility === 'visible',
    covers: over(e) || [...(e.closest('label') || e).querySelectorAll('span')].some(over),
    inside: b.left >= 0 && b.top >= 0 && b.right <= innerWidth && b.bottom <= innerHeight,
    whole: t.scrollHeight <= t.clientHeight + 1 && t.scrollWidth <= t.clientWidth + 1,
    font: parseFloat(cs.fontSize), words,
    box: [b.left, b.top, b.right, b.bottom].map(Math.round),
  };
}"""

# (view, size) -> controls whose tooltip must be on screen there, so leaving
# every tooltip out cannot pass.
_WALKS = {
    ("home", 480, 230): 4, ("home", 320, 256): 3,
    ("lobby", 480, 230): 49, ("lobby", 320, 256): 49,
    ("last-match", 480, 230): 4, ("last-match", 320, 256): 4,
    ("settings", 768, 368): 10, ("settings", 480, 230): 4,
    ("settings", 320, 256): 4,
    ("settings", 1920, 920): 10, ("home", 1920, 920): 4,
}


def _open(pw_browser, mock_server, view, w, h):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": w, "height": h},
                                 reduced_motion="reduce")
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    page.goto(f"{mock_server.url}/?ui_mock=1&mode=sr#{view}",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function("(v) => document.body.dataset.view === v",
                           arg=view, timeout=10_000)
    assert page.evaluate(_SETTLED), f"{view} never settled"
    return ctx, page


def _said(ctx, page):
    """What the browser hands a screen reader for the focused control."""
    cdp = ctx.new_cdp_session(page)
    obj = cdp.send("Runtime.evaluate", {"expression": "document.activeElement"})
    node = cdp.send("Accessibility.getPartialAXTree", {
        "objectId": obj["result"]["objectId"], "fetchRelatives": False})["nodes"][0]
    cdp.detach()
    said = [str(node.get(k, {}).get("value", "")) for k in ("name", "description")]
    return " ".join(" ".join(said).split())


def _focus(page, sel):
    page.keyboard.press("Shift")  # makes the next focus a keyboard one
    page.locator(sel).focus()
    page.evaluate("() => new Promise((r) => requestAnimationFrame(() =>"
                  " requestAnimationFrame(() => requestAnimationFrame(r))))")


@pytest.mark.parametrize("walk", _WALKS, ids=lambda w: f"{w[0]}-{w[1]}x{w[2]}")
def test_tooltip_is_clear_of_its_control_and_its_words_are_said(
        mock_server, pw_browser, walk):
    view, w, h = walk
    ctx, page = _open(pw_browser, mock_server, view, w, h)
    bad, unsaid, seen, small = [], [], 0, 0
    try:
        for _ in range(90):
            page.keyboard.press("Tab")
            r = page.evaluate(_READ)
            if r is None:
                continue
            if r.get("again"):
                break
            if not r["open"]:
                continue
            if r["words"] not in _said(ctx, page):
                unsaid.append(r["who"])
            if not r["seen"]:
                continue
            seen += 1
            small += r["font"] < 18
            if r["covers"] or not r["inside"] or not r["whole"] or r["font"] < 16:
                bad.append(r)
    finally:
        ctx.close()
    assert not bad, bad
    assert not unsaid, unsaid
    assert seen >= _WALKS[walk], (seen, small)
    if w == 1920:
        assert small == 0, small


def test_a_left_out_tooltip_comes_back_when_its_control_gets_room(
        mock_server, pw_browser):
    ctx, page = _open(pw_browser, mock_server, "settings", 480, 230)
    try:
        _focus(page, "#set-theme")
        # RM-2292: the focus itself now finds this tip room, so scroll its
        # row to mid window, where neither side has any.
        page.evaluate("() => { const b = document.querySelector('#set-theme').closest('label')"
                      ".getBoundingClientRect(); window.scrollBy(0, Math.round("
                      "b.top - (innerHeight - b.height) / 2)); }")
        page.wait_for_function("() => getComputedStyle(document.querySelector("
                               "'.app-tooltip')).visibility === 'hidden'", timeout=5_000)
        r = page.evaluate(_READ)
        assert r["open"] and not r["seen"], r
        # Scroll the page so the control sits at the window's top edge.
        page.evaluate("() => window.scrollBy(0, document.querySelector("
                      "'#set-theme').closest('label').getBoundingClientRect().top - 2)")
        page.wait_for_function("() => getComputedStyle(document.querySelector("
                               "'.app-tooltip')).visibility === 'visible'", timeout=5_000)
        page.evaluate("() => delete document.activeElement.dataset.seenByGuard")
        r = page.evaluate(_READ)
        assert r["seen"] and not r["covers"] and r["inside"] and r["whole"], r
        # The next control's tooltip is back at full size.
        page.evaluate("() => window.scrollTo(0, 0)")
        page.set_viewport_size({"width": 1920, "height": 920})
        # s201 landing merge: the window "resize" event (which hides any
        # tip, main.js) is dispatched at the next frame on Chromium 160, so
        # it landed after the focus below and hid the new tip. Let it fire
        # first; the tip the focus then shows is the one measured.
        page.evaluate("() => new Promise((r) => requestAnimationFrame(() =>"
                      " requestAnimationFrame(r)))")
        _focus(page, "#set-push-runes")
        r = page.evaluate(_READ)
        assert r["seen"] and r["font"] == 18, r
    finally:
        ctx.close()


def test_rich_words_are_said_after_a_tooltip_that_was_left_out(
        mock_server, pw_browser):
    ctx, page = _open(pw_browser, mock_server, "settings", 480, 230)
    try:
        _focus(page, "#set-dev-mode")
        r = page.evaluate(_READ)
        assert r["open"] and not r["seen"], r
        page.evaluate("() => document.querySelector('#set-theme').setAttribute('data-tt-html',"
                      " '<div class=\"lol-tt-title\">Rich title</div><div>and body</div>')")
        _focus(page, "#set-theme")
        assert "Rich title and body" in _said(ctx, page)
    finally:
        ctx.close()


def test_the_words_are_on_the_control_only_while_it_has_focus(
        mock_server, pw_browser):
    ctx, page = _open(pw_browser, mock_server, "settings", 1920, 920)
    read = "(s) => document.querySelector(s).getAttribute('aria-description')"
    try:
        _focus(page, "#set-theme")
        assert page.evaluate(read, "#set-theme").startswith("Dashboard color palette.")
        # Escape closes the tooltip; the control is still focused.
        page.keyboard.press("Escape")
        assert page.evaluate(read, "#set-theme")
        # New words reach it, and cleared words leave it.
        page.evaluate("() => { document.querySelector('#set-theme').dataset.tt = 'New words'; }")
        page.wait_for_function("() => document.querySelector('#set-theme')"
                               ".getAttribute('aria-description') === 'New words'", timeout=5_000)
        page.evaluate("() => { document.querySelector('#set-theme').dataset.tt = ''; }")
        page.wait_for_function("() => !document.querySelector('#set-theme')"
                               ".hasAttribute('aria-description')", timeout=5_000)
        _focus(page, "#set-push-runes")
        assert page.evaluate(read, "#set-push-runes")
        page.evaluate("() => document.activeElement.blur()")
        assert page.evaluate(read, "#set-push-runes") is None
        # A description the page wrote itself is never touched.
        page.evaluate("() => document.querySelector('#set-push-build')"
                      ".setAttribute('aria-description', 'its own')")
        _focus(page, "#set-push-build")
        assert page.evaluate(read, "#set-push-build") == "its own"
        page.evaluate("() => document.activeElement.blur()")
        assert page.evaluate(read, "#set-push-build") == "its own"
    finally:
        ctx.close()
