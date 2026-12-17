"""
tests/snapshot_panels/test_timer_repaint_keeps_focus_and_popups_s144u735.py
S144-U-735 (s144 uiux): no dashboard timer takes a keyboard user's place
away - pinned across every ui_mock page at once.

Why a cross-page pin: every timer-repaint focus loss this program fixed was
found one host at a time - the champ select counters (S144-U-322), P&B cells
(S144-U-320), summoner-spell edit (S144-U-323), build chooser (RM-971), the
Home RECENT cards (S144-U-734) - each pinned on its own surface. Nothing caught
the NEXT host. This file reads the rendered page instead of a list of known
hosts: whatever a timer destroys, a keyboard user resting on it keeps focus.

Two contracts, ui_mock, headless Chromium, Playwright clock, over the header
chrome plus the active view root (#home-overlay for Home, else #view-<view>):

  1. REPAINT. A MutationObserver records every focusable control a timer
     removes in 32 s of page clock; each such control KIND (tag plus first
     class, or its id) is then focused, up to its first two instances, and the
     clock run 22 s on a freshly loaded page (champ select stops repainting
     about a minute in, so a shared page would test outside the window).
     When the focused node was destroyed, focus must not fall to <body>: it
     must sit on the rebuilt control of the same kind at the same place in
     the list, with the same label. Every discovered kind must be caught
     destroyed while focused at least once.
  2. POPUPS. Every displayed disclosure (an [aria-expanded] trigger or a
     <summary>; the first of each kind; a classless one is kinded by its
     role / aria-haspopup / data-* attribute names) opened from the keyboard is still open
     after 32 s of page clock, and focus has not fallen to <body>.

Widths: every page at the 1920x920 baseline; the four pages a timer repaints
(Home, champ select SR / ARAM / Arena) again at 360 wide, where the reflowed
layout draws the same hosts.

Non-vacuity: the four repaint pages must each be measured destroying their
named kinds (REPAINT_PAGES), and every kind is proven on a focused node; every
page opens at least the header view menu, and the
pages below name their own disclosure kinds; two positive controls prove the
readers fail - an injected button a timer replaces with no focus carry, and an
injected disclosure a timer closes - while the same injections WITH a carry /
without the closing timer pass.

Measured on this branch with these readers (s144 cycle 685): 0 lost focus,
0 closed popups. Timer-destroyed kinds: Home .home-recent-card (none since
S144-U-987: a still tick no longer rebuilds the cards); champ select
SR #csv-lock-btn, .csv-summspell-edit, .csv-build-path-row,
#csv-rune-save-default; ARAM the same plus .csv-bench-cell and .csv-build-row;
Arena .csv-build-path-row and #csv-rune-save-default. No other ui_mock page
destroys a focusable control on a timer.
"""
import pytest

from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_pointer_controls_keyboard_reach_s144u733 import (
    PAGES as _U733_PAGES,
)

PAGES = [(name, query) for name, query, _ in _U733_PAGES]
# The pages a timer repaints, and the focusable kinds each must be measured
# destroying (the s144 cycle 685 floor; a new kind is welcome, a lost one is
# a reader that stopped seeing the repaint).
# S144-U-987: Home's 20 s tick no longer rebuilds the RECENT cards when its
# rows did not change (it re-asked for every portrait and item icon), so a
# still ui_mock feed destroys no Home control: its floor is empty, and the
# page stays in the 360 sweep so a future Home repaint is still caught. The
# changed-rows rebuild keeps focus: test_home_recent_card_focus_across_
# refresh_s144u734.py.
REPAINT_PAGES = {
    "home": set(),
    "champ-select-sr": {"#csv-lock-btn", "#csv-rune-save-default",
                        "button.csv-summspell-edit", "div.csv-build-path-row"},
    "champ-select-aram": {"#csv-lock-btn", "#csv-rune-save-default",
                          "button.csv-summspell-edit", "div.csv-bench-cell",
                          "div.csv-build-row"},
    "champ-select-arena": {"#csv-rune-save-default", "div.csv-build-path-row"},
}
# The Active Match build-order strip: the next buy, then the classless items
# (S144-U-751: every WP-D1 item card icon carries data-item-tip).
_BUILD_ORDER = {"div.bm-next",
                "div[aria-haspopup][data-item-tip][data-radial-item]"
                "[data-radial-name][role]"}
