"""
tests/snapshot_panels/test_champ_select_cc_chip_mode_s144u908.py
S144-U-908: the champ select TEAM ANALYSIS CC chips ask their routes for the
mode of the queue being drafted, from the one core-pinned queue table.

web/js/panels/champ_select.js held three hand-kept copies of a queue -> CC
mode map (_csvRenderCcBlendedEhpThreat, _csvRenderCcConditionalPressure,
_csvTaContext). Each named SR only for 400 / 420 / 430 / 700, KIWI only for
2400 and ARENA for 1700 / 1710 / 1750, and sent ARAM for everything else.
So a Ranked Flex (440), Swiftplay (480), Quickplay (490), Ranked 5s (710) or
bot (830-893) draft, and the rotating Rift queues (900 ARURF, 1900 URF), asked
/api/cc-blended-ehp-threat and /api/cc-conditional-pressure for ARAM, where
agents/daemon_slayer/cc_pressure.py applies the per-champion aramTenacity
balance: the chips quoted ARAM-adjusted CC seconds on Summoner's Rift. The
ARAM Mayhem variants (2401 / 2403 / 2405 / 2410 / 2450) asked ARAM where
2400 asks KIWI.

MEASURED headless before the fix (this file, the ui_mock champ-select
fixtures, every CC request URL recorded): 440 / 480 / 490 / 710 / 870 / 900 /
1900 / "440" asked mode=ARAM on both routes; 2401-2450 asked ARAM; the
controls (420 SR, 450 ARAM, 920 ARAM, 2400 KIWI, 1750 ARENA, unknown 9999
ARAM) held.

Contract pinned here (headless Chromium, /?ui_mock=1&mode=<sr|aram|arena>
#champ-select with the fixture's queue_id replaced):
  - every Summoner's Rift queue the dashboard names (the draft queues and the
    rotating 900 / 1020 / 1400 / 1900) asks SR on both routes;
  - 720 ARAM Clash asks ARAM, every ARAM Mayhem id (2400 set) asks KIWI;
  - Arena asks ARENA; a digit-string id reads as its number;
  - a queue the dashboard does not name keeps the old ARAM default (the
    routes' own default);
  - the TEAM ANALYSIS header verdict reads the payload the chips fetched
    (the same mode key), so it quotes the CC chains, never "reading team
    profile...".
"""
import json
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_champ_select_pickban_display_names import (
    _NO_MOTION,
)

_MOCK = Path(__file__).resolve().parents[2] / "web" / "data" / "ui_mock"

_BLENDED = {
    "ok": True, "tier": "bad",
    "ally_avg_cc_blended_ehp": 2400, "enemy_avg_cc_blended_ehp": 2100,
    "ally_total_cc_seconds": 1.0, "enemy_total_cc_seconds": 3.0,
}
_CONDITIONAL = {
    "ok": True, "tier": "bad",
    "ally_total_cc_seconds": 1.0, "enemy_total_cc_seconds": 3.0,
}
_VERDICT = "CC deficit - enemy chains 3.0s vs your 1.0s"

_READY = (
    "() => { const v = document.getElementById('csv-ta-verdict');"
    " return !!(v && v.textContent.indexOf('CC deficit') === 0); }")


def _open_read(mock_server, pw_browser, layout, queue_id):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    page.add_init_script(_NO_MOTION)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    name = f"champ_select_{layout}.json"
    doc = json.loads((_MOCK / name).read_text(encoding="utf-8"))
    doc["champ_select"]["queue_id"] = queue_id
    body = json.dumps(doc)
    asked: dict[str, list[str]] = {"blended": [], "conditional": []}

    def _answer(key, payload):
        def _h(route):
            q = parse_qs(urlparse(route.request.url).query,
                         keep_blank_values=True)
            asked[key].extend(q.get("mode", ["<none>"]))
            route.fulfill(status=200, content_type="application/json",
                          body=json.dumps(payload))
        return _h

    page.route(f"**/data/ui_mock/{name}*",
               lambda r: r.fulfill(status=200, body=body,
                                   content_type="application/json"))
    page.route("**/api/cc-blended-ehp-threat?**",
               _answer("blended", _BLENDED))
    page.route("**/api/cc-conditional-pressure?**",
               _answer("conditional", _CONDITIONAL))
    page.route("**/api/champ-select/adaptive-summoners*",
               lambda r: r.fulfill(status=200, body="{}",
                                   content_type="application/json"))
    page.route("**/api/minimap-crop*", lambda r: r.fulfill(status=404, body=""))
    try:
        page.goto(mock_server.url + f"/?ui_mock=1&mode={layout}#champ-select",
                  wait_until="domcontentloaded", timeout=15_000)
        try:
            page.wait_for_function(_READY, timeout=12_000)
        except Exception:  # noqa: BLE001 - read what is there and report it
            pass
        page.wait_for_timeout(300)
        verdict = page.evaluate(
            "() => (document.getElementById('csv-ta-verdict') || {})"
            ".textContent || ''")
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"
    return {
        "blended": sorted(set(asked["blended"])),
        "conditional": sorted(set(asked["conditional"])),
        "verdict": verdict,
    }


_CASES = [
    # Summoner's Rift queues the old maps sent to ARAM.
    ("sr", 440, "SR"), ("sr", 480, "SR"), ("sr", 490, "SR"),
    ("sr", 710, "SR"), ("sr", 870, "SR"), ("sr", "440", "SR"),
    # Rotating modes on the Rift: no ARAM balance applies.
    ("sr", 900, "SR"), ("sr", 1900, "SR"),
    # ARAM family: Clash is ARAM, every Mayhem id is KIWI like 2400.
    ("aram", 720, "ARAM"), ("aram", 2401, "KIWI"), ("aram", 2403, "KIWI"),
    ("aram", 2405, "KIWI"), ("aram", 2410, "KIWI"), ("aram", 2450, "KIWI"),
    ("aram", "2401", "KIWI"),
    # Controls: what the old maps already answered right.
    ("sr", 420, "SR"), ("aram", 450, "ARAM"), ("aram", 920, "ARAM"),
    ("aram", 2400, "KIWI"), ("arena", 1750, "ARENA"),
    ("aram", 9999, "ARAM"),
]


@pytest.mark.parametrize(("layout", "queue_id", "want"), _CASES)
def test_cc_chips_ask_the_queue_mode(layout, queue_id, want, mock_server,
                                     pw_browser):
    out = _open_read(mock_server, pw_browser, layout, queue_id)
    assert out["blended"] == [want], out
    assert out["conditional"] == [want], out
    # The header verdict reads the cache under the same mode key the chips
    # filled; a different key reads nothing and says "reading team
    # profile...".
    assert out["verdict"] == _VERDICT, out
