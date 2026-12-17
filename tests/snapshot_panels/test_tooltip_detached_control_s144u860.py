"""
tests/snapshot_panels/test_tooltip_detached_control_s144u860.py
A hover tip whose control a re-render removes from the page goes with it;
it never stays up, or follows the pointer, naming a control that is gone
(session 144, lane uiux, S144-U-860).

THE DEFECT. MEASURED headless on the prior tree (lane/uiux 3bddd64fea,
1920x920): the app tooltip (web/js/main.js initTooltips) hides a hover
tip on the control's mouseout. A panel re-render that REMOVES the hovered
control (innerHTML rebuild, remove()) fires no mouseout on the removed
node: Chrome only re-hit-tests the resting pointer and fires mouseover on
whatever is under it now. When that is untitled, the handler returned
early, so:
  - a control rebuilt as an untitled one kept the old tip ("Old words")
    up, and a pointer move inside the new control moved the stale tip
    along with it (place() hid a detached control only for a focus tip);
  - a control removed with nothing in its place kept the tip up over
    empty page.
The removed node also stayed in the lifted set with its title stripped
(the S144-U-851 known limit), so a panel that re-inserted that node got
it back with no title and with this code's aria-description.

THE FIX. On mouseover, a shown tip whose control has left the page is
hidden first (every lifted title the pointer has left is put back); the
normal path then shows the new control's own tip, if it has one.

WHAT IS MEASURED (headless Chromium, 1920x920):
  - probe rebuilt as an untitled button under the resting pointer: the
    tip goes with no pointer move, and a move inside the new button does
    not bring it back; the removed node has its title back and none of
    this code's aria-description;
  - probe removed with nothing in its place: the tip goes;
  - probe rebuilt as a titled button with new words: the tip shows the new
    words (the normal show path is kept);
  - the real SR BUILD pane (active_match.js _renderAmBuildBody) repainted
    on rc:recipes-ready under a pointer resting on a titled item icon: the
    app tip still shows that icon's words, read from the rebuilt icon.
"""
from tests.snapshot_panels.conftest import _WS_STUB

ICON_IMG = "#view-active-match .bm-live .bm-strip [data-radial-item] img[alt]"


def _open(mock_server, pw_browser, url):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.goto(mock_server.url + url, wait_until="domcontentloaded",
              timeout=15_000)
    return ctx, page, errors


def _tip(page):
    return page.evaluate(
        "() => { const t = document.querySelector('.app-tooltip');"
        " return { shown: t.classList.contains('show'),"
        " text: t.textContent.replace(/\\s+/g, ' ').trim() }; }")


def _center(page, sel):
    b = page.locator(sel).first.bounding_box()
    return b["x"] + b["width"] / 2, b["y"] + b["height"] / 2


_BTN = ('<button id="{id}"{title} style="width:140px;height:50px">'
        '{id}</button>')


def _host(page, inner):
    page.evaluate(
        "(h) => { let host = document.getElementById('u860-host');"
        " if (!host) { host = document.createElement('div');"
        " host.id = 'u860-host';"
        " host.style.cssText = 'position:fixed;left:40px;top:300px;"
        "z-index:20000'; document.body.appendChild(host); }"
        " host.innerHTML = h; }", inner)


def _btn(bid, title=None):
    t = f' title="{title}"' if title else ""
    return _BTN.format(id=bid, title=t)


def _hover_probe(page, bid, words):
    _host(page, _btn(bid, words))
    page.mouse.move(*_center(page, "#" + bid))
    page.wait_for_function(
        "document.querySelector('.app-tooltip.show')", timeout=5_000)
    assert _tip(page) == {"shown": True, "text": words}, _tip(page)
    page.evaluate("(i) => { window.__u860old = document.getElementById(i); }",
                  bid)


def _gone(page):
    page.wait_for_timeout(400)
    return _tip(page)


def _start(mock_server, pw_browser):
    ctx, page, errors = _open(mock_server, pw_browser,
                              "/?ui_mock=1&mode=sr#lobby")
    page.wait_for_function(
        "document.querySelector('#voice-toggle')", timeout=15_000)
    return ctx, page, errors


def test_a_control_rebuilt_untitled_under_the_pointer_takes_its_tip(
        mock_server, pw_browser):
    ctx, page, errors = _start(mock_server, pw_browser)
    try:
        _hover_probe(page, "u860-a", "Old words")
        _host(page, _btn("u860-b"))  # the panel re-renders, no title now
        assert _gone(page)["shown"] is False, _tip(page)
        x, y = _center(page, "#u860-b")
        page.mouse.move(x + 4, y + 3)  # a move inside the new control
        page.wait_for_timeout(200)
        assert _tip(page)["shown"] is False, _tip(page)
        old = page.evaluate(
            "() => { const o = window.__u860old; return {"
            " connected: o.isConnected, title: o.getAttribute('title'),"
            " ad: o.getAttribute('aria-description'),"
            " mark: o.hasAttribute('data-tt-ad') }; }")
        assert old == {"connected": False, "title": "Old words",
                       "ad": None, "mark": False}, old
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]


def test_a_control_removed_under_the_pointer_takes_its_tip(mock_server,
                                                           pw_browser):
    ctx, page, errors = _start(mock_server, pw_browser)
    try:
        _hover_probe(page, "u860-c", "Gone words")
        page.evaluate("() => document.getElementById('u860-host').remove()")
        assert _gone(page)["shown"] is False, _tip(page)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]


def test_a_control_rebuilt_titled_shows_the_new_words(mock_server,
                                                      pw_browser):
    ctx, page, errors = _start(mock_server, pw_browser)
    try:
        _hover_probe(page, "u860-d", "D words")
        _host(page, _btn("u860-e", "E words"))
        page.wait_for_timeout(400)
        assert _tip(page) == {"shown": True, "text": "E words"}, _tip(page)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]


def test_the_build_pane_repaint_keeps_the_icon_tip(mock_server, pw_browser):
    ctx, page, errors = _open(mock_server, pw_browser,
                              "/?ui_mock=1&mode=sr#active-match")
    try:
        page.wait_for_selector(ICON_IMG, timeout=10_000)
        page.wait_for_timeout(800)
        # The pane sits below the 920 px fold: bring the icon into view
        # before the pointer rests on it (a scroll hides any tip).
        page.locator(ICON_IMG).first.scroll_into_view_if_needed()
        page.wait_for_timeout(200)
        page.mouse.move(*_center(page, ICON_IMG))
        page.wait_for_function(
            "document.querySelector('.app-tooltip.show')", timeout=5_000)
        before = _tip(page)
        old = page.evaluate(
            "(s) => { window.__u860old = document.querySelector(s);"
            " return window.__u860old.getAttribute('data-tt'); }", ICON_IMG)
        assert old and before == {"shown": True, "text": old}, (old, before)

        page.evaluate(
            "() => document.dispatchEvent(new Event('rc:recipes-ready'))")
        page.wait_for_function(
            "() => !window.__u860old.isConnected", timeout=5_000)
        page.wait_for_timeout(400)
        now = page.evaluate(
            "(s) => { const i = document.querySelector(s);"
            " return { tt: i.getAttribute('data-tt'),"
            " title: i.getAttribute('title') }; }", ICON_IMG)
        # The rebuilt icon under the pointer is the one the tip names.
        assert now["tt"] == old and now["title"] is None, now
        assert _tip(page) == {"shown": True, "text": old}, _tip(page)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
