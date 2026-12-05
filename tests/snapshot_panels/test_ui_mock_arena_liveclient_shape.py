"""
tests/snapshot_panels/test_ui_mock_arena_liveclient_shape.py
The Arena Active Match ui_mock fixture's liveclient block is what the
/api/state producer really sends (session 144, lane uiux, S144-U-489; the
sixth and last fixture of the S144-U-483 row, after S144-U-481 did Mayhem,
S144-U-485 brawl, S144-U-486 complete, S144-U-487 SR and S144-U-488 ARAM).

THE DEFECT. /api/state.liveclient is dashboard/_liveclient.py
liveclient_summary(): derived scalars (hp / hp_max / level / kda / cs /
game_time_s / kill_participation_pct ...), the lean allPlayers roster
(_lean_roster), the per-player position / creep_score slice and an
activePlayer that carries the two identity keys only. It never sends
gameData or activePlayer.championStats. But web/data/ui_mock/
active_match_arena.json (the ?ui_mock=1&mode=arena audit fixture) carried
the RAW Live Client envelope: no level, no gold, no scores, no
owned_item_ids, no item display names and a rawChampionName that was the
plain champion name instead of the localization key the Live Client
serves. Every derived-shape reader came up empty on it: under &overlay=1
the stats panel gates on lc.hp_max (web/js/panels/stats_panel.js
renderStatsPanel) and stayed hidden, so the Arena overlay audit page never
showed the LVL / KDA panel a real Arena game shows.

THE FIX. The fixture's liveclient block is now exactly what
liveclient_summary() emits for the synthetic raw envelope below (gameMode
CHERRY, map 30, every position blank). The fixture's own values are kept
(Arena at 7:24, the twelve champions, names and six two-player teams with
their "100".."600" team strings, every row's item ids, Jinx's four items,
HP 2450 / 2680, mana 312 / 420). The stat lines are one real two-player
Arena (queue 1700, 16 players) game's, read from data/rewind_history.db at
7:24: the tracked player's sub-team and the next five sub-teams by sub-team
id are kept (the other two are dropped, so the lobby is the fixture's
twelve), members in participant order with the tracked player first;
kills / deaths / assists come from its CHAMPION_KILL events up to 444 000
ms whose killer and victim are both among those twelve (assists credited
to the twelve only), levels / creep scores (lane plus jungle minions) /
the operator's current gold from its 7:00 frame. Every kept player is
level 9 there, the bulk Arena level at 7:00; the prior coach level 12 is
not (19 of 2256 recorded queue-1700 7:00 frames), so coach.level now
equals the real line's 9. No game id, match id, puuid or Riot ID is copied
(RM-906). The twelve's kills equal their deaths (20 / 20).

Pinned here:
  - the fixture block equals the producer's output for that envelope (the
    sr_items / boots keys come from the static build tables, so those are
    pinned by shape and owned head, not by the suggested items);
  - no raw-envelope key survives (gameData, championStats, a non-lean row);
  - six disjoint two-player teams, lobby kills equal lobby deaths, the
    players slice is index-aligned with one active row, and the coach
    block agrees with the clock, the champion, the level and the inventory;
  - under ?ui_mock=1&mode=arena&overlay=1 the stats panel is shown with the
    Arena row set (LVL / KDA, no CS or KP row) and its You column reads the
    producer's level and KDA ratio.
"""
import json
import time
from pathlib import Path
from unittest import mock

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_ROOT = Path(__file__).resolve().parents[2]
_FIXTURE = _ROOT / "web" / "data" / "ui_mock" / "active_match_arena.json"