# Disclosure kinds a page must open beyond the header view menu.
OWN_POPUPS = {
    "lobby": {"#lv-lane-primary", "#lv-lane-secondary", "#lv-mode-trigger"},
    "champ-select-sr": {"button.csv-summspell-edit"},
    "champ-select-aram": {"button.csv-summspell-edit"},
    "active-match-sr": _BUILD_ORDER,
    "active-match-aram": _BUILD_ORDER,
    "active-match-arena": _BUILD_ORDER,
    "active-match-mayhem": _BUILD_ORDER,
    "last-match-sr": {"summary.lm-hero-stats-summary"},
    "last-match-aram": {"summary.lm-hero-stats-summary"},
    "last-match-arena": {"summary.lm-hero-stats-summary"},
    "last-match-brawl": {"summary.lm-hero-stats-summary"},
}

# Shared page-side helpers: the two roots, a control's KIND selector, shown.
_LIB = """
  window.__u735 = window.__u735 || {};
  const L = window.__u735;
  L.FOC = 'a[href],button,input,select,textarea,summary,'
    + '[tabindex]:not([tabindex="-1"])';
  L.roots = () => { const v = document.body.dataset.view;
    const vr = v === 'home' ? document.getElementById('home-overlay')
      : document.getElementById('view-' + v);
    return [document.querySelector('body > header'), vr].filter(Boolean); };
  // A classless control (the Active Match build-order items) is kinded by
  // its role / aria-haspopup / data-* attribute NAMES, never a bare tag.
  L.kind = (e) => { if (e.id) return '#' + CSS.escape(e.id);
    const t = e.tagName.toLowerCase();
    if (e.classList.length) return t + '.' + CSS.escape(e.classList[0]);
    return t + [...e.attributes].map((a) => a.name)
      .filter((n) => n.startsWith('data-') || n === 'role'
        || n === 'aria-haspopup').sort().map((n) => '[' + n + ']').join('');
  };
  L.shown = (e) => { const cs = getComputedStyle(e);
    const r = e.getBoundingClientRect();
    return cs.display !== 'none' && cs.visibility !== 'hidden'
      && r.width > 0 && r.height > 0; };
  L.inRoots = (e) => L.roots().some((r) => r.contains(e));
  L.all = (k) => [...document.querySelectorAll(k)]
    .filter((e) => L.inRoots(e) && L.shown(e));
  L.label = (e) => (e.getAttribute('aria-label') || e.textContent || '')
    .replace(/\\s+/g, ' ').trim().slice(0, 60);
"""

_WATCH = "() => {" + _LIB + """
  L.removed = new Set();
  L.mo = new MutationObserver((ms) => { for (const m of ms) {
    for (const n of m.removedNodes) { if (n.nodeType !== 1) continue;
      const list = n.matches(L.FOC) ? [n] : [...n.querySelectorAll(L.FOC)];
      for (const e of list) L.removed.add(L.kind(e)); } } });
  for (const r of L.roots()) L.mo.observe(r, {childList: true, subtree: true});
}"""

_STOP = """() => { const L = window.__u735; L.mo.disconnect();
  return [...L.removed].sort(); }"""

_FOCUS = "([k, i]) => {" + _LIB + """
  const e = L.all(k)[i]; if (!e) return null; e.focus();
  if (document.activeElement !== e) return null;
  L.f = e; return L.label(e); }"""

_AFTER = "([k, i]) => {" + _LIB + """
  const a = document.activeElement, list = L.all(k);
  return {destroyed: !L.f.isConnected, body: a === document.body,
          idx: list.indexOf(a), label: list.includes(a) ? L.label(a) : null,
          act: a.tagName + '.' + String(a.className).slice(0, 50)}; }"""

_TRIGGERS = "() => {" + _LIB + """
  const seen = new Set(), out = [];
  for (const r of L.roots()) for (const e of r.querySelectorAll(
      '[aria-expanded], summary')) {
    if (!L.shown(e)) continue; const k = L.kind(e);
    if (seen.has(k)) continue; seen.add(k); out.push(k); }
  return out; }"""

