"""
S144-U-361 (s144 uiux) - the Daemon Slayer row's build-order ring is
reachable and operable from the keyboard, and a focused item icon keeps
focus when the BUILD pane repaints.

THE DEFECT. web/js/lib/overlay_item_radial.js wired the five-wedge ring
(EARLY / LATE / DEFER / KEEP / MUTE: the operator's per-item override of the
live build order) to a right-click only. The item icons were plain divs with
no tabindex, so a keyboard user could neither reach an icon nor open the
ring; the ring had no menu semantics, its wedges were named by a bare word
("EARLY", "MUTE") and no key closed it but a mouse click elsewhere
(measured headless under ?ui_mock=1&mode=sr#active-match: 16 tabbables in
the Active Match view, none of them an item icon). Cycle 356's NEXT
CANDIDATE asked for the BUILD-pane focus carry of the item icons; there was
nothing to carry until the icons could take focus.

THE RULING (docs/qa/UI_UX_PROGRAM_QA_2026-07-22.md, S144-U-361). A LIVE-row
icon is a menu button: tabindex 0, role button, aria-haspopup menu,
aria-expanded, named "<item>, +<delta> <unit>[, owned | next buy], build
order options". Enter, Space, the ContextMenu key and Shift+F10 open the
ring centred on the icon with focus on EARLY. The ring is role menu, named
"<item> build order"; each wedge is a menuitem whose name starts with its
visible word. Arrow keys go to the wedge on that side, Tab / Shift+Tab walk
all five and wrap, Escape closes (one Escape layer). A ring opened from the
keyboard hands focus back to its icon on close - after a wedge action
rebuilds the row, to the same item's icon, else the icon now at the same
position. A right-click ring never moves focus. The static Meta / Ultimate
rows stay out of the tab order (no radial there).

WHAT IS MEASURED (headless Chromium, DOM + focus + computed style, never a
grep): names and roles; each opening key; arrow / Tab movement; Escape;
LATE moves the item one slot back and focus follows it into the new node;
MUTE drops the item and focus lands on the icon now at its position; a
stale-signature repaint keeps an icon focused (new node, same item); the
repaint never pulls focus from the view menu trigger; the icon cell meets
--hit-min; the icon ring and the wedge ring draw, with their contrast on the
surface they sit on, at 1920x920, 923x1280 and in the overlay shell.
"""

import json
import sys

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

LIVE = "#view-active-match .bm-live .bm-strip"
ICON = LIVE + " [data-radial-item]"
RADIAL = "#rc-item-radial"

_SHAPE_OK = {
    "ok": True,
    "baseline_pct": {"damage": 40, "survivability": 30, "utility": 30},
    "shaped_pct": {"damage": 50, "survivability": 25, "utility": 25},
}

# The production rebuild path (as in test_ds_shaper_focus_across_rebuild):
# a stale stamp is what a changed input signature looks like to
# _renderAmBuildBody; the same mock envelope is rendered again.
_REBUILD = """async () => {
    const m = await import('/js/panels/active_match.js');
    const fx = await (await fetch('/data/ui_mock/active_match_sr.json')).json();
    const body = document.querySelector('#view-active-match .bm-live').closest('[data-am-build-sig]');
    body.dataset.amBuildSig = 'stale-s144u361';
    m.renderActiveMatch(fx.coach || {}, {
        mode: fx.mode || 'sr',
        lcuPhase: fx.phase || 'InProgress',
        liveclient: fx.liveclient || null,
    });
    return body.dataset.amBuildSig !== 'stale-s144u361';
}"""

_ACTIVE = """() => {
    const a = document.activeElement;
    const icons = Array.from(document.querySelectorAll('[data-radial-item]'));
    return {
        item: a ? a.getAttribute('data-radial-item') : null,
        action: a ? a.getAttribute('data-action') : null,
        index: icons.indexOf(a),
        old: !!(a && a.__u361),
        fv: !!(a && a.matches(':focus-visible')),
        id: a ? a.id : null,
        connected: !!(a && a.isConnected),
    };
}"""

