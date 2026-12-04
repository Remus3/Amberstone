"""
tests/snapshot_panels/test_am_ds_cards_live_level_s144u675.py
S144-U-675 (session 144, lane uiux): the Active Match RELATIVE ITEM POWER
card (#csv-ds-relscore, web/js/panels/ds_relscore.js) and the FIGHT MODEL
card (#csv-ds-knobs, web/js/panels/ds_knobs.js) ask the DS engine at the
operator's LIVE champion level, not at a fixed level 11.

MEASURED headless at 1920x920 under ?ui_mock=1&mode=aram (Senna, coach and
liveclient level 13), before the fix:
  /api/ds-relscore?champion=Senna&mode=ARAM&level=11&items=3033,3047,3071
  /api/ds-knobs?champion=Senna&mode=ARAM&level=11&items=3033,3047,3071
while the combo card and the spike markers on the same page asked level 13.
Both cards were written for champ select (no level yet, so 11 stood in for
"mid game") and moved to Active Match in QA 2026-07-03 B20/B22 with the
constant kept. The route uses the level twice (dashboard/routes_ds_relscore.py
_compute: the champion's stats at that level and the auto-resolved enemy
armor / MR from compute_enemy_stats(mode, level)), so a level 13 Senna was
scored as a level 11 one against level 11 resists. The SR fixture sits at
level 11, which is why no SR render showed it.

RULING: the synthetic champ-select state _amDsSyntheticCs builds carries
live_level (the coach row's level, else the liveclient's), and both cards
read it when it is an integer 1..18; anything else (champ select, a missing
or junk level) keeps the old 11.

Pinned per fixture (aram 13, arena 9, complete 16) on the request each card
sends, plus a control that the combo card agrees on the level.

Reverses if: the cards move back to champ select only, or the routes stop
taking a level (the request pins fail first).
"""
import json
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_MOCK = Path(__file__).resolve().parents[2] / "web" / "data" / "ui_mock"


def _render(pw_browser, mock_server, query):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list = []
    asked: dict = {"relscore": [], "knobs": [], "combo": []}
    page.on("pageerror", lambda err: errors.append(str(err)))

    def _record(kind):
        def _h(route, request):
            asked[kind].append(parse_qs(urlparse(request.url).query))
            route.fulfill(status=503, content_type="application/json",
                          body=json.dumps({"ok": False, "error": "stub"}))
        return _h

    # String-glob matchers written at the call site (RM-1506).
    page.route("**/api/ds-relscore*", _record("relscore"))
    page.route("**/api/ds-knobs*", _record("knobs"))
    page.route("**/api/ds-combo*", _record("combo"))
    try:
        page.goto(mock_server.url + "/" + query + "#active-match",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "(document.getElementById('am-sub')?.textContent || '')"
            ".indexOf('InProgress') >= 0",
            timeout=15_000)
        deadline = 0
        while deadline < 30 and not (asked["relscore"] and asked["knobs"]
                                     and asked["combo"]):
            page.wait_for_timeout(250)
            deadline += 1
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    return asked


@pytest.mark.parametrize(("mode", "level"), [
    ("aram", 13), ("arena", 9), ("complete", 16)])
def test_relscore_and_knobs_ask_the_live_level(mock_server, pw_browser,
                                               mode, level):
    fx = json.loads((mock_server.web_root / "data" / "ui_mock"
                     / f"active_match_{mode}.json").read_text(encoding="utf-8")) \
        if hasattr(mock_server, "web_root") else None
    if fx is not None:
        assert fx["coach"]["level"] == level, fx["coach"].get("level")
    asked = _render(pw_browser, mock_server, f"?ui_mock=1&mode={mode}")
    assert asked["relscore"], "the relative item power card never asked"
    assert asked["knobs"], "the fight model card never asked"
    for kind in ("relscore", "knobs"):
        for q in asked[kind]:
            assert q.get("level") == [str(level)], (kind, q)
    # Control: the combo card on the same page already reads the live level.
    assert asked["combo"], "the combo card never asked"
    assert asked["combo"][-1].get("level") == [str(level)], asked["combo"][-1]
