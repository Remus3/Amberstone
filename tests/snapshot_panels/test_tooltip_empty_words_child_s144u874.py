"""
tests/snapshot_panels/test_tooltip_empty_words_child_s144u874.py
A child with NO words of its own (data-tt="", data-tt-html="") inside a
titled control is no tooltip node: the app tooltip falls through to the
nearest ancestor with words, exactly as it already does for an untitled
child, and lifts that ancestor's title so the browser's own tooltip never
shows it instead. A title="" child still stops the walk: by the HTML title
rule it means "no advisory text", so the browser shows nothing there and
neither does the app (session 144, lane uiux, S144-U-874).

WHY. S144-U-872 filed the known limit: initTooltips found its control with
closest("[title], [data-tt], [data-tt-html]"), which stops at a data-tt=""
child; show() then found no words and returned, and the parent's title was
never lifted. MEASURED headless at lane/uiux fa968d50b8 (1920x920, a
probe <div title="Outer words"> holding a span):
  - untitled span: app tip "Outer words", browser tooltip "" (lifted).
  - data-tt="" span: NO app tip, and the browser's own tooltip showed
    "Outer words" (the parent title was never lifted) - the same parent
    words reached the user in the browser's style instead of the app's,
    only because the child carried an empty attribute. Inconsistent.
  - Tab focus on a focusable data-tt="" child: no tip (an untitled
    focusable child shows the parent's words).
Census of the ?ui_mock=1 pages (home, lobby, champ select, history,
settings, replay, the sr / aram / arena / tft / tft_round / mayhem active
match, the sr / tft / arena last match, the sr / tft / aram overlay): 22
tooltip nodes with no words, every one a title="" and none inside a
titled control. So the defect is LATENT on today's pages: fixed so a
panel that empties a child's data-tt never swaps the app tip for the
browser's.

S144-U-875, found by the title="" pin: a hover on a title="" node made
capture() REMOVE the empty title for good (it removed every title it
read), so over a titled ancestor the browser's own tooltip then showed
the ancestor's words the panel's "" had ruled out, and the panel's ""
was gone from the page. MEASURED at fa968d50b8: <span title=""> in a
<div title="Outer words">: no app tip, browser tooltip "Outer words".
Latent on the mock pages too (no title="" node there has a titled
ancestor). Fix: capture() keeps an empty title.

S144-U-876, found when U-875 kept title="" on the page (the S144-U-858
focus pin went red): the mouseover and focusin handlers cleared the
pending hide BEFORE show() looked for words. On a node with no words
show() returned, so the hide the last control's mouseout or focusout had
armed was gone and that control's tip stayed up over a control it does
not belong to. MEASURED at fa968d50b8 with two side-by-side buttons
(title="A words", title=""): pointer from A onto B, and Tab from A to B,
both left "A words" showing. Fix: show() reports whether a tip showed;
only then is the pending hide cleared.

FIX (initTooltips in web/js/main.js): tipTarget(node) walks from the
nearest tooltip node up past every node with no words and no title
attribute; it stops at a node with words, or at a title="" node (left to
show() exactly as before: no tip). The mouseover and focusin paths both
use it. Supersedes the S144-U-872 pin that kept the parent's title as
the browser's tooltip over a data-tt="" child.
"""
from tests.snapshot_panels.test_tooltip_detached_control_s144u860 import (
    _host,
    _start,
    _tip,
)
from tests.snapshot_panels.test_tooltip_nested_title_s144u872 import (
    _away,
    _box,
    _native,
    _nest,
    _shown,
    _titles,
)


def _enter(page, sel="#i"):
    _away(page)
    b = _box(page, sel)
    x, y = b["x"] + 10, b["y"] + 10
    page.mouse.move(x, y)  # one move: straight onto the child
    return x, y


def _leave_restores(page, ids, want):
    _away(page)
    page.wait_for_timeout(300)
    assert _tip(page)["shown"] is False
    assert _titles(page, ids) == want


