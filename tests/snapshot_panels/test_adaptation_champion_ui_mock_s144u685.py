"""
tests/snapshot_panels/test_adaptation_champion_ui_mock_s144u685.py
S144-U-685 (s144 uiux): on the Active Match ui_mock audit page the ADAPTATION
panel (web/js/main.js maybeRefreshAdaptation -> fetchAdaptation, GET
/api/adaptation) asks for the champion and enemy team the fixture depicts.

WHY. The ui_mock page has no game behind it, so the /api/state payload carries
no champion and no enemy team. S144-U-684 already routed the ask's MODE to the
landed fixture, but the champion still came from that empty payload, so every
League fixture (sr, aram, arena, brawl) asked /api/adaptation for nobody: the
panel painted "no data" and "-" under a Jinx / Senna / Vayne / Smolder render
whose coach block names the champion. MEASURED red on the prior tree with
this file (no League fixture asked /api/adaptation at all).

Ruling (docs/qa/UI_UX_PROGRAM_QA_2026-07-22.md, S144-U-685): on the fixture
path the ask takes the champion from the fixture's coach block (its
liveclient block as the fallback) and the enemy team from the same coach keys
the live payload is read with (liveclient.enemy_team as the fallback); the
/api/state payload is not read there, so a stray live payload never mixes
into an audit render. Off the mock path nothing changes. The TFT fixtures name
no champion, so they ask nothing (control).

Drive path: /?ui_mock=1&mode=<m>#active-match, the shipped ui_mock fixtures
(synthetic values, no game, match or player id). Every /api/adaptation request
is recorded and answered with one fixed "present" body, so the pin also reads
the champion line the panel paints from that answer.
"""
import json
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_REPO = Path(__file__).resolve().parents[2]
_FIXTURES = _REPO / "web" / "data" / "ui_mock"

_ANSWER = {
    "present": True, "champion": "", "mode": "", "games_played": 7,
    "wins": 4, "losses": 3, "win_rate": 4 / 7,
    "recent_win_rate": None, "recent_sample_size": 0,
    "counters": [], "top_items": [],
}


def _fixture(name: str) -> dict:
    return json.loads((_FIXTURES / f"active_match_{name}.json")
                      .read_text(encoding="utf-8"))


def _adaptation_asks(mock_server, pw_browser, mock_mode, state=None):
    mock_server._store["data"] = state or {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    asked: list[dict] = []

    def _record(route):
        qs = parse_qs(urlparse(route.request.url).query)
        ask = {k: v[0] for k, v in qs.items()}
        asked.append(ask)
        body = dict(_ANSWER, champion=ask.get("champion", ""),
                    mode=ask.get("mode", ""))
        route.fulfill(status=200, content_type="application/json",
                      body=json.dumps(body))

    page.route("**/api/adaptation?**", _record)
    page.route("**/api/trending?**",
               lambda r: r.fulfill(status=200,
                                   content_type="application/json",
                                   body='{"hot": [], "cold": []}'))
    page.route("**/api/minimap-crop*",
               lambda r: r.fulfill(status=404, body=""))
    try:
        page.goto(mock_server.url
                  + f"/?ui_mock=1&mode={mock_mode}#active-match",
                  wait_until="domcontentloaded", timeout=15_000)
        # The state poll drives the ask; bounded wait for the trending ask
        # (asked on every state tick, champion or not), then a settle.
        for _ in range(150):
            if asked:
                break
            page.wait_for_timeout(100)
        page.wait_for_timeout(1_500)
        painted = page.evaluate(
            "(document.getElementById('adapt-champ') || {}).textContent || ''")
    finally:
        ctx.close()
    assert not errors, errors[:3]
    return asked, painted


@pytest.mark.parametrize(("mock_mode", "want_mode"), [
    ("sr", "sr_ranked"),
    ("aram", "aram"),
    ("arena", "arena"),
    ("arena_live", "arena"),
    ("brawl", "brawl"),
])
def test_adaptation_asks_the_fixture_champion(mock_server, pw_browser,
                                              mock_mode, want_mode):
    fx = _fixture(mock_mode)
    champ = fx["coach"]["champion"]
    enemies = (fx["coach"].get("enemy_team")
               or fx["liveclient"]["enemy_team"])
    asked, painted = _adaptation_asks(mock_server, pw_browser, mock_mode)
    assert asked, (mock_mode, "never asked /api/adaptation")
    for ask in asked:
        assert ask.get("champion") == champ, (mock_mode, ask)
        assert ask.get("mode") == want_mode, (mock_mode, ask)
        assert ask.get("enemies", "").split(",") == enemies, (mock_mode, ask)
    assert painted == f"{champ}  ({want_mode})", (mock_mode, painted)


def test_a_live_payload_does_not_mix_into_the_fixture_ask(mock_server,
                                                         pw_browser):
    # A stray /api/state payload naming another champion is not read on the
    # fixture path: the audit render asks for the game it depicts.
    stray = {"mode_key": "client",
             "coach": {"champion": "Teemo", "enemy_comp": ["Garen"]}}
    asked, _painted = _adaptation_asks(mock_server, pw_browser, "sr",
                                       state=stray)
    assert asked, "never asked /api/adaptation"
    assert {a.get("champion") for a in asked} == {"Jinx"}, asked
    assert "Garen" not in {a.get("enemies", "") for a in asked}, asked


@pytest.mark.parametrize("mock_mode", ["tft", "tft_live"])
def test_tft_fixtures_ask_no_champion(mock_server, pw_browser, mock_mode):
    # Control: the TFT fixtures name no League champion, so there is nobody
    # to ask for (the page paints its "no data" line, as before).
    asked, painted = _adaptation_asks(mock_server, pw_browser, mock_mode)
    assert asked == [], (mock_mode, asked)
    assert painted in ("", "-"), (mock_mode, painted)