# Resolve any CSS colour (oklch included) to sRGB bytes, composite the
# ancestors' fills from the root down, and return the WCAG ratio.
_CONTRAST_JS = """
function _rgba(c) {
    const cv = document.createElement('canvas'); cv.width = cv.height = 1;
    const x = cv.getContext('2d');
    x.clearRect(0, 0, 1, 1); x.fillStyle = '#000'; x.fillStyle = c; x.fillRect(0, 0, 1, 1);
    const d = x.getImageData(0, 0, 1, 1).data;
    return [d[0], d[1], d[2], d[3] / 255];
}
function _over(top, under) {
    const a = top[3];
    return [0, 1, 2].map((i) => top[i] * a + under[i] * (1 - a)).concat([1]);
}
function _surface(el) {
    const chain = [];
    for (let n = el; n && n.nodeType === 1; n = n.parentElement) chain.push(n);
    let out = _rgba(getComputedStyle(document.documentElement).backgroundColor);
    if (out[3] === 0) out = [255, 255, 255, 1];
    for (let i = chain.length - 1; i >= 0; i--) {
        const c = _rgba(getComputedStyle(chain[i]).backgroundColor);
        if (c[3] > 0) out = _over(c, out);
    }
    return out;
}
function _lum(c) {
    const f = (v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); };
    return 0.2126 * f(c[0]) + 0.7152 * f(c[1]) + 0.0722 * f(c[2]);
}
function _ratio(a, b) {
    const x = _lum(a), y = _lum(b);
    return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05);
}
"""


def _open(pw_browser, mock_server, size=(1920, 920), query=""):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": size[0], "height": size[1]})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route(
        "**/api/ds-shape*", lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps(_SHAPE_OK))
    )
    # RM-2193: a quiet stream. From 4 s on, main.js pollIfStale would render
    # the fixture's own tick over the one a test rendered (a buy, an empty
    # tick), so a slow run lost it.
    page.route("**/api/state", lambda route, _request: route.abort())
    try:
        page.goto(
            mock_server.url + f"/?ui_mock=1&mode=sr{query}#active-match", wait_until="domcontentloaded", timeout=15_000
        )
        page.wait_for_selector(ICON, timeout=10_000)
        page.mouse.move(0, 0)
    except Exception:
        page.close()
        ctx.close()
        raise
    return ctx, page, errors


@pytest.fixture
def am(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server)
    yield page, errors
    page.close()
    ctx.close()


def _ids(page):
    return page.eval_on_selector_all(ICON, "els => els.map(e => e.getAttribute('data-radial-item'))")


def _focus_icon(page, n):
    """Reach icon n from the keyboard: focus the one before it (or icon 0) and Tab."""
    if n == 0:
        page.locator(ICON).nth(0).focus()
        page.keyboard.press("Shift+Tab")
        page.keyboard.press("Tab")
    else:
        page.locator(ICON).nth(n - 1).focus()
        page.keyboard.press("Tab")
    page.locator(ICON).nth(n).evaluate("el => { el.__u361 = 1; }")


def _radial(page):
    return page.evaluate(
        "() => { const r = document.querySelector('#rc-item-radial');"
        " return r ? { vis: getComputedStyle(r).visibility, role: r.getAttribute('role'),"
        " name: r.getAttribute('aria-label') } : null; }"
    )


def test_live_icons_are_named_menu_buttons_and_static_rows_are_not(am):
    page, errors = am
    cells = page.eval_on_selector_all(
        ICON,
        "els => els.map(e => ({ tab: e.tabIndex, role: e.getAttribute('role'),"
        " pop: e.getAttribute('aria-haspopup'), exp: e.getAttribute('aria-expanded'),"
        " name: e.getAttribute('aria-label'), alt: (e.querySelector('img') || {}).alt || '',"
        " w: e.getBoundingClientRect().width, h: e.getBoundingClientRect().height }))",
    )
    assert len(cells) == 5, cells
    for c in cells:
        assert c["tab"] == 0 and c["role"] == "button", c
        assert c["pop"] == "menu" and c["exp"] == "false", c
        assert c["name"].startswith(c["alt"] + ", +"), c
        assert c["name"].endswith(", build order options"), c
        # HIT-TARGETS: the cell clears --hit-min (42px) both ways.
        assert c["w"] >= 42 and c["h"] >= 42, c
    # The first unowned icon is the next buy and says so.
    assert any(", next buy, " in c["name"] for c in cells), cells
    # Meta / Ultimate rows: no radial, nothing tabbable.
    static = page.evaluate(
        "() => Array.from(document.querySelectorAll('#view-active-match .bm-meta, #view-active-match .bm-ult'))"
        ".map(r => r.querySelectorAll('[tabindex], [data-radial-item]').length)"
    )
    assert static and all(n == 0 for n in static), static
    assert not errors, errors


