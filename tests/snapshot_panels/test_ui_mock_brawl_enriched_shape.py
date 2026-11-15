"""
tests/snapshot_panels/test_ui_mock_brawl_enriched_shape.py
The Brawl (URF) Post Game Review ui_mock fixture's enriched block is what
dashboard/builders_lcu_enrich.py _enrich_from_lcu() really returns
(session 144, lane uiux, S144-U-525; the Brawl slice of S144-U-510).

THE DEFECT. /api/last-match renders match.enriched, which the producer builds
with _enrich_from_lcu() over the LCU /lol-match-history/v1/games/{id} detail
stored on the row. S144-U-502 made the Brawl fixture's top-level row and
Quick Review the producer's output but left the enriched block hand-written.
Its stat values are one real queue-900 URF game (re-measured read-only over
rewind_history.db: every roster column, the operator's runes, damage, heal
and vision lines and both team rows match that game), but its SHAPE was not
the enricher's:
  - runes.secondary carried four slots ([8143, 8140, 0, 0]); the enricher
    sends two (perk4, perk5);
  - both team rows carried bans [0, 0, 0, 0, 0], the Match-V5 ban columns;
    queue 900 has no ban phase (all 56 recorded queue-900 team rows ban
    0 x 5) and the LCU detail of every recorded no-ban queue sends bans []
    (174 of 174 queue-2400 / 3140 details in match_history.db);
  - no roster row carried subteam_id / subteam_placement, which the
    enricher appends to every row since S144-U-515 (0 outside Arena);
  - game_creation_date lacked the milliseconds every recorded LCU detail
    carries (220 of 220 dated details end in ".mmmZ").

THE FIX. The block is exactly _enrich_from_lcu(_detail(), TRACKED) for the
synthetic detail below, whose numbers are the recorded game's and whose
names and ids are synthetic (RM-906). Nothing the view draws moves: the
roster, team chart, objectives, Quick Review and carry lines keep their
values (tests/snapshot_panels/test_ui_mock_brawl_last_match_shape.py's
producer pin stays green unedited).
"""
import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

ROOT = Path(__file__).resolve().parent.parent.parent
FIXTURE = ROOT / "web" / "data" / "ui_mock" / "last_match_brawl.json"

TRACKED = "synthetic-tracked-player"
ME_PID = 4

# One row per participant, in participant order (the recorded game's values):
# (pid, team, champ, name, k, d, a, minions, neutral, gold_earned,
#  dmg_to_champs, dmg_taken, vision, level, items0-6, spell1, spell2)
PLAYERS = [
    (1, 100, 48, "SampleTop", 2, 11, 5, 65, 11, 10102, 16106, 31965, 0, 16,
     [3153, 3078, 3111, 1055, 2021, 1028, 3340], 4, 6),
    (2, 100, 38, "SampleMid", 6, 12, 5, 86, 5, 14547, 25846, 28995, 6, 19,
     [3147, 3020, 3100, 3089, 3135, 2508, 3340], 4, 14),
    (3, 100, 131, "SampleJg", 4, 7, 4, 72, 8, 10493, 16871, 20208, 6, 18,
     [3100, 3010, 3157, 4645, 0, 0, 3364], 4, 6),
    (4, 100, 133, "SamplePlayer", 3, 13, 9, 42, 8, 9964, 16349, 22956, 25,
     17, [3087, 3006, 3142, 1037, 3086, 1018, 3340], 4, 6),
    (5, 100, 15, "SampleBot", 5, 10, 7, 109, 12, 13285, 21351, 27135, 21,
     19, [3032, 1018, 6675, 3031, 3123, 3006, 3340], 4, 6),
    (6, 200, 23, "MockFoeA", 12, 4, 8, 106, 38, 15252, 23882, 28527, 12, 21,
     [3172, 3153, 3046, 3031, 3072, 0, 3340], 4, 6),
    (7, 200, 111, "MockFoeB", 6, 3, 14, 38, 4, 12516, 13751, 22246, 19, 20,
     [1054, 3084, 3047, 3075, 2504, 1011, 3340], 6, 4),
    (8, 200, 110, "MockFoeC", 12, 4, 4, 101, 20, 15676, 24338, 14738, 6, 21,
     [3124, 3115, 0, 3153, 3302, 3172, 3340], 4, 7),
    (9, 200, 75, "MockFoeD", 13, 5, 6, 108, 43, 16054, 34861, 52505, 27, 22,
     [3078, 3139, 3073, 3170, 3742, 1033, 3340], 6, 4),
    (10, 200, 142, "MockFoeE", 10, 4, 9, 62, 0, 13623, 23623, 16826, 16, 20,
     [6655, 3175, 4645, 3089, 3145, 0, 3340], 6, 4),
]