def test_an_untitled_child_shows_the_parent_words(mock_server, pw_browser):
    # Anchor: the behaviour the empty-words child is ruled to match.
    ctx, page, errors = _start(mock_server, pw_browser)
    try:
        _host(page, _nest('title="Outer words"', 'class="u874"'))
        x, y = _enter(page)
        _shown(page, "Outer words")
        assert _native(page, x, y) == ""
        _leave_restores(page, ["o"], ["Outer words"])
        assert errors == []
    finally:
        ctx.close()


def test_an_empty_data_tt_child_shows_the_parent_words(mock_server,
                                                        pw_browser):
    ctx, page, errors = _start(mock_server, pw_browser)
    try:
        _host(page, _nest('title="Outer words"', 'data-tt=""'))
        x, y = _enter(page)
        _shown(page, "Outer words")
        assert _native(page, x, y) == ""
        assert _titles(page, ["o"]) == [None]
        assert page.evaluate(
            "() => document.getElementById('o')"
            ".getAttribute('aria-description')") == "Outer words"
        _leave_restores(page, ["o"], ["Outer words"])
        assert page.evaluate(
            "() => document.getElementById('o')"
            ".hasAttribute('aria-description')") is False
        assert errors == []
    finally:
        ctx.close()


def test_an_empty_data_tt_html_child_shows_the_parent_words(mock_server,
                                                             pw_browser):
    ctx, page, errors = _start(mock_server, pw_browser)
    try:
        _host(page, _nest('title="Outer words"', 'data-tt-html=""'))
        x, y = _enter(page)
        _shown(page, "Outer words")
        assert _native(page, x, y) == ""
        _leave_restores(page, ["o"], ["Outer words"])
        assert errors == []
    finally:
        ctx.close()


def test_the_walk_passes_several_empty_nodes_to_a_data_tt_ancestor(
        mock_server, pw_browser):
    ctx, page, errors = _start(mock_server, pw_browser)
    try:
        _host(page,
              '<div id="g" title="Top words" style="display:inline-block;'
              'width:400px;height:120px">'
              '<div id="o" data-tt="Middle words" style="display:'
              'inline-block;width:300px;height:80px">'
              '<span id="i" data-tt="" style="display:inline-block;'
              'width:100px;height:40px"><b id="k" data-tt-html=""'
              ' style="display:inline-block;width:60px;height:30px">k</b>'
              '</span></div></div>')
        x, y = _enter(page, "#k")
        _shown(page, "Middle words")
        # The titled grandparent is lifted too (S144-U-872), so the
        # browser's own tooltip stays quiet.
        assert _native(page, x, y) == ""
        assert _titles(page, ["g"]) == [None]
        _leave_restores(page, ["g"], ["Top words"])
        assert errors == []
    finally:
        ctx.close()


def test_an_empty_title_child_still_shows_no_tip(mock_server, pw_browser):
    # title="" is the HTML "no advisory text": the browser shows nothing
    # over it, so the app shows nothing and lifts nothing.
    ctx, page, errors = _start(mock_server, pw_browser)
    try:
        _host(page, _nest('title="Outer words"', 'title=""'))
        x, y = _enter(page)
        page.wait_for_timeout(300)
        assert _tip(page)["shown"] is False
        assert _native(page, x, y) == ""
        assert _titles(page, ["o", "i"]) == ["Outer words", ""]
        assert errors == []
    finally:
        ctx.close()


def test_a_hover_never_strips_an_empty_title(mock_server, pw_browser):
    # S144-U-875: the hover kept title="" for good, no titled ancestor
    # needed (the shape of all 22 title="" nodes on the mock pages).
    ctx, page, errors = _start(mock_server, pw_browser)
    try:
        _host(page, '<span id="e" title="" style="display:inline-block;'
                    'width:100px;height:40px">e</span>')
        _enter(page, "#e")
        page.wait_for_timeout(300)
        assert _tip(page)["shown"] is False
        assert _titles(page, ["e"]) == [""]
        _leave_restores(page, ["e"], [""])
        assert errors == []
    finally:
        ctx.close()


