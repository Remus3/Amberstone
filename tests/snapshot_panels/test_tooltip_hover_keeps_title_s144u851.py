"""
tests/snapshot_panels/test_tooltip_hover_keeps_title_s144u851.py
A mouse hover never takes a control's title words from a screen reader
(session 144, lane uiux, S144-U-851).

THE DEFECT. MEASURED headless on the prior tree (?ui_mock=1, 1920x920,
eight views: Home, Lobby, Settings, Post Game Review, History, Active
Match SR, Active Match TFT, Champ Select) through the Chromium
accessibility tree (CDP Accessibility.getPartialAXTree): the app tooltip
(web/js/main.js initTooltips) moved a hovered control's `title` to
data-tt and never put it back, so the browser's own tooltip would not
double the app tip. 57 visible focus stops carry a title; on all 57 the
title is the accessible DESCRIPTION ("Promote to leader", "Copy
username", "Voice off", "Save this rune page as the default for ...").
After one mouse pass over each, 57 of 57 had lost that description (0 of
57 lost their accessible name: every one is named by its text or an
aria-label). A screen-reader user on a shared desktop, or one whose
pointer tracking reads what is under the mouse, heard the control without
its explanation from then on.

THE FIX. The hover lifts the title only while the pointer is inside the
control and puts it back when the pointer leaves (mouseout to a node
outside it). While lifted, the words ride on aria-description (only when
the control has no description of its own), and that temporary attribute
is removed with the restore. A click while the pointer is still over the
control keeps the title lifted, so no native tooltip appears under it. A
re-entry inside the 80 ms hide window lifts the put-back title again. A
data-tt a panel updates after the restore wins over the put-back title.

WHAT IS MEASURED (headless Chromium, 1920x920, the design baseline):
  - SWEEP: on Lobby, Champ Select and Home every visible titled focus stop
    keeps its accessible name, description and title attribute after a
    hover in and out (counts anchored, so an empty view fails);
  - the footer Voice toggle (a real mouse): the tip shows the words, the
    title is lifted while hovered and the description stays; after the
    pointer leaves the title and description are back and no
    aria-description is left behind; a second hover shows the tip again;
  - a click with the pointer still over a control keeps the title lifted
    until the pointer leaves;
  - nested titles: the outer stays lifted while the pointer is inside it;
  - a data-tt updated after the restore is what the next hover shows;
  - no page error.
"""
import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_MARK = """() => {
  const sel = 'a[href],button,input,select,textarea,summary,[tabindex]';
  let i = 0;
  for (const el of document.querySelectorAll(sel)) {
    if (el.disabled || el.getAttribute('tabindex') === '-1') continue;
    const r = el.getBoundingClientRect();
    if (r.width <= 0 || r.height <= 0) continue;
    if (!el.getAttribute('title')) continue;
    el.setAttribute('data-u851', String(i));
    i++;
  }
  return i;
}"""

_HOVER_EACH = """() => {
  for (const el of document.querySelectorAll('[data-u851]')) {
    el.dispatchEvent(new MouseEvent('mouseover', {bubbles: true}));
    el.dispatchEvent(new MouseEvent('mouseout', {bubbles: true,
                                                 relatedTarget: document.body}));
  }
}"""

# (view id, mode, hash, minimum titled focus stops)
_VIEWS = (
    ("lobby", "sr", "#lobby", 20),
    ("champ_select", "sr", "#champ-select", 3),
    ("home", "sr", "#home", 3),
)


def _open(mock_server, pw_browser, mode, hash_):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.goto(mock_server.url + f"/?ui_mock=1&mode={mode}" + hash_,
              wait_until="domcontentloaded", timeout=15_000)
    return ctx, page, errors


def _ax(cdp, sel):
    root = cdp.send("DOM.getDocument", {"depth": -1})["root"]["nodeId"]
    nid = cdp.send("DOM.querySelector",
                   {"nodeId": root, "selector": sel})["nodeId"]
    assert nid, sel
    node = cdp.send("Accessibility.getPartialAXTree",
                    {"nodeId": nid, "fetchRelatives": False})["nodes"][0]
    return ((node.get("name") or {}).get("value", ""),
            (node.get("description") or {}).get("value", ""))


def _attrs(page, sel):
    return page.evaluate(
        "(s) => { const e = document.querySelector(s); return {"
        " title: e.getAttribute('title'),"
        " ad: e.getAttribute('aria-description'),"
        " mark: e.hasAttribute('data-tt-ad') }; }", sel)


