"""
tests/snapshot_panels/test_match_row_inert_affordance.py
S144-U-343 (s144 uiux): a Session / History row that opens nothing does not
look clickable.

THE DEFECT. web/css/panels/header.css gave the shared row class
`.history-session-row, .history-match-row` a `cursor: pointer` and a
`:hover` rule that turns the border --accent. Every History SESSIONS row is
wired (S144-U-342), but a `.history-match-row` is wired only by
web/js/main.js `_wireMatchRowToHistoricalPgr`, and only when it has a
timestamp (it then adds .history-match-row-clickable, role=button,
tabindex=0). Two kinds of match row open nothing and still drew both cues:
  - every Session REPLAYED CHAMPIONS row (#session-champs), an aggregate
    "<champion> <n>g <kda>" line with no click handler at all;
  - a Session MATCHES or History MATCHES row whose match has no timestamp.
MEASURED headless under /?ui_mock=1#session at 1920x920 before the fix: the
REPLAYED CHAMPIONS "Jinx 2g" row computes cursor "pointer", and on hover
its top border turns the resolved --accent - the same "this opens
something" signal as a wired match row, on a row that opens nothing.

THE FIX (the S144-U-316 Home RECENT precedent). The base row rule no longer
sets a cursor; the pointer and the --accent hover border belong to a
session row and to a wired match row (.history-match-row-clickable) only,
and the inline `li.style.cursor` in `_wireMatchRowToHistoricalPgr` is
dropped so the stylesheet is the one owner of the cursor. A wired row is
unchanged.

WHAT IS MEASURED (headless Chromium, computed values, never a grep):
  - an inert row (REPLAYED CHAMPIONS, a MATCHES row with no timestamp, in
    Session and in History) is not role=button, its cursor is not
    "pointer", and hovering it leaves its border colours at rest;
  - a wired match row and a History session row keep cursor "pointer" and
    the --accent hover border;
  - no match row carries an inline cursor style.

The routed payloads are the served ui_mock fixtures with one match
timestamp blanked; no game data.
"""

import json
from pathlib import Path

from tests.snapshot_panels.conftest import _WS_STUB

ROOT = Path(__file__).resolve().parent.parent.parent
_SESSION = json.loads((ROOT / "web" / "data" / "ui_mock" / "session.json").read_text(encoding="utf-8"))
_HISTORY = json.loads((ROOT / "web" / "data" / "ui_mock" / "history.json").read_text(encoding="utf-8"))
CHAMPS = "#session-champs .history-match-row"
S_MATCHES = "#session-matches .history-match-row"
H_MATCHES = "#history-match-list .history-match-row"
H_SESSIONS = "#history-session-list .history-session-row"
INERT = 1  # the match whose timestamp is blanked

_SHEET = "*, *::before, *::after { transition: none !important; animation: none !important; }"

_STATE_JS = r"""
([sel, idx]) => {
  document.body.classList.remove('cursor-hidden');
  const el = document.querySelectorAll(sel)[idx];
  const cs = getComputedStyle(el);
  const probe = document.createElement('span');
  probe.style.color = 'var(--accent)';
  el.appendChild(probe);
  const accent = getComputedStyle(probe).color;
  probe.remove();
  return {
    role: el.getAttribute('role'),
    cursor: cs.cursor,
    top: cs.borderTopColor,
    right: cs.borderRightColor,
    left: cs.borderLeftColor,
    bg: cs.backgroundColor,
    inlineCursor: el.style.cursor,
    hovered: el.matches(':hover'),
    text: el.textContent.replace(/\s+/g, ' ').trim(),
    accent,
  };
}
"""


def _session_body():
    body = json.loads(json.dumps(_SESSION))
    body["matches"][INERT]["timestamp"] = ""
    return body


def _history_body():
    body = json.loads(json.dumps(_HISTORY))
    for scope in body["scopes"].values():
        for sess in scope.get("sessions", []):
            if len(sess.get("matches") or []) > INERT:
                sess["matches"][INERT]["timestamp"] = ""
    return body


