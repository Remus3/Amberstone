"""
tests/snapshot_panels/test_ds_card_request_mode_brawl_s144u681.py
S144-U-681 (s144 uiux): in a Brawl game every Active Match DS card asks its
route for SR, the mode the brawl coach itself scores that game in.

WHY. RC's "brawl" mode_key is NOT Riot's Brawl (DDragon map 35). Riot's Brawl
is a forbidden mode, stopped upstream as MODE_UNSUPPORTED (Riot compliance
2026-08-11, docs/OVERLAY_COMPLIANCE_PLAN.md); what reaches MODE_BRAWL is URF /
ARURF / ONEFORALL / GAMEMODEX / NEXUSBLITZ, which play on SR items, and
coaches/brawl_coach.py _ds_engine_mode / _ds_resolver_mode return SR / sr for
every one of them. The DS engine reads mode=BRAWL as map 35 (rank.MODE_MAP_ID),
so a card that asked BRAWL scored the game against the wrong item pool:
MEASURED 2026-12-04 in process (real DataSnapshot, no :8860 call),
routes_spike_curve._build_champ_curve("Ahri", "mage", ...) gives a different
curve for BRAWL than for SR (first points 0.0296 vs 0.0314, 0.0520 vs 0.0582);
Jinx, Darius and Leona curves were equal.

The six cards fed _amDsSyntheticCs (queue 420 in a brawl game) already asked
SR; the combo card (_amDsComboMode), the spike-marker strip and the threat
donuts (_SPK_MODE_MAP / _amThreatMode) asked BRAWL. MEASURED red on the prior
tree with this file. Ruling: every DS card asks SR in a brawl game; see
docs/qa/UI_UX_PROGRAM_QA_2026-07-22.md (S144-U-681).

Drive path: /?ui_mock=1&mode=brawl#active-match, the shipped ui_mock fixture
(synthetic values, no game, match or player id). Every request carrying
a mode parameter to one of the DS routes below is recorded and answered 404 (the cards draw their degraded
state; only the request is pinned). The ARAM fixture is the control: its DS
requests still ask ARAM.
"""
from urllib.parse import parse_qs, urlparse

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

# Every DS route an Active Match card can ask with a mode parameter.
_DS_ROUTES = ("ds-combo", "ds-relscore", "ds-sweep", "ds-profile",
              "ds-matchup", "ds-knobs", "ds-statcheck", "spike-markers",
              "spike-curve", "damage-mix")

# Requests that must be seen in both renders: the combo card and the spike-marker
# strip (two of the three that asked BRAWL) and the relscore card (fed by the
# synthetic cs).
_MUST_ASK = ("ds-combo", "ds-relscore", "spike-markers")


def _modes_by_route(mock_server, pw_browser, mock_mode):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    asked: dict[str, set[str]] = {}

    def _record(route):
        u = urlparse(route.request.url)
        mode = parse_qs(u.query).get("mode")
        if mode is not None:
            asked.setdefault(u.path.rsplit("/", 1)[-1], set()).add(mode[0])
        route.fulfill(status=404, body="")

    for name in _DS_ROUTES:
        page.route(f"**/api/{name}?**", _record)
    page.route("**/api/minimap-crop*",
               lambda r: r.fulfill(status=404, body=""))
    try:
        page.goto(mock_server.url
                  + f"/?ui_mock=1&mode={mock_mode}#active-match",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            """() => { const el = document.getElementById('csv-sugg-ds-combo');
                       return el && !el.hidden; }""",
            timeout=15_000)
        # Bounded wait for the must-ask requests, then a short settle so a late
        # request asking the wrong mode is still seen.
        for _ in range(100):
            if all(name in asked for name in _MUST_ASK):
                break
            page.wait_for_timeout(100)
        page.wait_for_timeout(500)
    finally:
        ctx.close()
    assert not errors, errors[:3]
    return asked


@pytest.mark.parametrize(("mock_mode", "want"), [("brawl", "SR"), ("aram", "ARAM")])
def test_every_ds_card_asks_the_mode_the_coach_scores(
        mock_server, pw_browser, mock_mode, want):
    asked = _modes_by_route(mock_server, pw_browser, mock_mode)
    for name in _MUST_ASK:
        assert name in asked, (mock_mode, name, "never asked", sorted(asked))
    wrong = {name: sorted(modes) for name, modes in asked.items()
             if modes != {want}}
    assert not wrong, (mock_mode, want, wrong)
