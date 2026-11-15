"""
tests/snapshot_panels/test_ui_mock_brawl_liveclient_shape.py
The brawl Active Match ui_mock fixture's liveclient block is what the
/api/state producer really sends (session 144, lane uiux, S144-U-485; the
second fixture of the S144-U-483 row, after S144-U-481 did Mayhem).

THE DEFECT. /api/state.liveclient is dashboard/_liveclient.py
liveclient_summary(): derived scalars (hp / hp_max / level / kda / cs /
game_time_s / kill_participation_pct ...), the lean allPlayers roster
(_lean_roster) and an activePlayer that carries the two identity keys only.
It never sends gameData or activePlayer.championStats. But
web/data/ui_mock/active_match_brawl.json (the ?ui_mock=1&mode=brawl audit
fixture, RM-969) carried the RAW Live Client envelope, so every
derived-shape reader came up empty on it: under &overlay=1 the stats panel
gates on lc.hp_max (web/js/panels/stats_panel.js renderStatsPanel) and
stayed hidden, so the brawl overlay audit page never showed the panel a
real URF game shows.

THE FIX. The fixture's liveclient block is now exactly what
liveclient_summary() emits for the synthetic raw envelope below, which
keeps the prior fixture's own values (the recorded URF match at 11:00:
the ten champions, teams, levels, scores, the tracked Smolder's inventory,
level 10, 123 gold, HP 1301 / 1858, resource 0 / 0; every team's kills
already equal the other team's deaths). Rows are shaped like :2999's
(rawChampionName is the "game_character_displayname_<Id>" key).

Pinned here:
  - the fixture block equals the producer's output for that envelope (the
    sr_items / boots keys come from the static build tables, so those are
    pinned by shape and owned head, not by the suggested items);
  - no raw-envelope key survives (gameData, championStats, a non-lean row);
  - no champion is on both teams, and the coach block agrees with it;
  - under ?ui_mock=1&mode=brawl&overlay=1 the stats panel is shown and its
    You column reads the producer's level, CS, KDA ratio and KP.
"""
import json
import time
from pathlib import Path
from unittest import mock

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_ROOT = Path(__file__).resolve().parents[2]
_FIXTURE = _ROOT / "web" / "data" / "ui_mock" / "active_match_brawl.json"

# name, champion, team, level, (kills, deaths, assists, creepScore)
_ROWS = [
    ("SampleOrderA", "Rumble", "ORDER", 11, (2, 3, 1, 71)),
    ("SampleOrderB", "Vayne", "ORDER", 10, (2, 5, 0, 34)),
    ("SampleOrderC", "Zyra", "ORDER", 11, (1, 2, 3, 71)),
    ("SampleOrderD", "Veigar", "ORDER", 11, (1, 3, 2, 57)),
    ("SampleOrderE", "Malphite", "ORDER", 13, (10, 1, 1, 114)),
    ("SampleChaosA", "Zed", "CHAOS", 12, (6, 4, 4, 69)),
    ("SampleChaosB", "Singed", "CHAOS", 11, (2, 5, 2, 55)),
    ("SampleChaosC", "Zilean", "CHAOS", 11, (0, 1, 6, 60)),
    ("SampleChaosD", "Mel", "CHAOS", 11, (5, 2, 1, 52)),
    ("SamplePlayer", "Smolder", "CHAOS", 10, (1, 4, 3, 32)),
]
# The tracked player's recorded inventory (the other rows carry none).
_MY_ITEMS = [
    (1055, 0, "Doran's Blade"), (3078, 1, "Trinity Force"),
    (3009, 2, "Boots of Swiftness"), (1037, 3, "Pickaxe"),
    (1028, 4, "Ruby Crystal"), (3340, 6, "Stealth Ward"),
]
# Keys whose value comes from the static build tables (item_advisor and the
# DS next-buy fallback), not from the envelope.
_TABLE_KEYS = ("sr_items", "sr_boots_phase", "sr_boots_swap")


def _raw_envelope() -> dict:
    """A synthetic Live Client allgamedata frame, shaped like :2999's."""
    players = []
    for name, champ, team, level, (k, d, a, cs) in _ROWS:
        items = []
        if name == "SamplePlayer":
            items = [{"itemID": i, "slot": s, "displayName": n}
                     for i, s, n in _MY_ITEMS]
        players.append({
            "summonerName": name, "riotIdGameName": name,
            "championName": champ,
            "rawChampionName": "game_character_displayname_" + champ,
            "team": team, "level": level, "position": "", "isDead": False,
            "scores": {"kills": k, "deaths": d, "assists": a,
                       "creepScore": cs},
            "items": items,
        })
    return {
        "activePlayer": {
            "summonerName": "SamplePlayer", "riotIdGameName": "SamplePlayer",
            "level": 10, "currentGold": 123,
            "championStats": {
                "currentHealth": 1301, "maxHealth": 1858,
                "resourceValue": 0, "resourceMax": 0,
            },
        },
        "allPlayers": players,
        "events": {"Events": []},
        "gameData": {"gameMode": "URF", "gameTime": 660.3, "mapNumber": 11},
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
    assert want.get("hp_max") == 1858 and len(want.get("allPlayers")) == 10
    assert want.get("game_mode") == "URF" and want.get("game_time_s") == 660
    strip = lambda d: {k: v for k, v in d.items() if k not in _TABLE_KEYS}  # noqa: E731
    assert strip(got) == strip(want)
    # Table-derived keys: same key set, and the owned head is the inventory.
    assert sorted(k for k in got if k in _TABLE_KEYS) == sorted(
        k for k in want if k in _TABLE_KEYS)
    owned = [r["name"] for r in got.get("sr_items", []) if r.get("owned")]
    assert owned == [r["name"] for r in want["sr_items"] if r["owned"]]
    assert len(owned) == 5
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


def test_teams_are_disjoint_and_the_coach_block_agrees():
    data = _fixture()
    lc, coach = data["liveclient"], data["coach"]
    assert not set(lc["ally_team"]) & set(lc["enemy_team"])
    assert len(set(lc["ally_team"] + lc["enemy_team"])) == 10
    # dashboard/_state_builder.py merges these liveclient fields into the
    # blank brawl coach keys; the served coach block carries the same values.
    for key in ("game_time", "game_time_s", "kda", "cs", "level", "gold",
                "hp", "hp_max", "mana", "mana_max", "champion",
                "owned_items", "owned_item_ids", "enemy_team", "ally_team",
                "game_mode"):
        assert coach[key] == lc[key], key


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
        page.goto(mock_server.url + "/?ui_mock=1&mode=brawl&overlay=1",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "document.body.dataset.shell === 'overlay'"
            " && (document.getElementById('am-sub')?.textContent || '')"
            ".indexOf('InProgress') >= 0", timeout=10_000)
        page.wait_for_function(
            "(() => { const m = document.getElementById('am-statspanel');"
            " return !!m && !m.hidden; })()", timeout=10_000)
        got = page.evaluate(_PANEL_JS)
        # kda ratio (1 + 3) / 4 = 1, which stats_panel.js _fmtRatio prints
        # with one decimal (S144-U-530); kp 4 of 14 team kills = 29 percent.
        assert got == {"hidden": False, "shown": True, "lvl": "10",
                       "cs": "32", "kda": "1.0", "kp": "29"}, got
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
