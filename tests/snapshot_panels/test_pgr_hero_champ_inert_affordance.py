"""
tests/snapshot_panels/test_pgr_hero_champ_inert_affordance.py
S144-U-344 (s144 uiux): a Post Game Review champion name that opens nothing
does not look clickable, and one that opens History is the only one that
does.

THE DEFECT. web/css/panels/last_match.css gave the shared hero name class
`.lm-hero-champ` a `cursor: pointer` and a `:hover` dashed underline in
--text-dim. Only the LIVE Post Game Review name (#lm-champion-name) is
wired: web/js/panels/last_match.js sends a click / Enter / Space to History
filtered to that champion, and only when `data-champion` is set. Two names
open nothing and still drew the cues:
  - the ARCHIVE Post Game Review name (#hpgr-champion-name, reached from a
    History match row): no handler at all, yet cursor "pointer" and the
    hover underline - on a view whose only control is Back
    (tests/snapshot_panels/test_hpgr_back_focus_ring.py);
  - the LIVE name on its no-data state ("-"), and on a match with no
    champion ("?"): still role=button, tabindex=0, the pointer, the hover
    underline and the "Open History filtered to this champion" tooltip, a
    Tab stop whose Enter does nothing ("?" filtered History to a
    champion named "?").
MEASURED headless at 1920x920 before the fix: the archive name computes
cursor "pointer" and its hover border-bottom turns the resolved --text-dim;
the no-data live name is a role=button Tab stop with cursor "pointer".

THE FIX (the S144-U-316 / S144-U-343 precedent: the affordance follows the
wire). The base `.lm-hero-champ` rule sets no cursor; the pointer and the
hover underline belong to `.lm-hero-champ[role="button"]`. The live name is
armed by last_match.js `_setChampLink` only while it names a real champion
(role=button, tabindex=0, data-champion, the tooltip) and disarmed on the
no-data / no-champion path; the archive name is never armed. The static
markup starts disarmed.

WHAT IS MEASURED (headless Chromium, computed values, never a grep):
  - the archive name: no role, not a Tab stop, no tooltip, cursor not
    "pointer", hover leaves its border colour at rest;
  - the live name with a champion: role=button, tabindex 0, the tooltip,
    cursor "pointer", hover turns the underline --text-dim, and Enter opens
    History with that champion as the focus filter;
  - the live name with no data and with no champion: disarmed exactly like
    the archive name, and a click leaves the view where it is.

The routed payloads are the served ui_mock fixtures (champion blanked for
the no-champion case) and {"found": false}; no game data.
"""

import json
from pathlib import Path

from tests.snapshot_panels.conftest import _WS_STUB

ROOT = Path(__file__).resolve().parent.parent.parent
_MOCK = ROOT / "web" / "data" / "ui_mock"
LIVE = "#lm-champion-name"
ARCH = "#hpgr-champion-name"
TT = "Open History filtered to this champion"

_SHEET = "*, *::before, *::after { transition: none !important; animation: none !important; }"

# Records the champion the name hands to History (History removes the key
# as soon as it applies the filter).
_FOCUS_SPY = """
(() => {
  const set = Storage.prototype.setItem;
  Storage.prototype.setItem = function(k, v) {
    if (k === 'rc-history-focus-champion') window.__rcFocusChampion = String(v);
    return set.call(this, k, v);
  };
})();
"""

_STATE_JS = r"""
(sel) => {
  document.body.classList.remove('cursor-hidden');
  const el = document.querySelector(sel);
  const cs = getComputedStyle(el);
  const probe = document.createElement('span');
  probe.style.color = 'var(--text-dim)';
  el.parentElement.appendChild(probe);
  const dim = getComputedStyle(probe).color;
  probe.remove();
  return {
    role: el.getAttribute('role'),
    tab: el.tabIndex,
    tt: el.getAttribute('data-tt'),
    champ: el.dataset.champion || '',
    cursor: cs.cursor,
    bottom: cs.borderBottomColor,
    hovered: el.matches(':hover'),
    text: el.textContent.trim(),
    view: document.body.dataset.view,
    dim,
  };
}
"""


