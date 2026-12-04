"""
tests/snapshot_panels/test_trending_mode_ui_mock_s144u684.py
S144-U-684 (s144 uiux): on the Active Match ui_mock audit page the ADAPTATION
panel's hot / cold streak rows (web/js/main.js fetchTrending, GET
/api/trending) ask for the fixture's game mode, not ARAM.

WHY. The ui_mock page has no game behind it: /api/state carries no mode_key and
every health envelope reports "client", so the page mode stays "client" for
every League fixture (RM-897 stamps and holds the fixture mode for TFT only).
maybeRefreshAdaptation passed that "client" tag on, and fetchTrending maps
"client" to "aram", so ?ui_mock=1&mode=brawl (and sr, and arena) painted
ARAM streaks under a Brawl / SR / Arena audit render. Observed cycle 634 on
the brawl render; MEASURED red on the prior tree with this file (brawl, sr
and arena each asked only mode=aram).

Ruling (docs/qa/UI_UX_PROGRAM_QA_2026-07-22.md, S144-U-684): on the ui_mock
fixture path the adaptation / trending ask uses the landed fixture's mode and
asks nothing before the fixture lands; off the mock path nothing changes, and
the "client" -> aram default for the out-of-game page stays (the analyzer has
no client mode). The mode pill / body[data-mode] stamp is NOT widened here
(RM-897 keeps that TFT-only; widening it changes every League audit render).

Drive path: /?ui_mock=1&mode=<m>#active-match, the shipped ui_mock fixtures
(synthetic values, no game, match or player id). Every /api/trending request is
recorded and answered with an empty streak body. The ARAM fixture is the
control: it asked ARAM before and after.
"""
from urllib.parse import parse_qs, urlparse

import pytest

from tests.snapshot_panels.conftest import _WS_STUB


def _trending_modes(mock_server, pw_browser, mock_mode):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    asked: list[str] = []

    def _record(route):
        mode = parse_qs(urlparse(route.request.url).query).get("mode", [""])[0]
        asked.append(mode)
        route.fulfill(status=200, content_type="application/json",
                      body='{"hot": [], "cold": []}')

    page.route("**/api/trending?**", _record)
    page.route("**/api/minimap-crop*",
               lambda r: r.fulfill(status=404, body=""))
    try:
        page.goto(mock_server.url
                  + f"/?ui_mock=1&mode={mock_mode}#active-match",
                  wait_until="domcontentloaded", timeout=15_000)
        # Bounded wait for the first ask (the state poll drives it), then a
        # settle so a later ask with the wrong mode is still seen.
        for _ in range(150):
            if asked:
                break
            page.wait_for_timeout(100)
        page.wait_for_timeout(1_500)
        stamped = page.evaluate("document.body.dataset.mode || ''")
    finally:
        ctx.close()
    assert not errors, errors[:3]
    return asked, stamped


@pytest.mark.parametrize(("mock_mode", "want"), [
    ("brawl", "brawl"),
    ("sr", "sr_ranked"),
    ("arena", "arena"),
    ("aram", "aram"),       # control: asked ARAM before the fix too
])
def test_trending_asks_the_fixture_mode(mock_server, pw_browser,
                                        mock_mode, want):
    asked, _stamped = _trending_modes(mock_server, pw_browser, mock_mode)
    assert asked, (mock_mode, "never asked /api/trending")
    assert set(asked) == {want}, (mock_mode, want, asked)


def test_the_mode_stamp_is_not_widened(mock_server, pw_browser):
    # The fix routes the ask only; the page-wide mode stamp stays RM-897's
    # TFT-only hold, so a League fixture page never stamps the fixture's mode
    # (MEASURED on the prior tree: body[data-mode] is still unset here).
    _asked, stamped = _trending_modes(mock_server, pw_browser, "brawl")
    assert stamped in ("", "client"), stamped
