"""
tests/snapshot_panels/test_lobby_party_rank_s144r26a.py
S144-R-26 (a): the live Pre-Game Lobby party row shows a partner's solo rank.

The party row (web/js/main.js _renderPartyMembers, its "Section 2") renders
"<TIER> <DIV> <LP> LP" when the member carries m.rank.tier, "LVL n : Unranked"
for a tierless rank object and "LVL n" with no rank object (S144-U-471). Live,
no member ever carried a rank, so every partner read Unranked (LOBBY_QA_2026-07-04
G3). dashboard/_party_mains.py now merges each partner's League-V4 solo entry
into lobby.members[], and the tierless UNRANKED_RANK when League-V4 holds none.

Drive path: the lcu block is produced by the REAL backend
(dashboard._party_mains refresh + enrich_party_mains, Riot calls stubbed),
then served from a routed /api/state with phase "Lobby" and NO ui_mock, so
the panel paints from state.latest.lcu exactly as it does live (the ui_mock
path would paint web/data/ui_mock/lobby.json, which already carries ranks).
Headless Chromium only; every name is synthetic (RM-906).
"""
import json

import pytest

import core.archetype_picks as AP
import core.riot_api as RA
import dashboard._party_mains as PM
from tests.snapshot_panels._route_match import on_path
from tests.snapshot_panels.conftest import _WS_STUB

_SOLO = {"P-RankedMate": [{"queueType": "RANKED_SOLO_5x5", "tier": "DIAMOND",
                           "rank": "IV", "leaguePoints": 47}],
         "P-FlexMate": [{"queueType": "RANKED_FLEX_SR", "tier": "GOLD",
                         "rank": "I", "leaguePoints": 9}]}


def _member(game, level, *, is_self=False, leader=False):
    return {"riot_id": f"{game}#NA1", "game_name": game, "tag_line": "NA1",
            "summoner_name": game, "is_self": is_self, "is_leader": leader,
            "summoner_level": level}


@pytest.fixture
def lcu(monkeypatch):
    """The lcu envelope after the real enrichment, Riot calls stubbed."""
    PM._reset_cache_for_tests()
    monkeypatch.setattr(PM, "_maybe_trigger", lambda *a, **k: None)
    monkeypatch.setattr(RA, "get_account_by_riot_id",
                        lambda g, t, **k: {"puuid": f"P-{g}"})
    monkeypatch.setattr(RA, "get_summoner_rank",
                        lambda p, region="na1": _SOLO.get(p, []))
    monkeypatch.setattr(RA, "get_top_champion_masteries",
                        lambda p, **k: [{"championId": 222,
                                         "championLevel": 7,
                                         "championPoints": 43989}])
    monkeypatch.setattr(AP, "champion_name_by_key", lambda cid: "Jinx")
    members = [_member("SampleSelf", 372, is_self=True, leader=True),
               _member("RankedMate", 218), _member("FlexMate", 55)]
    PM._refresh(members, PM._member_key(members), PM._DEFAULT_REGION)
    yield PM.enrich_party_mains({
        "phase": "Lobby",
        "lobby": {"queue_id": 420, "queue_name": "Ranked Solo/Duo",
                  "party_size": 3, "max_party_size": 5, "is_leader": True,
                  "party_type": "open", "search_state": "Idle",
                  "members": members}})
    PM._reset_cache_for_tests()


_READ_ROWS = """() => Array.from(
  document.querySelectorAll('#lv-members-list > li')).map((li) => {
    const n = li.querySelector('.lobby-member-name');
    const r = li.querySelector('.lv-party-section-rank');
    return {name: n ? n.textContent.trim() : null,
            rank: r ? r.textContent.trim() : null};
  })"""


def test_party_row_renders_partner_rank_and_unranked_fallback(
        mock_server, pw_browser, lcu):
    body = json.dumps({"lcu": lcu})
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(ignore_https_errors=True,
                                 viewport={"width": 1920, "height": 1080})
    ctx.route(on_path("/api/state"),
              lambda route, request: route.fulfill(
                  status=200, content_type="application/json", body=body))
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    try:
        page.goto(mock_server.url + "/#lobby", wait_until="domcontentloaded",
                  timeout=15_000)
        page.wait_for_function(
            "document.querySelector('#lv-members-list') && document"
            ".querySelector('#lv-members-list').textContent"
            ".indexOf('FlexMate') >= 0",
            timeout=15_000)
        rows = {r["name"]: r["rank"] for r in page.evaluate(_READ_ROWS)}
    finally:
        ctx.close()
    assert not errors, errors[:3]
    assert rows.get("RankedMate") == "DIAMOND IV 47 LP", rows
    assert rows.get("FlexMate") == "LVL 55 : Unranked", rows
    # The self row is out of scope (own rank is the home header's): it carries
    # no rank object, so S144-U-471's row makes no rank claim for it.
    assert rows.get("SampleSelf") == "LVL 372", rows