def _open(pw_browser, mock_server, view):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route(
        "**/data/ui_mock/session.json",
        lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps(_session_body())),
    )
    page.route(
        "**/data/ui_mock/history.json",
        lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps(_history_body())),
    )
    page.goto(mock_server.url + f"/?ui_mock=1#{view}", wait_until="domcontentloaded", timeout=15_000)
    if view == "session":
        page.wait_for_function(
            "([c, m]) => document.body.dataset.view === 'session'"
            " && document.querySelectorAll(c).length >= 1"
            " && document.querySelectorAll(m).length >= 4",
            arg=[CHAMPS, S_MATCHES],
            timeout=12_000,
        )
    else:
        page.wait_for_function(
            "(s) => document.body.dataset.view === 'history' && document.querySelectorAll(s).length >= 2",
            arg=H_SESSIONS,
            timeout=12_000,
        )
        page.locator(H_SESSIONS).first.click()
        page.wait_for_function("(m) => document.querySelectorAll(m).length >= 3", arg=H_MATCHES, timeout=12_000)
    page.evaluate("document.fonts.ready.then(() => true)")
    page.add_style_tag(content=_SHEET)
    page.mouse.move(0, 0)
    return ctx, page, errors


def _close(ctx, page, errors):
    page.close()
    ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"


def _state(page, sel, idx):
    return page.evaluate(_STATE_JS, [sel, idx])


def _hover(page, sel, idx):
    page.mouse.move(0, 0)
    page.locator(sel).nth(idx).hover()
    return _state(page, sel, idx)


def _assert_inert(page, sel, idx):
    rest = _state(page, sel, idx)
    hov = _hover(page, sel, idx)
    assert rest["role"] is None, rest
    assert rest["cursor"] != "pointer", rest
    assert hov["hovered"], hov
    assert hov["cursor"] != "pointer", hov
    for k in ("top", "right", "left", "bg"):
        assert hov[k] == rest[k], (k, rest, hov)
    assert hov["top"] != hov["accent"], hov


def _assert_wired(page, sel, idx):
    rest = _state(page, sel, idx)
    hov = _hover(page, sel, idx)
    assert rest["cursor"] == "pointer", rest
    assert hov["hovered"] and hov["cursor"] == "pointer", hov
    assert rest["top"] != rest["accent"], rest
    assert hov["top"] == hov["accent"], hov


def test_session_replayed_champion_row_is_inert(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, "session")
    try:
        n = page.locator(CHAMPS).count()
        assert n >= 1, n
        first = _state(page, CHAMPS, 0)
        assert first["text"].startswith("Jinx"), first
        for i in range(n):
            _assert_inert(page, CHAMPS, i)
    finally:
        _close(ctx, page, errors)


def test_session_match_row_without_timestamp_is_inert(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, "session")
    try:
        _assert_inert(page, S_MATCHES, INERT)
    finally:
        _close(ctx, page, errors)


def test_session_wired_match_rows_keep_pointer_and_hover(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, "session")
    try:
        n = page.locator(S_MATCHES).count()
        for i in range(n):
            if i == INERT:
                continue
            assert _state(page, S_MATCHES, i)["role"] == "button"
            _assert_wired(page, S_MATCHES, i)
    finally:
        _close(ctx, page, errors)


def test_history_inert_and_wired_match_rows(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, "history")
    try:
        _assert_inert(page, H_MATCHES, INERT)
        n = page.locator(H_MATCHES).count()
        for i in range(n):
            if i == INERT:
                continue
            assert _state(page, H_MATCHES, i)["role"] == "button"
            _assert_wired(page, H_MATCHES, i)
    finally:
        _close(ctx, page, errors)


def test_history_session_rows_keep_pointer_and_hover(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, "history")
    try:
        # row 0 is the picked (.active, --info) row; read an unpicked one
        _assert_wired(page, H_SESSIONS, 1)
    finally:
        _close(ctx, page, errors)


def test_the_stylesheet_owns_the_match_row_cursor(mock_server, pw_browser):
    for view, sels in (("session", (CHAMPS, S_MATCHES)), ("history", (H_MATCHES,))):
        ctx, page, errors = _open(pw_browser, mock_server, view)
        try:
            for sel in sels:
                n = page.locator(sel).count()
                rows = [_state(page, sel, i) for i in range(n)]
                assert all(r["inlineCursor"] == "" for r in rows), (view, sel, rows)
        finally:
            _close(ctx, page, errors)
