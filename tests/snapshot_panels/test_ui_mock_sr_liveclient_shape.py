"""
tests/snapshot_panels/test_ui_mock_sr_liveclient_shape.py
The SR Active Match ui_mock fixture's liveclient block is what the
/api/state producer really sends (session 144, lane uiux, S144-U-487; the
fourth fixture of the S144-U-483 row, after S144-U-481 did Mayhem,
S144-U-485 brawl and S144-U-486 complete).

THE DEFECT. /api/state.liveclient is dashboard/_liveclient.py
liveclient_summary(): derived scalars (hp / hp_max / level / kda / cs /
game_time_s / kill_participation_pct ...), the lean allPlayers roster
(_lean_roster), the per-player position / creep_score slice and an
activePlayer that carries the two identity keys only. It never sends
gameData or activePlayer.championStats. But web/data/ui_mock/
active_match_sr.json (the ?ui_mock=1&mode=sr audit fixture, the default
Active Match mock and the one most snapshot modules drive) carried the RAW
Live Client envelope plus a hand-written players slice: no level, no gold,
no scores, no owned_item_ids. Every derived-shape reader came up empty on
it: under &overlay=1 the stats panel gates on lc.hp_max
(web/js/panels/stats_panel.js renderStatsPanel) and stayed hidden, so the
SR overlay audit page never showed the panel a real SR game shows.

THE FIX. The fixture's liveclient block is now exactly what
liveclient_summary() emits for the synthetic raw envelope below. The
fixture's own values are kept (SR at 18:42, the ten champions, names and
teams, every row's item ids, Jinx's three items, HP 1843 / 1950, mana
287 / 410). The stat lines (levels, kills / deaths / assists, creep scores
and the operator's current gold) are one real ranked SR game's, read from
data/rewind_history.db at 18:42: per-player kills / deaths / assists from
its CHAMPION_KILL events up to 1 122 000 ms, levels / creep scores (lane
plus jungle minions) / gold from its 18:00 frame, mapped by team position
(blue side = ORDER). The prior hand-written creep scores are replaced, so
no stat line is invented. No game id, match id, puuid or Riot ID is copied
(RM-906). Every team's kills equal the other team's deaths (19 / 15), and
the operator's level 11 matches the coach block's.

Pinned here:
  - the fixture block equals the producer's output for that envelope (the
    sr_items / boots keys come from the static build tables, so those are
    pinned by shape and owned head, not by the suggested items);
  - no raw-envelope key survives (gameData, championStats, a non-lean row);
  - teams are disjoint, scores are consistent across teams, the players
    slice is index-aligned with one active row, and the coach block agrees
    with the clock, the champion, the level and the inventory;
  - under ?ui_mock=1&mode=sr&overlay=1 the stats panel is shown and its
    You column reads the producer's level, CS, KDA ratio and KP.
"""
import json
import time
from pathlib import Path
from unittest import mock

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_ROOT = Path(__file__).resolve().parents[2]
_FIXTURE = _ROOT / "web" / "data" / "ui_mock" / "active_match_sr.json"

# name, champion, team, position, level, (kills, deaths, assists, creepScore)
_ROWS = [
    ("TopGapper", "Jax", "ORDER", "TOP", 13, (7, 4, 0, 124)),
    ("JgUnit", "LeeSin", "ORDER", "JUNGLE", 10, (1, 2, 5, 105)),
    ("MidCarry", "Syndra", "ORDER", "MIDDLE", 10, (5, 4, 1, 67)),
    ("SamplePlayer", "Jinx", "ORDER", "BOTTOM", 11, (5, 3, 1, 136)),
    ("HookKing", "Thresh", "ORDER", "UTILITY", 8, (1, 2, 7, 7)),
    ("BlindPick99", "Teemo", "CHAOS", "TOP", 12, (4, 7, 0, 133)),
    ("SpiderMain", "Elise", "CHAOS", "JUNGLE", 11, (3, 3, 2, 112)),
    ("TimeWarp", "Ekko", "CHAOS", "MIDDLE", 12, (5, 3, 1, 134)),
    ("BotDC", "Kaisa", "CHAOS", "BOTTOM", 10, (2, 3, 3, 109)),
    ("GrabBag", "Blitzcrank", "CHAOS", "UTILITY", 9, (1, 3, 7, 15)),
]
# Every row's recorded item ids (slot order); the tracked player's carry
# their display names, which owned_items reads.
_ITEMS = {
    "TopGapper": [3074, 3047, 3133],
    "JgUnit": [6701, 3158],
    "MidCarry": [6655, 3020],
    "SamplePlayer": [3006, 3087, 3085],
    "HookKing": [3190, 3158],
    "BlindPick99": [3115, 3020, 3157],
    "SpiderMain": [3742, 3111],
    "TimeWarp": [6653, 3020],
    "BotDC": [3124, 3006],
    "GrabBag": [3190, 3047],
}
_MY_NAMES = ["Berserker's Greaves", "Statikk Shiv", "Runaan's Hurricane"]
# Keys whose value comes from the static build tables (item_advisor and the
# DS next-buy fallback), not from the envelope.
_TABLE_KEYS = ("sr_items", "sr_boots_phase", "sr_boots_swap")