# The operator's own stat keys beyond the roster columns.
ME_EXTRA = {
    "perk0": 8005, "perk1": 9111, "perk2": 9103, "perk3": 8017,
    "perk4": 8143, "perk5": 8140, "perkPrimaryStyle": 8000,
    "perkSubStyle": 8100,
    "physicalDamageDealtToChampions": 13792,
    "magicDamageDealtToChampions": 1547,
    "trueDamageDealtToChampions": 1009,
    "damageSelfMitigated": 9174, "damageDealtToObjectives": 21488,
    "damageDealtToTurrets": 148, "totalHeal": 1655,
    "totalHealsOnTeammates": 0, "totalDamageShieldedOnTeammates": 0,
    "totalUnitsHealed": 1, "wardsPlaced": 14, "wardsKilled": 0,
    "visionWardsBoughtInGame": 0,
    "gameEndedInSurrender": False, "gameEndedInEarlySurrender": False,
}

# (teamId, win, firstBlood, firstTower, firstBaron, firstDragon,
#  firstInhibitor, baron, dragon, tower, inhib, herald, horde)
TEAMS = [
    (100, "Fail", False, False, False, True, False, 0, 2, 3, 0, 0, 0),
    (200, "Win", True, True, True, False, True, 1, 2, 11, 3, 0, 3),
]

DURATION_S = 1005
CREATION_DATE = "2026-10-26T16:00:00.000Z"


def _creation_ms():
    dt = datetime.strptime(CREATION_DATE, "%Y-%m-%dT%H:%M:%S.%fZ")
    return int(dt.replace(tzinfo=timezone.utc).timestamp() * 1000)


