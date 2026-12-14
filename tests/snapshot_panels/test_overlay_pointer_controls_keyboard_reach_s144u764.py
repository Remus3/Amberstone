"""
tests/snapshot_panels/test_overlay_pointer_controls_keyboard_reach_s144u764.py
Anything the in-game overlay draws with a pointer cursor can be reached from
the keyboard (s144 lane uiux, S144-U-764).

Why: S144-U-733 pinned this contract on every ui_mock DASHBOARD page; the
overlay (?overlay=1) is the other keyboard surface (S144-U-736..739 made its
launcher menu and DS controls pane keyboard-operable, S144-U-763 gave every
Tab stop a ring) and nothing read the overlay for a control a mouse user is
shown and a keyboard user is not.

Contract, headless Chromium at 1920x1080, the real overlay page fed one live
envelope per game family (SR, ARAM, Arena, Mayhem from the ui_mock Active
Match fixtures, TFT from the recorded overlay feed), the launcher menu open
(the tap the rc-shell delivers), over the whole body:
  - every displayed element whose computed cursor is "pointer" is itself
    focusable (a native control, a link with an href, a label, a summary, or
    tabindex >= 0), or sits inside one;
  - an element that only inherits its pointer from a pointer parent is
    judged once, at that parent;
  - a pointer element that wraps a focusable control is left to that
    control, a named limit of this pin (the S144-U-733 rule).
Plus the keyboard path itself: Tab reaches a named launcher button that
says whether its menu is open (aria-expanded, aria-controls), Enter opens
the menu, the next Tab lands on a menu control, Space shuts it.

Non-vacuity: each League family measures at least 30 pointer elements and
TFT at least 4, and an injected pointer div proves the reader flags a
mouse-only element.

Measured before the fix (s144 cycle 711), all five families: with the menu
open 0 mouse-only elements (52 pointer elements League, 7 TFT); with it shut
exactly one, #w-launcher - the launcher square, the menu's only opener: a
div with a pointer cursor, a tap handler and no role, tabindex or key
handler, so a keyboard user in ACTIVE could walk the open menu but never
open it. After: 0 mouse-only in all ten cases (55 / 35 League, 10 / 4 TFT;
the three icon bars now count, inside the button). The square stays the
pointer target (tap vs drag); its icon, which fills it, is the button,
because the square holds the menu and a button's children are
presentational.
"""
import json
import pathlib

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_ROOT = pathlib.Path(__file__).resolve().parents[2]
_UI_MOCK = _ROOT / "web" / "data" / "ui_mock"
_FIXTURES = pathlib.Path(__file__).resolve().parent / "fixtures"

LEAGUE = {"sr": "active_match_sr", "aram": "active_match_aram",
          "arena": "active_match_arena", "mayhem": "active_match_aram_mayhem"}
FAMILIES = [*LEAGUE, "tft"]
FLOOR = {**{f: 30 for f in LEAGUE}, "tft": 4}

_NO_MOTION = ("*,*::before,*::after{transition:none!important;"
              "animation:none!important}")

# Returns {pointer, mouse}.
_MEASURE = """() => {
  const FOC = 'a[href],button,input,select,textarea,summary,label,'
    + '[tabindex]:not([tabindex="-1"]),[contenteditable="true"]';
  const shown = (e) => { const cs = getComputedStyle(e);
    const r = e.getBoundingClientRect();
    return cs.display !== 'none' && cs.visibility !== 'hidden'
      && r.width > 0 && r.height > 0; };
  const ptr = (e) => !!e && getComputedStyle(e).cursor === 'pointer';
  const root = document.body;
  let pointer = 0;
  const mouse = [];
  for (const e of root.querySelectorAll('*')) {
    if (!ptr(e) || !shown(e)) continue;
    if (e.closest('[inert]')) continue;
    const p = e.parentElement;
    if (p && p !== root && ptr(p) && !p.matches(FOC)) continue;
    pointer += 1;
    if (e.matches(FOC) || e.closest(FOC)) continue;
    if (e.querySelector(FOC)) continue;
    mouse.push({tag: e.tagName, id: e.id,
                cls: String(e.className).slice(0, 60),
                role: e.getAttribute('role'),
                text: (e.innerText || e.getAttribute('title') || '')
                  .trim().slice(0, 40)});
  }
  return {pointer, mouse};
}"""


def _envelope(family):
    if family == "tft":
        return json.loads((_FIXTURES / "tft_overlay_feed.json")
                          .read_text(encoding="utf-8"))
    d = json.loads((_UI_MOCK / f"{LEAGUE[family]}.json")
                   .read_text(encoding="utf-8"))
    return {"mode_key": d["mode"], "coach": d["coach"],
            "liveclient": d["liveclient"], "lcu": {"phase": "InProgress"}}


_LIVE = {f: "() => { const s = document.getElementById('am-sub');"
            " return !!s && s.textContent.indexOf('InProgress') >= 0; }"
         for f in LEAGUE}
_LIVE["tft"] = ("() => { const h = document.getElementById('ovt-hud');"
                " return !!h && !h.hidden; }")
_TAP_LAUNCHER = """() => { const el = document.querySelector('#w-launcher');
  if (!el) return false;
  const o = {clientX: 30, clientY: 30, pointerId: 1, bubbles: true,
             cancelable: true};
  el.dispatchEvent(new PointerEvent('pointerdown', o));
  el.dispatchEvent(new PointerEvent('pointerup', o)); return true; }"""