@pytest.mark.parametrize("key", ["Enter", " ", "ContextMenu", "Shift+F10"], ids=["enter", "space", "menu", "shift-f10"])
def test_each_opening_key_opens_the_ring_on_early(am, key):
    page, errors = am
    _focus_icon(page, 1)
    name = page.locator(ICON).nth(1).evaluate("el => el.getAttribute('data-radial-name')")
    # Every contextmenu event the key raises, kept to read after dispatch.
    page.evaluate(
        "() => { window.__u361cm = []; window.addEventListener('contextmenu', (e) => window.__u361cm.push(e), true); }"
    )
    page.keyboard.press(key)
    # The ContextMenu key raises a contextmenu event on the wedge it focused;
    # it must be cancelled (no browser menu over the ring) like any other.
    cm = page.evaluate(
        "() => window.__u361cm.map(e => ({ prevented: e.defaultPrevented,"
        " wedge: !!(e.target.closest && e.target.closest('#rc-item-radial')) }))"
    )
    if key == "ContextMenu" and not cm and sys.platform != "win32":
        # Measured: Chromium on Windows raises a contextmenu event for the
        # ContextMenu key (aimed at the focused wedge); headless Chromium on
        # the Linux CI runners raises none (CI runs 47227470619 / 47295330423 /
        # 47497669412: "raised no contextmenu event"). There, raise the event
        # Windows would, on the element that holds focus, so the cancel pin
        # below still reads the ring's own handler rather than nothing.
        page.evaluate(
            "() => document.activeElement.dispatchEvent(new MouseEvent('contextmenu',"
            " { bubbles: true, cancelable: true }))"
        )
        cm = page.evaluate(
            "() => window.__u361cm.map(e => ({ prevented: e.defaultPrevented,"
            " wedge: !!(e.target.closest && e.target.closest('#rc-item-radial')) }))"
        )
    if key == "ContextMenu":
        assert cm, "the ContextMenu key raised no contextmenu event; the pin below would be vacuous"
        assert all(c["wedge"] for c in cm), cm
    assert all(c["prevented"] for c in cm), cm
    r = _radial(page)
    assert r == {"vis": "visible", "role": "menu", "name": f"{name} build order"}, r
    a = page.evaluate(_ACTIVE)
    assert a["action"] == "earlier" and a["fv"] is True, a
    assert page.locator(ICON).nth(1).get_attribute("aria-expanded") == "true"
    roles = page.eval_on_selector_all(
        RADIAL + " .rc-radial-wedge",
        "els => els.map(e => [e.getAttribute('role'), e.textContent, e.getAttribute('aria-label')])",
    )
    assert len(roles) == 5, roles
    for role, text, label in roles:
        assert role == "menuitem", roles
        # Label in name: the accessible name starts with the visible word.
        assert label.lower().startswith(text.lower() + " - "), roles
    assert not errors, errors


def test_arrows_and_tab_move_within_the_ring(am):
    page, errors = am
    _focus_icon(page, 0)
    page.keyboard.press("Enter")
    seq = [
        ("ArrowRight", "later"),
        ("ArrowDown", "defer"),
        ("ArrowLeft", "keep"),
        ("ArrowUp", "earlier"),
        ("Shift+Tab", "silence"),
        ("Tab", "earlier"),
        ("Tab", "later"),
        ("ArrowLeft", "keep"),
        ("Tab", "silence"),
        ("Tab", "earlier"),
    ]
    for key, want in seq:
        page.keyboard.press(key)
        a = page.evaluate(_ACTIVE)
        assert a["action"] == want and a["fv"] is True, (key, a)
    assert _radial(page)["vis"] == "visible"
    assert not errors, errors


def test_escape_closes_and_hands_focus_back_to_the_icon(am):
    page, errors = am
    _focus_icon(page, 2)
    page.keyboard.press("Enter")
    page.keyboard.press("ArrowDown")
    page.keyboard.press("Escape")
    assert _radial(page)["vis"] == "hidden"
    a = page.evaluate(_ACTIVE)
    assert a["old"] is True and a["index"] == 2 and a["fv"] is True, a
    assert page.locator(ICON).nth(2).get_attribute("aria-expanded") == "false"
    assert not errors, errors


def test_late_moves_the_item_back_and_focus_follows_it(am):
    page, errors = am
    before = _ids(page)
    _focus_icon(page, 1)
    page.keyboard.press("Enter")
    page.keyboard.press("ArrowRight")
    page.keyboard.press("Enter")
    after = _ids(page)
    assert _radial(page)["vis"] == "hidden"
    assert after.index(before[1]) == 2, (before, after)
    a = page.evaluate(_ACTIVE)
    # A new node (the row really rebuilt) for the same item, ring drawn.
    assert a == {
        "item": before[1],
        "action": None,
        "index": 2,
        "old": False,
        "fv": True,
        "id": "",
        "connected": True,
    }, a
    assert not errors, errors


def test_mute_drops_the_item_and_focus_lands_on_its_position(am):
    page, errors = am
    before = _ids(page)
    _focus_icon(page, 0)
    page.keyboard.press("Enter")
    page.keyboard.press("Shift+Tab")
    assert page.evaluate(_ACTIVE)["action"] == "silence"
    page.keyboard.press("Enter")
    after = _ids(page)
    assert before[0] not in after and len(after) == len(before) - 1, (before, after)
    a = page.evaluate(_ACTIVE)
    assert a["item"] == after[0] and a["index"] == 0 and a["fv"] is True, a
    assert not errors, errors


