"""
tests/snapshot_panels/test_home_recent_card_focus_across_refresh_s144u734.py
S144-U-734 (s144 uiux): a Home RECENT card keeps keyboard focus across the
Home summary refresh.

THE DEFECT. web/js/main.js `_homeFetchAndRender` runs on a 20 s interval
(`_HOME.intervalMs`) and `_homeRenderRecent` empties #home-recent-list with
`innerHTML = ""` and builds fresh cards. Since S144-U-311 a card that opens
its match in History is a keyboard control (role=button, tabindex=0), so a
keyboard user resting on one lost it on the next tick: the focused node was
destroyed and focus fell to <body>. MEASURED headless (ui_mock, 1920x920,
Playwright clock run 22 s, s144 cycle 684): 3 of 3 cards LOST focus to
<body>. The same sweep over every ui_mock page found the champ select
"my pick" rebuilds (lock button, summoner-spell edit, build rows, ARAM bench)
already keep focus, 18 of 18; the Home recent list was the one timer-rebuilt
host that did not.

THE FIX. `_homeRenderRecent` snapshots the focused card's key (its match
timestamp, now stamped as data-match-ts, plus its position) before the
rebuild and re-focuses the card with that key after it, else the armed card
at the same position (a newer match pushed it down the list, or it left the
list). Focus that was not on a card is never moved (no focus steal), and an
unarmed card (no timestamp) is never a target. The canonical pattern is
web/js/lib/overlay_layout.js `_captureMenuFocus` / `_restoreMenuFocus`.

S144-U-987: a tick whose rows did not change no longer rebuilds the list at
all (it asked for every portrait and item icon again), so a still refresh
keeps the focused node itself; the restore below runs on a CHANGED payload.

WHAT IS MEASURED (headless Chromium, live DOM, never a grep):
  - live path, another row's KDA changes: each of the three cards, focused,
    survives a real refresh (the focused node is proven destroyed, so a
    repaint really ran) with focus on the rebuilt card for the same match,
    still :focus-visible;
  - ui_mock, a still refresh: the focused card is the same node, still
    focused (S144-U-987);
  - live path, a newer match arrives on top: focus follows the same match
    to its new position; the match then leaves the list: focus stays on the
    card at the old position;
  - focus outside the list (on <body>, or on a Home mode tab) is not moved
    into it by a refresh.
The routed live payloads reuse the ui_mock Home fixture's own rows
(champion, mode, kda, timestamp); no game data.
"""
import copy
import json
import re
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

ROOT = Path(__file__).resolve().parent.parent.parent
CARDS = "#home-recent-list .home-recent-card"
_HOME = json.loads(
    (ROOT / "web" / "data" / "ui_mock" / "home.json").read_text(encoding="utf-8")
)
_ROWS = _HOME["recent"][:3]

# Mark the focused card's node, so a later read can prove it was destroyed.
_MARK = """([sel, i]) => { const c = document.querySelectorAll(sel)[i];
  if (!c) return null; c.focus(); window.__u734 = c;
  return document.activeElement === c
    ? c.querySelector('.home-recent-champ').textContent : null; }"""

_READ = """(sel) => { const a = document.activeElement;
  const cards = [...document.querySelectorAll(sel)];
  return {destroyed: !!window.__u734 && !window.__u734.isConnected,
          body: a === document.body, idx: cards.indexOf(a),
          champ: cards.includes(a)
            ? a.querySelector('.home-recent-champ').textContent : null,
          ts: cards.includes(a) ? (a.dataset.matchTs || null) : null,
          fv: cards.includes(a) && a.matches(':focus-visible'),
          tab: a && a.classList && a.classList.contains('home-mode-tab')
            ? a.dataset.hmode : null,
          n: cards.length}; }"""


def _tick(page, seconds=22):
    """Run the page clock past one 20 s Home refresh, letting fetches land."""
    for _ in range(seconds):
        page.clock.run_for(1000)
        page.wait_for_timeout(40)
    page.wait_for_timeout(250)


def _open(pw_browser, mock_server, payloads=None):
    """ui_mock Home when PAYLOADS is None, else the live path with
    /api/home/summary answered from PAYLOADS["body"] (mutable per test)."""
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.clock.install()
    if payloads is not None:
        page.route(re.compile(r"/api/home/summary"), lambda r: r.fulfill(
            status=200, content_type="application/json",
            body=json.dumps(payloads["body"])))
        url = "/#home"
    else:
        url = "/?ui_mock=1&mode=sr#home"
    page.goto(mock_server.url + url, wait_until="domcontentloaded",
              timeout=15_000)
    page.wait_for_function("document.body.dataset.view === 'home'",
                           timeout=10_000)
    for _ in range(6):
        page.clock.run_for(500)
        page.wait_for_timeout(100)
    page.wait_for_function(
        f"document.querySelectorAll('{CARDS}').length === 3", timeout=10_000)
    page.mouse.move(0, 0)
    page.keyboard.press("Shift")  # keyboard modality for :focus-visible
    return ctx, page, errors


def _close(ctx, page, errors):
    page.close()
    ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"


