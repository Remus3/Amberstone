"""
tests/snapshot_panels/test_pointer_controls_keyboard_reach_s144u733.py
Anything the dashboard draws with a pointer cursor can be reached from the
keyboard, on every ui_mock page (s144 lane uiux, S144-U-733).

Why a cross-page pin: every mouse-only control this program has fixed was
found one surface at a time - the History SESSIONS rows (S144-U-342), the
champ select summoner spells, bench, counters and pick / ban cells, the Home
recent cards, the Replay match rows, the Active Match defence tiles
(S144-U-598) - each a bare element with a click listener and a pointer
cursor that Tab never reached. Each fix carries its own surface pin; nothing
caught the NEXT one. This file reads the rendered page instead of a list of
known controls: a pointer cursor is the page telling a mouse user "this is a
control", so a keyboard user must be able to reach it too.

Contract, ui_mock, headless Chromium at the 1920x920 baseline, over the
header chrome plus the active view root (#home-overlay for Home, else
#view-<view>) of the 28 pages below:
  - every displayed element whose computed cursor is "pointer" is itself
    focusable (a native control, a link with an href, a label, a summary, or
    tabindex >= 0), or sits inside one;
  - an element that only inherits its pointer from a pointer parent is
    judged once, at that parent;
  - a pointer element that wraps a focusable control is left to that
    control (a card whose button is the keyboard path), a named limit of
    this pin, not a ruling that such a card is fine.
Non-vacuity: every page measures at least one pointer element (the header
chrome always holds 4), every view but the five TFT ones holds at least one
of its own, and two positive controls prove the reader flags a mouse-only
element: an injected pointer div, and the S144-U-342 defect replayed (a
History session row stripped of its role and tabindex).

Measured on this branch with this reader (s144 cycle 683): 0 mouse-only
elements on every page. Pointer elements judged per view: Home 47, Session
30, History 40, Lobby 23, champ select 16 / 32 / 14 (SR / ARAM / Arena),
every League Active Match and Post Game Review 7, Replay 12, Build Insights
15, User Builds 11, Settings 59, the bare historical PGR 1; the TFT Active
Match and TFT Post Game Review views draw none of their own.
"""
import pytest

from tests.snapshot_panels.conftest import _WS_STUB

PAGES = [
    ("home", "/?ui_mock=1#home", 1),
    ("session", "/?ui_mock=1#session", 1),
    ("history", "/?ui_mock=1#history", 1),
    ("lobby", "/?ui_mock=1#lobby", 1),
    ("champ-select-sr", "/?ui_mock=1&mode=sr#champ-select", 1),
    ("champ-select-aram", "/?ui_mock=1&mode=aram#champ-select", 1),
    ("champ-select-arena", "/?ui_mock=1&mode=arena#champ-select", 1),
    ("active-match-sr", "/?ui_mock=1&mode=sr#active-match", 1),
    ("active-match-aram", "/?ui_mock=1&mode=aram#active-match", 1),
    ("active-match-arena", "/?ui_mock=1&mode=arena#active-match", 1),
    ("active-match-arena-live", "/?ui_mock=1&mode=arena_live#active-match", 1),
    ("active-match-complete", "/?ui_mock=1&mode=complete#active-match", 1),
    ("active-match-mayhem", "/?ui_mock=1&mode=mayhem#active-match", 1),
    ("active-match-brawl", "/?ui_mock=1&mode=brawl#active-match", 1),
    ("active-match-tft", "/?ui_mock=1&mode=tft#active-match", 0),
    ("active-match-tft-live", "/?ui_mock=1&mode=tft_live#active-match", 0),
    ("active-match-tft-round", "/?ui_mock=1&mode=tft_round#active-match", 0),
    ("last-match-sr", "/?ui_mock=1&mode=sr#last-match", 1),
    ("last-match-aram", "/?ui_mock=1&mode=aram#last-match", 1),
    ("last-match-arena", "/?ui_mock=1&mode=arena#last-match", 1),
    ("last-match-brawl", "/?ui_mock=1&mode=brawl#last-match", 1),
    ("last-match-tft", "/?ui_mock=1&mode=tft#last-match", 0),
    ("last-match-tft-merged", "/?ui_mock=1&mode=tft_merged#last-match", 0),
    ("replay", "/?ui_mock=1#replay", 1),
    ("build-insights", "/?ui_mock=1#build-insights", 1),
    ("user-builds", "/?ui_mock=1#user-builds", 1),
    ("settings", "/?ui_mock=1#settings", 1),
    ("historical-pgr", "/?ui_mock=1#historical-pgr", 1),
]

