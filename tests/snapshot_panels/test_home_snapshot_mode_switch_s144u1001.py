"""
tests/snapshot_panels/test_home_snapshot_mode_switch_s144u1001.py
S144-U-1001 - a Home mode-tab switch never shows the previous mode's
player-snapshot card under the new tab.

main.js _renderHomeSnapshot fetches /api/player-snapshot?mode=<tab> from
the end of the home-summary .then, so a tab pick waits two round trips (the
summary, then the snapshot) before the card repaints. Until then the card
kept the previous mode's model: SR's dial, minis and bars under the ARAM
tab; on a pick of ALL, SR's card stayed on screen until the ALL summary
landed; and after ALL had hidden it, a pick of SR un-hid ARAM's old card.
The fix paints the card's own empty "loading..." state (the reserved-height
card, so nothing reflows) the moment the card's painted mode differs from
the picked tab, hides it at once on ALL, and keeps a same-mode refetch (the
20 s poll, a re-click of the active tab) on its painted card.

Determinism: an init script wraps window.fetch so a request whose URL holds
every substring in window.__rcHold is held in the page until the test
releases it. Same mock-server + Playwright harness as
test_home_snapshot_stale_reply_s144u998.py.
"""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
FIXTURE = ROOT / "web" / "data" / "ui_mock" / "home.json"
MAIN_JS = ROOT / "web" / "js" / "main.js"


def _model(dial_value, band, label, mode):
    # The graded shape dashboard/routes_player_snapshot.py returns: 3 minis,
    # 4 bars, up to 3 tags (strong / shape / weak).
    bars = [
        {"key": k, "label": k.upper(), "score": 50, "provenance": "source_truth"}
        for k in ("income", "combat", "objectives", "vision")
    ]
    tags = [
        {"label": "Strong laner", "tone": "strong"},
        {"label": "Balanced", "tone": "neutral"},
        {"label": "Low vision", "tone": "weak"},
    ]
    return {
        "header": {
            "name": None,
            "rank_tier": None,
            "rank_lp": None,
            "level": None,
            "streak": None,
            "champion_id": None,
            "result": None,
        },
        "dial": {"value": dial_value, "band": band, "label": label},
        "minis": [
            {"key": "kda", "value": "2.10", "provenance": "source_truth"},
            {"key": "winrate", "value": "50%", "provenance": "source_truth"},
            {"key": "kp", "value": "48%", "provenance": "inferred"},
        ],
        "bars": bars,
        "tags": tags,
        "profile_ref": {"mode": mode, "window": "24h", "match_id": None},
        "confidence": "high",
        "sample_n": 9,
        "empty": False,
    }


_MODELS = {
    "sr": _model(71, "good", "SR last 24h", "sr"),
    "aram": _model(33, "poor", "ARAM last 24h", "aram"),
    "arena": _model(55, "ok", "ARENA last 24h", "arena"),
}

# Holds every fetch whose URL contains ALL of the substrings in the array
# window.__rcHold (null = hold nothing) until window.__rcRelease() is
# called. __rcHeld counts held requests.
_HOLD = """
(() => {
  const realFetch = window.fetch.bind(window);
  window.__rcHold = null;
  window.__rcHeld = 0;
  const waiters = [];
  window.__rcRelease = () => { while (waiters.length) waiters.shift()(); };
  window.fetch = function (input, init) {
    const url = String((input && input.url) || input);
    const pats = window.__rcHold;
    if (pats && pats.every((s) => url.indexOf(s) !== -1)) {
      window.__rcHeld += 1;
      return new Promise((resolve) => waiters.push(resolve))
        .then(() => realFetch(input, init));
    }
    return realFetch(input, init);
  };
})();
"""


