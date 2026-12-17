"""
tests/snapshot_panels/test_tooltip_empty_title_s144u858.py
A title a panel empties (title = "") is a cleared title to the app
tooltip: the shown tip goes, and the old words never come back on a later
hover or keyboard focus (session 144, lane uiux, S144-U-858).

THE DEFECT. MEASURED headless on the prior tree (1920x920): the app
tooltip (web/js/main.js initTooltips) handles a title a panel REMOVES
(S144-U-852) and a title a panel CHANGES (S144-U-856), but not a title a
panel sets to the empty string:
  - the retitle observer skipped an empty title, so a tip shown for the
    control (by hover or by keyboard focus) kept the OLD words, and the
    tooltip's own aria-description kept them while the pointer stayed;
  - dropStaleCopy treated title="" as a live title, so the data-tt copy
    of the old words was never dropped: the next hover of a still-visible
    control showed the cleared words again.
The one writer of an empty title in web/js is the TFT board cue
(web/js/panels/active_match.js _amTftUpdateMore: the title is "" when no
unit is below, and the cue hides). There the shown tip did not go stale
(Chrome re-hit-tests the resting pointer after the cue hides), but the
cue kept the old "N more units below" copy in data-tt. Any title written
from a value that can be empty (el.title = text) takes the probe path.

THE FIX. initTooltips treats an empty title as no title: the observer
drops the lift (and its own aria-description), drops the stale copy, and
hides a shown tip that has no words left (it re-reads a data-tt the panel
wrote itself); dropStaleCopy keys on a non-empty title.

WHAT IS MEASURED (headless Chromium, 1920x920 unless named):
  - a probe button emptied while hovered: no tip, no aria-description, no
    data-tt; a later hover and a later keyboard focus show no tip; a new
    title later shows its new words;
  - a probe emptied while its keyboard-focus tip is up: the tip goes;
  - a probe whose data-tt the panel wrote itself keeps showing that;
  - the real TFT board cue (items board at 1024x920, units below): the
    pointer rests on "+N BELOW", the box grows so nothing is below, the
    cue hides, the tip never reads the cue's words and the cue keeps no
    copy of them.
"""
import copy
import json
from pathlib import Path

from tests.snapshot_panels.conftest import _WS_STUB

_ROUND = (Path(__file__).resolve().parents[2] / "web" / "data" / "ui_mock"
          / "active_match_tft_round.json")
_ITEMS = ["Infinity Edge", "Last Whisper", "Guinsoo's Rageblade"]