# name, championName, raw id, team, level, (kills, deaths, assists, creepScore)
_ROWS = [
    ("SamplePlayer", "Jinx", "Jinx", "100", 9, (1, 4, 0, 0)),
    ("MyDuo", "Karma", "Karma", "100", 9, (0, 4, 1, 0)),
    ("FoeOneA", "Garen", "Garen", "200", 9, (0, 1, 4, 0)),
    ("FoeOneB", "Lulu", "Lulu", "200", 9, (4, 2, 0, 0)),
    ("FoeTwoA", "Yasuo", "Yasuo", "300", 9, (0, 3, 2, 0)),
    ("FoeTwoB", "Yone", "Yone", "300", 9, (2, 2, 0, 0)),
    ("FoeThreeA", "Mundo", "DrMundo", "400", 9, (2, 0, 2, 0)),
    ("FoeThreeB", "Soraka", "Soraka", "400", 9, (2, 0, 2, 0)),
    ("FoeFourA", "Zed", "Zed", "500", 9, (3, 2, 0, 0)),
    ("FoeFourB", "Akali", "Akali", "500", 9, (0, 2, 3, 0)),
    ("FoeFiveA", "Vayne", "Vayne", "600", 9, (5, 0, 1, 0)),
    ("FoeFiveB", "Thresh", "Thresh", "600", 9, (1, 0, 5, 0)),
]
# Every row's recorded item ids (slot order); the tracked player's carry
# their display names, which owned_items reads.
_ITEMS = {
    "SamplePlayer": [3006, 3087, 3095, 3031],
    "MyDuo": [3504, 3107, 3158],
    "FoeOneA": [6630, 3047, 3071],
    "FoeOneB": [3504, 3107],
    "FoeTwoA": [6673, 3006, 3046],
    "FoeTwoB": [6673, 3006],
    "FoeThreeA": [3084, 3047, 3193],
    "FoeThreeB": [3504, 3107],
    "FoeFourA": [6701, 3158, 3142],
    "FoeFourB": [6653, 3020],
    "FoeFiveA": [3124, 3006, 3085],
    "FoeFiveB": [3190, 3047],
}
_MY_NAMES = ["Berserker's Greaves", "Statikk Shiv", "Stormrazor",
             "Infinity Edge"]
# Keys whose value comes from the static build tables (item_advisor and the
# DS next-buy fallback), not from the envelope.
_TABLE_KEYS = ("sr_items", "sr_boots_phase", "sr_boots_swap")


def _raw_envelope() -> dict:
    """A synthetic Live Client allgamedata frame, shaped like :2999's."""
    players = []
    for name, champ, raw, team, level, (k, d, a, cs) in _ROWS:
        items = []
        for slot, iid in enumerate(_ITEMS[name]):
            row = {"itemID": iid, "slot": slot}
            if name == "SamplePlayer":
                row["displayName"] = _MY_NAMES[slot]
            items.append(row)
        players.append({
            "summonerName": name, "riotIdGameName": name,
            "championName": champ,
            "rawChampionName": "game_character_displayname_" + raw,
            "team": team, "level": level, "position": "", "isDead": False,
            "scores": {"kills": k, "deaths": d, "assists": a,
                       "creepScore": cs},
            "items": items,
        })
    return {
        "activePlayer": {
            "summonerName": "SamplePlayer", "riotIdGameName": "SamplePlayer",
            "level": 9, "currentGold": 250,
            "championStats": {
                "currentHealth": 2450, "maxHealth": 2680,
                "resourceValue": 312, "resourceMax": 420,
                "resourceType": "MANA",
            },
        },
        "allPlayers": players,
        "events": {"Events": []},
        "gameData": {"gameMode": "CHERRY", "gameTime": 444.0,
                     "mapNumber": 30},
    }


def _produced() -> dict:
    from core.liveclient_cache import Snapshot
    from dashboard._liveclient import liveclient_summary
    snap = Snapshot(data=_raw_envelope(), ts=time.time())
    with mock.patch("core.liveclient_cache.get", return_value=snap):
        return liveclient_summary()


def _fixture() -> dict:
    return json.loads(_FIXTURE.read_text(encoding="utf-8"))


def test_fixture_liveclient_is_what_the_producer_sends():
    want = _produced()
    got = _fixture()["liveclient"]
    # Anchor: the producer really ran (an empty dict is its failure value).
    assert want.get("hp_max") == 2680 and len(want.get("allPlayers")) == 12
    assert want.get("game_mode") == "CHERRY"
    assert want.get("game_time_s") == 444 and want.get("game_time") == "7:24"
    strip = lambda d: {k: v for k, v in d.items() if k not in _TABLE_KEYS}  # noqa: E731
    assert strip(got) == strip(want)
    # Table-derived keys: same key set, and the owned head is the inventory.
    assert sorted(k for k in got if k in _TABLE_KEYS) == sorted(
        k for k in want if k in _TABLE_KEYS)
    owned = [r["name"] for r in got.get("sr_items", []) if r.get("owned")]
    assert owned == [r["name"] for r in want.get("sr_items", [])
                     if r["owned"]]
    for row in got.get("sr_items", []):
        assert set(row) == {"name", "owned", "next"}, row