def _tip(page):
    return page.evaluate(
        "() => { const t = document.querySelector('.app-tooltip');"
        " return { shown: t.classList.contains('show'),"
        " text: t.textContent.replace(/\\n/g, ' ') }; }")


def _empty_point(page):
    # A point whose element (and every ancestor) carries no tooltip words.
    pt = page.evaluate(
        "() => { for (let y = 900; y > 300; y -= 20) {"
        " for (let x = 960; x < 1900; x += 40) {"
        " const e = document.elementFromPoint(x, y);"
        " if (e && !e.closest('[title],[data-tt],[data-tt-html]'))"
        " return [x, y]; } } return null; }")
    assert pt, "no empty point to move the pointer to"
    return pt


@pytest.mark.parametrize("view", _VIEWS, ids=[v[0] for v in _VIEWS])
def test_a_hover_keeps_every_titled_focus_stops_words(
        mock_server, pw_browser, view):
    _vid, mode, hash_, floor = view
    ctx, page, errors = _open(mock_server, pw_browser, mode, hash_)
    try:
        page.wait_for_function(
            "(n) => { let c = 0; for (const e of document.querySelectorAll("
            "'button[title],[tabindex][title],a[href][title]')) {"
            " if (e.getBoundingClientRect().width > 0) c++; }"
            " return c >= n; }", arg=floor, timeout=15_000)
        page.wait_for_timeout(500)
        n = page.evaluate(_MARK)
        assert n >= floor, (n, floor)
        cdp = ctx.new_cdp_session(page)
        cdp.send("Accessibility.enable")
        before = {}
        for i in range(n):
            sel = f'[data-u851="{i}"]'
            before[i] = (_ax(cdp, sel), _attrs(page, sel)["title"])
        assert any(b[0][1] for b in before.values()), \
            "anchor: no titled stop carries an AX description"
        page.evaluate(_HOVER_EACH)
        page.wait_for_timeout(200)
        lost = []
        for i in range(n):
            sel = f'[data-u851="{i}"]'
            a = _attrs(page, sel)
            after = (_ax(cdp, sel), a["title"])
            if after != before[i] or a["ad"] is not None or a["mark"]:
                lost.append((i, before[i], after, a))
        assert not lost, f"{len(lost)} of {n} changed: {lost[:3]}"
        cdp.detach()
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]


def test_the_voice_toggle_keeps_its_words_through_a_real_hover(
        mock_server, pw_browser):
    sel = "#voice-toggle"
    ctx, page, errors = _open(mock_server, pw_browser, "sr", "#lobby")
    try:
        page.wait_for_function(
            "(s) => { const e = document.querySelector(s);"
            " return e && e.getBoundingClientRect().width > 0"
            " && e.getAttribute('title'); }", arg=sel, timeout=15_000)
        cdp = ctx.new_cdp_session(page)
        cdp.send("Accessibility.enable")
        words = _attrs(page, sel)["title"]
        name0, desc0 = _ax(cdp, sel)
        assert desc0 == words, (desc0, words)  # anchor: title = description
        box = page.locator(sel).bounding_box()
        cx, cy = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
        away = _empty_point(page)

        page.mouse.move(cx, cy)
        page.wait_for_function(
            "document.querySelector('.app-tooltip.show')", timeout=5_000)
        assert " ".join(_tip(page)["text"].split()) == words
        # While hovered: the native title is lifted (no doubled tooltip)
        # and the words stay the description.
        a = _attrs(page, sel)
        assert a["title"] is None and a["ad"] == words, a
        assert _ax(cdp, sel) == (name0, words)

        page.mouse.move(*away)
        page.wait_for_timeout(250)
        assert not _tip(page)["shown"]
        a = _attrs(page, sel)
        assert a["title"] == words and a["ad"] is None and not a["mark"], a
        assert _ax(cdp, sel) == (name0, desc0)

        # A second hover still shows the words and lifts the title again.
        page.mouse.move(cx, cy)
        page.wait_for_function(
            "document.querySelector('.app-tooltip.show')", timeout=5_000)
        assert " ".join(_tip(page)["text"].split()) == words
        assert _attrs(page, sel)["title"] is None
        page.mouse.move(*away)
        page.wait_for_timeout(250)
        assert _attrs(page, sel)["title"] == words
        cdp.detach()
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]


