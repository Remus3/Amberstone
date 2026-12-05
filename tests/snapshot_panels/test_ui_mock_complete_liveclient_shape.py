"""
tests/snapshot_panels/test_ui_mock_complete_liveclient_shape.py
The finished-build Active Match ui_mock fixture's liveclient block is what
the /api/state producer really sends (session 144, lane uiux, S144-U-486;
the third fixture of the S144-U-483 row, after S144-U-481 did Mayhem and
S144-U-485 did brawl).

THE DEFECT. /api/state.liveclient is dashboard/_liveclient.py
liveclient_summary(): derived scalars (hp / hp_max / level / kda / cs /
game_time_s / kill_participation_pct ...), the lean allPlayers roster
(_lean_roster) and an activePlayer that carries the two identity keys only.
It never sends gameData or activePlayer.championStats. But
web/data/ui_mock/active_match_complete.json (the ?ui_mock=1&mode=complete
audit fixture for queue defect B#3, the finished-build BUILD pane) carried
the RAW Live Client envelope plus a hand-written players slice: no level,
no gold, no scores, no owned_item_ids. Every derived-shape reader came up
empty on it: under &overlay=1 the stats panel gates on lc.hp_max
(web/js/panels/stats_panel.js renderStatsPanel) and stayed hidden, so the
finished-build overlay page never showed the panel a real late SR game
shows.

THE FIX. The fixture's liveclient block is now exactly what
liveclient_summary() emits for the synthetic raw envelope below. The
fixture's own values are kept (SR at 31:20, the ten champions and teams,
Jinx's six finished items, HP 2140 / 2140, mana 470 / 470). The values the
prior fixture lacked (levels, kills / deaths / assists, creep scores and
the operator's current gold) are one real ranked SR game's, read from
data/rewind_history.db at 31:20: per-player kills / deaths / assists from
its CHAMPION_KILL events up to 1 880 000 ms, levels / creep scores / gold
from its 31:00 frame, mapped by team position (blue side = ORDER). No game
id, match id, puuid or Riot ID is copied (RM-906). Every team's kills
equal the other team's deaths (36 / 34), and the operator's level 16
matches the coach block's.

Pinned here:
  - the fixture block equals the producer's output for that envelope (the
    sr_items / boots keys come from the static build tables, so those are
    pinned by shape and owned head, not by the suggested items);
  - no raw-envelope key survives (gameData, championStats, a non-lean row);
  - teams are disjoint, scores are consistent across teams, and the coach
    block agrees with the clock, the champion, the level and the inventory;
  - all six owned items are inventory items, so the finished-build line
    still has six to count (test_ui_mock_active_match_complete.py owns the
    BUILD pane contract itself);
  - under ?ui_mock=1&mode=complete&overlay=1 the stats panel is shown and
    its You column reads the producer's level, CS, KDA ratio and KP.
"""
import json
import time
from pathlib import Path
from unittest import mock

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_ROOT = Path(__file__).resolve().parents[2]
_FIXTURE = _ROOT / "web" / "data" / "ui_mock" / "active_match_complete.json"

