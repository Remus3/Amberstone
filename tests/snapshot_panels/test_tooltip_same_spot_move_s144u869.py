"""
tests/snapshot_panels/test_tooltip_same_spot_move_s144u869.py
A hovered control that a panel moves but leaves under the resting pointer
keeps its app tooltip and its lifted title, and the tooltip still lets go
of it when the pointer later leaves (session 144, lane uiux, S144-U-869).

WHY. S144-U-867 test 4 pinned one same-spot move (append to its own list)
with no mutant aimed at it. MEASURED headless at lane/uiux c7d8ba690c
(1920x920, probe buttons on the ?ui_mock=1 lobby page): a same-spot move
fires NO mouseover, mouseout, mouseenter or mouseleave at all, for each of
four moves (append to its own list, re-parent into a second container at
the same spot, replaceChildren with itself, wrap in a new span). So a
change to the mouseover / mouseout handlers (for example an unconditional
hide at the top of mouseover) cannot fail a same-spot pin: no handler
runs. What CAN break it is a removal watcher, a childList MutationObserver
that hides the tip when its control shows up in removedNodes, without
asking whether the node is back on the page. A move is a removal and an
insertion in one task, so such a watcher drops a tip whose control never
left the pointer.

RM-2213: "no event at all" holds with the Blink feature
BoundaryEventDispatchTracksNodeRemoval off, as Playwright driver 1.59.0
launches the browser. Driver 1.65.3 leaves it on, and the same moves fire a
mouseover on the moved control, so a mouseover handler that hides does run
(Chromium 147 and 159 measure the same). Which events fire is the browser's
business and is not asserted.

WHAT IS PINNED, per move kind:
  - the moved control is still what the resting pointer is on;
  - the tip never loses "show", not for one frame (no blink);
  - the tip stays up with its words, the title stays lifted (no browser
    tooltip beside the app tip) and the words stay on aria-description;
  - a pointer move inside the moved control keeps all of that;
  - the pointer leaving the moved control hides the tip and puts the title
    back with none of this code's aria-description, so the lift is still
    tracked on the moved node.
"""
import pytest

from tests.snapshot_panels.test_tooltip_detached_control_s144u860 import (
    _btn,
    _center,
    _host,
    _start,
    _tip,
)

# Counts every time the tip loses "show", even for one frame.
_REC = (
    "() => { window.__u869drops = 0;"
    " const tip = document.querySelector('.app-tooltip');"
    " new MutationObserver(() => {"
    " if (!tip.classList.contains('show')) window.__u869drops++; })"
    ".observe(tip, { attributes: true, attributeFilter: ['class'] }); }")

_BOX = ('<div id="{id}" style="position:absolute;left:0;top:0;'
        'width:300px;height:80px;pointer-events:none">{inner}</div>')

# Two containers stacked at one spot; only the control takes the pointer.
_TWO = ('<style>#u869-x{pointer-events:auto}</style>'
        '<div style="position:relative;width:300px;height:80px">'
        + _BOX.format(id="u869-a", inner=_btn("u869-x", "X words"))
        + _BOX.format(id="u869-b", inner="") + "</div>")
_ONE = ('<div id="u869-a" style="width:300px;height:80px">'
        + _btn("u869-x", "X words") + "</div>")

_MOVES = {
    "append_to_own_list": (
        _ONE,
        "() => document.getElementById('u869-a')"
        ".appendChild(document.getElementById('u869-x'))"),
    "reparent_at_same_spot": (
        _TWO,
        "() => document.getElementById('u869-b')"
        ".appendChild(document.getElementById('u869-x'))"),
    "replace_children_with_itself": (
        _ONE,
        "() => document.getElementById('u869-a')"
        ".replaceChildren(document.getElementById('u869-x'))"),
    "wrap_in_a_new_span": (
        _ONE,
        "() => { const x = document.getElementById('u869-x');"
        " const w = document.createElement('span'); w.id = 'u869-w';"
        " x.parentNode.insertBefore(w, x); w.appendChild(x); }"),
}


def _ctl(page):
    return page.evaluate(
        "() => { const o = document.getElementById('u869-x'); return {"
        " connected: o.isConnected, title: o.getAttribute('title'),"
        " ad: o.getAttribute('aria-description'),"
        " mark: o.hasAttribute('data-tt-ad') }; }")


_LIFTED = {"connected": True, "title": None, "ad": "X words", "mark": True}
_RESTORED = {"connected": True, "title": "X words", "ad": None,
             "mark": False}


@pytest.mark.parametrize("kind", sorted(_MOVES))
def test_a_same_spot_move_keeps_the_tip_and_lets_go_on_leave(
        mock_server, pw_browser, kind):
    html, move = _MOVES[kind]
    ctx, page, errors = _start(mock_server, pw_browser)
    try:
        _host(page, html)
        at = _center(page, "#u869-x")
        page.mouse.move(*at)
        page.wait_for_function(
            "document.querySelector('.app-tooltip.show')", timeout=5_000)
        assert _tip(page) == {"shown": True, "text": "X words"}, _tip(page)
        assert _ctl(page) == _LIFTED, _ctl(page)
        page.evaluate(_REC)
        page.evaluate(move)
        page.wait_for_timeout(400)  # past the 80 ms mouseout grace
        assert page.evaluate(
            "([x, y]) => document.elementFromPoint(x, y).id",
            list(at)) == "u869-x", kind
        assert page.evaluate("() => window.__u869drops") == 0, kind
        assert _tip(page) == {"shown": True, "text": "X words"}, _tip(page)
        assert _ctl(page) == _LIFTED, _ctl(page)
        x, y = _center(page, "#u869-x")
        page.mouse.move(x + 5, y + 4)  # a move inside the moved control
        page.wait_for_timeout(200)
        assert _tip(page) == {"shown": True, "text": "X words"}, _tip(page)
        assert _ctl(page) == _LIFTED, _ctl(page)
        page.mouse.move(5, 5)  # the pointer leaves the moved control
        page.wait_for_timeout(400)
        assert _tip(page)["shown"] is False, _tip(page)
        # The counter sees a real hide, so its zero above is not vacuous.
        assert page.evaluate("() => window.__u869drops") >= 1, kind
        assert _ctl(page) == _RESTORED, _ctl(page)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