_PROBES = """() => {
  const wrap = document.createElement('div');
  wrap.id = 'u851-outer';
  wrap.title = 'Outer words';
  wrap.style.cssText = 'position:fixed;left:40px;top:300px;width:400px;'
    + 'height:200px;padding:60px;z-index:20000;background:#222';
  const b = document.createElement('button');
  b.id = 'u851-inner'; b.title = 'Inner words'; b.textContent = 'inner';
  b.style.cssText = 'width:120px;height:50px';
  wrap.appendChild(b);
  const c = document.createElement('button');
  c.id = 'u851-click'; c.title = 'Click words'; c.textContent = 'click';
  c.style.cssText = 'position:fixed;left:40px;top:560px;width:120px;'
    + 'height:50px;z-index:20000';
  document.body.appendChild(wrap);
  document.body.appendChild(c);
}"""


def _center(page, sel):
    b = page.locator(sel).bounding_box()
    return b["x"] + b["width"] / 2, b["y"] + b["height"] / 2


def test_click_nesting_and_a_later_data_tt_update(mock_server, pw_browser):
    ctx, page, errors = _open(mock_server, pw_browser, "sr", "#lobby")
    try:
        page.wait_for_function(
            "document.querySelector('#voice-toggle')", timeout=15_000)
        page.evaluate(_PROBES)
        away = _empty_point(page)

        # A click with the pointer still over the control hides the tip
        # but keeps the title lifted, so no native tooltip appears.
        page.mouse.move(*_center(page, "#u851-click"))
        page.wait_for_function(
            "document.querySelector('.app-tooltip.show')", timeout=5_000)
        page.mouse.down()
        page.mouse.up()
        page.wait_for_timeout(150)
        assert not _tip(page)["shown"]
        assert _attrs(page, "#u851-click")["title"] is None
        page.mouse.move(*away)
        page.wait_for_timeout(150)
        assert _attrs(page, "#u851-click")["title"] == "Click words"

        # A re-entry inside the 80 ms hide window (the shown control is
        # still the active one) lifts the put-back title again.
        page.mouse.move(*_center(page, "#u851-click"))
        page.wait_for_function(
            "document.querySelector('.app-tooltip.show')", timeout=5_000)
        page.evaluate(
            "() => { const c = document.getElementById('u851-click');"
            " c.dispatchEvent(new MouseEvent('mouseout', {bubbles: true,"
            " relatedTarget: document.body}));"
            " c.dispatchEvent(new MouseEvent('mouseover', {bubbles: true})); }")
        assert _attrs(page, "#u851-click")["title"] is None
        page.mouse.move(*away)
        page.wait_for_timeout(150)
        assert _attrs(page, "#u851-click")["title"] == "Click words"

        # Nested: the outer stays lifted while the pointer is inside it.
        ox = page.locator("#u851-outer").bounding_box()
        page.mouse.move(ox["x"] + ox["width"] - 10, ox["y"] + 10)
        page.wait_for_function(
            "document.querySelector('.app-tooltip.show')", timeout=5_000)
        assert _tip(page)["text"] == "Outer words"
        page.mouse.move(*_center(page, "#u851-inner"))
        page.wait_for_function(
            "document.querySelector('.app-tooltip').textContent"
            " === 'Inner words'", timeout=5_000)
        assert _attrs(page, "#u851-outer")["title"] is None
        assert _attrs(page, "#u851-inner")["title"] is None
        page.mouse.move(ox["x"] + ox["width"] - 10, ox["y"] + 10)
        page.wait_for_timeout(150)
        assert _attrs(page, "#u851-inner")["title"] == "Inner words"
        assert _attrs(page, "#u851-outer")["title"] is None
        page.mouse.move(*away)
        page.wait_for_timeout(150)
        assert _attrs(page, "#u851-outer")["title"] == "Outer words"

        # A panel that updates data-tt after the restore: the next hover
        # shows the new words, never the put-back title.
        page.evaluate(
            "document.getElementById('u851-click').dataset.tt = 'New words'")
        page.mouse.move(*_center(page, "#u851-click"))
        page.wait_for_function(
            "document.querySelector('.app-tooltip.show')", timeout=5_000)
        assert _tip(page)["text"] == "New words"
        page.mouse.move(*away)
        page.wait_for_timeout(150)
        assert _attrs(page, "#u851-click")["title"] == "New words"
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