def test_an_empty_title_with_data_tt_words_keeps_the_title(mock_server,
                                                           pw_browser):
    # The panel's own data-tt words show as the app tip; the title=""
    # stays, so the browser's own tooltip over the child stays quiet.
    ctx, page, errors = _start(mock_server, pw_browser)
    try:
        _host(page, _nest('title="Outer words"',
                          'title="" data-tt="Panel words"'))
        x, y = _enter(page)
        _shown(page, "Panel words")
        assert _native(page, x, y) == ""
        assert _titles(page, ["o", "i"]) == [None, ""]
        _leave_restores(page, ["o", "i"], ["Outer words", ""])
        assert errors == []
    finally:
        ctx.close()


_PAIR = ('<button id="a" title="A words" style="width:140px;height:50px">'
         'a</button><button id="b" title="" style="width:140px;'
         'height:50px">b</button>')


def test_a_pointer_onto_an_empty_title_neighbour_lets_the_tip_go(
        mock_server, pw_browser):
    # S144-U-876: the mouseover on B cleared the hide A's mouseout armed,
    # then found no words on B, so A's tip stayed up over B.
    ctx, page, errors = _start(mock_server, pw_browser)
    try:
        _host(page, _PAIR)
        _enter(page, "#a")
        _shown(page, "A words")
        b = _box(page, "#b")
        page.mouse.move(b["x"] + 20, b["y"] + 20)
        page.wait_for_timeout(300)
        assert _tip(page)["shown"] is False, _tip(page)
        assert _titles(page, ["a", "b"]) == ["A words", ""]
        assert errors == []
    finally:
        ctx.close()


def test_a_tab_onto_an_empty_title_neighbour_lets_the_tip_go(mock_server,
                                                             pw_browser):
    ctx, page, errors = _start(mock_server, pw_browser)
    try:
        _host(page, _PAIR)
        _away(page)
        page.keyboard.press("Shift")
        page.locator("#a").focus()
        _shown(page, "A words")
        page.keyboard.press("Tab")
        page.wait_for_function(
            "document.activeElement && document.activeElement.id === 'b'",
            timeout=5_000)
        page.wait_for_timeout(200)
        assert _tip(page)["shown"] is False, _tip(page)
        assert errors == []
    finally:
        ctx.close()


def test_from_the_parent_onto_an_empty_child_keeps_the_tip(mock_server,
                                                           pw_browser):
    ctx, page, errors = _start(mock_server, pw_browser)
    try:
        _host(page, _nest('title="Outer words"', 'data-tt=""'))
        _away(page)
        ob = _box(page, "#o")
        page.mouse.move(ob["x"] + 250, ob["y"] + 60)  # parent padding
        _shown(page, "Outer words")
        ib = _box(page, "#i")
        x, y = ib["x"] + 10, ib["y"] + 10
        page.mouse.move(x, y)
        page.wait_for_timeout(300)
        assert _tip(page) == {"shown": True, "text": "Outer words"}
        assert _native(page, x, y) == ""
        _leave_restores(page, ["o"], ["Outer words"])
        assert errors == []
    finally:
        ctx.close()


def test_keyboard_focus_on_an_empty_child_shows_the_parent_words(
        mock_server, pw_browser):
    ctx, page, errors = _start(mock_server, pw_browser)
    try:
        _host(page,
              '<div id="o" title="Outer words" style="display:inline-block;'
              'width:300px;height:80px"><button id="i" data-tt=""'
              ' style="width:100px;height:40px">i</button></div>')
        _away(page)
        page.keyboard.press("Shift")
        page.locator("#i").focus()
        _shown(page, "Outer words")
        # The focus path reads, never lifts.
        assert _titles(page, ["o"]) == ["Outer words"]
        page.evaluate("document.getElementById('i').blur()")
        page.wait_for_timeout(200)
        assert _tip(page)["shown"] is False
        assert errors == []
    finally:
        ctx.close()
