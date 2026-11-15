"""
tests/snapshot_panels/test_ui_mock_mayhem_liveclient_shape.py
The ARAM Mayhem Active Match ui_mock fixture's liveclient block is what the
/api/state producer really sends (session 144, lane uiux, S144-U-481).

THE DEFECT. /api/state.liveclient is dashboard/_liveclient.py
liveclient_summary(): derived scalars (hp / hp_max / level / kda / cs /
game_time_s / kill_participation_pct ...), the lean allPlayers roster
(_lean_roster) and an activePlayer that carries the two identity keys only.
It never sends gameData or activePlayer.championStats. But
web/data/ui_mock/active_match_aram_mayhem.json - the pseudo-screen overlay
fixture (tools/pseudo_screen_overlay.py mayhem) - carried the RAW Live
Client envelope (activePlayer.championStats, gameData.gameTime, rows with
no level / scores and a rawChampionName that was the bare id, not the live
"game_character_displayname_<Id>" key). Every derived-shape reader came up
empty on it: the overlay stats panel gates on lc.hp_max
(web/js/panels/stats_panel.js renderStatsPanel) and stayed hidden, so the
overlay audit page never showed the panel a real Mayhem game shows. The
same fixture also put Sett on both teams, which an ARAM draw cannot do.

THE FIX. The fixture's liveclient block is now exactly what
liveclient_summary() emits for the synthetic raw envelope below (the prior
fixture's own values kept: Ziggs, 9:47, level 13, HP 1385 / 1710, mana
412 / 640, the same items; scores chosen so every team's kills equal the
other team's deaths and no kill participation passes 100 percent). The
ally Sett is Darius.

Pinned here:
  - the fixture block equals the producer's output for that envelope (the
    sr_items / boots keys come from the static build tables, so those are
    pinned by shape and owned head, not by the suggested items);
  - no raw-envelope key survives (gameData, championStats, a non-lean row);
  - no champion is on both teams;
  - under ?ui_mock=1&mode=mayhem&overlay=1 the stats panel is shown and its
    You column reads the producer's level, CS, KDA ratio and KP.
"""
import json
import time
from pathlib import Path
from unittest import mock

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_ROOT = Path(__file__).resolve().parents[2]
_FIXTURE = _ROOT / "web" / "data" / "ui_mock" / "active_match_aram_mayhem.json"

# name, champion, team, level, (kills, deaths, assists, creepScore), item ids
_ROWS = [
    ("SamplePlayer", "Ziggs", "ORDER", 13, (6, 3, 8, 61), [6655, 3020, 4645]),
    ("AllyOne", "Braum", "ORDER", 12, (0, 4, 12, 18), [3190, 3047]),
    ("AllyTwo", "Kayle", "ORDER", 13, (5, 3, 9, 74), [3115, 3006, 3085]),
    ("AllyThree", "Darius", "ORDER", 13, (4, 5, 11, 52), [3071, 3047]),
    ("AllyFour", "Nami", "ORDER", 12, (1, 3, 13, 15), [3504, 3107]),
    ("EnemyOne", "Sett", "CHAOS", 13, (5, 3, 10, 49), [3084, 3047, 3053]),
    ("EnemyTwo", "Jinx", "CHAOS", 13, (6, 4, 7, 80), [3031, 3006]),
    ("EnemyThree", "Brand", "CHAOS", 12, (3, 4, 12, 47), [6653, 3020]),
    ("EnemyFour", "Malphite", "CHAOS", 12, (1, 2, 14, 33), [3068, 3047]),
    ("EnemyFive", "Lux", "CHAOS", 12, (3, 3, 13, 41), [6655, 3020]),
]
_MY_ITEM_NAMES = {6655: "Luden's Companion", 3020: "Sorcerer's Shoes",
                  4645: "Shadowflame"}
# Keys whose value comes from the static build tables (item_advisor and the
# DS next-buy fallback), not from the envelope.
_TABLE_KEYS = ("sr_items", "sr_boots_phase", "sr_boots_swap")


