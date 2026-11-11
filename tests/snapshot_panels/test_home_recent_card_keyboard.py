"""
tests/snapshot_panels/test_home_recent_card_keyboard.py
S144-U-311 (s144 uiux): a Home RECENT card that opens its match in History
is a keyboard control, not a mouse-only one.

THE DEFECT. web/js/main.js `_homeRenderRecent` builds each card as a plain
<div> and, when the row carries a timestamp, wires a `click` listener that
deep-links History to that match (sessionStorage "rc-history-focus-ts").
The card had no tabindex, no role and no key handler, and
web/css/panels/home.css had no :focus-visible rule for it. MEASURED headless
under /?ui_mock=1#home at 1920x920 before the fix: Tab from the top of the
page never lands on any of the three cards (tabIndex -1, role null), so
"show me that match in History" was unreachable without a mouse, while the
History match rows the same flow lands on are already role=button,
tabindex=0, Enter / Space (`_wireMatchRowToHistoricalPgr`, RM-1314).

THE FIX. A wired card (the same `m.timestamp` gate as the click) gets
role=button, tabindex=0, an Enter / Space keydown that runs the same open
as the click, and the RM-1210 / RM-1314 focus ring (`outline: 2px solid
var(--accent)`, offset 2px inside the 8px list gap). History then moves
focus onto the deep-linked match row, so the keyboard user lands on the
match they asked for instead of <body>. A card with no timestamp stays
inert: no role, no tabindex.

WHAT IS MEASURED (headless Chromium, computed values, never a grep):
  - all three cards sit in the Tab order, in card order;
  - each focused card matches :focus-visible and draws the solid >= 2px
    --accent ring, >= 3:1 against the opaque surface it is painted on (the
    PAIR), unclipped by an overflow box and clear of the neighbour card;
  - Enter on one card and Space on another open #history with that
    card's timestamp, and focus lands on the deep-linked History row;
  - a card with no timestamp has no role and no tabindex;
  - the ring holds in every :root[data-theme] block of web/css/themes.css.

The routed Home payload reuses the History fixture's own rows (champion,
mode, kda, timestamp) so the deep link resolves to a real row; no game data.
"""
import json
import re
from pathlib import Path

from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_home_history_nav_focus_ring import (
    _RING_JS,
    _assert_rings,
)

ROOT = Path(__file__).resolve().parent.parent.parent
CARDS = "#home-recent-list .home-recent-card"
N_CARDS = 3

_HOME = json.loads(
    (ROOT / "web" / "data" / "ui_mock" / "home.json").read_text(encoding="utf-8")
)
_HIST = json.loads(
    (ROOT / "web" / "data" / "ui_mock" / "history.json").read_text(
        encoding="utf-8")
)
_HIST_ROWS = _HIST["scopes"]["14d"]["sessions"][0]["matches"]


def _recent_from_history():
    out = []
    for m in _HIST_ROWS[:N_CARDS]:
        out.append({
            "champion": m["champion"], "mode": m["mode"],
            "kda": m["kda"], "grade": m["grade"],
            "timestamp": m["timestamp"], "duration_s": m["duration_s"],
            "win": m.get("win"), "items": [],
        })
    return out


def _open(pw_browser, mock_server, recent=None):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": 920}
    )
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    if recent is not None:
        body = dict(_HOME)
        body["recent"] = recent
        page.route("**/data/ui_mock/home.json", lambda r: r.fulfill(
            status=200, content_type="application/json",
            body=json.dumps(body)))
    page.goto(
        mock_server.url + "/?ui_mock=1&mode=sr#home",
        wait_until="domcontentloaded",
        timeout=15_000,
    )
    page.wait_for_function(
        "document.body.dataset.view === 'home'", timeout=10_000
    )
    page.wait_for_function(
        f"document.querySelectorAll('{CARDS}').length === {N_CARDS}",
        timeout=10_000,
    )
    page.evaluate("document.fonts.ready.then(() => true)")
    page.add_style_tag(
        content="*, *::before, *::after { transition: none !important;"
        " animation: none !important; }"
    )
    page.mouse.move(0, 0)
    page.keyboard.press("Shift")  # keyboard modality for :focus-visible
    return ctx, page, errors


def _close(ctx, page, errors):
    page.close()
    ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"


