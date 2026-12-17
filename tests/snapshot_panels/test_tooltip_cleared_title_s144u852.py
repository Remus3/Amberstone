"""
tests/snapshot_panels/test_tooltip_cleared_title_s144u852.py
A title a panel clears never comes back as a stale app tooltip
(session 144, lane uiux, S144-U-852).

THE DEFECT. MEASURED headless on the prior tree (1920x920, the Post Game
Review takeaway, web/js/panels/last_match.js _setTakeaway): the app
tooltip (web/js/main.js initTooltips capture()) copies a hovered
control's title into data-tt. A writer that later CLEARS the title (the
takeaway when the new pick has no "why"; also main.js _ubNameItemIcon and
the advisory badge) removed only the title, so the copy stayed and the
next hover or keyboard focus showed the OLD words: the "why" of a
takeaway that is no longer on screen. And when the writer ran while the
pointer was still over the control (title lifted), the pointer leaving
put the old title back, so the stale words reached the screen reader and
the browser tooltip too.

THE FIX.
  - initTooltips remembers the data-tt it COPIED from a title. When the
    title is gone (and not lifted by the hover itself) and data-tt still
    holds that copy, the copy is dropped: no tip, no put-back title. A
    data-tt the panel wrote itself is never touched.
  - every writer that clears a title also clears data-tt, so a clear that
    lands while the pointer is over the control is not undone when it
    leaves (a guard below pins every removeAttribute("title") in web/js).

WHAT IS MEASURED (headless Chromium, 1920x920):
  - a probe button: hover in and out, a writer clears only the title, the
    next hover shows no tip, the next keyboard focus shows no tip, and
    data-tt is gone; a later title shows its new words;
  - a probe whose data-tt the panel wrote itself keeps showing it;
  - the real takeaway: a pick with a "why" shows it on hover; a re-render
    whose pick has no "why" shows no tip on the next hover, and a re-render
    while hovered leaves no title and no aria-description after the
    pointer leaves;
  - the source guard: every title clear in web/js also clears data-tt.
"""
import json
import re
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
        " text: t.textContent.replace(/\\n/g, ' ') }; }")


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


def _hover_and_leave(page, sel, away):
    page.mouse.move(*_center(page, sel))
    page.wait_for_function(
        "document.querySelector('.app-tooltip.show')", timeout=5_000)
    words = " ".join(_tip(page)["text"].split())
    page.mouse.move(*away)
    page.wait_for_timeout(200)
    return words


def _hover_shows_nothing(page, sel):
    page.mouse.move(*_center(page, sel))
    page.wait_for_timeout(250)
    return not _tip(page)["shown"]


_PROBES = """() => {
  const mk = (id, top, title, tt) => {
    const b = document.createElement('button');
    b.id = id; b.textContent = id;
    if (title) b.title = title;
    if (tt) b.setAttribute('data-tt', tt);
    b.style.cssText = 'position:fixed;left:40px;top:' + top + 'px;'
      + 'width:140px;height:50px;z-index:20000';
    document.body.appendChild(b);
  };
  mk('u852-copy', 300, 'Old words', null);
  mk('u852-own', 400, 'Panel words', 'Panel words');
}"""