def test_fixture_carries_no_raw_envelope_key():
    from dashboard._liveclient import _lean_roster
    lc = _fixture()["liveclient"]
    assert "gameData" not in lc
    assert set(lc["activePlayer"]) == {"summonerName", "riotIdGameName"}
    lean = set(_lean_roster([{}])[0])
    for row in lc["allPlayers"]:
        assert set(row) == lean, row
        assert row["rawChampionName"].startswith(
            "game_character_displayname_"), row
    for row in lc["players"]:
        assert set(row) == {"position", "team", "creep_score", "is_active"}


def test_teams_scores_roster_and_the_coach_block_agree():
    data = _fixture()
    lc, coach = data["liveclient"], data["coach"]
    rows = lc["allPlayers"]
    # Six two-player sub-teams; my duo is the ally team, the other ten the
    # enemy team.
    teams: dict[str, list[str]] = {}
    for row in rows:
        teams.setdefault(row["team"], []).append(row["championName"])
    assert sorted(teams) == ["100", "200", "300", "400", "500", "600"]
    assert all(len(v) == 2 for v in teams.values()), teams
    assert lc["ally_team"] == ["Jinx", "Karma"]
    assert len(lc["enemy_team"]) == 10
    assert not set(lc["ally_team"]) & set(lc["enemy_team"])
    # The twelve's kills equal their deaths (one lobby, every kill inside it).
    kills = sum(r["scores"]["kills"] for r in rows)
    deaths = sum(r["scores"]["deaths"] for r in rows)
    assert kills == deaths == 20
    # Arena has no lanes or minions: every position is blank and every creep
    # score 0; the slice stays index-aligned with one active row.
    players = lc["players"]
    assert len(players) == len(rows)
    assert [r["position"] for r in players] == [""] * 12
    assert [r["creep_score"] for r in players] == [0] * 12
    assert [i for i, r in enumerate(players) if r["is_active"]] == [0]
    assert lc["kda"] == "1/4/0" and lc["cs"] == 0 and lc["gold"] == 250
    # The coach block's own values (dashboard/_state_builder.py keeps them,
    # the merge only fills blanks) agree with the liveclient block. The coach
    # clock is game_time_s only, as the Arena coach serves it (S144-U-723:
    # it writes no "M:SS" game_time string, fixtures/arena_served.json).
    assert coach["game_time_s"] == lc["game_time_s"] == 444
    assert "game_time" not in coach and lc["game_time"] == "7:24"
    assert coach["champion"] == lc["champion"] == "Jinx"
    assert coach["level"] == lc["level"] == 9
    assert coach["items"] == lc["owned_items"] == _MY_NAMES
    assert lc["owned_item_ids"] == [str(i) for i in _ITEMS["SamplePlayer"]]


_PANEL_JS = """() => {
  const m = document.getElementById('am-statspanel');
  if (!m) return null;
  const cell = (k) => {
    const e = m.querySelector('.sp-you[data-c="' + k + '"]');
    return e ? e.textContent : null;
  };
  const keys = Array.from(m.querySelectorAll('.sp-you[data-c]'))
    .map((e) => e.dataset.c);
  return {hidden: m.hidden, shown: m.checkVisibility(), keys: keys,
          lvl: cell('lvl'), kda: cell('kda')};
}"""


@pytest.mark.parametrize("height", [1080, 920])
def test_overlay_stats_panel_reads_the_producer_values(
    height, mock_server, pw_browser
):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": height})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    try:
        page.goto(mock_server.url + "/?ui_mock=1&mode=arena&overlay=1",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "document.body.dataset.shell === 'overlay'"
            " && (document.getElementById('am-sub')?.textContent || '')"
            ".indexOf('InProgress') >= 0", timeout=10_000)
        page.wait_for_function(
            "(() => { const m = document.getElementById('am-statspanel');"
            " return !!m && !m.hidden; })()", timeout=10_000)
        got = page.evaluate(_PANEL_JS)
        # Arena rows are LVL / KDA only; kda ratio (1 + 0) / 4 = 0.25.
        assert got == {"hidden": False, "shown": True,
                       "keys": ["lvl", "kda"], "lvl": "9",
                       "kda": "0.3"}, got
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
