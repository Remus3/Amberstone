"""
tests/snapshot_panels/test_tooltip_nested_title_s144u872.py
A titled control inside a titled control: when the pointer lands straight
on the inner one, the app tooltip lifts the OUTER title too, so the
browser's own tooltip never shows the outer words beside the app tip, and
both titles come back when the pointer leaves (session 144, lane uiux,
S144-U-872).

WHY. S144-U-871 named "a child that carries its own title inside a titled
control (nested tips)" as not measured. The dashboard has one: every Home
recent-match card carries the match summary as its title ("SR - 12:55 PM -
32m - 260 CS ...") and holds item icons titled with the item name (14 such
pairs on the ?ui_mock=1 Home page; none on the lobby, champ select,
history, settings, active-match or overlay mock pages). MEASURED headless
at lane/uiux 3538c9e79d (1920x920):
  - pointer over the outer control first, then onto the inner one: both
    titles lifted, the tip shows the inner words; back to the outer area
    the inner title comes back and the tip shows the outer words; leaving
    puts both back. No defect.
  - pointer landing STRAIGHT on the inner control (a fast mouse skips the
    card's padding; a single move): initTooltips lifted only the inner
    title. The outer title stayed on the page, and with the inner title
    gone the HTML title rule makes the nearest titled ancestor's words the
    advisory text for the hovered node, so the browser's own tooltip
    showed the card summary beside the app tip naming the item - the
    doubled tooltip S144-U-851 lifts titles to prevent. DEFECT, fixed.

FIX (initTooltips in web/js/main.js): a hover also lifts every titled
ancestor of the shown control, up to the first one whose title is empty
("" is no advisory text and stops the walk), the same lift the pointer
gets by crossing the ancestor's own area first; restoreLeft already puts
an ancestor back once the pointer is out of it.

WHAT IS PINNED: the native advisory text under the pointer (the nearest
element at or above the hovered node that has a title attribute, its
value) is "" while an app tip shows, on the real Home card and on
probes for a direct entry, a three-level nest, a fast re-entry within
the 80 ms hide delay, a data-tt control inside a titled one, and an
empty-title stop; the leave puts every title back.
"""
from tests.snapshot_panels.test_tooltip_detached_control_s144u860 import (
    _host,
    _open,
    _start,
    _tip,
)

# What the browser's own tooltip would show for the node under (x, y):
# the title of the nearest element at or above it that HAS a title
# attribute ("" when that title is empty, or when there is none).
_NATIVE = (
    "([x, y]) => { let n = document.elementFromPoint(x, y);"
    " while (n && n.nodeType === 1 && !n.hasAttribute('title'))"
    " n = n.parentElement;"
    " return (n && n.nodeType === 1) ? n.getAttribute('title') : ''; }")


def _native(page, x, y):
    return page.evaluate(_NATIVE, [x, y])


def _titles(page, ids):
    return page.evaluate(
        "(ids) => ids.map(i => document.getElementById(i)"
        ".getAttribute('title'))", ids)


def _box(page, sel):
    return page.locator(sel).first.bounding_box()


def _shown(page, words):
    page.wait_for_function(
        "(w) => { const t = document.querySelector('.app-tooltip');"
        " return t.classList.contains('show') &&"
        " t.textContent.replace(/\\s+/g, ' ').trim() === w; }",
        arg=words, timeout=5_000)


_SPAN = ('<span id="{id}"{attr} style="display:inline-block;'
         'width:{w}px;height:{h}px">{id}</span>')


def _nest(outer_attr, inner_attr):
    return ('<div id="o" ' + outer_attr + ' style="display:inline-block;'
            'width:300px;height:80px">'
            + _SPAN.format(id="i", attr=" " + inner_attr, w=100, h=40)
            + "</div>")


def _away(page):
    page.mouse.move(1500, 900)
    page.wait_for_timeout(200)


def test_home_card_item_icon_hovered_straight_never_shows_the_card_title(
        mock_server, pw_browser):
    ctx, page, errors = _open(mock_server, pw_browser, "/?ui_mock=1#home")
    try:
        icon_sel = ".home-recent-card .home-recent-item-icon[title]"
        page.wait_for_function(
            "(s) => document.querySelector(s)", arg=icon_sel,
            timeout=15_000)
        pair = page.evaluate(
            "(s) => { const i = document.querySelector(s);"
            " const c = i.closest('.home-recent-card');"
            " i.id = 'u872-icon'; c.id = 'u872-card';"
            " return [i.getAttribute('title'), c.getAttribute('title')]; }",
            icon_sel)
        item, card = pair
        assert item and card and item != card, pair
        _away(page)
        b = _box(page, "#u872-icon")
        x, y = b["x"] + b["width"] / 2, b["y"] + b["height"] / 2
        page.mouse.move(x, y)  # one move: straight onto the icon
        _shown(page, item)
        assert _native(page, x, y) == "", _titles(
            page, ["u872-icon", "u872-card"])
        _away(page)
        page.wait_for_timeout(300)
        assert _tip(page)["shown"] is False
        assert _titles(page, ["u872-icon", "u872-card"]) == [item, card]
        assert errors == []
    finally:
        ctx.close()