def _open(mock_server, pw_browser, url, w=1920, h=920, payload=None):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": w, "height": h})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    if payload is not None:
        body = json.dumps(payload)
        page.route(
            "**/active_match_tft_round.json*",
            lambda route: route.fulfill(
                status=200, content_type="application/json", body=body))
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
  const mk = (id, top, title, tt) => {
    const b = document.createElement('button');
    b.id = id; b.textContent = id;
    b.title = title;
    if (tt) b.setAttribute('data-tt', tt);
    b.style.cssText = 'position:fixed;left:40px;top:' + top + 'px;'
      + 'width:140px;height:50px;z-index:20000';
    document.body.appendChild(b);
  };
  mk('u858-plain', 300, 'Old words', null);
  mk('u858-focus-a', 400, 'Before words', null);
  mk('u858-focus', 500, 'Old focus words', null);
}"""


def _set_title(page, sel, words):
    page.evaluate("([s, w]) => { document.querySelector(s).title = w; }",
                  [sel, words])
    page.wait_for_timeout(150)


def test_an_emptied_title_takes_its_tip_and_its_copy_with_it(mock_server,
                                                            pw_browser):
    ctx, page, errors = _open(mock_server, pw_browser,
                              "/?ui_mock=1&mode=sr#lobby")
    try:
        page.wait_for_function(
            "document.querySelector('#voice-toggle')", timeout=15_000)
        page.evaluate(_PROBES)
        away = _empty_point(page)

        sel = "#u858-plain"
        _hover(page, sel)
        assert _tip(page)["text"] == "Old words"  # anchor: lifted
        a = _attrs(page, sel)
        assert a["title"] is None and a["ad"] == "Old words", a

        # The panel empties the title while the pointer is inside.
        _set_title(page, sel, "")
        assert _tip(page)["shown"] is False, _tip(page)
        a = _attrs(page, sel)
        assert a["tt"] is None and a["ad"] is None and not a["mark"], a
        assert a["title"] in (None, ""), a

        # Pointer out and back in: no tip, and the old words are not put
        # back as a title for the browser or a screen reader.
        page.mouse.move(*away)
        page.wait_for_timeout(200)
        a = _attrs(page, sel)
        assert a["title"] in (None, "") and a["tt"] is None, a
        page.mouse.move(*_center(page, sel))
        page.wait_for_timeout(300)
        assert _tip(page)["shown"] is False, _tip(page)
        page.mouse.move(*away)
        page.wait_for_timeout(200)

        # Keyboard focus: no tip either.
        page.keyboard.press("Shift")
        page.evaluate("document.querySelector('#u858-focus-a').focus()")
        page.keyboard.press("Shift+Tab")
        page.wait_for_function(
            "document.activeElement && "
            "document.activeElement.id === 'u858-plain'", timeout=5_000)
        page.wait_for_timeout(200)
        assert _tip(page)["shown"] is False, _tip(page)

        # A new title later shows its new words.
        page.evaluate("document.activeElement.blur()")
        _set_title(page, sel, "New words")
        _hover(page, sel)
        assert _tip(page) == {"shown": True, "text": "New words"}, _tip(page)
        page.mouse.move(*away)
        page.wait_for_timeout(200)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]


def test_an_emptied_title_hides_a_keyboard_focus_tip(mock_server,
                                                     pw_browser):
    ctx, page, errors = _open(mock_server, pw_browser,
                              "/?ui_mock=1&mode=sr#lobby")
    try:
        page.wait_for_function(
            "document.querySelector('#voice-toggle')", timeout=15_000)
        page.evaluate(_PROBES)
        page.keyboard.press("Shift")
        page.evaluate("document.querySelector('#u858-focus-a').focus()")
        page.keyboard.press("Tab")
        page.wait_for_function(
            "document.activeElement && "
            "document.activeElement.id === 'u858-focus'", timeout=5_000)
        page.wait_for_function(
            "document.querySelector('.app-tooltip.show')", timeout=5_000)
        assert _tip(page)["text"] == "Old focus words", _tip(page)
        _set_title(page, "#u858-focus", "")
        assert _tip(page)["shown"] is False, _tip(page)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]


def test_a_panel_data_tt_survives_an_emptied_title(mock_server, pw_browser):
    # A data-tt the panel wrote itself (never copied from a title) is the
    # panel's words: an emptied title does not drop it, and the shown tip
    # re-reads it.
    ctx, page, errors = _open(mock_server, pw_browser,
                              "/?ui_mock=1&mode=sr#lobby")
    try:
        page.wait_for_function(
            "document.querySelector('#voice-toggle')", timeout=15_000)
        page.evaluate(
            "() => { const b = document.createElement('button');"
            " b.id = 'u858-own'; b.textContent = 'own';"
            " b.setAttribute('data-tt', 'Panel words');"
            " b.style.cssText = 'position:fixed;left:40px;top:300px;"
            "width:140px;height:50px;z-index:20000';"
            " document.body.appendChild(b); }")
        sel = "#u858-own"
        _hover(page, sel)
        assert _tip(page)["text"] == "Panel words"  # anchor
        _set_title(page, sel, "")
        assert _tip(page) == {"shown": True, "text": "Panel words"}, _tip(page)
        assert _attrs(page, sel)["tt"] == "Panel words"
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]


def _items_board() -> dict:
    payload = copy.deepcopy(json.loads(_ROUND.read_text(encoding="utf-8")))
    for u in payload["coach"]["tft_board"]:
        u["items"] = list(_ITEMS)
    assert len(payload["coach"]["tft_board"]) == 7, payload["coach"]["tft_board"]
    return payload


def test_the_board_cue_tip_goes_when_nothing_is_below(mock_server,
                                                      pw_browser):
    ctx, page, errors = _open(mock_server, pw_browser,
                              "/?ui_mock=1&mode=tft_round#active-match",
                              w=1024, h=920, payload=_items_board())
    cue = "#am-build-body .am-tft-more"
    try:
        page.wait_for_function(
            "(s) => { const c = document.querySelector(s);"
            " return c && !c.hidden && /BELOW/.test(c.textContent); }",
            arg=cue, timeout=10_000)
        n = page.evaluate(
            "(s) => parseInt(document.querySelector(s).textContent"
            ".replace('+', ''), 10)", cue)
        assert n >= 1, n
        _hover(page, cue)
        want = f"{n} more unit{'' if n == 1 else 's'} below - scroll the board"
        assert _tip(page) == {"shown": True, "text": want}, _tip(page)

        # The box grows (a pane reflow, no scroll and no window resize):
        # nothing is below, so the cue empties its title and hides.
        page.evaluate(
            "() => { const w = document.querySelector("
            "'#am-build-body .am-tft-board-wrap');"
            " w.style.height = '3000px'; w.style.maxHeight = 'none'; }")
        page.wait_for_function(
            "(s) => document.querySelector(s).hidden", arg=cue,
            timeout=5_000)
        page.wait_for_timeout(150)
        # Chrome re-hit-tests the resting pointer after the layout change,
        # so the tip may now be the eyebrow's own; never the cue's words.
        assert _tip(page)["text"] != want, _tip(page)
        a = _attrs(page, cue)
        assert a["tt"] is None and a["ad"] is None and not a["mark"], a
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