_OPEN_STATE = "(k) => {" + _LIB + """
  const e = L.all(k)[0]; const a = document.activeElement;
  const open = !e ? null : e.tagName === 'SUMMARY'
    ? !!(e.parentElement && e.parentElement.open)
    : e.getAttribute('aria-expanded') === 'true';
  return {found: !!e, open, body: a === document.body,
          act: a.tagName + '.' + String(a.className).slice(0, 50)}; }"""


def _tick(page, seconds):
    """Run the page clock SECONDS, letting fetches and frames land."""
    for _ in range(seconds):
        page.clock.run_for(1000)
        page.wait_for_timeout(30)
    page.wait_for_timeout(150)


def _open(pw_browser, mock_server, query, width=1920):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": width, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    # Deterministic: no live minimap crop and no vision answer.
    page.route("**/api/minimap-crop*", lambda r: r.fulfill(status=404, body=""))
    page.route("**/api/vision-state*", lambda r: r.fulfill(
        status=503, content_type="application/json", body="{}"))
    page.clock.install()
    page.goto(mock_server.url + query, wait_until="domcontentloaded",
              timeout=15_000)
    want = query.rsplit("#", 1)[1]
    page.wait_for_function(f"() => document.body.dataset.view === '{want}'",
                           timeout=10_000)
    for _ in range(6):
        page.clock.run_for(500)
        page.wait_for_timeout(100)
    page.mouse.move(0, 0)
    page.keyboard.press("Shift")  # keyboard modality, as a Tab user has
    return ctx, page, errors


def _close(ctx, page, errors):
    page.close()
    ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"


def _repaint_sweep(fresh):
    """Return (kinds a timer destroyed, proven checks, lost-focus findings).
    FRESH() returns (ctx, page, errors) for a newly loaded page: discovery runs
    on one, and every focus check on its own, so each check starts inside the
    page's repaint window (champ select stops repainting about a minute in)."""
    ctx, page, errors = fresh()
    try:
        page.evaluate(_WATCH)
        _tick(page, 32)
        kinds = page.evaluate(_STOP)
    finally:
        _close(ctx, page, errors)
    proven, lost = [], []
    for k in kinds:
        for i in range(2):
            ctx, page, errors = fresh()
            try:
                label = page.evaluate(_FOCUS, [k, i])
                if label is None:
                    continue
                _tick(page, 22)
                r = page.evaluate(_AFTER, [k, i])
            finally:
                _close(ctx, page, errors)
            if not r["destroyed"]:
                continue
            proven.append((k, i, label))
            if r["body"] or r["idx"] != i or r["label"] != label:
                lost.append({"kind": k, "i": i, "was": label, **r})
    return kinds, proven, lost


def _popup_sweep(page, reopen):
    """Open each disclosure kind from the keyboard, run 32 s, read it back.
    Return (opened kinds, findings). REOPEN() gives a fresh page when a
    disclosure will not close, so one never shadows the next."""
    opened, bad = [], []
    for k in page.evaluate(_TRIGGERS):
        if page.evaluate(_FOCUS, [k, 0]) is None:
            bad.append({"kind": k, "why": "trigger not focusable"})
            continue
        if page.evaluate(_OPEN_STATE, k)["open"]:
            # Open on arrival (the picked Comp Book row, whose Hide works
            # since S144-U-861): close it first, so Enter opens it.
            page.keyboard.press("Enter")
            page.wait_for_timeout(150)
            if page.evaluate(_OPEN_STATE, k)["open"]:
                bad.append({"kind": k, "why": "Enter did not close it"})
                continue
            page.evaluate(_FOCUS, [k, 0])
        page.keyboard.press("Enter")
        page.wait_for_timeout(150)
        before = page.evaluate(_OPEN_STATE, k)
        if not before["open"]:
            bad.append({"kind": k, "why": "Enter did not open it", **before})
            continue
        opened.append(k)
        _tick(page, 32)
        after = page.evaluate(_OPEN_STATE, k)
        if not after["open"] or after["body"]:
            bad.append({"kind": k, "why": "a timer took it away", **after})
        page.keyboard.press("Escape")
        page.wait_for_timeout(100)
        if page.evaluate(_OPEN_STATE, k)["open"]:
            page.evaluate(_FOCUS, [k, 0])
            page.keyboard.press("Enter")
            page.wait_for_timeout(100)
        if page.evaluate(_OPEN_STATE, k)["open"]:
            page = reopen()
    return opened, bad