def _raw_envelope() -> dict:
    """A synthetic Live Client allgamedata frame, shaped like :2999's."""
    players = []
    for name, champ, team, level, (k, d, a, cs), items in _ROWS:
        players.append({
            "summonerName": name, "riotIdGameName": name,
            "championName": champ,
            "rawChampionName": "game_character_displayname_" + champ,
            "team": team, "level": level, "position": "",
            "scores": {"kills": k, "deaths": d, "assists": a,
                       "creepScore": cs},
            "items": [{"itemID": i, "slot": s,
                       "displayName": _MY_ITEM_NAMES.get(i, "")}
                      for s, i in enumerate(items)],
        })
    return {
        "activePlayer": {
            "summonerName": "SamplePlayer", "riotIdGameName": "SamplePlayer",
            "level": 13, "currentGold": 1240,
            "championStats": {
                "currentHealth": 1385, "maxHealth": 1710,
                "resourceValue": 412, "resourceMax": 640,
                "resourceType": "MANA", "abilityPower": 205, "armor": 72,
                "magicResist": 46, "moveSpeed": 370, "abilityHaste": 20,
                "attackDamage": 91,
            },
        },
        "allPlayers": players,
        "events": {"Events": []},
        "gameData": {"gameTime": 587.4, "gameMode": "KIWI"},
    }


def _produced() -> dict:
    from core.liveclient_cache import Snapshot
    from dashboard._liveclient import liveclient_summary
    snap = Snapshot(data=_raw_envelope(), ts=time.time())
    with mock.patch("core.liveclient_cache.get", return_value=snap):
        return liveclient_summary()


def _fixture_lc() -> dict:
    return json.loads(_FIXTURE.read_text(encoding="utf-8"))["liveclient"]


def test_fixture_liveclient_is_what_the_producer_sends():
    want = _produced()
    got = _fixture_lc()
    # Anchor: the producer really ran (an empty dict is its failure value).
    assert want.get("hp_max") == 1710 and len(want.get("allPlayers")) == 10
    strip = lambda d: {k: v for k, v in d.items() if k not in _TABLE_KEYS}  # noqa: E731
    assert strip(got) == strip(want)
    # Table-derived keys: same key set, and the owned head is the inventory.
    assert sorted(k for k in got if k in _TABLE_KEYS) == sorted(
        k for k in want if k in _TABLE_KEYS)
    owned = [r["name"] for r in got.get("sr_items", []) if r.get("owned")]
    assert owned == want["owned_items"]
    for row in got.get("sr_items", []):
        assert set(row) == {"name", "owned", "next"}, row


def test_fixture_carries_no_raw_envelope_key():
    from dashboard._liveclient import _lean_roster
    lc = _fixture_lc()
    assert "gameData" not in lc
    assert set(lc["activePlayer"]) == {"summonerName", "riotIdGameName"}
    lean = set(_lean_roster([{}])[0])
    for row in lc["allPlayers"]:
        assert set(row) == lean, row
        assert row["rawChampionName"].startswith(
            "game_character_displayname_"), row


def test_no_champion_is_on_both_teams():
    lc = _fixture_lc()
    assert not set(lc["ally_team"]) & set(lc["enemy_team"])
    assert len(set(lc["ally_team"] + lc["enemy_team"])) == 10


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
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": height})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    try:
        page.goto(mock_server.url + "/?ui_mock=1&mode=mayhem&overlay=1",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "document.body.dataset.shell === 'overlay'"
            " && (document.getElementById('am-sub')?.textContent || '')"
            ".indexOf('InProgress') >= 0", timeout=10_000)
        page.wait_for_function(
            "(() => { const m = document.getElementById('am-statspanel');"
            " return !!m && !m.hidden; })()", timeout=10_000)
        got = page.evaluate(_PANEL_JS)
        # kda ratio (6 + 8) / 3 = 4.7; kp 14 of 16 team kills = 88 percent.
        assert got == {"hidden": False, "shown": True, "lvl": "13",
                       "cs": "61", "kda": "4.7", "kp": "88"}, got
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
