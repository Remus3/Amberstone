"""
tests/snapshot_panels/test_history_session_row_keyboard.py
The History SESSIONS rows are keyboard controls (s144 lane uiux,
S144-U-342).

The History view lists the sessions of the picked scope in
#history-session-list; picking one fills the MATCHES card with that
session's matches, and a match row opens its archived Post Game Review.
web/js/main.js _historyFetchAndRender built each session row as a bare
<li class="history-session-row"> with a click listener only: no role, no
tabindex, no key handler. The shared header.css rule gives it a pointer
cursor and a hover border, so it reads as a control, but Tab never reached
it and Enter / Space did nothing. MEASURED headless before the fix
(/?ui_mock=1#history, the served fixture, 1920 x 920): 5 session rows,
every one tabIndex -1 with no role, Tab from the last scope tab skipped the
whole list - so from the keyboard the MATCHES card stayed on "SELECT A
SESSION" and no archived match could be opened by session.

RULING: a session row is role=button, tabindex=0, aria-pressed while it is
the session shown, named "<date>, <W-L>, <n> games, <duration> - show its
matches"; Enter / Space pick it like the click (Space does not scroll); it
draws the --accent ring of the match rows (S144-U-98 precedent: 2px at a
1px offset, inside the 4px list gap); the pressed state follows every path
that picks a session (click, keys, the Home deep-links, a list repaint);
and keyboard focus on a row survives the list's repaint (a scope reply
landing while the operator is in the list), by session date, else by
position.
"""

from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_home_history_nav_focus_ring import (
    _RING_JS,
    _assert_rings,
)

ROWS = "#history-session-list .history-session-row"


# S144-U-778: each control is the only child of its own <li>, so a row is
# picked by its item's position.
def _nth(n):
    return f"#history-session-list > li:nth-child({n}) > .history-session-row"


# web/data/ui_mock/history.json scopes["14d"]: date -> (games, played time
# the row names from time_played_s, S144-U-467).
SESSIONS = [
    ("2026-05-22", 4, "1h 31m"),
    ("2026-05-20", 3, "1h 8m"),
    ("2026-05-18", 5, "2h 17m"),
    ("2026-05-15", 1, "28m"),
    ("2026-05-12", 1, "12m"),
]
_SHEET = "*, *::before, *::after { transition: none !important; animation: none !important; }"

_ROWS_JS = r"""(sel) => [...document.querySelectorAll(sel)].map((li) => ({
  date: li.dataset.sessionDate || null,
  role: li.getAttribute('role'),
  tabIndex: li.tabIndex,
  pressed: li.getAttribute('aria-pressed'),
  label: li.getAttribute('aria-label') || '',
  active: li.classList.contains('active'),
  focused: document.activeElement === li,
}))"""

_HEAD_JS = r"""() => ({
  head: (document.getElementById('history-detail-head') || {}).textContent || '',
  matches: document.querySelectorAll('#history-match-list .history-match-row').length,
})"""