def test_a_cleared_title_leaves_no_stale_tip(mock_server, pw_browser):
    ctx, page, errors = _open(mock_server, pw_browser,
                              "/?ui_mock=1&mode=sr#lobby")
    try:
        page.wait_for_function(
            "document.querySelector('#voice-toggle')", timeout=15_000)
        page.evaluate(_PROBES)
        away = _empty_point(page)
        sel = "#u852-copy"

        assert _hover_and_leave(page, sel, away) == "Old words"  # anchor
        a = _attrs(page, sel)
        assert a["title"] == "Old words" and a["tt"] == "Old words", a

        # A writer clears the title only (the pre-fix writer shape).
        page.evaluate(
            "document.getElementById('u852-copy').removeAttribute('title')")
        assert _hover_shows_nothing(page, sel), _tip(page)
        page.mouse.move(*away)
        page.wait_for_timeout(200)
        a = _attrs(page, sel)
        assert a == {"title": None, "tt": None, "ad": None,
                     "mark": False}, a

        # Keyboard focus shows nothing either.
        page.keyboard.press("Shift")
        page.locator(sel).focus()
        page.wait_for_timeout(150)
        assert page.evaluate(
            "document.activeElement.id") == "u852-copy"
        assert not _tip(page)["shown"], _tip(page)
        page.evaluate("document.activeElement.blur()")

        # A later title shows its own new words.
        page.evaluate(
            "document.getElementById('u852-copy').title = 'New words'")
        assert _hover_and_leave(page, sel, away) == "New words"
        assert _attrs(page, sel)["title"] == "New words"

        # A data-tt the panel wrote itself is the panel's: a cleared title
        # does not drop it.
        own = "#u852-own"
        assert _hover_and_leave(page, own, away) == "Panel words"
        page.evaluate(
            "document.getElementById('u852-own').removeAttribute('title')")
        assert _hover_and_leave(page, own, away) == "Panel words"
        assert _attrs(page, own)["tt"] == "Panel words"
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]


def _payloads():
    base = json.loads(_FIXTURE.read_text(encoding="utf-8"))
    base.pop("mock", None)
    base.pop("note", None)
    with_why = json.loads(json.dumps(base))
    no_why = json.loads(json.dumps(base))
    item = no_why["quick_review"]["my_chronic"][0]
    item.pop("why", None)
    why = with_why["quick_review"]["my_chronic"][0]["why"]
    return with_why, no_why, item["text"], why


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


def test_the_takeaway_why_never_outlives_its_pick(mock_server, pw_browser):
    with_why, no_why, text, why = _payloads()
    current = {"p": with_why}

    def _handler(route):
        return route.fulfill(status=200, content_type="application/json",
                             body=json.dumps(current["p"]))

    ctx, page, errors = _open(mock_server, pw_browser, "/#last-match",
                              route=_handler)
    sel = "#lm-takeaway-text"
    try:
        _render(page, current, with_why, text)
        away = _empty_point(page)
        assert _attrs(page, sel)["title"] == why  # anchor: the why is set
        assert _hover_and_leave(page, sel, away) == " ".join(why.split())

        # The next pick has no why: the next hover shows nothing.
        _render(page, current, no_why, text)
        assert _hover_shows_nothing(page, sel), _tip(page)
        page.mouse.move(*away)
        page.wait_for_timeout(200)
        a = _attrs(page, sel)
        assert a == {"title": None, "tt": None, "ad": None,
                     "mark": False}, a

        # A re-render while the pointer is over the text: leaving puts no
        # stale title back and leaves no aria-description.
        _render(page, current, with_why, text)
        page.mouse.move(*_center(page, sel))
        page.wait_for_function(
            "document.querySelector('.app-tooltip.show')", timeout=5_000)
        assert _attrs(page, sel)["title"] is None  # lifted while hovered
        _render(page, current, no_why, text)
        page.mouse.move(*away)
        page.wait_for_timeout(200)
        a = _attrs(page, sel)
        assert a == {"title": None, "tt": None, "ad": None,
                     "mark": False}, a
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]


_CLEAR = re.compile(r"""(\w+)\.removeAttribute\(\s*["']title["']\s*\)""")


def test_every_title_clear_in_web_js_also_clears_data_tt():
    found = []
    bad = []
    for path in sorted((_ROOT / "web" / "js").rglob("*.js")):
        if ".test." in path.name:
            continue
        lines = path.read_text(encoding="utf-8").splitlines()
        for i, line in enumerate(lines):
            m = _CLEAR.search(line)
            if not m:
                continue
            rel = f"{path.relative_to(_ROOT).as_posix()}:{i + 1}"
            # The tooltip's own lift (main.js capture) is the one site that
            # moves the title INTO data-tt on purpose.
            if path.name == "main.js" and "function capture(el)" in \
                    "\n".join(lines[max(0, i - 15):i]):
                continue
            found.append(rel)
            near = "\n".join(lines[i:i + 3])
            pair = f'{m.group(1)}.removeAttribute("data-tt")'
            if pair not in near:
                bad.append(rel)
    assert len(found) >= 4, found  # anchor: the four known writers
    assert not bad, bad
