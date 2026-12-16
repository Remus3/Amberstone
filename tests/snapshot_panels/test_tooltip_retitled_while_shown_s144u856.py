"""
tests/snapshot_panels/test_tooltip_retitled_while_shown_s144u856.py
A title a panel CHANGES while its app tooltip is up shows the new words at
once: in the tip, to a screen reader, and never as a second browser tooltip
(session 144, lane uiux, S144-U-856).

THE DEFECT. MEASURED headless on the prior tree (1920x920): the app tooltip
(web/js/main.js initTooltips capture()) lifts a hovered control's title into
data-tt and onto aria-description while the pointer is inside (S144-U-851).
A panel that re-renders while the pointer stays there writes a NEW title
(the Post Game Review takeaway, web/js/panels/last_match.js _setTakeaway,
when the next pick has another "why"; the in-game TFT Comp Book stage and
trait lines on a pick switch). The tooltip never saw it:
  - the shown tip kept the OLD words;
  - aria-description (set by the tooltip) kept the OLD words, and it wins
    over the title as the control's description, so a screen reader heard
    the old "why";
  - the new title stayed on the control, so the browser's own tooltip came
    up beside the app tip with different words.
A keyboard-focus tip (S144-U-849) kept the old words the same way.

THE FIX. initTooltips watches the title of every control it lifted or is
showing (one MutationObserver, attributeFilter title). A new title on a
lifted control is lifted again: data-tt and the tooltip's own
aria-description take the new words. The shown tip re-reads its words. An
aria-description the panel wrote itself is never touched.

WHAT IS MEASURED (headless Chromium, 1920x920):
  - a probe button retitled while hovered: tip, data-tt and
    aria-description read the new words, no title on the control while the
    pointer is inside; after the pointer leaves, the title is the new words
    and no aria-description is left;
  - a probe with its own aria-description keeps it;
  - a probe retitled while its keyboard-focus tip is up shows the new words;
  - the real takeaway: a re-render whose pick has another "why", while the
    pointer is over the text, shows the new "why" in the tip and on
    aria-description, with no title doubling it.
"""
import json
from pathlib import Path

from tests.snapshot_panels.conftest import _WS_STUB

_ROOT = Path(__file__).resolve().parents[2]
_FIXTURE = _ROOT / "web" / "data" / "ui_mock" / "last_match_sr.json"


def _open(mock_server, pw_browser, url, route=None):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    if route:
        page.route("**/api/last-match*", route)
    page.goto(mock_server.url + url, wait_until="domcontentloaded",
              timeout=15_000)
    return ctx, page, errors


def _attrs(page, sel):
    return page.evaluate(
        "(s) => { const e = document.querySelector(s); return {"
        " title: e.getAttribute('title'),"
        " tt: e.getAttribute('data-tt'),"
        " ad: e.getAttribute('aria-description'),"
        " mark: e.hasAttribute('data-tt-ad') }; }", sel)


def _tip(page):
    return page.evaluate(
        "() => { const t = document.querySelector('.app-tooltip');"
        " return { shown: t.classList.contains('show'),"
        " text: t.textContent.replace(/\\s+/g, ' ').trim() }; }")


def _center(page, sel):
    b = page.locator(sel).bounding_box()
    return b["x"] + b["width"] / 2, b["y"] + b["height"] / 2


def _empty_point(page):
    pt = page.evaluate(
        "() => { for (let y = 900; y > 300; y -= 20) {"
        " for (let x = 960; x < 1900; x += 40) {"
        " const e = document.elementFromPoint(x, y);"
        " if (e && !e.closest('[title],[data-tt],[data-tt-html]'))"
        " return [x, y]; } } return null; }")
    assert pt, "no empty point to move the pointer to"
    return pt


def _hover(page, sel):
    page.mouse.move(*_center(page, sel))
    page.wait_for_function(
        "document.querySelector('.app-tooltip.show')", timeout=5_000)


_PROBES = """() => {
  const mk = (id, top, title, ad) => {
    const b = document.createElement('button');
    b.id = id; b.textContent = id;
    b.title = title;
    if (ad) b.setAttribute('aria-description', ad);
    b.style.cssText = 'position:fixed;left:40px;top:' + top + 'px;'
      + 'width:140px;height:50px;z-index:20000';
    document.body.appendChild(b);
  };
  mk('u856-plain', 300, 'Old words', null);
  mk('u856-own', 400, 'Old words', 'Panel description');
  mk('u856-focus', 500, 'Old focus words', null);
}"""


