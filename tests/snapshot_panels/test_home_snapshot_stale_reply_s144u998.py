"""
tests/snapshot_panels/test_home_snapshot_stale_reply_s144u998.py
S144-U-998 - a player-snapshot reply for a tab the operator has already left
never paints the Home card.

main.js _renderHomeSnapshot fires GET /api/player-snapshot?mode=<tab> from
the end of the home-summary .then, on every tab pick and every 20 s poll.
The summary fetch carries a request generation (RM-508: only the newest
request renders) but the snapshot fetch had none, so two snapshot requests
could be outstanding (SR picked, then ARAM picked before SR's model came
back) and whichever reply landed LAST painted the card: the SR model under
the ARAM tab, or SR's "coaching paused - retrying" failure card over a good
ARAM card. The fix stamps each snapshot request with its own generation
(bumped on the ALL tab too, which fires no request) and drops a reply, good
or failed, that is not the newest.

Found by the same probe: picking ALL after a mode tab set the mount's
hidden attribute but the card stayed on screen, because .player-snapshot's
display rules (web/css/panels/player_snapshot.css) outrank the user-agent
[hidden] rule; a .player-snapshot[hidden] rule now hides it.

Determinism: an init script wraps window.fetch so a mode=sr snapshot
request is held in the page until the test releases it (to resolve or to
reject); the route stubs answer each mode with its own model. The ARAM
reply therefore always lands first and the SR reply always lands last.
Same mock-server + Playwright harness as test_home_snapshot_card.py.
"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
FIXTURE = ROOT / "web" / "data" / "ui_mock" / "home.json"
MAIN_JS = ROOT / "web" / "js" / "main.js"


def _model(dial_value, band, label, mode):
    return {
        "header": {"name": None, "rank_tier": None, "rank_lp": None,
                   "level": None, "streak": None, "champion_id": None,
                   "result": None},
        "dial": {"value": dial_value, "band": band, "label": label},
        "minis": [
            {"key": "kda", "value": "2.10", "provenance": "source_truth"},
            {"key": "winrate", "value": "50%", "provenance": "source_truth"},
            {"key": "kp", "value": "48%", "provenance": "inferred"},
        ],
        "bars": [
            {"key": "income", "label": "INCOME", "score": 50,
             "provenance": "source_truth"},
        ],
        "tags": [],
        "profile_ref": {"mode": mode, "window": "24h", "match_id": None},
        "confidence": "high", "sample_n": 9, "empty": False,
    }


# SR always answers dial 71. ARAM answers 33 on its first request and 34 on
# every later one, so a dial of 34 proves the SECOND ARAM reply has painted
# (the first ARAM reply already reads 33, so 33 alone proves nothing).
_SR_MODEL = _model(71, "good", "SR last 24h", "sr")


def _aram_model(n):
    return _model(33 if n == 0 else 34, "poor", "ARAM last 24h", "aram")

# Holds every mode=sr player-snapshot request while window.__rcHoldSr is
# true, until the test calls window.__rcReleaseSr(ok). ok=true lets the real
# (route-stubbed) fetch through; ok=false rejects it, as a dropped network
# connection would. __rcSrHeld counts held requests, __rcSrDone counts
# released ones whose promise has settled.
_HOLD_SR = """
(() => {
  const realFetch = window.fetch.bind(window);
  window.__rcHoldSr = false;
  window.__rcSrHeld = 0;
  window.__rcSrDone = 0;
  const waiters = [];
  window.__rcReleaseSr = (ok) => {
    while (waiters.length) waiters.shift()(ok);
  };
  window.fetch = function (input, init) {
    const url = String((input && input.url) || input);
    if (window.__rcHoldSr && url.indexOf("/api/player-snapshot") !== -1
        && url.indexOf("mode=sr") !== -1) {
      window.__rcSrHeld += 1;
      return new Promise((resolve) => waiters.push(resolve)).then((ok) => {
        const p = ok ? realFetch(input, init)
                     : Promise.reject(new TypeError("Failed to fetch"));
        return p.finally(() => { window.__rcSrDone += 1; });
      });
    }
    return realFetch(input, init);
  };
})();
"""


def _open_home(pw_browser, mock_server):
    from tests.snapshot_panels.conftest import _WS_STUB

    body = FIXTURE.read_text(encoding="utf-8")
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": 1080}
    )
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    page.add_init_script(_HOLD_SR)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))

    def _fulfill_home(r):
        r.fulfill(status=200, content_type="application/json", body=body)
    page.route("**/data/ui_mock/home.json", _fulfill_home)
    page.route("**/api/home/summary*", _fulfill_home)

    aram_calls = [0]

    def _fulfill_snapshot(r):
        if "mode=sr" in r.request.url:
            model = _SR_MODEL
        else:
            model = _aram_model(aram_calls[0])
            aram_calls[0] += 1
        r.fulfill(status=200, content_type="application/json",
                   body=json.dumps(model))
    page.route("**/api/player-snapshot*", _fulfill_snapshot)

    page.goto(mock_server.url + "/?ui_mock=1#home",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function(
        "document.getElementById('home-overlay') && "
        "!!document.getElementById('home-overlay').dataset.modeTab",
        timeout=10_000,
    )
    return ctx, page, errors


def _pick(page, tab):
    page.locator(f'.home-mode-tab[data-hmode="{tab}"]').click()
    page.wait_for_function(
        "document.getElementById('home-overlay').dataset.modeTab "
        f"=== '{tab}'",
        timeout=5_000,
    )


def _dial(page):
    return page.evaluate(
        "(() => { const v = document.querySelector("
        "'#home-snapshot-card .ps-dial-value');"
        " return v ? v.textContent.trim() : null; })()"
    )


def _card_text(page):
    return page.evaluate(
        "document.getElementById('home-snapshot-card').textContent"
    )


def _sr_then_aram_then_late_sr(page, ok):
    """ARAM shown -> pick SR (its snapshot request is held) -> pick ARAM
    (its reply paints) -> release the held SR request (ok or failed) and
    let its promise chain run out."""
    _pick(page, "ARAM")
    page.wait_for_function(
        "(() => { const v = document.querySelector("
        "'#home-snapshot-card .ps-dial-value');"
        " return v && v.textContent.trim() === '33'; })()",
        timeout=10_000,
    )
    page.evaluate("window.__rcHoldSr = true")
    _pick(page, "SR")
    page.wait_for_function("window.__rcSrHeld >= 1", timeout=10_000)
    _pick(page, "ARAM")
    # 34 = the second ARAM reply has painted, so the SR reply is the late one.
    page.wait_for_function(
        "(() => { const v = document.querySelector("
        "'#home-snapshot-card .ps-dial-value');"
        " return v && v.textContent.trim() === '34'; })()",
        timeout=10_000,
    )
    page.evaluate(f"window.__rcReleaseSr({'true' if ok else 'false'})")
    page.wait_for_function("window.__rcSrDone >= 1", timeout=10_000)
    # The settled fetch promise still has its .json() and .then hops to run;
    # two animation frames plus a short wait cover every microtask hop.
    page.evaluate(
        "new Promise((r) => requestAnimationFrame("
        "() => requestAnimationFrame(r)))"
    )
    page.wait_for_timeout(250)


def test_late_sr_reply_never_paints_under_aram(mock_server, pw_browser):
    ctx, page, errors = _open_home(pw_browser, mock_server)
    try:
        _sr_then_aram_then_late_sr(page, ok=True)
        tab = page.evaluate(
            "document.getElementById('home-overlay').dataset.modeTab"
        )
        assert tab == "ARAM"
        assert _dial(page) == "34", (
            "the late SR snapshot reply repainted the card under the ARAM "
            f"tab: dial reads {_dial(page)!r}, card {_card_text(page)!r}"
        )
        assert "SR last 24h" not in _card_text(page)
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors [late SR reply]: {errors[:3]}"


def test_late_sr_failure_never_blanks_the_aram_card(mock_server, pw_browser):
    ctx, page, errors = _open_home(pw_browser, mock_server)
    try:
        _sr_then_aram_then_late_sr(page, ok=False)
        card = page.locator("#home-snapshot-card")
        assert "ps-is-empty" not in (card.get_attribute("class") or ""), (
            "the late SR snapshot failure painted the empty card over the "
            f"good ARAM card: {_card_text(page)!r}"
        )
        assert _dial(page) == "34"
        assert "coaching paused" not in _card_text(page)
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors [late SR failure]: {errors[:3]}"


def test_late_sr_reply_after_all_tab_stays_unpainted(mock_server,
                                                     pw_browser):
    """ALL fires no snapshot request but still supersedes the SR one: a
    late SR reply must not write SR's model into the hidden mount, which
    the next real tab would show until its own reply landed."""
    ctx, page, errors = _open_home(pw_browser, mock_server)
    try:
        _pick(page, "ARAM")
        page.wait_for_function(
            "(() => { const v = document.querySelector("
            "'#home-snapshot-card .ps-dial-value');"
            " return v && v.textContent.trim() === '33'; })()",
            timeout=10_000,
        )
        page.evaluate("window.__rcHoldSr = true")
        _pick(page, "SR")
        page.wait_for_function("window.__rcSrHeld >= 1", timeout=10_000)
        _pick(page, "ALL")
        # The ALL summary has landed and hidden the mount (the generation
        # bump happens in that same call), so the SR reply is the late one.
        page.wait_for_function(
            "document.getElementById('home-snapshot-card').hidden === true",
            timeout=10_000,
        )
        page.evaluate("window.__rcReleaseSr(true)")
        page.wait_for_function("window.__rcSrDone >= 1", timeout=10_000)
        page.evaluate(
            "new Promise((r) => requestAnimationFrame("
            "() => requestAnimationFrame(r)))"
        )
        page.wait_for_timeout(250)
        # Since S144-U-1001 the SR pick paints the card's empty "loading..."
        # state (ARAM's 33 is gone by design), so the proof is that SR's
        # model (dial 71, "SR last 24h") never landed in the hidden card.
        assert _dial(page) != "71" and "SR last 24h" not in _card_text(page), (
            "the late SR reply wrote SR's model into the hidden card on the "
            f"ALL tab: dial reads {_dial(page)!r}"
        )
        assert "loading" in _card_text(page), _card_text(page)
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors [late SR after ALL]: {errors[:3]}"


def test_card_hides_when_all_is_picked_after_a_mode(mock_server,
                                                     pw_browser):
    """Spec 7.1 decision #1: the card hides on the ALL tab. A fresh context
    on ALL never paints it (test_home_snapshot_card.py), but once a mode tab
    painted it, .player-snapshot's own display rules outranked the
    user-agent [hidden] rule and picking ALL left the SR card on screen
    under the ALL tab. Checked at the design baseline (wide-host grid) and
    at the companion width (the one-column flex card)."""
    for width, height in ((1920, 1080), (920, 1280)):
        ctx, page, errors = _open_home(pw_browser, mock_server)
        try:
            page.set_viewport_size({"width": width, "height": height})
            _pick(page, "SR")
            page.wait_for_function(
                "(() => { const v = document.querySelector("
                "'#home-snapshot-card .ps-dial-value');"
                " return v && v.textContent.trim() === '71'; })()",
                timeout=10_000,
            )
            assert page.locator("#home-snapshot-card").is_visible()
            _pick(page, "ALL")
            page.wait_for_function(
                "document.getElementById('home-snapshot-card').hidden "
                "=== true",
                timeout=10_000,
            )
            display = page.evaluate(
                "getComputedStyle(document.getElementById("
                "'home-snapshot-card')).display"
            )
            assert display == "none", (
                f"at {width}x{height} the hidden card on the ALL tab still "
                f"displays as {display!r}: {_card_text(page)[:40]!r}"
            )
            assert not page.locator("#home-snapshot-card").is_visible()
            # Back to a mode tab: the card shows again.
            _pick(page, "SR")
            page.wait_for_function(
                "!document.getElementById('home-snapshot-card').hidden",
                timeout=10_000,
            )
            assert page.locator("#home-snapshot-card").is_visible()
        finally:
            page.close()
            ctx.close()
        assert not errors, f"JS errors [hide on ALL {width}]: {errors[:3]}"


def test_fix_stamps_a_snapshot_generation():
    """Source pin: the snapshot generation is bumped before the ALL early
    return and checked in both the reply and the failure branch. Since
    S144-U-1001 the bump and the ALL hide live in _homeSnapshotForTab,
    which _renderHomeSnapshot calls first and the tab pick calls too."""
    src = MAIN_JS.read_text(encoding="utf-8")
    start = src.index("function _homeSnapshotForTab(")
    assert start < src.index("function _renderHomeSnapshot(")
    assert "const gen = _homeSnapshotForTab(mode, el);" in src
    body = src[start:src.index("function _homeFetchFailed(", start)]
    bump = body.index("_HOME.snapGen = (_HOME.snapGen || 0) + 1")
    assert bump < body.index('if (mode === "ALL")')
    assert body.count("if (gen !== _HOME.snapGen) return;") == 2


def test_ascii_only():
    raw = Path(__file__).read_bytes()
    assert all(b < 0x80 for b in raw)
    assert b"\r" not in raw
