"""
tests/snapshot_panels/test_home_recent_card_inert_affordance.py
S144-U-316 (s144 uiux): a Home RECENT card with no timestamp does not look
clickable.

THE DEFECT. web/js/main.js `_homeRenderRecent` wires a card (click, Enter /
Space, role=button, tabindex=0) only when its row carries a timestamp; a
card without one is inert (S144-U-311). web/css/panels/home.css still gave
EVERY card `cursor: pointer` and the `:hover` lift (border to --accent-2,
translateX(2px)). MEASURED headless under /?ui_mock=1#home at 1920x920
before the fix, with the middle card's timestamp blanked: the inert card's
computed cursor is "pointer", and on hover its border turns --accent-2 and
it shifts 2 px right - the same "this opens something" signal as a wired
card, on a card that opens nothing.

THE FIX. The pointer cursor and the hover lift are scoped to a wired card
(`.home-recent-card[role="button"]`); the inline `card.style.cursor` in
main.js is dropped so the stylesheet is the one owner. A wired card is
unchanged.

WHAT IS MEASURED (headless Chromium, computed values, never a grep):
  - an inert card's cursor is not "pointer"; a wired card's is;
  - hovering an inert card leaves its border colour and transform at
    their rest values; hovering a wired card still turns the border the
    resolved --accent-2 and translates it 2 px right;
  - no card carries an inline cursor style (the stylesheet owns it).

The routed Home payload reuses the History fixture's own rows (champion,
mode, kda, timestamp); no game data.
"""
import json
from pathlib import Path

from tests.snapshot_panels.conftest import _WS_STUB

ROOT = Path(__file__).resolve().parent.parent.parent
CARDS = "#home-recent-list .home-recent-card"
N_CARDS = 3
INERT = 1

_HOME = json.loads(
    (ROOT / "web" / "data" / "ui_mock" / "home.json").read_text(encoding="utf-8")
)
_HIST = json.loads(
    (ROOT / "web" / "data" / "ui_mock" / "history.json").read_text(
        encoding="utf-8")
)
_HIST_ROWS = _HIST["scopes"]["14d"]["sessions"][0]["matches"]


def _recent(inert_idx=INERT):
    out = []
    for i, m in enumerate(_HIST_ROWS[:N_CARDS]):
        out.append({
            "champion": m["champion"], "mode": m["mode"],
            "kda": m["kda"], "grade": m["grade"],
            "timestamp": "" if i == inert_idx else m["timestamp"],
            "duration_s": m["duration_s"],
            "win": m.get("win"), "items": [],
        })
    return out


def _open(pw_browser, mock_server, recent):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": 920}
    )
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    body = dict(_HOME)
    body["recent"] = recent
    page.route("**/data/ui_mock/home.json", lambda r: r.fulfill(
        status=200, content_type="application/json", body=json.dumps(body)))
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
    return ctx, page, errors


def _close(ctx, page, errors):
    page.close()
    ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"


_STATE_JS = """
([sel, idx]) => {
  const c = document.querySelectorAll(sel)[idx];
  const cs = getComputedStyle(c);
  const probe = document.createElement('span');
  probe.style.color = 'var(--accent-2)';
  c.appendChild(probe);
  const accent2 = getComputedStyle(probe).color;
  probe.remove();
  return {
    role: c.getAttribute('role'),
    cursor: cs.cursor,
    border: cs.borderTopColor,
    transform: cs.transform,
    inlineCursor: c.style.cursor,
    hovered: c.matches(':hover'),
    accent2,
  };
}
"""


def _state(page, idx):
    return page.evaluate(_STATE_JS, [CARDS, idx])


def _hover(page, idx):
    page.mouse.move(0, 0)
    page.hover(f"{CARDS}:nth-child({idx + 1})")
    return _state(page, idx)


def test_inert_card_cursor_is_not_pointer_wired_card_is(
        mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, _recent())
    try:
        rows = [_state(page, i) for i in range(N_CARDS)]
    finally:
        _close(ctx, page, errors)
    assert rows[INERT]["role"] is None, rows
    assert rows[INERT]["cursor"] != "pointer", rows[INERT]
    for i in range(N_CARDS):
        if i != INERT:
            assert rows[i]["role"] == "button", rows[i]
            assert rows[i]["cursor"] == "pointer", rows[i]


def test_hovering_an_inert_card_draws_no_lift(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, _recent())
    try:
        rest = _state(page, INERT)
        hov = _hover(page, INERT)
    finally:
        _close(ctx, page, errors)
    assert hov["hovered"], hov
    assert hov["cursor"] != "pointer", hov
    assert hov["border"] == rest["border"], (rest, hov)
    assert hov["border"] != hov["accent2"], hov
    assert hov["transform"] == rest["transform"] == "none", (rest, hov)


def test_hovering_a_wired_card_still_lifts(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, _recent())
    try:
        rest = _state(page, 0)
        hov = _hover(page, 0)
    finally:
        _close(ctx, page, errors)
    assert hov["hovered"] and hov["role"] == "button", hov
    assert rest["transform"] == "none", rest
    assert hov["cursor"] == "pointer", hov
    assert hov["border"] == hov["accent2"], hov
    assert hov["transform"] == "matrix(1, 0, 0, 1, 2, 0)", hov


def test_the_stylesheet_owns_the_cursor(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, _recent())
    try:
        rows = [_state(page, i) for i in range(N_CARDS)]
    finally:
        _close(ctx, page, errors)
    assert all(r["inlineCursor"] == "" for r in rows), rows


def test_all_wired_cards_keep_pointer_with_no_inert_card(
        mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, _recent(inert_idx=-1))
    try:
        rows = [_state(page, i) for i in range(N_CARDS)]
    finally:
        _close(ctx, page, errors)
    assert all(r["role"] == "button" and r["cursor"] == "pointer"
               for r in rows), rows
