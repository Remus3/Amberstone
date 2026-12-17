"""
tests/snapshot_panels/test_ds_card_request_mode_s144u677.py
S144-U-677 (s144 uiux): the Active Match DS sweep, matchup and profile cards
ask their routes for the mode of the game the operator is playing.

WHY. The three cards are fed a champ-select-shaped state by active_match.js
_amDsSyntheticCs, which carries queue_id 420 / 450 / 1750 for an SR / ARAM /
Arena game precisely so the DS cards can derive the DS mode (the relscore,
knobs and statcheck cards do: queue_id -> SR / ARAM / ARENA). The sweep
(ds_sweep.js renderDsSweepForChampSelect), matchup
(ds_matchup.js renderDsMatchupForChampSelect) and profile
(ds_profile.js renderDsProfileForChampSelect) cards ignored it and sent a
hard-coded mode=SR, so in an ARAM or Arena game they asked
/api/ds-sweep, /api/ds-matchup and /api/ds-profile for Summoner's Rift numbers
while the relscore card next to them asked for ARAM / ARENA. All three routes
accept SR / ARAM / ARENA / BRAWL (RM-1327 / RM-1330). Today the route numbers
do not move with the mode (no apply_mode_modifiers), so the visible effect is
nil; the request is what was wrong, and it is what this file pins. MEASURED
red on the prior tree with this file: every ARAM and Arena request said
mode=SR.

Drive path: /?ui_mock=1&mode=<sr|aram|arena_live>#active-match, the shipped
ui_mock fixtures (synthetic values, no game, match or player id), with the
three routes answered by small synthetic payloads and every request URL
recorded. The SR fixture is the control: it still asks mode=SR.
"""
import json
from urllib.parse import parse_qs, urlparse

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_SWEEP = {
    "ok": True, "champion": "X", "axis": "target_armor", "mode": "SR",
    "points": [{"x": 0, "dps": 812.4}, {"x": 60, "dps": 604.1},
               {"x": 120, "dps": 486.9}],
}
_PROFILE = {
    "ok": True, "champion": "X", "mode": "SR",
    "axes": [{"key": "waveclear", "label": "Waveclear", "pct": 71,
              "tier": "high", "detail": "fast"}],
}
_MATCHUP = {
    "ok": True, "champ_a": "X", "champ_b": "Y", "mode": "SR",
    "verdict": "even", "swing_pct": 4.0, "pct_a_removed": 0.3,
    "pct_b_removed": 0.55, "notes": [],
}
_ROUTES = (("ds-sweep", _SWEEP), ("ds-profile", _PROFILE),
           ("ds-matchup", _MATCHUP))

# The relscore card already derives its mode from the same synthetic queue_id;
# it is read here as the reference the three cards must agree with.
_CASES = [("sr", "SR"), ("aram", "ARAM"), ("arena_live", "ARENA")]


def _modes_asked(mock_server, pw_browser, mock_mode):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    asked: dict[str, list[str]] = {name: [] for name, _ in _ROUTES}
    asked["ds-relscore"] = []

    def _answer(name, payload):
        def _h(route):
            asked[name].append(route.request.url)
            route.fulfill(status=200, content_type="application/json",
                          body=json.dumps(payload))
        return _h

    for name, payload in _ROUTES:
        page.route(f"**/api/{name}?**", _answer(name, payload))

    def _relscore(route):
        asked["ds-relscore"].append(route.request.url)
        route.fulfill(status=404, body="")

    page.route("**/api/ds-relscore**", _relscore)
    page.route("**/api/minimap-crop*",
               lambda r: r.fulfill(status=404, body=""))
    try:
        page.goto(mock_server.url
                  + f"/?ui_mock=1&mode={mock_mode}#active-match",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            """() => ['csv-sugg-ds-sweep', 'csv-sugg-ds-profile',
                      'csv-sugg-ds-matchup'].every((id) => {
                 const el = document.getElementById(id);
                 return el && !el.hidden
                   && el.textContent.trim().length > 0; })""",
            timeout=15_000)
    finally:
        ctx.close()
    assert not errors, errors[:3]
    out = {}
    for name, urls in asked.items():
        out[name] = sorted({(parse_qs(urlparse(u).query).get("mode")
                             or ["<none>"])[0] for u in urls})
    return out, asked


@pytest.mark.parametrize(("mock_mode", "want"), _CASES)
def test_the_ds_cards_ask_for_the_live_game_mode(
        mock_server, pw_browser, mock_mode, want):
    modes, asked = _modes_asked(mock_server, pw_browser, mock_mode)
    for name, _ in _ROUTES:
        assert asked[name], (mock_mode, name, "card never asked its route")
        assert modes[name] == [want], (mock_mode, name, modes[name])
    # The relscore card in the same pane derives its mode from the same
    # synthetic queue_id; the three cards now agree with it.
    assert asked["ds-relscore"], (mock_mode, "relscore never asked")
    assert modes["ds-relscore"] == [want], (mock_mode, modes["ds-relscore"])