def test_a_titled_child_entered_straight_lifts_the_parent_title(
        mock_server, pw_browser):
    ctx, page, errors = _start(mock_server, pw_browser)
    try:
        _host(page, _nest('title="Outer words"', 'title="Inner words"'))
        _away(page)
        b = _box(page, "#i")
        x, y = b["x"] + 10, b["y"] + 10
        page.mouse.move(x, y)
        _shown(page, "Inner words")
        assert _native(page, x, y) == ""
        assert _titles(page, ["o", "i"]) == [None, None]
        # The same lift the parent gets when the pointer crosses it first.
        assert page.evaluate(
            "() => document.getElementById('o')"
            ".getAttribute('aria-description')") == "Outer words"
        # Over to the parent's own area: the parent's tip, child put back.
        o = _box(page, "#o")
        page.mouse.move(o["x"] + 250, o["y"] + 60)
        _shown(page, "Outer words")
        assert _native(page, o["x"] + 250, o["y"] + 60) == ""
        assert _titles(page, ["o", "i"]) == [None, "Inner words"]
        _away(page)
        page.wait_for_timeout(300)
        assert _tip(page)["shown"] is False
        assert _titles(page, ["o", "i"]) == ["Outer words", "Inner words"]
        assert page.evaluate(
            "() => document.getElementById('o')"
            ".hasAttribute('aria-description')") is False
        assert errors == []
    finally:
        ctx.close()


def test_a_three_level_nest_lifts_every_titled_ancestor(mock_server,
                                                         pw_browser):
    ctx, page, errors = _start(mock_server, pw_browser)
    try:
        _host(page,
              '<div id="g" title="Top words" style="display:inline-block;'
              'width:400px;height:120px">'
              + _nest('title="Outer words"', 'title="Inner words"')
              + "</div>")
        _away(page)
        b = _box(page, "#i")
        x, y = b["x"] + 10, b["y"] + 10
        page.mouse.move(x, y)
        _shown(page, "Inner words")
        assert _native(page, x, y) == ""
        assert _titles(page, ["g", "o", "i"]) == [None, None, None]
        # Out of the middle control but still inside the top one.
        g = _box(page, "#g")
        page.mouse.move(g["x"] + 370, g["y"] + 100)
        _shown(page, "Top words")
        assert _titles(page, ["g", "o", "i"]) == [
            None, "Outer words", "Inner words"]
        _away(page)
        page.wait_for_timeout(300)
        assert _titles(page, ["g", "o", "i"]) == [
            "Top words", "Outer words", "Inner words"]
        assert errors == []
    finally:
        ctx.close()


def test_a_fast_reentry_inside_the_hide_delay_lifts_the_parent_again(
        mock_server, pw_browser):
    ctx, page, errors = _start(mock_server, pw_browser)
    try:
        _host(page, _nest('title="Outer words"', 'title="Inner words"'))
        _away(page)
        b = _box(page, "#i")
        x, y = b["x"] + 10, b["y"] + 10
        page.mouse.move(x, y)
        _shown(page, "Inner words")
        # Out of both and straight back within the 80 ms hide delay: the
        # shown control is still the inner one.
        page.mouse.move(1500, 900)
        page.mouse.move(x, y)
        page.wait_for_timeout(300)
        assert _tip(page) == {"shown": True, "text": "Inner words"}
        assert _native(page, x, y) == ""
        assert _titles(page, ["o", "i"]) == [None, None]
        _away(page)
        page.wait_for_timeout(300)
        assert _titles(page, ["o", "i"]) == ["Outer words", "Inner words"]
        assert errors == []
    finally:
        ctx.close()


def test_a_data_tt_control_inside_a_titled_one_lifts_the_title(
        mock_server, pw_browser):
    ctx, page, errors = _start(mock_server, pw_browser)
    try:
        _host(page, _nest('title="Outer words"', 'data-tt="Tip words"'))
        _away(page)
        b = _box(page, "#i")
        x, y = b["x"] + 10, b["y"] + 10
        page.mouse.move(x, y)
        _shown(page, "Tip words")
        assert _native(page, x, y) == ""
        assert _titles(page, ["o"]) == [None]
        _away(page)
        page.wait_for_timeout(300)
        assert _titles(page, ["o"]) == ["Outer words"]
        assert errors == []
    finally:
        ctx.close()


def test_a_child_with_no_words_shows_the_parent_words(mock_server,
                                                      pw_browser):
    ctx, page, errors = _start(mock_server, pw_browser)
    try:
        # S144-U-874 supersedes this cycle's first rule (the parent's
        # title stayed as the browser's tooltip): a data-tt="" child is
        # no tooltip node, so the parent's words show as the app tip and
        # its title is lifted. (Pins on that: the S144-U-874 file.)
        _host(page, _nest('title="Outer words"', 'data-tt=""'))
        _away(page)
        b = _box(page, "#i")
        x, y = b["x"] + 10, b["y"] + 10
        page.mouse.move(x, y)
        _shown(page, "Outer words")
        assert _native(page, x, y) == ""
        assert _titles(page, ["o"]) == [None]
        _away(page)
        page.wait_for_timeout(300)
        assert _titles(page, ["o"]) == ["Outer words"]
        assert errors == []
    finally:
        ctx.close()


def test_an_empty_title_stops_the_ancestor_lift(mock_server, pw_browser):
    ctx, page, errors = _start(mock_server, pw_browser)
    try:
        # title="" on the middle element is "no advisory text": nothing
        # above it can reach the browser tooltip, so nothing above it is
        # lifted (and no aria-description is written there).
        _host(page,
              '<div id="g" title="Top words" style="display:inline-block;'
              'width:400px;height:120px">'
              + _nest('title=""', 'title="Inner words"') + "</div>")
        _away(page)
        b = _box(page, "#i")
        x, y = b["x"] + 10, b["y"] + 10
        page.mouse.move(x, y)
        _shown(page, "Inner words")
        assert _native(page, x, y) == ""
        assert _titles(page, ["g", "o", "i"]) == ["Top words", "", None]
        assert page.evaluate(
            "() => document.getElementById('g')"
            ".hasAttribute('aria-description')") is False
        _away(page)
        page.wait_for_timeout(300)
        assert _titles(page, ["g", "o", "i"]) == [
            "Top words", "", "Inner words"]
        assert errors == []
    finally:
        ctx.close()
