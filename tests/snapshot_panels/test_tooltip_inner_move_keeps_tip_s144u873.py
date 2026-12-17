"""
tests/snapshot_panels/test_tooltip_inner_move_keeps_tip_s144u873.py
A pointer that moves INSIDE the control whose app tooltip is shown - from
its label span onto its own padding and back, or out and straight back in
within the 80 ms hide delay - keeps the tip up; leaving still hides it
(session 144, lane uiux, S144-U-873).

WHY. Found while measuring S144-U-872 (nested titles). A move from a
child onto the control's own area fires mouseout on the child (whose
closest titled node is the control) and then mouseover on the control.
The mouseout armed the 80 ms hide; the mouseover found the control was
the shown one and returned BEFORE clearing that timer, so the tip went
down 80 ms later with the pointer still inside the control, and nothing
brought it back until the pointer left and came in again. MEASURED
headless at lane/uiux 3538c9e79d (1920x920, 300 x 80 titled button
holding a 100 x 30 span): span -> padding left the tip hidden. The early
return is older than this lane (main's initTooltips has the same
`if (!el || el === activeEl) return;` ahead of clearTimeout), so every
titled control with a child (an icon, a label span, a card) dropped its
tip on an inner move. DEFECT, fixed: the shown-control branch clears a
pointer-armed hide (a focus-shown tip's timer is left alone).

WHAT IS PINNED: no frame where the tip loses "show" across span ->
padding -> span; a fast out-and-back keeps it; the title stays lifted
throughout; a real leave still hides the tip and puts the title back.
"""
from tests.snapshot_panels.test_tooltip_detached_control_s144u860 import (
    _host,
    _start,
    _tip,
)

_BTN = ('<button id="u873-b" title="Button words" style="width:300px;'
        'height:80px"><span id="u873-s" style="display:inline-block;'
        'width:100px;height:30px">S</span></button>')

# Count every time the tip loses "show", even for one frame.
_DROPS = (
    "() => { window.__u873drops = 0;"
    " const tip = document.querySelector('.app-tooltip');"
    " new MutationObserver(() => {"
    " if (!tip.classList.contains('show')) window.__u873drops++; })"
    ".observe(tip, { attributes: true, attributeFilter: ['class'] }); }")


def _drops(page):
    return page.evaluate("() => window.__u873drops")


def _title(page):
    return page.evaluate(
        "() => document.getElementById('u873-b').getAttribute('title')")


def _setup(page):
    _host(page, _BTN)
    page.mouse.move(1500, 900)
    page.wait_for_timeout(200)
    s = page.locator("#u873-s").bounding_box()
    b = page.locator("#u873-b").bounding_box()
    span = (s["x"] + 10, s["y"] + 10)
    pad = (b["x"] + b["width"] - 15, b["y"] + b["height"] - 10)
    page.mouse.move(*span)
    page.wait_for_function(
        "document.querySelector('.app-tooltip.show')", timeout=5_000)
    assert _tip(page) == {"shown": True, "text": "Button words"}
    page.evaluate(_DROPS)
    return span, pad


def test_span_to_padding_and_back_keeps_the_tip(mock_server, pw_browser):
    ctx, page, errors = _start(mock_server, pw_browser)
    try:
        span, pad = _setup(page)
        page.mouse.move(*pad)
        page.wait_for_timeout(300)
        assert _tip(page) == {"shown": True, "text": "Button words"}
        assert _title(page) is None
        page.mouse.move(*span)
        page.wait_for_timeout(300)
        assert _tip(page) == {"shown": True, "text": "Button words"}
        assert _title(page) is None
        page.mouse.move(*pad)
        page.wait_for_timeout(300)
        assert _tip(page) == {"shown": True, "text": "Button words"}
        assert _drops(page) == 0
        assert errors == []
    finally:
        ctx.close()


def test_out_and_straight_back_in_keeps_the_tip(mock_server, pw_browser):
    ctx, page, errors = _start(mock_server, pw_browser)
    try:
        span, _pad = _setup(page)
        page.mouse.move(1500, 900)
        page.mouse.move(*span)
        page.wait_for_timeout(300)
        assert _tip(page) == {"shown": True, "text": "Button words"}
        assert _title(page) is None
        assert errors == []
    finally:
        ctx.close()


def test_a_real_leave_still_hides_the_tip(mock_server, pw_browser):
    ctx, page, errors = _start(mock_server, pw_browser)
    try:
        span, pad = _setup(page)
        page.mouse.move(*pad)
        page.wait_for_timeout(150)
        page.mouse.move(1500, 900)
        page.wait_for_timeout(300)
        assert _tip(page)["shown"] is False
        assert _title(page) == "Button words"
        assert _drops(page) == 1
        assert errors == []
    finally:
        ctx.close()
