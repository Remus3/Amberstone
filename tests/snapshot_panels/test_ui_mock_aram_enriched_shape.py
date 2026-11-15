"""
tests/snapshot_panels/test_ui_mock_aram_enriched_shape.py
The ARAM Post Game Review ui_mock fixture's enriched block is what
dashboard/builders_lcu_enrich.py _enrich_from_lcu() really returns
(session 144, lane uiux, S144-U-511; the ARAM slice of S144-U-510, closes
S144-U-497).

THE DEFECT. /api/last-match renders match.enriched, which the producer builds
with _enrich_from_lcu() over the LCU /lol-match-history/v1/games/{id} detail
stored on the row. S144-U-496 made the ARAM fixture's top-level row and Quick
Review the producer's output but left the enriched block hand-written, and it
carried values no recorded queue-450 game produces. Measured read-only over
the 2073 queue-450 games (20730 participant rows) in rewind_history.db:
  - the enemy deaths (46) exceeded the operator team's kills (40) by 6; the
    recorded gap (opposing deaths minus kills) is 0..4 and 3591 of 4146
    team sides are equal;
  - Thresh (412) on both teams; 0 of 2073 games repeat a champion;
  - every player's trinket slot (item6) held the Stealth Ward 3340; the
    recorded item6 is Poro-Snax 2052 (16196 rows), empty (4435) or 3330
    (99), never 3340;
  - all ten players carried a vision score of 1-4; 20177 of 20730 rows
    score 0 and no row places a ward;
  - the winners took 11 towers; no recorded side takes more than 4;
  - runes.secondary with four slots where the enricher sends two
    (perk4, perk5);
  - a game_creation_ts two years before its game_creation_date
    (1716598440000 is 2024-05-25), a creation date equal to the store row's
    game END and without the milliseconds every recorded LCU detail carries,
    and a three-part game_version where all 174 recorded ARAM-mode LCU
    details in match_history.db send four parts.

THE FIX. The block is exactly _enrich_from_lcu(DETAIL, TRACKED) for the
synthetic detail below, which has the recorded details' shape (bans [] as
every ARAM team row sends) and keeps the fixture's own game: the champions,
items, runes, damage, heal and gold lines and the operator's 12/4/22. Changed
values only: enemy deaths 7 / 8 / 9 / 7 / 9 so each side's kills equal the
opposing deaths (ally 40 = enemy deaths 40; enemy kills 25, ally deaths 26),
the enemy Thresh -> Nautilus (111, on neither roster), item6 2052 for all
ten, vision 0, the winners' towers 11 -> 4, two secondary runes, the
creation stamp the store row's game end minus the 18:44 duration, and a
four-part synthetic build. No real game id, puuid or Riot ID (RM-906). The
top-level row and the Quick Review stay what
tests/snapshot_panels/test_ui_mock_aram_last_match_shape.py's producer pin
re-derives (KP 34 of 40, gold and damage shares do not move).

S144-U-541: eight build slots held ids no ARAM game can carry (3194 in no
DDragon; 3001 / 3193 on no map; 3026 on map 11 only). They now carry the
recorded queue-450 values that
tests/snapshot_panels/test_ui_mock_aram_item_legality.py derives and pins.
"""
import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

ROOT = Path(__file__).resolve().parent.parent.parent
FIXTURE = ROOT / "web" / "data" / "ui_mock" / "last_match_aram.json"

TRACKED = "synthetic-tracked-player"
PORO_SNAX = 2052

# One row per participant, in participant order:
# (pid, team, champ, name, tag, k, d, a, minions, gold_earned,
#  dmg_to_champs, dmg_taken, level, items0-5)
PLAYERS = [
    (1, 100, 222, "SamplePlayer", "Trist", 12, 4, 22, 56, 13420,
     38420, 18620, 18, [3094, 3006, 3046, 6675, 3072, 3031]),
    (2, 100, 117, "LuluFan", "NA1", 4, 6, 28, 32, 9800,
     12400, 14200, 17, [3504, 3047, 2065, 3107, 3050, 3158]),
    (3, 100, 412, "HookKing", "NA1", 6, 5, 26, 22, 10100,
     14800, 26400, 17, [3107, 3047, 3121, 3050, 3084, 2502]),
    (4, 100, 99, "MidLazer", "NA1", 10, 5, 18, 48, 12100,
     32100, 16800, 18, [3115, 6655, 3020, 3157, 3089, 3135]),
    (5, 100, 64, "InsecMain", "NA1", 8, 6, 24, 38, 11200,
     24800, 22000, 17, [3074, 3047, 3071, 3053, 6692, 3742]),
    (6, 200, 17, "BlindEnjoyer", "NA1", 5, 7, 12, 24, 8400,
     17200, 19800, 16, [3115, 3020, 3116, 3157, 3089, 0]),
    (7, 200, 53, "GrabBot", "NA1", 3, 8, 14, 18, 7200,
     9800, 24600, 15, [3068, 3110, 3121, 3083, 3050, 0]),
    (8, 200, 145, "BotDC", "NA1", 7, 9, 9, 42, 11400,
     26400, 18200, 17, [3094, 3006, 6672, 3031, 6675, 0]),
    (9, 200, 134, "MidLane99", "NA1", 6, 7, 11, 38, 9800,
     22400, 14200, 16, [3115, 3020, 3157, 3089, 3135, 0]),
    (10, 200, 111, "AnchorDrop", "NA1", 4, 9, 13, 20, 8200,
     12800, 22800, 15, [3107, 3047, 3084, 3050, 0, 0]),
]

