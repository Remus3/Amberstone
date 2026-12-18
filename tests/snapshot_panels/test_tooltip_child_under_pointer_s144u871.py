"""
tests/snapshot_panels/test_tooltip_child_under_pointer_s144u871.py
A titled control whose CHILD is under the resting pointer keeps its app
tooltip and its lifted title through a same-spot move of the control and
through a re-render of the child, and the tip still lets go when the
pointer leaves (session 144, lane uiux, S144-U-871).

WHY. S144-U-869 pinned the same-spot moves with the pointer resting on the
control itself and named "the pointer on a CHILD of the moved control" as
not measured. Real titled controls carry children (an icon, a label span),
and the pointer usually rests on one. MEASURED headless at lane/uiux
6bdf046730 (1920x920, probe button holding a 120 x 40 span on the
?ui_mock=1 lobby page):
  - the four S144-U-869 moves of the control, pointer on its child: no
    mouseover, mouseout, mouseenter or mouseleave at all; tip, lift and
    aria-description kept; a later leave hides the tip and puts the title
    back. Moving the child to the end of its own control: the same.
  - the child under the pointer replaced (replaceChildren with a new span,
    or innerHTML): Chrome fires NO mouseout and exactly one mouseover, on
    the new child, whose relatedTarget is the REMOVED child (detached).
    initTooltips reads the mouseover's control, finds it is the shown one
    and keeps the tip. No defect.
  - the same re-render that also retitles the control: the tip and the
    aria-description read the new words, and the leave puts the new title
    back.

WHICH EVENTS FIRE IS THE BROWSER'S BUSINESS (RM-2213). The list above is
with the Blink feature BoundaryEventDispatchTracksNodeRemoval off, as
Playwright driver 1.59.0 launches the browser. Driver 1.65.3 leaves it on:
the removed node's nearest ancestor counts as where the pointer was, so the
same moves fire a mouseover on the child, and a re-rendered child's
mouseover names the control, not the removed child. The launch flag decides
it, not the Chromium build: 147 and 159 measure the same. The tip is the
same either way, so no event list is asserted here.

WHAT IS PINNED: the pointer still rests on the (new) child, the tip and
lift kept with no frame where the tip loses "show", a pointer move inside
keeping all of that, and the leave hiding the tip and putting the (new)
title back.

Aimed mutants (initTooltips in web/js/main.js), measured:
  - a removal watcher that hides when the node UNDER THE POINTER leaves
    the page (even with an isConnected re-check): Chrome's resync
    mouseover re-shows the tip a frame later, so only the no-drop count
    sees it; killed by this file alone.
  - hide-and-return on a mouseover whose relatedTarget has left the page
    (the wrong form of the S144-U-860 check): killed here and by
    S144-U-860 with that Blink feature off; with it on no such mouseover
    exists.
  - the S144-U-869 removal watcher without an isConnected re-check:
    killed here (the control moves) and by S144-U-869 / S144-U-867.
"""
import pytest

from tests.snapshot_panels.test_tooltip_detached_control_s144u860 import (
    _center,
    _host,
    _start,
    _tip,
)

_REC = (
    # Every time the tip loses "show", even for one frame before a
    # resync mouseover brings it back (a flicker the 400 ms waits below
    # cannot see on their own).
    "() => { window.__u871drops = 0;"
    " const tip = document.querySelector('.app-tooltip');"
    " new MutationObserver(() => {"
    " if (!tip.classList.contains('show')) window.__u871drops++; })"
    ".observe(tip, { attributes: true, attributeFilter: ['class'] }); }")

_SPAN = ('<span id="{id}" style="display:inline-block;width:120px;'
         'height:40px">X</span>')
_CTL = ('<button id="u871-x" title="X words" style="width:140px;'
        'height:50px">' + _SPAN.format(id="u871-c") + "</button>")
_BOX = ('<div id="{id}" style="position:absolute;left:0;top:0;'
        'width:300px;height:80px;pointer-events:none">{inner}</div>')
# Two containers stacked at one spot; only the control takes the pointer.
_TWO = ('<style>#u871-x{pointer-events:auto}</style>'
        '<div style="position:relative;width:300px;height:80px">'
        + _BOX.format(id="u871-a", inner=_CTL)
        + _BOX.format(id="u871-b", inner="") + "</div>")
_ONE = '<div id="u871-a" style="width:300px;height:80px">' + _CTL + "</div>"

_NEW = ("const n = document.createElement('span'); n.id = 'u871-n';"
        " n.style.cssText = 'display:inline-block;width:120px;"
        "height:40px'; n.textContent = 'X';")