def _detail():
    """A synthetic LCU match detail carrying the recorded URF game."""
    idents, parts = [], []
    for (pid, team, champ, name, k, d, a, mins, neutral, gold, dmg, taken,
         vis, lvl, items, sp1, sp2) in PLAYERS:
        idents.append({"participantId": pid, "player": {
            "gameName": name, "tagLine": "MOCK", "summonerName": "",
            "puuid": (TRACKED if pid == ME_PID
                      else f"synthetic-player-{pid}"),
            "platformId": "NA1"}})
        stats = {"participantId": pid, "win": team == 200,
                 "champLevel": lvl, "kills": k, "deaths": d, "assists": a,
                 "totalMinionsKilled": mins, "neutralMinionsKilled": neutral,
                 "goldEarned": gold, "totalDamageDealtToChampions": dmg,
                 "totalDamageTaken": taken, "visionScore": vis}
        stats.update({f"item{i}": v for i, v in enumerate(items)})
        stats.update({f"playerAugment{i}": 0 for i in range(1, 7)})
        stats.update({"playerSubteamId": 0, "subteamPlacement": 0})
        if pid == ME_PID:
            stats.update(ME_EXTRA)
        parts.append({"participantId": pid, "teamId": team,
                      "championId": champ, "spell1Id": sp1, "spell2Id": sp2,
                      "stats": stats,
                      "timeline": {"lane": "NONE", "role": "SUPPORT"}})
    teams = []
    for (tid, win, fb, ft, fbar, fdrag, finh, bar, drag, tw, inh, her,
         horde) in TEAMS:
        teams.append({
            "teamId": tid, "win": win, "firstBlood": fb, "firstTower": ft,
            "firstBaron": fbar, "firstDargon": fdrag,
            "firstInhibitor": finh, "baronKills": bar, "dragonKills": drag,
            "towerKills": tw, "inhibitorKills": inh, "riftHeraldKills": her,
            "hordeKills": horde, "vilemawKills": 0,
            "dominionVictoryScore": 0, "bans": []})
    return {
        "gameId": 9005, "platformId": "NA1", "gameMode": "URF",
        "gameType": "MATCHED_GAME", "queueId": 900, "mapId": 11,
        "seasonId": 0, "gameDuration": DURATION_S,
        "gameCreation": _creation_ms(), "gameCreationDate": CREATION_DATE,
        "gameVersion": "15.24.733.5841", "gameModeMutators": [],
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


def test_two_secondary_runes_and_no_ban_phase():
    e = _fixture()["match"]["enriched"]
    assert len(e["runes"]["secondary"]) == 2, e["runes"]
    assert 0 not in e["runes"]["secondary"]
    for t in e["teams"]:
        # Queue 900 has no ban phase; a no-ban LCU detail sends [].
        assert t["bans"] == [], t


def test_every_roster_row_carries_the_subteam_fields_at_zero():
    roster = _fixture()["match"]["enriched"]["roster"]
    assert len(roster) == 10
    for r in roster:
        assert list(r)[-2:] == ["subteam_id", "subteam_placement"], r
        assert (r["subteam_id"], r["subteam_placement"]) == (0, 0), r


def test_team_kills_match_the_opposing_deaths():
    e = _fixture()["match"]["enriched"]
    by = {t: [r for r in e["roster"] if r["team_id"] == t] for t in (100, 200)}
    for mine, theirs in ((100, 200), (200, 100)):
        kills = sum(r["kills"] for r in by[mine])
        deaths = sum(r["deaths"] for r in by[theirs])
        # Recorded queue-900 range over 28 games: deaths - kills in 0..2.
        assert 0 <= deaths - kills <= 2, (mine, kills, deaths)


def test_creation_stamp_agrees_with_the_store_row():
    m = _fixture()["match"]
    e = m["enriched"]
    assert e["game_creation_ts"] == _creation_ms()
    assert e["game_creation_date"] == CREATION_DATE
    assert e["game_duration_s"] == m["duration_s"]
    assert len(e["game_version"].split(".")) == 4
    # The store stamps the game end in local time, so the UTC end and the
    # stamp differ by a whole-hour zone offset (no zone is pinned here).
    end = datetime.strptime(m["timestamp"], "%Y-%m-%d %H:%M:%S")
    store_ms = int(end.replace(tzinfo=timezone.utc).timestamp() * 1000)
    gap = e["game_creation_ts"] + e["game_duration_s"] * 1000 - store_ms
    assert gap % 3_600_000 == 0 and abs(gap) <= 14 * 3_600_000, gap


def test_the_roster_agrees_with_the_operator_row_and_team_results():
    m = _fixture()["match"]
    e = m["enriched"]
    me = [r for r in e["roster"] if r["is_me"]]
    assert len(me) == 1
    me = me[0]
    assert me["participant_id"] == ME_PID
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
def test_the_brawl_mock_chart_shows_the_recorded_totals(
        mock_server, pw_browser, height):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": height})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    try:
        page.goto(mock_server.url + "/?ui_mock=1&mode=brawl#last-match",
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
    assert chart["Kills"] == ("20", "53"), rows
    assert chart["Deaths"] == ("53", "20"), rows
    assert chart["Towers"] == ("3", "11"), rows
    assert chart["Vision"] == ("58", "80"), rows
    assert overflow <= 0