# The operator's own stat keys beyond the roster columns.
ME_EXTRA = {
    "perk0": 8021, "perk1": 8009, "perk2": 9103, "perk3": 8014,
    "perk4": 8226, "perk5": 8237, "perkPrimaryStyle": 8000,
    "perkSubStyle": 8200,
    "physicalDamageDealtToChampions": 31200,
    "magicDamageDealtToChampions": 4820,
    "trueDamageDealtToChampions": 2400,
    "damageSelfMitigated": 8400, "damageDealtToObjectives": 16800,
    "damageDealtToTurrets": 12500, "totalHeal": 5800,
    "totalHealsOnTeammates": 1200, "totalDamageShieldedOnTeammates": 0,
    "totalUnitsHealed": 4, "wardsPlaced": 0, "wardsKilled": 0,
    "visionWardsBoughtInGame": 0,
    "gameEndedInSurrender": False, "gameEndedInEarlySurrender": False,
}

# (teamId, win, firstBlood, firstTower, firstInhibitor, tower, inhib)
TEAMS = [
    (100, "Win", True, True, True, 4, 2),
    (200, "Fail", False, False, False, 3, 0),
]

# The store row's game end (match_history.db timestamp) minus the duration.
DURATION_S = 1124
CREATION_DATE = "2026-05-25T01:15:16.000Z"


def _creation_ms():
    dt = datetime.strptime(CREATION_DATE, "%Y-%m-%dT%H:%M:%S.%fZ")
    return int(dt.replace(tzinfo=timezone.utc).timestamp() * 1000)


def _detail():
    """A synthetic LCU match detail with the recorded ARAM details' shape."""
    idents, parts = [], []
    for (pid, team, champ, name, tag, k, d, a, mins, gold, dmg, taken,
         lvl, items) in PLAYERS:
        idents.append({"participantId": pid, "player": {
            "gameName": name, "tagLine": tag, "summonerName": "",
            "puuid": TRACKED if pid == 1 else f"synthetic-player-{pid}",
            "platformId": "NA1"}})
        stats = {"participantId": pid, "win": team == 100,
                 "champLevel": lvl, "kills": k, "deaths": d, "assists": a,
                 "totalMinionsKilled": mins, "neutralMinionsKilled": 0,
                 "goldEarned": gold, "totalDamageDealtToChampions": dmg,
                 "totalDamageTaken": taken, "visionScore": 0}
        stats.update({f"item{i}": v for i, v in enumerate(items)})
        stats["item6"] = PORO_SNAX
        stats.update({f"playerAugment{i}": 0 for i in range(1, 7)})
        stats.update({"playerSubteamId": 0, "subteamPlacement": 0})
        if pid == 1:
            stats.update(ME_EXTRA)
        parts.append({"participantId": pid, "teamId": team,
                      "championId": champ, "spell1Id": 4, "spell2Id": 32,
                      "stats": stats,
                      "timeline": {"lane": "NONE", "role": "NONE"}})
    teams = []
    for (tid, win, fb, ft, finh, tw, inh) in TEAMS:
        teams.append({
            "teamId": tid, "win": win, "firstBlood": fb, "firstTower": ft,
            "firstBaron": False, "firstDargon": False,
            "firstInhibitor": finh, "baronKills": 0, "dragonKills": 0,
            "towerKills": tw, "inhibitorKills": inh, "riftHeraldKills": 0,
            "hordeKills": 0, "vilemawKills": 0, "dominionVictoryScore": 0,
            "bans": []})
    return {
        "gameId": 9001, "platformId": "NA1", "gameMode": "ARAM",
        "gameType": "MATCHED_GAME", "queueId": 450, "mapId": 12,
        "seasonId": 0, "gameDuration": DURATION_S,
        "gameCreation": _creation_ms(), "gameCreationDate": CREATION_DATE,
        "gameVersion": "16.10.715.4372", "gameModeMutators": [],
        "endOfGameResult": "GameComplete",
        "participantIdentities": idents, "participants": parts,
        "teams": teams,
    }