# Moves that leave the same child under the resting pointer.
_QUIET = {
    "control_append_to_own_list": (
        _ONE,
        "() => document.getElementById('u871-a')"
        ".appendChild(document.getElementById('u871-x'))"),
    "control_reparent_at_same_spot": (
        _TWO,
        "() => document.getElementById('u871-b')"
        ".appendChild(document.getElementById('u871-x'))"),
    "control_replace_children_with_itself": (
        _ONE,
        "() => document.getElementById('u871-a')"
        ".replaceChildren(document.getElementById('u871-x'))"),
    "control_wrap_in_a_new_span": (
        _ONE,
        "() => { const x = document.getElementById('u871-x');"
        " const w = document.createElement('span'); w.id = 'u871-w';"
        " x.parentNode.insertBefore(w, x); w.appendChild(x); }"),
    "child_append_to_own_control": (
        _ONE,
        "() => document.getElementById('u871-x')"
        ".appendChild(document.getElementById('u871-c'))"),
}

# Re-renders of the child under the pointer.
_RERENDER = {
    "child_replace_children": (
        "() => { " + _NEW
        + " document.getElementById('u871-x').replaceChildren(n); }"),
    "child_inner_html": (
        "() => { document.getElementById('u871-x').innerHTML = '"
        + _SPAN.format(id="u871-n") + "'; }"),
}


def _ctl(page):
    return page.evaluate(
        "() => { const o = document.getElementById('u871-x'); return {"
        " connected: o.isConnected, title: o.getAttribute('title'),"
        " ad: o.getAttribute('aria-description'),"
        " mark: o.hasAttribute('data-tt-ad') }; }")


def _lifted(words):
    return {"connected": True, "title": None, "ad": words, "mark": True}


def _restored(words):
    return {"connected": True, "title": words, "ad": None, "mark": False}


def _under(page, at):
    return page.evaluate(
        "([x, y]) => document.elementFromPoint(x, y).id", list(at))


def _hover_child(page, html):
    """Rest the pointer on the child; return the point it rests on."""
    _host(page, html)
    at = _center(page, "#u871-c")
    page.mouse.move(*at)
    page.wait_for_function(
        "document.querySelector('.app-tooltip.show')", timeout=5_000)
    assert _tip(page) == {"shown": True, "text": "X words"}, _tip(page)
    assert _ctl(page) == _lifted("X words"), _ctl(page)
    page.evaluate(_REC)
    return at


def _inside_then_leave(page, words):
    x, y = _center(page, "#u871-x")
    page.mouse.move(x + 5, y + 4)  # a move inside the control
    page.wait_for_timeout(200)
    assert _tip(page) == {"shown": True, "text": words}, _tip(page)
    assert _ctl(page) == _lifted(words), _ctl(page)
    page.mouse.move(5, 5)  # the pointer leaves the control
    page.wait_for_timeout(400)
    assert _tip(page)["shown"] is False, _tip(page)
    # The drop counter sees a real hide (so its zeros above are not
    # vacuous).
    assert page.evaluate("() => window.__u871drops") >= 1
    assert _ctl(page) == _restored(words), _ctl(page)


@pytest.mark.parametrize("kind", sorted(_QUIET))
def test_a_same_spot_move_under_a_resting_child_keeps_the_tip(
        mock_server, pw_browser, kind):
    html, move = _QUIET[kind]
    ctx, page, errors = _start(mock_server, pw_browser)
    try:
        at = _hover_child(page, html)
        page.evaluate(move)
        page.wait_for_timeout(400)  # past the 80 ms mouseout grace
        assert _under(page, at) == "u871-c", kind
        assert page.evaluate("() => window.__u871drops") == 0, kind
        assert page.evaluate(
            "() => document.getElementById('u871-c').isConnected") is True
        assert _tip(page) == {"shown": True, "text": "X words"}, _tip(page)
        assert _ctl(page) == _lifted("X words"), _ctl(page)
        _inside_then_leave(page, "X words")
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]


@pytest.mark.parametrize("kind", sorted(_RERENDER))
def test_a_child_rerendered_under_the_pointer_keeps_the_tip(
        mock_server, pw_browser, kind):
    ctx, page, errors = _start(mock_server, pw_browser)
    try:
        at = _hover_child(page, _ONE)
        page.evaluate(_RERENDER[kind])
        page.wait_for_timeout(400)
        assert _under(page, at) == "u871-n", kind
        # The tip never drops, even for the frame before a resync
        # mouseover on the new child.
        assert page.evaluate("() => window.__u871drops") == 0, kind
        assert _tip(page) == {"shown": True, "text": "X words"}, _tip(page)
        assert _ctl(page) == _lifted("X words"), _ctl(page)
        _inside_then_leave(page, "X words")
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]


def test_a_child_rerender_that_retitles_the_control_reads_the_new_words(
        mock_server, pw_browser):
    ctx, page, errors = _start(mock_server, pw_browser)
    try:
        at = _hover_child(page, _ONE)
        page.evaluate(
            "() => { const x = document.getElementById('u871-x');"
            " x.title = 'Y words'; " + _NEW + " x.replaceChildren(n); }")
        page.wait_for_timeout(400)
        assert _under(page, at) == "u871-n"
        assert page.evaluate("() => window.__u871drops") == 0
        assert _tip(page) == {"shown": True, "text": "Y words"}, _tip(page)
        assert _ctl(page) == _lifted("Y words"), _ctl(page)
        _inside_then_leave(page, "Y words")
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