# name, champion, team, position, level, (kills, deaths, assists, creepScore)
_ROWS = [
    ("TopGapper", "Jax", "ORDER", "TOP", 17, (4, 4, 16, 188)),
    ("JgUnit", "LeeSin", "ORDER", "JUNGLE", 18, (9, 8, 12, 265)),
    ("MidCarry", "Syndra", "ORDER", "MIDDLE", 18, (10, 10, 7, 278)),
    ("SamplePlayer", "Jinx", "ORDER", "BOTTOM", 16, (13, 8, 7, 247)),
    ("HookKing", "Thresh", "ORDER", "UTILITY", 13, (0, 4, 23, 24)),
    ("BlindPick99", "Teemo", "CHAOS", "TOP", 17, (5, 5, 11, 194)),
    ("SpiderMain", "Elise", "CHAOS", "JUNGLE", 17, (8, 7, 9, 246)),
    ("TimeWarp", "Ekko", "CHAOS", "MIDDLE", 16, (9, 7, 7, 191)),
    ("BotDC", "Kaisa", "CHAOS", "BOTTOM", 17, (9, 11, 7, 259)),
    ("GrabBag", "Blitzcrank", "CHAOS", "UTILITY", 14, (3, 6, 18, 23)),
]
# Every row's recorded item ids (slot order); the tracked player's carry
# their display names, which owned_items reads.
_ITEMS = {
    "TopGapper": [3074, 3047, 3133, 3053],
    "JgUnit": [6701, 3158, 3071],
    "MidCarry": [6655, 3020, 3089],
    "SamplePlayer": [3006, 6676, 3031, 3036, 3085, 3072],
    "HookKing": [3190, 3158, 3050],
    "BlindPick99": [3115, 3020, 3157, 3089],
    "SpiderMain": [3742, 3111, 3075],
    "TimeWarp": [6653, 3020, 3157],
    "BotDC": [3124, 3006, 3094],
    "GrabBag": [3190, 3047, 3050],
}
_MY_NAMES = [
    "Berserker's Greaves", "The Collector", "Infinity Edge",
    "Lord Dominik's Regards", "Runaan's Hurricane", "Bloodthirster",
]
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
            "level": 16, "currentGold": 237,
            "championStats": {
                "currentHealth": 2140, "maxHealth": 2140,
                "resourceValue": 470, "resourceMax": 470,
                "resourceType": "MANA",
            },
        },
        "allPlayers": players,
        "events": {"Events": []},
        "gameData": {"gameMode": "CLASSIC", "gameTime": 1880.0,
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
    assert want.get("hp_max") == 2140 and len(want.get("allPlayers")) == 10
    assert want.get("game_mode") == "CLASSIC"
    assert want.get("game_time_s") == 1880 and want.get("game_time") == "31:20"
    strip = lambda d: {k: v for k, v in d.items() if k not in _TABLE_KEYS}  # noqa: E731
    assert strip(got) == strip(want)
    # Table-derived keys: same key set, and the owned head is the inventory.
    assert sorted(k for k in got if k in _TABLE_KEYS) == sorted(
        k for k in want if k in _TABLE_KEYS)
    owned = [r["name"] for r in got.get("sr_items", []) if r.get("owned")]
    assert owned == [r["name"] for r in want["sr_items"] if r["owned"]]
    assert owned == _MY_NAMES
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


def test_teams_scores_and_the_coach_block_agree():
    data = _fixture()
    lc, coach = data["liveclient"], data["coach"]
    assert not set(lc["ally_team"]) & set(lc["enemy_team"])
    assert len(set(lc["ally_team"] + lc["enemy_team"])) == 10
    kills = {"ORDER": 0, "CHAOS": 0}
    deaths = {"ORDER": 0, "CHAOS": 0}
    for row in lc["allPlayers"]:
        kills[row["team"]] += row["scores"]["kills"]
        deaths[row["team"]] += row["scores"]["deaths"]
    assert kills["ORDER"] == deaths["CHAOS"] == 36
    assert kills["CHAOS"] == deaths["ORDER"] == 34
    # The coach block's own values (dashboard/_state_builder.py keeps them,
    # the merge only fills blanks) agree with the liveclient block. The SR
    # coach serves its clock as game_time_s only, no "M:SS" string
    # (S144-U-723, fixtures/sr.json).
    assert coach["game_time_s"] == lc["game_time_s"]
    assert "game_time" not in coach
    assert coach["champion"] == lc["champion"]
    assert coach["level"] == lc["level"]
    assert coach["items"] == lc["owned_items"]


def test_all_six_owned_items_are_inventory_items():
    from core.daemon_slayer_resolver import NON_INVENTORY_IDS
    lc = _fixture()["liveclient"]
    ids = lc["owned_item_ids"]
    assert len(ids) == 6 and not set(ids) & set(NON_INVENTORY_IDS)
    assert ids == [str(i) for i in _ITEMS["SamplePlayer"]]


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
        page.goto(mock_server.url + "/?ui_mock=1&mode=complete&overlay=1",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "document.body.dataset.shell === 'overlay'"
            " && (document.getElementById('am-sub')?.textContent || '')"
            ".indexOf('InProgress') >= 0", timeout=10_000)
        page.wait_for_function(
            "(() => { const m = document.getElementById('am-statspanel');"
            " return !!m && !m.hidden; })()", timeout=10_000)
        got = page.evaluate(_PANEL_JS)
        # kda ratio (13 + 7) / 8 = 2.5; kp 20 of 36 team kills = 56 percent.
        assert got == {"hidden": False, "shown": True, "lvl": "16",
                       "cs": "247", "kda": "2.5", "kp": "56"}, got
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