def test_repaint_keeps_a_focused_icon_focused(am):
    page, errors = am
    before = _ids(page)
    _focus_icon(page, 3)
    assert page.evaluate(_REBUILD) is True
    page.wait_for_timeout(50)
    a = page.evaluate(_ACTIVE)
    assert a["old"] is False and a["item"] == before[3] and a["fv"] is True, a
    # And the next Enter acts on the restored icon.
    page.keyboard.press("Enter")
    assert _radial(page)["vis"] == "visible"
    assert not errors, errors


def test_repaint_never_pulls_focus_off_the_view_trigger(am):
    page, errors = am
    page.locator("#view-trigger").focus()
    assert page.evaluate(_REBUILD) is True
    page.wait_for_timeout(50)
    assert page.evaluate("() => document.activeElement && document.activeElement.id") == "view-trigger"
    assert not errors, errors


def test_right_click_ring_moves_no_focus_on_escape(am):
    page, errors = am
    page.locator("#view-trigger").focus()
    box = page.locator(ICON).nth(0).bounding_box()
    # dispatch the contextmenu event alone (no mousedown), so the trigger
    # keeps focus and any move is the ring's own doing.
    page.locator(ICON).nth(0).dispatch_event(
        "contextmenu", {"clientX": box["x"] + 10, "clientY": box["y"] + 10, "bubbles": True, "cancelable": True}
    )
    assert _radial(page)["vis"] == "visible"
    # A right-click on the ring itself is cancelled and goes no further (no
    # browser menu, no overlay hide menu behind it); the ring stays up.
    on_ring = page.evaluate(
        "() => { let reached = false; const mark = () => { reached = true; };"
        " document.addEventListener('contextmenu', mark);"
        " const w = document.querySelector('#rc-item-radial .rc-radial-wedge[data-action=\"keep\"]');"
        " const e = new MouseEvent('contextmenu', { bubbles: true, cancelable: true });"
        " w.dispatchEvent(e); document.removeEventListener('contextmenu', mark);"
        " return { prevented: e.defaultPrevented, reached }; }"
    )
    assert on_ring == {"prevented": True, "reached": False}, on_ring
    assert _radial(page)["vis"] == "visible"
    page.keyboard.press("Escape")
    assert _radial(page)["vis"] == "hidden"
    assert page.evaluate("() => document.activeElement && document.activeElement.id") == "view-trigger"
    assert not errors, errors


@pytest.mark.parametrize(
    ("size", "query"),
    [((1920, 920), ""), ((923, 1280), ""), ((1920, 920), "&overlay=1")],
    ids=["dashboard-1920", "companion-923", "overlay-1920"],
)
def test_icon_ring_and_wedge_ring_draw_with_contrast(mock_server, pw_browser, size, query):
    ctx, page, errors = _open(pw_browser, mock_server, size=size, query=query)
    try:
        _focus_icon(page, 1)
        icon = (
            page.locator(ICON)
            .nth(1)
            .evaluate(
                "el => {" + _CONTRAST_JS + " const cs = getComputedStyle(el);"
                " const m = cs.boxShadow.match(/^(.*?)\\s+0px\\s+0px\\s+0px\\s+2px/);"
                " const ring = m ? _rgba(m[1]) : null;"
                " const bg = _surface(el.parentElement);"
                " return { fv: el.matches(':focus-visible'), shadow: cs.boxShadow, outline: cs.outlineStyle,"
                " ratio: ring ? _ratio(ring, bg) : 0 }; }"
            )
        )
        assert icon["fv"] is True and icon["outline"] == "none", icon
        assert icon["ratio"] >= 3, icon
        page.keyboard.press("Enter")
        wedge = page.evaluate(
            "() => {" + _CONTRAST_JS + " const el = document.activeElement; const cs = getComputedStyle(el);"
            " const r = el.getBoundingClientRect();"
            " return { action: el.getAttribute('data-action'), fv: el.matches(':focus-visible'),"
            " style: cs.outlineStyle, width: cs.outlineWidth, offset: cs.outlineOffset, color: cs.outlineColor,"
            " ratio: _ratio(_rgba(cs.outlineColor), _surface(el)),"
            " inView: r.left >= 0 && r.top >= 0 && r.right <= innerWidth && r.bottom <= innerHeight }; }"
        )
        assert wedge["action"] == "earlier" and wedge["fv"] is True, wedge
        assert (wedge["style"], wedge["width"], wedge["offset"], wedge["color"]) == (
            "solid",
            "2px",
            "1px",
            "rgb(102, 204, 255)",
        ), wedge
        assert wedge["ratio"] >= 3 and wedge["inView"] is True, wedge
        assert not errors, errors
    finally:
        page.close()
        ctx.close()