def test_every_card_is_in_the_tab_order(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server)
    try:
        attrs = page.evaluate(
            "(sel) => [...document.querySelectorAll(sel)].map((c) =>"
            " ({role: c.getAttribute('role'), tab: c.tabIndex,"
            "   champ: c.querySelector('.home-recent-champ').textContent}))",
            CARDS,
        )
        assert [a["champ"] for a in attrs] == [
            r["champion"] for r in _HOME["recent"][:N_CARDS]], attrs
        assert all(a["role"] == "button" and a["tab"] == 0
                   for a in attrs), attrs
        # Walk the real Tab order from the top of the page.
        page.evaluate("document.activeElement && document.activeElement.blur()")
        hits = []
        for _ in range(250):
            page.keyboard.press("Tab")
            idx = page.evaluate(
                "(sel) => [...document.querySelectorAll(sel)]"
                ".indexOf(document.activeElement)", CARDS)
            if idx >= 0:
                hits.append(idx)
                if len(hits) == N_CARDS:
                    break
        assert hits == list(range(N_CARDS)), hits
    finally:
        _close(ctx, page, errors)


def test_focused_cards_paint_the_accent_ring(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server)
    try:
        rows = page.evaluate(_RING_JS, CARDS)
        _assert_rings(rows, N_CARDS, "Home RECENT card")
    finally:
        _close(ctx, page, errors)


def _activate(pw_browser, mock_server, idx, key):
    recent = _recent_from_history()
    ctx, page, errors = _open(pw_browser, mock_server, recent)
    try:
        page.focus(f"{CARDS}:nth-child({idx + 1})")
        page.keyboard.press(key)
        page.wait_for_function(
            "document.body.dataset.view === 'history'", timeout=10_000)
        want = recent[idx]["timestamp"]
        page.wait_for_function(
            "(ts) => { const a = document.activeElement;"
            " return !!a && a.dataset && a.dataset.matchTs === ts; }",
            arg=want, timeout=10_000)
        got = page.evaluate(
            "() => { const a = document.activeElement;"
            " return {ts: a.dataset.matchTs, fv: a.matches(':focus-visible'),"
            " inList: !!a.closest('#history-match-list'),"
            " hash: location.hash}; }")
    finally:
        _close(ctx, page, errors)
    assert got["hash"] == "#history", got
    assert got["inList"] and got["ts"] == want, got
    assert got["fv"], f"the landed History row shows no focus ring: {got}"


def test_enter_opens_the_match_in_history(mock_server, pw_browser):
    _activate(pw_browser, mock_server, 0, "Enter")


def test_space_opens_the_match_in_history(mock_server, pw_browser):
    _activate(pw_browser, mock_server, 2, " ")


def test_card_without_a_timestamp_stays_inert(mock_server, pw_browser):
    recent = _recent_from_history()
    recent[1] = dict(recent[1], timestamp="")
    ctx, page, errors = _open(pw_browser, mock_server, recent)
    try:
        attrs = page.evaluate(
            "(sel) => [...document.querySelectorAll(sel)].map((c) =>"
            " ({role: c.getAttribute('role'),"
            "   tab: c.getAttribute('tabindex')}))", CARDS)
    finally:
        _close(ctx, page, errors)
    assert attrs[0] == {"role": "button", "tab": "0"}, attrs
    assert attrs[1] == {"role": None, "tab": None}, attrs
    assert attrs[2] == {"role": "button", "tab": "0"}, attrs


def _themes():
    text = (ROOT / "web" / "css" / "themes.css").read_text(encoding="utf-8")
    return sorted(set(re.findall(r':root\[data-theme="([a-z0-9_-]+)"\]', text)))


def test_ring_holds_in_every_theme(mock_server, pw_browser):
    themes = _themes()
    assert len(themes) >= 5, f"theme scan anchor: {themes}"
    failures, accents, seen = [], set(), 0
    ctx, page, errors = _open(pw_browser, mock_server)
    try:
        for t in themes:
            page.evaluate(
                "(t) => document.documentElement.setAttribute('data-theme', t)",
                t,
            )
            page.keyboard.press("Shift")
            rows = page.evaluate(_RING_JS, CARDS)
            seen += len(rows)
            for r in rows:
                accents.add(r["accent"])
                if not (r["focused"] and r["fv"] and r["style"] == "solid"
                        and r["width"] >= 2 and r["ring"] == r["accent"]
                        and r["contrast"] >= 3.0 and not r["clippedBy"]):
                    failures.append((t, r))
    finally:
        _close(ctx, page, errors)
    assert seen == len(themes) * N_CARDS, seen
    assert len(accents) >= 2, f"theme flip did not re-theme: {accents}"
    assert not failures, failures[:4]