def _raw_envelope() -> dict:
    """A synthetic Live Client allgamedata frame, shaped like :2999's."""
    players = []
    for name, champ, team, pos, level, (k, d, a, cs) in _ROWS:
        items = []
        for slot, iid in enumerate(_ITEMS[name]):
            row = {"itemID": iid, "slot": slot}
            if name == "SamplePlayer":
                row["displayName"] = _MY_NAMES[slot]
            items.append(row)
        players.append({
            "summonerName": name, "riotIdGameName": name,
            "championName": champ,
            "rawChampionName": "game_character_displayname_" + champ,
            "team": team, "level": level, "position": pos, "isDead": False,
            "scores": {"kills": k, "deaths": d, "assists": a,
                       "creepScore": cs},
            "items": items,
        })
    return {
        "activePlayer": {
            "summonerName": "SamplePlayer", "riotIdGameName": "SamplePlayer",
            "level": 11, "currentGold": 695,
            "championStats": {
                "currentHealth": 1843, "maxHealth": 1950,
                "resourceValue": 287, "resourceMax": 410,
                "resourceType": "MANA",
            },
        },
        "allPlayers": players,
        "events": {"Events": []},
        "gameData": {"gameMode": "CLASSIC", "gameTime": 1122.0,
                     "mapNumber": 11},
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
    assert want.get("hp_max") == 1950 and len(want.get("allPlayers")) == 10
    assert want.get("game_mode") == "CLASSIC"
    assert want.get("game_time_s") == 1122 and want.get("game_time") == "18:42"
    strip = lambda d: {k: v for k, v in d.items() if k not in _TABLE_KEYS}  # noqa: E731
    assert strip(got) == strip(want)
    # Table-derived keys: same key set, and the owned head is the inventory.
    assert sorted(k for k in got if k in _TABLE_KEYS) == sorted(
        k for k in want if k in _TABLE_KEYS)
    owned = [r["name"] for r in got.get("sr_items", []) if r.get("owned")]
    assert owned == [r["name"] for r in want["sr_items"] if r["owned"]]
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
    assert not set(lc["ally_team"]) & set(lc["enemy_team"])
    assert len(set(lc["ally_team"] + lc["enemy_team"])) == 10
    kills = {"ORDER": 0, "CHAOS": 0}
    deaths = {"ORDER": 0, "CHAOS": 0}
    for row in lc["allPlayers"]:
        kills[row["team"]] += row["scores"]["kills"]
        deaths[row["team"]] += row["scores"]["deaths"]
    assert kills["ORDER"] == deaths["CHAOS"] == 19
    assert kills["CHAOS"] == deaths["ORDER"] == 15
    # The players slice stays index-aligned with one active row (the
    # role-matched DS matchup branch reads it, test_ds_matchup_panel.py).
    players = lc["players"]
    assert len(players) == len(lc["allPlayers"])
    assert [r["position"] for r in players] == [r[3] for r in _ROWS]
    assert [r["creep_score"] for r in players] == [r[5][3] for r in _ROWS]
    assert [i for i, r in enumerate(players) if r["is_active"]] == [3]
    # The coach block's own values (dashboard/_state_builder.py keeps them,
    # the merge only fills blanks) agree with the liveclient block. The SR
    # coach serves its clock as game_time_s only, no "M:SS" string
    # (S144-U-723, fixtures/sr.json).
    assert coach["game_time_s"] == lc["game_time_s"]
    assert "game_time" not in coach
    assert coach["champion"] == lc["champion"]
    assert coach["level"] == lc["level"]
    assert coach["items"] == lc["owned_items"] == _MY_NAMES
    assert lc["owned_item_ids"] == [str(i) for i in _ITEMS["SamplePlayer"]]


_PANEL_JS = """() => {
  const m = document.getElementById('am-statspanel');
  if (!m) return null;
  const cell = (k) => {
    const e = m.querySelector('.sp-you[data-c="' + k + '"]');
    return e ? e.textContent : null;
  };
  return {hidden: m.hidden, shown: m.checkVisibility(),
          lvl: cell('lvl'), cs: cell('cs'), kda: cell('kda'),
          kp: cell('kp')};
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
        page.goto(mock_server.url + "/?ui_mock=1&mode=sr&overlay=1",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "document.body.dataset.shell === 'overlay'"
            " && (document.getElementById('am-sub')?.textContent || '')"
            ".indexOf('InProgress') >= 0", timeout=10_000)
        page.wait_for_function(
            "(() => { const m = document.getElementById('am-statspanel');"
            " return !!m && !m.hidden; })()", timeout=10_000)
        got = page.evaluate(_PANEL_JS)
        # kda ratio (5 + 1) / 3 = 2.0, one decimal (S144-U-530); kp 6 of 19 team kills = 32 percent.
        assert got == {"hidden": False, "shown": True, "lvl": "11",
                       "cs": "136", "kda": "2.0", "kp": "32"}, got
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
