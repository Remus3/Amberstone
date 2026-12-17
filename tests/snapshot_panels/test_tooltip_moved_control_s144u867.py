"""
tests/snapshot_panels/test_tooltip_moved_control_s144u867.py
A hover or focus tip whose control a panel MOVES (re-parents or reorders,
the node stays on the page) out from under the pointer goes with it, and
the moved control gets its own title back (session 144, lane uiux,
S144-U-867).

WHY THIS IS A PIN AND NOT A FIX. S144-U-860 filed a known limit: "a
control MOVED (re-parented, still connected) out from under a resting
pointer keeps its tip until the next mouseout". MEASURED headless at
lane/uiux 8ded45058d (1920x920): there is no wait. A move is a removal
and an insertion in one task, so when Chrome re-hit-tests the resting
pointer the node is on the page again, and Chrome fires mouseout on it
(relatedTarget = the node now under the pointer) and mouseover on that
node. The app tooltip (web/js/main.js initTooltips) mouseout handler then
puts the lifted title back and hides the tip after its 80 ms grace. A
focused control that is moved loses focus (focusout, activeElement =
body), so a focus-shown tip goes too. No defect; this file pins it, so a
change to the mouseout / focusout paths cannot bring the limit back.

WHAT IS MEASURED (headless Chromium, 1920x920, probe buttons on the
?ui_mock=1 lobby page):
  - a hovered control moved to a far container, empty page left under
    the pointer: the tip goes with no pointer move, a move over the old
    spot does not bring it back, and the moved control has its title back
    with none of this code's aria-description;
  - a hovered control reordered to the end of its list, an untitled
    control now under the pointer: the tip goes, the title is back;
  - the same with a titled control now under the pointer: the tip shows
    that control's words, and the moved control has its title back;
  - a hovered control moved to the same spot (still under the pointer):
    no boundary event, the tip stays with its words and the title stays
    lifted (no browser tooltip beside the app tip);
  - a keyboard-focused control moved away: the focus tip goes.
"""
from tests.snapshot_panels.test_tooltip_detached_control_s144u860 import (
    _btn,
    _center,
    _host,
    _start,
    _tip,
)

_FAR = ('<div id="u867-far" style="position:fixed;left:900px;top:600px">'
        '</div>')


def _ctl(page, bid):
    return page.evaluate(
        "(i) => { const o = document.getElementById(i); return {"
        " connected: o.isConnected, title: o.getAttribute('title'),"
        " ad: o.getAttribute('aria-description'),"
        " mark: o.hasAttribute('data-tt-ad') }; }", bid)


def _hover(page, bid, words):
    page.mouse.move(*_center(page, "#" + bid))
    page.wait_for_function(
        "document.querySelector('.app-tooltip.show')", timeout=5_000)
    assert _tip(page) == {"shown": True, "text": words}, _tip(page)
    # Lifted while the pointer is inside: no browser tooltip beside it.
    assert _ctl(page, bid)["title"] is None, _ctl(page, bid)


def _settle(page):
    page.wait_for_timeout(400)  # past the 80 ms mouseout grace


def _restored(words):
    return {"connected": True, "title": words, "ad": None, "mark": False}


def test_a_control_moved_away_takes_its_tip(mock_server, pw_browser):
    ctx, page, errors = _start(mock_server, pw_browser)
    try:
        _host(page, '<div id="u867-slot" style="width:300px;height:80px">'
              + _btn("u867-a", "Moved words") + "</div>" + _FAR)
        _hover(page, "u867-a", "Moved words")
        page.evaluate(
            "() => document.getElementById('u867-far')"
            ".appendChild(document.getElementById('u867-a'))")
        _settle(page)
        assert _tip(page)["shown"] is False, _tip(page)
        assert _ctl(page, "u867-a") == _restored("Moved words")
        x, y = _center(page, "#u867-slot")
        page.mouse.move(x + 4, y + 3)  # a move over the emptied spot
        page.wait_for_timeout(200)
        assert _tip(page)["shown"] is False, _tip(page)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]


def test_a_reorder_that_puts_an_untitled_control_under_the_pointer(
        mock_server, pw_browser):
    ctx, page, errors = _start(mock_server, pw_browser)
    try:
        _host(page, '<div id="u867-list">' + _btn("u867-b", "B words")
              + _btn("u867-c") + "</div>")
        _hover(page, "u867-b", "B words")
        page.evaluate(
            "() => document.getElementById('u867-list')"
            ".appendChild(document.getElementById('u867-b'))")
        _settle(page)
        assert _tip(page)["shown"] is False, _tip(page)
        assert _ctl(page, "u867-b") == _restored("B words")
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]


def test_a_reorder_that_puts_a_titled_control_under_the_pointer(
        mock_server, pw_browser):
    ctx, page, errors = _start(mock_server, pw_browser)
    try:
        _host(page, '<div id="u867-list">' + _btn("u867-d", "D words")
              + _btn("u867-e", "E words") + "</div>")
        _hover(page, "u867-d", "D words")
        page.evaluate(
            "() => document.getElementById('u867-list')"
            ".appendChild(document.getElementById('u867-d'))")
        _settle(page)
        assert _tip(page) == {"shown": True, "text": "E words"}, _tip(page)
        assert _ctl(page, "u867-d") == _restored("D words")
        assert _ctl(page, "u867-e")["title"] is None, _ctl(page, "u867-e")
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]


def test_a_control_moved_to_the_same_spot_keeps_its_tip(mock_server,
                                                        pw_browser):
    ctx, page, errors = _start(mock_server, pw_browser)
    try:
        _host(page, '<div id="u867-list">' + _btn("u867-f", "F words")
              + "</div>")
        _hover(page, "u867-f", "F words")
        page.evaluate(
            "() => document.getElementById('u867-list')"
            ".appendChild(document.getElementById('u867-f'))")
        _settle(page)
        assert _tip(page) == {"shown": True, "text": "F words"}, _tip(page)
        got = _ctl(page, "u867-f")
        assert got["title"] is None and got["ad"] == "F words", got
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]


def test_a_focused_control_moved_away_takes_its_focus_tip(mock_server,
                                                          pw_browser):
    ctx, page, errors = _start(mock_server, pw_browser)
    try:
        page.mouse.move(5, 5)  # the pointer owns no tip here
        _host(page, '<div id="u867-list">' + _btn("u867-g", "G words")
              + _btn("u867-h", "H words") + "</div>" + _FAR)
        page.keyboard.press("Shift")  # a keyboard focus is :focus-visible
        page.evaluate("() => document.getElementById('u867-g').focus()")
        page.wait_for_function(
            "document.querySelector('.app-tooltip.show')", timeout=5_000)
        assert _tip(page) == {"shown": True, "text": "G words"}, _tip(page)
        page.evaluate(
            "() => document.getElementById('u867-far')"
            ".appendChild(document.getElementById('u867-g'))")
        _settle(page)
        assert _tip(page)["shown"] is False, _tip(page)
        # The focus path never lifts a title.
        assert _ctl(page, "u867-g") == _restored("G words")
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