def _ctx(pw_browser, mock_server):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    page.add_init_script(_FOCUS_SPY)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    return ctx, page, errors


def _settle(page):
    page.evaluate("document.fonts.ready.then(() => true)")
    page.add_style_tag(content=_SHEET)
    page.mouse.move(0, 0)


def _open_live(pw_browser, mock_server, body=None):
    ctx, page, errors = _ctx(pw_browser, mock_server)
    if body is None:
        page.goto(mock_server.url + "/?ui_mock=1&mode=sr#last-match", wait_until="domcontentloaded", timeout=15_000)
    else:
        page.route(
            "**/data/ui_mock/last_match_sr.json",
            lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps(body)),
        )
        page.route(
            "**/api/last-match*",
            lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps(body)),
        )
        page.goto(mock_server.url + "/?ui_mock=1&mode=sr#last-match", wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function("() => document.body.dataset.view === 'last-match'", timeout=12_000)
    return ctx, page, errors


def _open_archive(pw_browser, mock_server):
    ctx, page, errors = _ctx(pw_browser, mock_server)
    body = (_MOCK / "last_match_sr.json").read_text(encoding="utf-8")
    page.route("**/api/last-match*", lambda r: r.fulfill(status=200, content_type="application/json", body=body))
    page.goto(mock_server.url + "/?ui_mock=1&mode=sr#history", wait_until="domcontentloaded", timeout=15_000)
    page.locator("#history-session-list .history-session-row").first.click()
    page.locator("#history-match-list .history-match-row").first.click()
    page.wait_for_function(
        "(s) => { const e = document.querySelector(s); return !!e && e.textContent.trim() !== '-'; }",
        arg=ARCH,
        timeout=12_000,
    )
    return ctx, page, errors


def _close(ctx, page, errors):
    page.close()
    ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"


def _state(page, sel):
    return page.evaluate(_STATE_JS, sel)


def _hover(page, sel):
    page.mouse.move(0, 0)
    page.locator(sel).hover()
    return _state(page, sel)


def _assert_disarmed(page, sel):
    rest = _state(page, sel)
    hov = _hover(page, sel)
    assert rest["role"] is None, rest
    assert rest["tab"] < 0, rest
    assert rest["tt"] is None, rest
    assert rest["champ"] == "", rest
    assert rest["cursor"] != "pointer", rest
    assert hov["hovered"], hov
    assert hov["cursor"] != "pointer", hov
    assert hov["bottom"] == rest["bottom"], (rest, hov)
    assert hov["bottom"] != hov["dim"], hov
    return rest


def test_archive_champion_name_is_inert(mock_server, pw_browser):
    ctx, page, errors = _open_archive(pw_browser, mock_server)
    try:
        _settle(page)
        rest = _assert_disarmed(page, ARCH)
        assert rest["text"] not in ("", "-", "?"), rest
        assert rest["view"] == "historical-pgr", rest
        # The Back button stays the view's one Tab stop.
        stops = page.evaluate(
            "() => [...document.querySelectorAll('#view-historical-pgr *')]"
            ".filter(e => e.tabIndex >= 0 && !e.disabled && e.getClientRects().length)"
            ".map(e => e.id || e.className)"
        )
        assert stops == ["hpgr-back"], stops
    finally:
        _close(ctx, page, errors)


def test_live_champion_name_is_armed_and_opens_history(mock_server, pw_browser):
    ctx, page, errors = _open_live(pw_browser, mock_server)
    try:
        page.wait_for_function(
            "(s) => { const e = document.querySelector(s); return !!e && e.textContent.trim() !== '-'; }",
            arg=LIVE,
            timeout=12_000,
        )
        _settle(page)
        rest = _state(page, LIVE)
        hov = _hover(page, LIVE)
        assert rest["role"] == "button", rest
        assert rest["tab"] == 0, rest
        assert rest["tt"] == TT, rest
        assert rest["champ"] == rest["text"] and rest["text"] not in ("", "-", "?"), rest
        assert rest["cursor"] == "pointer", rest
        assert rest["bottom"] != rest["dim"], rest
        assert hov["hovered"] and hov["cursor"] == "pointer", hov
        assert hov["bottom"] == hov["dim"], hov
        page.mouse.move(0, 0)
        page.focus(LIVE)
        page.keyboard.press("Enter")
        page.wait_for_function("() => document.body.dataset.view === 'history'", timeout=8_000)
        # History consumes and clears the key, so read what was handed over.
        focus = page.evaluate("() => window.__rcFocusChampion")
        assert focus == rest["text"], focus
    finally:
        _close(ctx, page, errors)


def test_live_champion_name_on_no_data_is_inert(mock_server, pw_browser):
    ctx, page, errors = _open_live(pw_browser, mock_server, body={"found": False})
    try:
        page.wait_for_function(
            "() => { const m = document.getElementById('lm-meta');"
            " return !!m && /no matches captured yet/.test(m.textContent); }",
            timeout=12_000,
        )
        _settle(page)
        rest = _assert_disarmed(page, LIVE)
        assert rest["text"] == "-", rest
        page.locator(LIVE).click()
        page.keyboard.press("Enter")
        page.wait_for_timeout(300)
        assert _state(page, LIVE)["view"] == "last-match"
    finally:
        _close(ctx, page, errors)


def test_live_champion_name_without_a_champion_is_inert(mock_server, pw_browser):
    body = json.loads((_MOCK / "last_match_sr.json").read_text(encoding="utf-8"))
    body["match"]["champion"] = ""
    ctx, page, errors = _open_live(pw_browser, mock_server, body=body)
    try:
        page.wait_for_function(
            "(s) => { const e = document.querySelector(s); return !!e && e.textContent.trim() === '?'; }",
            arg=LIVE,
            timeout=12_000,
        )
        _settle(page)
        _assert_disarmed(page, LIVE)
        page.locator(LIVE).click()
        page.wait_for_timeout(300)
        assert _state(page, LIVE)["view"] == "last-match"
    finally:
        _close(ctx, page, errors)


def test_live_name_rearms_after_a_no_data_paint(mock_server, pw_browser):
    match = (_MOCK / "last_match_sr.json").read_text(encoding="utf-8")
    served = {"body": match}
    ctx, page, errors = _ctx(pw_browser, mock_server)
    page.route(
        "**/api/last-match*",
        lambda r: r.fulfill(status=200, content_type="application/json", body=served["body"]),
    )
    page.goto(mock_server.url + "/#last-match", wait_until="domcontentloaded", timeout=15_000)
    armed = "(s) => { const e = document.querySelector(s); return !!e && e.getAttribute('role') === 'button'; }"
    refetch = "() => import('/js/panels/last_match.js').then(m => { m.fetchAndRenderLastMatch(); return true; })"
    try:
        page.wait_for_function(armed, arg=LIVE, timeout=12_000)
        champ = _state(page, LIVE)["text"]
        served["body"] = json.dumps({"found": False})
        page.evaluate(refetch)
        page.wait_for_function("(s) => document.querySelector(s).textContent.trim() === '-'", arg=LIVE, timeout=8_000)
        _settle(page)
        _assert_disarmed(page, LIVE)
        served["body"] = match
        page.evaluate(refetch)
        page.wait_for_function(armed, arg=LIVE, timeout=8_000)
        again = _state(page, LIVE)
        assert again["tab"] == 0 and again["tt"] == TT, again
        assert again["champ"] == champ == again["text"], again
    finally:
        _close(ctx, page, errors)