def _open_home(pw_browser, mock_server, mock=True):
    from tests.snapshot_panels.conftest import _WS_STUB

    body = FIXTURE.read_text(encoding="utf-8")
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(ignore_https_errors=True, viewport={"width": 1920, "height": 1080})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    page.add_init_script(_HOLD)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))

    def _fulfill_home(r):
        r.fulfill(status=200, content_type="application/json", body=body)

    page.route("**/data/ui_mock/home.json", _fulfill_home)
    page.route("**/api/home/summary*", _fulfill_home)

    def _fulfill_snapshot(r):
        url = r.request.url
        mode = next((m for m in _MODELS if "mode=" + m in url), "sr")
        r.fulfill(status=200, content_type="application/json", body=json.dumps(_MODELS[mode]))

    page.route("**/api/player-snapshot*", _fulfill_snapshot)

    page.goto(
        mock_server.url + ("/?ui_mock=1#home" if mock else "/#home"), wait_until="domcontentloaded", timeout=15_000
    )
    page.wait_for_function(
        "document.getElementById('home-overlay') && !!document.getElementById('home-overlay').dataset.modeTab",
        timeout=10_000,
    )
    return ctx, page, errors


def _pick(page, tab):
    page.locator(f'.home-mode-tab[data-hmode="{tab}"]').click()
    page.wait_for_function(
        f"document.getElementById('home-overlay').dataset.modeTab === '{tab}'",
        timeout=5_000,
    )


def _wait_dial(page, value):
    page.wait_for_function(
        "(() => { const v = document.querySelector("
        "'#home-snapshot-card .ps-dial-value');"
        f" return v && v.textContent.trim() === '{value}'; }})()",
        timeout=10_000,
    )


def _hold(page, *pats):
    page.evaluate(f"window.__rcHold = {json.dumps(list(pats))}")


def _wait_held(page, n=1):
    page.wait_for_function(f"window.__rcHeld >= {n}", timeout=10_000)
    # Let the pick's synchronous work and any already-settled promise hop
    # run before reading the card.
    page.evaluate("new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)))")


def _card(page):
    return page.evaluate(
        "(() => { const el = document.getElementById('home-snapshot-card');"
        " const v = el.querySelector('.ps-dial-value');"
        " return { text: el.textContent, hidden: el.hidden,"
        " display: getComputedStyle(el).display,"
        " empty: el.classList.contains('ps-is-empty'),"
        " dial: v ? v.textContent.trim() : null }; })()"
    )


def _release(page):
    page.evaluate("window.__rcHold = null; window.__rcRelease()")


def test_mode_switch_never_shows_the_old_modes_card(mock_server, pw_browser):
    ctx, page, errors = _open_home(pw_browser, mock_server)
    try:
        _pick(page, "SR")
        _wait_dial(page, "71")
        _hold(page, "/api/player-snapshot", "mode=aram")
        _pick(page, "ARAM")
        _wait_held(page)
        card = _card(page)
        assert "SR last 24h" not in card["text"] and card["dial"] != "71", (
            f"while ARAM's snapshot was in flight the card still showed SR's model under the ARAM tab: {card!r}"
        )
        assert card["empty"] and "loading" in card["text"], card
        assert not card["hidden"] and card["display"] != "none", card
        _release(page)
        _wait_dial(page, "33")
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors [mode switch]: {errors[:3]}"


def test_same_mode_refetch_keeps_the_painted_card(mock_server, pw_browser):
    """Control: a refetch of the SAME mode (the 20 s poll, a re-click of the
    active tab) keeps the painted card - no loading flash."""
    ctx, page, errors = _open_home(pw_browser, mock_server)
    try:
        _pick(page, "SR")
        _wait_dial(page, "71")
        _hold(page, "/api/player-snapshot", "mode=sr")
        page.locator('.home-mode-tab[data-hmode="SR"]').click()
        _wait_held(page)
        card = _card(page)
        assert card["dial"] == "71" and not card["empty"], f"a same-mode refetch blanked the painted SR card: {card!r}"
        _release(page)
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors [same-mode refetch]: {errors[:3]}"


def test_mode_after_all_never_unhides_the_old_card(mock_server, pw_browser):
    ctx, page, errors = _open_home(pw_browser, mock_server)
    try:
        _pick(page, "ARAM")
        _wait_dial(page, "33")
        _pick(page, "ALL")
        page.wait_for_function(
            "document.getElementById('home-snapshot-card').hidden === true",
            timeout=10_000,
        )
        _hold(page, "/api/player-snapshot", "mode=sr")
        _pick(page, "SR")
        _wait_held(page)
        card = _card(page)
        assert not card["hidden"], card
        assert "ARAM last 24h" not in card["text"] and card["dial"] != "33", (
            f"picking SR after ALL un-hid ARAM's old card under the SR tab: {card!r}"
        )
        assert card["empty"] and "loading" in card["text"], card
        _release(page)
        _wait_dial(page, "71")
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors [mode after ALL]: {errors[:3]}"