def _open(pw_browser, mock_server, init=None):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    if init:
        page.add_init_script(init)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.goto(mock_server.url + "/?ui_mock=1#history", wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function(
        "(sel) => document.body.dataset.view === 'history' && document.querySelectorAll(sel).length === 5",
        arg=ROWS,
        timeout=12_000,
    )
    page.add_style_tag(content=_SHEET)
    page.evaluate("() => document.fonts.ready")
    page.wait_for_timeout(200)
    return ctx, page, errors


def _close(ctx, page, errors):
    page.close()
    ctx.close()
    assert not errors, errors[:3]


def _expect_picked(page, idx):
    rows = page.evaluate(_ROWS_JS, ROWS)
    for i, r in enumerate(rows):
        want = i == idx
        assert r["active"] is want, (idx, rows)
        assert r["pressed"] == ("true" if want else "false"), (idx, rows)
    date, games, _dur = SESSIONS[idx]
    got = page.evaluate(_HEAD_JS)
    assert got["head"].startswith("MATCHES"), got
    assert date in got["head"], got
    assert got["matches"] == games, got


def test_session_rows_are_named_keyboard_buttons(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server)
    try:
        rows = page.evaluate(_ROWS_JS, ROWS)
    finally:
        _close(ctx, page, errors)
    assert [r["date"] for r in rows] == [s[0] for s in SESSIONS], rows
    for r, (date, games, dur) in zip(rows, SESSIONS):
        assert r["role"] == "button", r
        assert r["tabIndex"] == 0, r
        assert r["pressed"] == "false", r
        assert not r["active"], r
        assert r["label"].startswith(date + ", "), r
        word = "game" if games == 1 else "games"
        assert f", {games} {word}, {dur} - show its matches" in r["label"], r
    # The served W-L of the first session (2 wins, 2 losses) is named.
    assert "2W-2L" in rows[0]["label"], rows[0]


def test_tab_reaches_the_session_rows_after_the_scope_tabs(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server)
    try:
        page.focus("#history-scope-tabs .view-tab[data-scope='tft']")
        page.keyboard.press("Tab")
        rows = page.evaluate(_ROWS_JS, ROWS)
        page.keyboard.press("Tab")
        rows2 = page.evaluate(_ROWS_JS, ROWS)
    finally:
        _close(ctx, page, errors)
    assert rows[0]["focused"], rows
    assert rows2[1]["focused"], rows2


@pytest.mark.parametrize("key", ["Enter", " "], ids=["enter", "space"])
def test_enter_and_space_pick_the_session(key, mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server)
    try:
        page.evaluate("() => document.addEventListener('keydown', (e) => { window.__dp = e.defaultPrevented; })")
        page.focus(_nth(3))
        page.keyboard.press(key)
        _expect_picked(page, 2)
        assert page.evaluate("() => window.__dp") is True
        rows = page.evaluate(_ROWS_JS, ROWS)
        assert rows[2]["focused"], rows
        # A second key pick moves the pressed state.
        page.focus(_nth(1))
        page.keyboard.press(key)
        _expect_picked(page, 0)
    finally:
        _close(ctx, page, errors)


def test_a_click_still_picks_and_presses_the_session(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server)
    try:
        page.click(_nth(2))
        _expect_picked(page, 1)
    finally:
        _close(ctx, page, errors)


def test_the_home_deep_link_presses_its_session(mock_server, pw_browser):
    init = "try { sessionStorage.setItem('rc-history-focus-ts', '2026-05-18 23:48:00'); } catch (_) {}"
    ctx, page, errors = _open(pw_browser, mock_server, init=init)
    try:
        page.wait_for_function(
            "() => document.querySelectorAll('#history-match-list .history-match-row').length === 5",
            timeout=8_000,
        )
        _expect_picked(page, 2)
    finally:
        _close(ctx, page, errors)


def test_the_champion_deep_link_presses_its_session(mock_server, pw_browser):
    # Yuumi first appears in the second session of the served 14d scope.
    init = "try { sessionStorage.setItem('rc-history-focus-champion', 'Yuumi'); } catch (_) {}"
    ctx, page, errors = _open(pw_browser, mock_server, init=init)
    try:
        page.wait_for_function(
            "() => document.querySelectorAll('#history-match-list .history-match-row').length === 3",
            timeout=8_000,
        )
        _expect_picked(page, 1)
    finally:
        _close(ctx, page, errors)


def test_the_session_rows_draw_the_accent_ring(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server)
    try:
        page.keyboard.press("Shift")  # keyboard modality for :focus-visible
        rows = page.evaluate(_RING_JS, ROWS)
        # The picked (active, --info) row keeps the ring too.
        page.click(_nth(2))
        page.keyboard.press("Shift")
        rows_picked = page.evaluate(_RING_JS, ROWS)
    finally:
        _close(ctx, page, errors)
    _assert_rings(rows, 5, "History session row")
    _assert_rings(rows_picked, 5, "History session row (one picked)")
    assert [r["active"] for r in rows_picked] == [False, True, False, False, False], rows_picked


def test_focus_and_the_pick_survive_the_session_list_repaint(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server)
    try:
        page.focus(_nth(4))
        page.keyboard.press("Enter")
        _expect_picked(page, 3)
        # A scope reply repaints the list while focus is in it (the 14d tab
        # clicked without moving focus, so the reply lands under the row).
        page.evaluate(
            "(sel) => { document.querySelectorAll(sel).forEach((li) => { li.__old = true; });"
            " document.querySelector(\"#history-scope-tabs .view-tab[data-scope='14d']\").click(); }",
            ROWS,
        )
        page.wait_for_function(
            "(sel) => { const r = [...document.querySelectorAll(sel)];"
            " return r.length === 5 && r.every((li) => !li.__old); }",
            arg=ROWS,
            timeout=8_000,
        )
        page.wait_for_timeout(100)
        rows = page.evaluate(_ROWS_JS, ROWS)
        _expect_picked(page, 3)
    finally:
        _close(ctx, page, errors)
    assert rows[3]["focused"], rows


def test_this_test_file_is_ascii():
    raw = Path(__file__).read_bytes()
    assert [b for b in raw if b > 0x7F] == []
    assert b"\r\n" not in raw