def _payload(rows):
    body = copy.deepcopy(_HOME)
    body["recent"] = copy.deepcopy(rows)
    return body


def _newer(champion, minute):
    row = copy.deepcopy(_ROWS[1])
    row["champion"] = champion
    row["timestamp"] = f"2026-05-22 16:{minute:02d}:00"
    return row


def _bumped(rows, j):
    """ROWS with row J's KDA changed: the next tick must rebuild the list
    (S144-U-987: equal rows are not rebuilt), the order stays the same."""
    out = copy.deepcopy(rows)
    out[j]["kda"] = "1/1/1" if out[j]["kda"] != "1/1/1" else "2/2/2"
    return out


@pytest.mark.parametrize("i", [0, 1, 2])
def test_a_focused_card_keeps_focus_across_the_refresh(
        i, mock_server, pw_browser):
    payloads = {"body": _payload(_ROWS)}
    ctx, page, errors = _open(pw_browser, mock_server, payloads)
    try:
        champ = page.evaluate(_MARK, [CARDS, i])
        assert champ == _ROWS[i]["champion"], champ
        payloads["body"] = _payload(_bumped(_ROWS, (i + 1) % 3))
        _tick(page)
        r = page.evaluate(_READ, CARDS)
    finally:
        _close(ctx, page, errors)
    # Non-vacuity: the refresh really rebuilt the list.
    assert r["destroyed"], ("no repaint ran in the window", r)
    assert not r["body"], ("focus fell to <body> on the refresh", r)
    assert r["idx"] == i and r["champ"] == _ROWS[i]["champion"], r
    assert r["ts"] == _ROWS[i]["timestamp"], r
    assert r["fv"], ("the restored card lost its :focus-visible ring", r)


def test_focus_follows_its_match_then_holds_its_place(mock_server, pw_browser):
    payloads = {"body": _payload(_ROWS)}
    ctx, page, errors = _open(pw_browser, mock_server, payloads)
    try:
        assert page.evaluate(_MARK, [CARDS, 1]) == _ROWS[1]["champion"]
        # A newer match lands on top: the focused match moves to slot 2.
        payloads["body"] = _payload([_newer("Ashe", 40)] + _ROWS[:2])
        _tick(page)
        moved = page.evaluate(_READ, CARDS)
        # Two more land: the focused match leaves the list entirely.
        page.evaluate("() => { window.__u734 = document.activeElement; }")
        payloads["body"] = _payload(
            [_newer("Lux", 50), _newer("Garen", 45), _newer("Ashe", 40)])
        _tick(page)
        gone = page.evaluate(_READ, CARDS)
    finally:
        _close(ctx, page, errors)
    assert moved["destroyed"], ("no repaint ran", moved)
    assert moved["idx"] == 2 and moved["champ"] == _ROWS[1]["champion"], moved
    assert moved["ts"] == _ROWS[1]["timestamp"], moved
    assert gone["destroyed"], ("no repaint ran", gone)
    assert gone["idx"] == 2 and gone["champ"] == "Ashe", gone


def test_a_still_refresh_keeps_the_focused_card_itself(
        mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server)
    try:
        # A paint drawn before the champions index landed is redrawn once
        # with the resolved portrait ids; settle past it first.
        for _ in range(30):
            if page.evaluate("() => [...document.querySelectorAll("
                             "'#home-recent-list img.home-recent-img')]"
                             ".some((i) => (i.getAttribute('src') || '')"
                             ".endsWith('/Kaisa.png'))"):
                break
            page.clock.run_for(1000)
            page.wait_for_timeout(40)
        page.wait_for_timeout(250)
        assert page.evaluate(_MARK, [CARDS, 1]) == _ROWS[1]["champion"]
        _tick(page)
        r = page.evaluate(_READ, CARDS)
        held = page.evaluate("() => document.activeElement === window.__u734")
    finally:
        _close(ctx, page, errors)
    assert not r["destroyed"] and held, ("a still tick rebuilt the list", r)
    assert r["idx"] == 1 and r["fv"], r


def test_a_refresh_never_pulls_focus_into_the_list(mock_server, pw_browser):
    payloads = {"body": _payload(_ROWS)}
    ctx, page, errors = _open(pw_browser, mock_server, payloads)
    try:
        page.evaluate("(sel) => { window.__u734 = document.querySelector(sel);"
                      " document.activeElement.blur(); }", CARDS)
        payloads["body"] = _payload(_bumped(_ROWS, 0))
        _tick(page)
        idle = page.evaluate(_READ, CARDS)
        page.evaluate("() => document.querySelector("
                      "'.home-mode-tab[data-hmode=\"SR\"]').focus()")
        page.evaluate("(sel) => { window.__u734 = document.querySelector(sel); }",
                      CARDS)
        payloads["body"] = _payload(_ROWS)
        _tick(page)
        on_tab = page.evaluate(_READ, CARDS)
    finally:
        _close(ctx, page, errors)
    assert idle["destroyed"] and idle["body"] and idle["idx"] == -1, idle
    assert on_tab["destroyed"] and on_tab["tab"] == "SR", on_tab
    assert on_tab["idx"] == -1, on_tab