# Returns {view, roots, pointer, inView, mouse}. A root is the header chrome
# and the active view root; Home has no #view-home, its root is #home-overlay.
_MEASURE = """() => {
  const FOC = 'a[href],button,input,select,textarea,summary,label,'
    + '[tabindex]:not([tabindex="-1"]),[contenteditable="true"]';
  const shown = (e) => { const cs = getComputedStyle(e);
    const r = e.getBoundingClientRect();
    return cs.display !== 'none' && cs.visibility !== 'hidden'
      && r.width > 0 && r.height > 0; };
  const ptr = (e) => !!e && getComputedStyle(e).cursor === 'pointer';
  const v = document.body.dataset.view;
  const viewRoot = v === 'home' ? document.getElementById('home-overlay')
    : document.getElementById('view-' + v);
  const roots = [document.querySelector('body > header'), viewRoot]
    .filter(Boolean);
  let pointer = 0, inView = 0;
  const mouse = [];
  for (const root of roots) {
    for (const e of root.querySelectorAll('*')) {
      if (!ptr(e) || !shown(e)) continue;
      const p = e.parentElement;
      // Inherited pointer: judged once, at the pointer parent.
      if (p && p !== root && ptr(p) && !p.matches(FOC)) continue;
      pointer += 1;
      if (root === viewRoot) inView += 1;
      if (e.matches(FOC) || e.closest(FOC)) continue;
      if (e.querySelector(FOC)) continue;
      mouse.push({tag: e.tagName, id: e.id,
                  cls: String(e.className).slice(0, 60),
                  role: e.getAttribute('role'),
                  text: (e.innerText || e.getAttribute('title') || '')
                    .trim().slice(0, 40)});
    }
  }
  return {view: v, roots: roots.length, viewRoot: !!viewRoot, pointer,
          inView, mouse};
}"""


def _open(pw_browser, mock_server, query):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    # Deterministic: no live minimap crop and no vision answer.
    page.route("**/api/minimap-crop*", lambda r: r.fulfill(status=404, body=""))
    page.route("**/api/vision-state*", lambda r: r.fulfill(
        status=503, content_type="application/json", body="{}"))
    page.goto(mock_server.url + query, wait_until="domcontentloaded",
              timeout=15_000)
    want = query.rsplit("#", 1)[1]
    page.wait_for_function(f"() => document.body.dataset.view === '{want}'",
                           timeout=10_000)
    # Let the ui_mock fetches land and the panels fill.
    page.wait_for_timeout(1200)
    page.evaluate("() => new Promise((r) => requestAnimationFrame("
                  "() => requestAnimationFrame(() => r())))")
    return ctx, page


@pytest.mark.parametrize(("name", "query", "min_in_view"), PAGES,
                         ids=[p[0] for p in PAGES])
def test_every_pointer_element_is_keyboard_reachable(
        name, query, min_in_view, mock_server, pw_browser):
    ctx, page = _open(pw_browser, mock_server, query)
    try:
        m = page.evaluate(_MEASURE)
    finally:
        page.close()
        ctx.close()
    assert m["viewRoot"] and m["roots"] == 2, (name, m)
    assert m["pointer"] >= 1, (name, "reader saw no pointer element", m)
    assert m["inView"] >= min_in_view, (name, m)
    assert m["mouse"] == [], (
        f"{name}: pointer-cursor elements Tab never reaches: {m['mouse'][:6]}")


def test_reader_flags_an_injected_mouse_only_element(mock_server, pw_browser):
    ctx, page = _open(pw_browser, mock_server, "/?ui_mock=1#settings")
    try:
        before = page.evaluate(_MEASURE)
        page.evaluate(
            "() => { const d = document.createElement('div');"
            " d.id = 'u733-probe'; d.textContent = 'click me';"
            " d.style.cursor = 'pointer';"
            " d.innerHTML += '<span>inherits</span>';"
            " document.getElementById('view-settings').appendChild(d); }")
        after = page.evaluate(_MEASURE)
    finally:
        page.close()
        ctx.close()
    assert before["mouse"] == [], before["mouse"]
    # Flagged once, at the div; its inheriting span is not a second hit.
    assert [x["id"] for x in after["mouse"]] == ["u733-probe"], after["mouse"]
    assert after["pointer"] == before["pointer"] + 1, (before, after)


def test_reader_flags_the_s144u342_session_row_shape(mock_server, pw_browser):
    """The History SESSIONS row before S144-U-342: a pointer <li> with a click
    listener, no role and no tabindex. Stripping the fix off one live row must
    turn this pin red for that row and no other."""
    ctx, page = _open(pw_browser, mock_server, "/?ui_mock=1#history")
    try:
        page.wait_for_selector("#history-session-list .history-session-row",
                               timeout=10_000)
        before = page.evaluate(_MEASURE)
        page.evaluate(
            "() => { const r = document.querySelector("
            "'#history-session-list .history-session-row');"
            " r.removeAttribute('tabindex'); r.removeAttribute('role');"
            " r.id = 'u733-row'; }")
        after = page.evaluate(_MEASURE)
    finally:
        page.close()
        ctx.close()
    assert before["mouse"] == [], before["mouse"]
    assert [x["id"] for x in after["mouse"]] == ["u733-row"], after["mouse"]