_MENU_OPEN = ("() => !!document.querySelector("
              "'#ovx-launcher-menu.ovx-menu-open .ovx-menu-row')")


def _open(pw_browser, mock_server, family, menu=True):
    env = _envelope(family)
    mock_server._store["data"] = env

    def stream(route):
        route.fulfill(status=200,
                      headers={"Content-Type": "text/event-stream",
                               "Cache-Control": "no-cache"},
                      body=f"retry: 500\ndata: {json.dumps(env)}\n\n")

    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 1080})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route("**/api/state-stream*", stream)
    page.goto(f"{mock_server.url}/?overlay=1",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function(
        "() => document.body.classList.contains('ovx-ready')",
        timeout=15_000)
    page.wait_for_function(_LIVE[family], timeout=15_000)
    page.add_style_tag(content=_NO_MOTION)
    if menu:
        assert page.evaluate(_TAP_LAUNCHER), "the launcher must mount"
        page.wait_for_function(_MENU_OPEN, timeout=5_000)
    page.wait_for_timeout(600)
    return ctx, page, errors


@pytest.mark.parametrize("menu", [True, False], ids=["menu-open", "menu-shut"])
@pytest.mark.parametrize("family", FAMILIES)
def test_every_overlay_pointer_element_is_keyboard_reachable(
        family, menu, mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, family, menu)
    try:
        m = page.evaluate(_MEASURE)
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"
    assert m["pointer"] >= FLOOR[family], (family, m)
    assert m["mouse"] == [], (
        f"{family}: overlay pointer-cursor elements Tab never reaches: "
        f"{m['mouse'][:10]} (pointer total {m['pointer']})")


# Tab from the top of the page until the launcher button holds focus.
_TAB_TO_LAUNCHER_LIMIT = 400


def _tab_to_launcher(page):
    page.evaluate("() => { if (document.activeElement) "
                  "document.activeElement.blur(); }")
    for i in range(_TAB_TO_LAUNCHER_LIMIT):
        page.keyboard.press("Tab")
        if page.evaluate("() => !!document.activeElement && document."
                         "activeElement.matches('#w-launcher .ovx-launcher-icon')"):
            return i + 1
    return None


_STATE = """() => { const b = document.querySelector('#w-launcher .ovx-launcher-icon');
  const m = document.getElementById('ovx-launcher-menu');
  const a = document.activeElement;
  return {role: b && b.getAttribute('role'), name: b && b.getAttribute('aria-label'),
          controls: b && b.getAttribute('aria-controls'),
          expanded: b && b.getAttribute('aria-expanded'),
          open: !!m && m.classList.contains('ovx-menu-open'),
          onButton: a === b, inMenu: !!m && m.contains(a),
          ctl: a && a.getAttribute('data-ovx-ctl')}; }"""


@pytest.mark.parametrize("family", ["sr", "tft"])
def test_the_launcher_menu_opens_and_shuts_from_the_keyboard(
        family, mock_server, pw_browser):
    """The launcher square was the menu's only opener and Tab never reached it:
    a keyboard user in ACTIVE could walk the open menu (S144-U-736..738) but
    could not open it. Tab now reaches a named button that says whether the
    menu is open; Enter opens it, Tab walks on into it, Space shuts it."""
    ctx, page, errors = _open(pw_browser, mock_server, family, menu=False)
    try:
        tabs = _tab_to_launcher(page)
        shut = page.evaluate(_STATE)
        page.keyboard.press("Enter")
        opened = page.evaluate(_STATE)
        page.keyboard.press("Tab")
        walked = page.evaluate(_STATE)
        page.keyboard.press("Shift+Tab")
        page.keyboard.press(" ")
        closed = page.evaluate(_STATE)
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"
    assert tabs is not None, "Tab never reached the launcher button"
    assert shut["role"] == "button" and shut["name"], shut
    assert shut["controls"] == "ovx-launcher-menu", shut
    assert (shut["expanded"], shut["open"]) == ("false", False), shut
    assert (opened["expanded"], opened["open"]) == ("true", True), opened
    assert opened["onButton"], ("Enter must leave focus on the button", opened)
    assert walked["inMenu"] and walked["ctl"], (
        "the next Tab must land on a menu control", walked)
    assert (closed["expanded"], closed["open"]) == ("false", False), closed
    assert closed["onButton"], closed


def test_reader_flags_an_injected_mouse_only_element(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, "sr", menu=False)
    try:
        before = page.evaluate(_MEASURE)
        page.evaluate(
            "() => { const d = document.createElement('div');"
            " d.id = 'u764-probe'; d.textContent = 'tap me';"
            " d.style.cssText = 'cursor:pointer;position:fixed;left:900px;"
            "top:500px;width:40px;height:40px';"
            " d.innerHTML += '<span>inherits</span>';"
            " document.body.appendChild(d); }")
        after = page.evaluate(_MEASURE)
    finally:
        page.close()
        ctx.close()
    assert before["mouse"] == [], before["mouse"]
    # Flagged once, at the div; its inheriting span is not a second hit.
    assert [x["id"] for x in after["mouse"]] == ["u764-probe"], after["mouse"]
    assert after["pointer"] == before["pointer"] + 1, (before, after)