def _fixture():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def test_the_enriched_block_is_the_enricher_output():
    from dashboard.builders_lcu_enrich import _enrich_from_lcu

    want = _enrich_from_lcu(_detail(), TRACKED)
    got = _fixture()["match"]["enriched"]
    # json.dumps keeps key order, so order drift fails too.
    assert json.dumps(got) == json.dumps(want), (
        sorted(k for k in want if got.get(k) != want.get(k)))


def test_team_kills_match_the_opposing_deaths():
    e = _fixture()["match"]["enriched"]
    by = {t: [r for r in e["roster"] if r["team_id"] == t] for t in (100, 200)}
    for mine, theirs in ((100, 200), (200, 100)):
        kills = sum(r["kills"] for r in by[mine])
        deaths = sum(r["deaths"] for r in by[theirs])
        # Recorded queue-450 range: deaths - kills in 0..4, never negative.
        assert 0 <= deaths - kills <= 4, (mine, kills, deaths)


def test_no_champion_repeats_and_the_trinket_is_an_aram_one():
    e = _fixture()["match"]["enriched"]
    champs = [r["champion_id"] for r in e["roster"]]
    assert len(set(champs)) == len(champs) == 10, champs
    for r in e["roster"]:
        assert r["items"][6] in (PORO_SNAX, 0, 3330), r["participant_id"]
    assert e["items"][6] in (PORO_SNAX, 0, 3330)


def test_vision_and_towers_are_recorded_aram_values():
    e = _fixture()["match"]["enriched"]
    assert all(r["vision_score"] == 0 for r in e["roster"])
    assert e["vision"] == {"score": 0, "wards_placed": 0,
                           "wards_killed": 0, "control_wards": 0}
    for t in e["teams"]:
        assert 0 <= t["tower_kills"] <= 4, t
        assert t["bans"] == []
        assert (t["baron_kills"], t["dragon_kills"], t["rift_herald_kills"],
                t["horde_kills"]) == (0, 0, 0, 0)
    assert len(e["runes"]["secondary"]) == 2


def test_creation_stamp_agrees_with_the_store_row():
    m = _fixture()["match"]
    e = m["enriched"]
    assert e["game_creation_ts"] == _creation_ms()
    assert e["game_duration_s"] == m["duration_s"]
    end = datetime.strptime(m["timestamp"], "%Y-%m-%d %H:%M:%S")
    end_ms = int(end.replace(tzinfo=timezone.utc).timestamp() * 1000)
    assert e["game_creation_ts"] + e["game_duration_s"] * 1000 == end_ms
    assert len(e["game_version"].split(".")) == 4


def test_the_roster_agrees_with_the_operator_row_and_team_results():
    m = _fixture()["match"]
    e = m["enriched"]
    me = [r for r in e["roster"] if r["is_me"]]
    assert len(me) == 1
    me = me[0]
    assert (me["kills"], me["deaths"], me["assists"], me["cs"]) == (
        m["kills"], m["deaths"], m["assists"], m["cs"])
    for key in ("champion_id", "team_id", "win", "champ_level", "items"):
        assert me[key] == e[key], key
    assert (me["summoner1"], me["summoner2"]) == (e["spell1_id"],
                                                  e["spell2_id"])
    wins = {t["team_id"]: t["win"] for t in e["teams"]}
    for r in e["roster"]:
        assert r["win"] == wins[r["team_id"]], r["participant_id"]
    ally_kills = sum(r["kills"] for r in e["roster"] if r["team_id"] == 100)
    assert round(100 * (me["kills"] + me["assists"]) / ally_kills) == (
        m["kp_pct"])


_CHART = """() => Array.from(
  document.querySelectorAll("#lm-chart-list > .lm-chart-row")
).map((r) => [
  r.querySelector(".lm-chart-label").textContent.trim(),
  r.querySelector(".lm-chart-bar-ally .lm-chart-bar-value").textContent.trim(),
  r.querySelector(".lm-chart-bar-enemy .lm-chart-bar-value").textContent.trim(),
])"""


@pytest.mark.parametrize("height", [1080, 920])
def test_the_aram_mock_chart_shows_recorded_totals(
        mock_server, pw_browser, height):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": height})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    try:
        page.goto(mock_server.url + "/?ui_mock=1&mode=aram#last-match",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "(() => document.querySelectorAll("
            "'#lm-chart-list > .lm-chart-row').length > 0)()",
            timeout=10_000,
        )
        rows = page.evaluate(_CHART)
        overflow = page.evaluate(
            "() => document.documentElement.scrollWidth - window.innerWidth")
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    chart = {label: (a, b) for label, a, b in rows}
    assert chart["Kills"] == ("40", "25"), rows
    assert chart["Deaths"] == ("26", "40"), rows
    assert chart["Towers"] == ("4", "3"), rows
    assert overflow <= 0