def test_pick_resets_the_card_before_the_summary_lands(mock_server, pw_browser):
    """Live path (no ui_mock): the snapshot fetch waits on the summary
    reply, so the card must change at the pick itself - the loading card
    for another mode, hidden at once for ALL."""
    ctx, page, errors = _open_home(pw_browser, mock_server, mock=False)
    try:
        _pick(page, "SR")
        _wait_dial(page, "71")
        _hold(page, "/api/home/summary", "mode=ARAM")
        _pick(page, "ARAM")
        _wait_held(page)
        card = _card(page)
        assert "SR last 24h" not in card["text"] and card["dial"] != "71", (
            f"while the ARAM summary was in flight the card still showed SR's model under the ARAM tab: {card!r}"
        )
        assert card["empty"] and "loading" in card["text"], card
        _release(page)
        _wait_dial(page, "33")
        held = page.evaluate("window.__rcHeld")
        _hold(page, "/api/home/summary")
        _pick(page, "ALL")
        _wait_held(page, held + 1)
        card = _card(page)
        assert card["hidden"] and card["display"] == "none", (
            f"while the ALL summary was in flight the ARAM card stayed on screen under the ALL tab: {card!r}"
        )
        _release(page)
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors [pick before summary]: {errors[:3]}"


def test_loading_card_keeps_the_graded_cards_box(mock_server, pw_browser):
    """5-phase audit pin at the design baseline (1920x920 usable): the
    loading card holds the graded card's height (no reflow of the Home
    column), its message is on the type scale (>= --fs-xs, 16 px) and the
    page gains no horizontal overflow."""
    ctx, page, errors = _open_home(pw_browser, mock_server)
    try:
        page.set_viewport_size({"width": 1920, "height": 920})
        _pick(page, "SR")
        _wait_dial(page, "71")
        box = "document.getElementById('home-snapshot-card').getBoundingClientRect()"
        graded = page.evaluate(f"(() => {{ const b = {box}; return [b.width, b.height]; }})()")
        _hold(page, "/api/player-snapshot", "mode=arena")
        _pick(page, "ARENA")
        _wait_held(page)
        got = page.evaluate(
            f"(() => {{ const b = {box};"
            " const m = document.querySelector("
            "'#home-snapshot-card .ps-empty-msg');"
            " return { w: b.width, h: b.height,"
            " msg: m ? m.textContent : null,"
            " fs: m ? parseFloat(getComputedStyle(m).fontSize) : 0,"
            " sw: document.documentElement.scrollWidth,"
            " iw: window.innerWidth }; })()"
        )
        assert got["msg"] == "loading...", got
        assert abs(got["h"] - graded[1]) <= 1, (
            f"the loading card is {got['h']} px tall, the graded card "
            f"{graded[1]} px: the Home column reflows on a tab switch"
        )
        assert abs(got["w"] - graded[0]) <= 1, (got, graded)
        assert got["fs"] >= 16, got
        assert got["sw"] <= got["iw"], got
        _release(page)
        _wait_dial(page, "55")
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors [loading box]: {errors[:3]}"


def test_source_tracks_the_painted_mode():
    """Source pin: the reply and failure branches record the mode they
    painted, and the tab pick resets the card before its fetch."""
    src = MAIN_JS.read_text(encoding="utf-8")
    start = src.index("function _renderHomeSnapshot(")
    body = src[start : src.index("function _homeFetchFailed(", start)]
    assert body.count("_HOME.snapMode = mode;") == 2
    pick = src[src.index("function _homeApplyModeTab(") :]
    pick = pick[: pick.index("_homeFetchAndRender();")]
    assert "_homeSnapshotForTab(tab, " in pick


def test_ascii_only():
    raw = Path(__file__).read_bytes()
    assert all(b < 0x80 for b in raw)
    assert b"\r" not in raw