_CASES = [(n, q, 1920) for n, q in PAGES] + [
    (n, q, 360) for n, q in PAGES if n in REPAINT_PAGES]


@pytest.mark.parametrize(("name", "query", "width"), _CASES,
                         ids=[f"{c[0]}-{c[2]}" for c in _CASES])
def test_a_timer_repaint_never_drops_keyboard_focus(
        name, query, width, mock_server, pw_browser):
    kinds, proven, lost = _repaint_sweep(
        lambda: _open(pw_browser, mock_server, query, width))
    assert set(kinds) >= REPAINT_PAGES.get(name, set()), (name, width, kinds)
    # Every kind a timer destroyed was caught destroyed while focused.
    assert {p[0] for p in proven} == set(kinds), (name, width, kinds, proven)
    assert lost == [], (
        f"{name} @{width}: a timer repaint dropped keyboard focus: {lost[:4]}")


@pytest.mark.parametrize(("name", "query"), PAGES, ids=[p[0] for p in PAGES])
def test_an_open_disclosure_survives_the_timers(
        name, query, mock_server, pw_browser):
    held = {}

    def reopen():
        _close(held["ctx"], held["page"], held["errors"])
        held["ctx"], held["page"], held["errors"] = _open(
            pw_browser, mock_server, query)
        return held["page"]

    held["ctx"], held["page"], held["errors"] = _open(
        pw_browser, mock_server, query)
    try:
        opened, bad = _popup_sweep(held["page"], reopen)
    finally:
        _close(held["ctx"], held["page"], held["errors"])
    assert "#view-trigger" in opened, (name, opened, bad)
    assert OWN_POPUPS.get(name, set()) <= set(opened), (name, opened, bad)
    assert bad == [], f"{name}: {bad[:4]}"


# A button a 5 s timer replaces. CARRY re-focuses the new one when the old one
# held focus (the pattern every fixed host uses); without it focus falls away.
_INJECT_REPAINT = """(carry) => { const host = document.createElement('div');
  host.id = 'u735-host'; document.getElementById('view-settings')
    .prepend(host);
  const paint = () => { const had = document.activeElement
      && host.contains(document.activeElement);
    host.innerHTML = '<button class="u735-probe">probe</button>';
    if (carry && had) host.firstChild.focus(); };
  paint(); setInterval(paint, 5000); }"""

# A disclosure; CLOSER adds a 5 s timer that collapses it.
_INJECT_POPUP = """(closer) => { const b = document.createElement('button');
  b.className = 'u735-disc'; b.textContent = 'probe';
  b.setAttribute('aria-expanded', 'false');
  b.addEventListener('click', () => b.setAttribute('aria-expanded',
    b.getAttribute('aria-expanded') === 'true' ? 'false' : 'true'));
  document.getElementById('view-settings').prepend(b);
  if (closer) setInterval(() => b.setAttribute('aria-expanded', 'false'),
    5000); }"""


@pytest.mark.parametrize("carry", [False, True], ids=["no-carry", "carry"])
def test_repaint_reader_flags_a_dropped_focus(carry, mock_server, pw_browser):
    def fresh():
        ctx, page, errors = _open(pw_browser, mock_server,
                                  "/?ui_mock=1#settings")
        page.evaluate(_INJECT_REPAINT, carry)
        return ctx, page, errors

    kinds, proven, lost = _repaint_sweep(fresh)
    assert "button.u735-probe" in kinds, kinds
    assert ("button.u735-probe", 0, "probe") in proven, proven
    flagged = [x["kind"] for x in lost]
    assert flagged == ([] if carry else ["button.u735-probe"]), lost


@pytest.mark.parametrize("closer", [True, False], ids=["closer", "no-closer"])
def test_popup_reader_flags_a_timer_that_closes(
        closer, mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, "/?ui_mock=1#settings")
    try:
        page.evaluate(_INJECT_POPUP, closer)
        opened, bad = _popup_sweep(page, lambda: page)
    finally:
        _close(ctx, page, errors)
    assert "button.u735-disc" in opened, (opened, bad)
    flagged = [x["kind"] for x in bad]
    assert flagged == (["button.u735-disc"] if closer else []), bad