def _retitle(page, sel, words):
    page.evaluate("([s, w]) => { document.querySelector(s).title = w; }",
                  [sel, words])
    page.wait_for_timeout(150)


def test_a_retitled_hovered_control_shows_its_new_words(mock_server,
                                                       pw_browser):
    ctx, page, errors = _open(mock_server, pw_browser,
                              "/?ui_mock=1&mode=sr#lobby")
    try:
        page.wait_for_function(
            "document.querySelector('#voice-toggle')", timeout=15_000)
        page.evaluate(_PROBES)
        away = _empty_point(page)

        sel = "#u856-plain"
        _hover(page, sel)
        assert _tip(page)["text"] == "Old words"  # anchor: lifted
        a = _attrs(page, sel)
        assert a["title"] is None and a["ad"] == "Old words", a

        _retitle(page, sel, "New words")
        assert _tip(page) == {"shown": True, "text": "New words"}, _tip(page)
        a = _attrs(page, sel)
        assert a == {"title": None, "tt": "New words", "ad": "New words",
                     "mark": True}, a

        page.mouse.move(*away)
        page.wait_for_timeout(200)
        a = _attrs(page, sel)
        assert a == {"title": "New words", "tt": "New words", "ad": None,
                     "mark": False}, a

        # A panel's own aria-description is the panel's: never rewritten.
        own = "#u856-own"
        _hover(page, own)
        _retitle(page, own, "Other words")
        assert _tip(page)["text"] == "Other words", _tip(page)
        a = _attrs(page, own)
        assert a["ad"] == "Panel description" and not a["mark"], a
        assert a["title"] is None, a
        page.mouse.move(*away)
        page.wait_for_timeout(200)
        assert _attrs(page, own)["title"] == "Other words"

        # A keyboard-focus tip follows a new title too.
        foc = "#u856-focus"
        page.keyboard.press("Shift")
        page.evaluate("document.querySelector('#u856-own').focus()")
        page.keyboard.press("Tab")
        page.wait_for_function(
            "document.activeElement && "
            "document.activeElement.id === 'u856-focus'", timeout=5_000)
        page.wait_for_function(
            "document.querySelector('.app-tooltip.show')", timeout=5_000)
        assert _tip(page)["text"] == "Old focus words", _tip(page)
        _retitle(page, foc, "New focus words")
        assert _tip(page) == {"shown": True,
                              "text": "New focus words"}, _tip(page)
        assert _attrs(page, foc)["title"] == "New focus words"
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]


def _payloads():
    base = json.loads(_FIXTURE.read_text(encoding="utf-8"))
    base.pop("mock", None)
    base.pop("note", None)
    one = json.loads(json.dumps(base))
    two = json.loads(json.dumps(base))
    item = two["quick_review"]["my_chronic"][0]
    item["why"] = "8 of your last 20 games graded D or F."
    return one, two, item["text"], one["quick_review"]["my_chronic"][0]["why"], item["why"]


def _render(page, current, payload, text):
    current["p"] = payload
    page.evaluate(
        "() => import('/js/panels/last_match.js')"
        ".then((m) => m.fetchAndRenderLastMatch())")
    page.wait_for_function(
        "(t) => { const e = document.getElementById('lm-takeaway-text');"
        " return e && e.textContent === t &&"
        " !document.getElementById('lm-takeaway').hidden; }",
        arg=text, timeout=10_000)
    page.wait_for_timeout(150)


def test_the_takeaway_tip_follows_a_new_why_while_hovered(mock_server,
                                                          pw_browser):
    one, two, text, why1, why2 = _payloads()
    assert why1 and why2 and why1 != why2  # anchor: two different whys
    current = {"p": one}

    def _handler(route):
        return route.fulfill(status=200, content_type="application/json",
                             body=json.dumps(current["p"]))

    ctx, page, errors = _open(mock_server, pw_browser, "/#last-match",
                              route=_handler)
    sel = "#lm-takeaway-text"
    try:
        _render(page, current, one, text)
        away = _empty_point(page)
        _hover(page, sel)
        assert _tip(page)["text"] == " ".join(why1.split())  # anchor

        _render(page, current, two, text)
        assert _tip(page) == {"shown": True, "text": why2}, _tip(page)
        a = _attrs(page, sel)
        assert a == {"title": None, "tt": why2, "ad": why2,
                     "mark": True}, a

        page.mouse.move(*away)
        page.wait_for_timeout(200)
        a = _attrs(page, sel)
        assert a == {"title": why2, "tt": why2, "ad": None,
                     "mark": False}, a
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
