"""
tests/snapshot_panels/test_ui_mock_sr_enriched_shape.py
The SR Post Game Review ui_mock fixture's enriched block is what
dashboard/builders_lcu_enrich.py _enrich_from_lcu() really returns
(session 144, lane uiux, S144-U-508; closes S144-U-493).

THE DEFECT. /api/last-match renders match.enriched, which the producer builds
with _enrich_from_lcu() over the LCU /lol-match-history/v1/games/{id} detail
stored on the row. S144-U-491 made the SR fixture's top-level row and Quick
Review the producer's output but left the enriched block hand-written, and it
carried values no recorded game can produce:
  - the enemy team's kills (20) exceeded the operator team's deaths (18), and
    the operator team's kills (32) fell 3 short of the enemy deaths (35).
    Measured read-only: over 659 queue 400 / 420 / 440 games in
    rewind_history.db no team's kills ever exceed the opposing deaths, and
    deaths exceed kills by at most 2 (executions); 547 of 659 are equal, and
    38 of the 45 SR LCU details in match_history.db are equal;
  - 6 Void Grubs (4 vs 2) and 2 Rift Heralds (1 vs 1) on a 16.x game. Every
    patch-16 game in rewind_history.db (85) took 0 or 3 grubs in total and
    0 or 1 Herald, and so did all 45 SR LCU details, so the PGR team chart
    drew a grub and a Herald row no game shows;
  - a banned champion on the roster (the enemy ban 64 is the operator team's
    jungler); 0 of the 45 recorded details ban a rostered champion;
  - bans as bare champion ids, where every recorded LCU team row (90 of 90)
    sends {"championId", "pickTurn"} dicts (turns 1-5 for team 100, 6-10 for
    team 200), which _enrich_from_lcu copies as-is;
  - a game_creation_ts two years before its game_creation_date
    (1716609480000 is 2024-05-25), a creation date without the milliseconds
    every recorded detail carries, and a three-part game_version where the
    45 recorded details all send four parts.

THE FIX. The block is exactly _enrich_from_lcu(DETAIL, TRACKED) for the
synthetic detail below, which has the recorded details' shape and keeps the
fixture's own game (the champions, items, builds, damage and vision lines,
and the operator's 9/3/11). Changed values only: deaths so each team's kills
equal the opposing deaths (ally 20 = enemy kills 20, enemy 32 = ally kills
32: TopDiff and HookOclock 5 deaths, BugSplat 6, FourShots 7, PixDust 8),
Heralds 1 vs 0, Void Grubs 2 vs 1, the enemy ban 64 -> 11 (Master Yi, on
neither roster nor ban list), bans as pickTurn dicts, the creation stamp
the store row's game end minus the 30:32 duration, and a four-part
synthetic build version. No real game id, puuid or Riot ID (RM-906). The
top-level row and the Quick Review are re-derived by
tests/snapshot_panels/test_ui_mock_sr_last_match_shape.py's producer pin
(the operator's line, KP and grade do not move).

S144-U-523 (closes S144-U-522): ROLE-SLOT ORDER. The Post Game Review lane
card (web/js/panels/pgr_lane_compare.js _laneOpponent) pairs the operator
with the enemy on participant slot pid +/- 5, assuming slots 1-5 and 6-10
each run TOP / JUNGLE / MIDDLE / BOTTOM / UTILITY. Measured read-only over
rewind_history.db: 602 of the 676 map-11 games with ten rows and every
team_position set follow that order exactly (463 / 515 queue 420, 125 / 140
queue 400). The fixture put the operator's Ahri (a mid laner, timeline lane
MIDDLE) on slot 1 while the enemy team ran TOP .. UTILITY, so the mock card
paired Ahri with the enemy top laner Darius. The operator's team now runs
Aatrox, Lee Sin, Ahri, Caitlyn, Thresh on slots 1-5: the operator sits on
slot 3 and meets the enemy mid laner Zed on slot 8. Only the slot numbers
of the operator's team moved; every stat line is unchanged.

S144-U-531 (closes S144-U-509): the block is now the WHOLE producer path,
_enrich_from_lcu and then _attach_match_timeline with Match-V5 answering
from tests/fixtures/match_v5_timeline_sr_ui_mock.json, so it carries
enriched.timeline and the @10 fold on every roster row; the enemy team takes
the first dragon, as the recorded game the timeline is rooted on did. The
timeline's own invariants are pinned in test_ui_mock_sr_timeline.py.

S144-U-555 (the last_match_sr.json half of S144-U-544): four roster rows
held items no SR game can hold (6630 Goredrinker on Aatrox and Darius, 6691
Duskblade on Kha'Zix, 3853 Shard of True Ice on Lulu). PLAYERS moves with
the fixture to the recorded values (6692 Eclipse, 6631 Stridebreaker, 3142
Youmuu's Ghostblade, 3870 Dream Maker); the rule and the counts are in
test_ui_mock_sr_last_match_item_legality.py. The Match-V5 timeline fixture
names no item, so it does not move.
"""
import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

ROOT = Path(__file__).resolve().parent.parent.parent
FIXTURE = ROOT / "web" / "data" / "ui_mock" / "last_match_sr.json"

TRACKED = "synthetic-tracked-player"

# The operator's participant slot: MIDDLE, the third role slot.
ME_PID = 3

ROLE_ORDER = ["TOP", "JUNGLE", "MIDDLE", "BOTTOM", "UTILITY"]

# The lane each fixture champion plays in this game.
CHAMP_ROLE = {
    266: "TOP", 64: "JUNGLE", 103: "MIDDLE", 51: "BOTTOM", 412: "UTILITY",
    122: "TOP", 121: "JUNGLE", 238: "MIDDLE", 202: "BOTTOM", 117: "UTILITY",
}

# One row per participant, in participant order:
# (pid, team, champ, name, tag, k, d, a, minions, neutral, gold_earned,
#  dmg_to_champs, dmg_taken, vision, level, items, spell1, spell2)
PLAYERS = [
    (1, 100, 266, "TopDiff", "NA1", 5, 5, 6, 174, 8, 11200,
     18600, 28400, 18, 15, [6692, 3047, 3053, 3071, 3065, 0, 3340], 4, 12),
    (2, 100, 64, "WardWalker", "NA1", 6, 5, 12, 22, 120, 10800,
     16400, 22000, 28, 15, [3071, 3047, 6333, 3074, 0, 0, 3340], 4, 11),
    (3, 100, 103, "SamplePlayer", "Trist", 9, 3, 11, 190, 8, 13100,
     28400, 14200, 22, 16, [6655, 3020, 3157, 3135, 3089, 3165, 3340], 4, 14),
    (4, 100, 51, "CritQueen", "NA1", 11, 2, 7, 214, 10, 14200,
     31200, 9800, 16, 16, [6672, 3006, 3094, 6675, 3036, 0, 3340], 4, 7),
    (5, 100, 412, "HookOclock", "NA1", 1, 5, 24, 38, 0, 8600,
     8200, 16800, 64, 13, [3190, 3047, 3158, 3107, 0, 0, 3364], 4, 14),
    (6, 200, 122, "NocheNoir", "NA1", 4, 5, 3, 160, 8, 10400,
     16200, 24800, 14, 15, [6631, 3047, 3742, 3053, 0, 0, 3340], 4, 6),
    (7, 200, 121, "BugSplat", "NA1", 5, 6, 4, 18, 120, 9600,
     14800, 18200, 12, 14, [3142, 3047, 3814, 6694, 0, 0, 3340], 4, 11),
    (8, 200, 238, "ShadowStep", "NA1", 6, 6, 5, 182, 8, 11000,
     22400, 13600, 13, 16, [3142, 3814, 3047, 6694, 3071, 0, 3340], 4, 14),
    (9, 200, 202, "FourShots", "NA1", 5, 7, 6, 200, 10, 11800,
     24600, 12400, 11, 16, [3031, 3006, 3094, 6676, 3036, 0, 3340], 4, 7),
    (10, 200, 117, "PixDust", "NA1", 0, 8, 14, 30, 0, 7800,
     7600, 15400, 58, 13, [3870, 3047, 3158, 6617, 0, 0, 3364], 4, 14),
]

# The operator's own stat keys beyond the roster columns.
ME_EXTRA = {
    "perk0": 8112, "perk1": 8139, "perk2": 8138, "perk3": 8135,
    "perk4": 8210, "perk5": 8237, "perkPrimaryStyle": 8100,
    "perkSubStyle": 8200,
    "physicalDamageDealtToChampions": 3200,
    "magicDamageDealtToChampions": 23800,
    "trueDamageDealtToChampions": 1400,
    "damageSelfMitigated": 6800, "damageDealtToObjectives": 9200,
    "damageDealtToTurrets": 6400, "totalHeal": 2400,
    "totalHealsOnTeammates": 0, "totalDamageShieldedOnTeammates": 0,
    "totalUnitsHealed": 1, "wardsPlaced": 12, "wardsKilled": 5,
    "visionWardsBoughtInGame": 4,
    "gameEndedInSurrender": False, "gameEndedInEarlySurrender": False,
}

# (teamId, win, firstBlood, firstTower, firstBaron, firstDargon,
#  firstInhibitor, baron, dragon, tower, inhib, herald, horde, bans)
# S144-U-531: the enemy team takes the first dragon (13:05), as the recorded
# game the timeline's event times come from did.
TEAMS = [
    (100, "Win", True, True, True, False, True, 1, 3, 9, 1, 1, 2,
     [157, 875, 234, 246, 91]),
    (200, "Fail", False, False, False, True, False, 0, 1, 3, 0, 0, 1,
     [11, 33, 526, 89, 50]),
]

# The store row's game end (match_history.db timestamp) minus the duration.
DURATION_S = 1832
CREATION_DATE = "2026-05-25T03:27:28.000Z"


def _creation_ms():
    dt = datetime.strptime(CREATION_DATE, "%Y-%m-%dT%H:%M:%S.%fZ")
    return int(dt.replace(tzinfo=timezone.utc).timestamp() * 1000)


def _detail():
    """A synthetic LCU match detail with the recorded SR details' shape."""
    idents, parts = [], []
    for (pid, team, champ, name, tag, k, d, a, mins, neut, gold, dmg,
         taken, vis, lvl, items, s1, s2) in PLAYERS:
        idents.append({"participantId": pid, "player": {
            "gameName": name, "tagLine": tag, "summonerName": "",
            "puuid": TRACKED if pid == ME_PID else f"synthetic-player-{pid}",
            "platformId": "NA1"}})
        stats = {"participantId": pid, "win": team == 100,
                 "champLevel": lvl, "kills": k, "deaths": d, "assists": a,
                 "totalMinionsKilled": mins, "neutralMinionsKilled": neut,
                 "goldEarned": gold, "totalDamageDealtToChampions": dmg,
                 "totalDamageTaken": taken, "visionScore": vis}
        stats.update({f"item{i}": v for i, v in enumerate(items)})
        stats.update({f"playerAugment{i}": 0 for i in range(1, 7)})
        stats.update({"playerSubteamId": 0, "subteamPlacement": 0})
        if pid == ME_PID:
            stats.update(ME_EXTRA)
        parts.append({"participantId": pid, "teamId": team,
                      "championId": champ, "spell1Id": s1, "spell2Id": s2,
                      "stats": stats,
                      "timeline": {
                          "lane": "MIDDLE" if pid == ME_PID else "NONE",
                          "role": "SOLO" if pid == ME_PID else "NONE"}})
    teams = []
    for (tid, win, fb, ft, fbar, fdr, finh, bar, dr, tw, inh, her, hor,
         bans) in TEAMS:
        base = 0 if tid == 100 else 5
        teams.append({
            "teamId": tid, "win": win, "firstBlood": fb, "firstTower": ft,
            "firstBaron": fbar, "firstDargon": fdr, "firstInhibitor": finh,
            "baronKills": bar, "dragonKills": dr, "towerKills": tw,
            "inhibitorKills": inh, "riftHeraldKills": her,
            "hordeKills": hor, "vilemawKills": 0, "dominionVictoryScore": 0,
            "bans": [{"championId": c, "pickTurn": base + i + 1}
                     for i, c in enumerate(bans)]})
    return {
        "gameId": 9003, "platformId": "NA1", "gameMode": "CLASSIC",
        "gameType": "MATCHED_GAME", "queueId": 420, "mapId": 11,
        "seasonId": 0, "gameDuration": DURATION_S,
        "gameCreation": _creation_ms(), "gameCreationDate": CREATION_DATE,
        "gameVersion": "16.10.715.4372", "gameModeMutators": [],
        "endOfGameResult": "GameComplete",
        "participantIdentities": idents, "participants": parts,
        "teams": teams,
    }


def _fixture():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


# S144-U-531: the synthetic Match-V5 timeline the producer attaches.
TIMELINE = (ROOT / "tests" / "fixtures"
            / "match_v5_timeline_sr_ui_mock.json")


def _produce(monkeypatch):
    """The producer path: _enrich_from_lcu, then _attach_match_timeline with
    Match-V5 answering from the committed synthetic timeline."""
    from core import riot_api
    from dashboard.builders_lcu_enrich import (_attach_match_timeline,
                                               _enrich_from_lcu)

    timeline = json.loads(TIMELINE.read_text(encoding="utf-8"))
    calls = []

    def _fake(match_id, region=None):
        calls.append((match_id, region))
        return timeline

    monkeypatch.setattr(riot_api, "get_match_timeline", _fake)
    detail = _detail()
    enriched = _enrich_from_lcu(detail, TRACKED)
    _attach_match_timeline(enriched, detail)
    assert calls == [("NA1_9003", "americas")]
    return enriched


def test_the_enriched_block_is_the_enricher_output(monkeypatch):
    want = _produce(monkeypatch)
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
        # Recorded range: deaths - kills in 0..2, never negative.
        assert 0 <= deaths - kills <= 2, (mine, kills, deaths)


def test_patch16_pit_objectives_are_recorded_totals():
    e = _fixture()["match"]["enriched"]
    assert e["game_version"].split(".")[0] == "16"
    assert sum(t["horde_kills"] for t in e["teams"]) in (0, 3)
    assert sum(t["rift_herald_kills"] for t in e["teams"]) in (0, 1)


def test_bans_are_lcu_dicts_and_never_rostered():
    e = _fixture()["match"]["enriched"]
    rostered = {r["champion_id"] for r in e["roster"]}
    for team, turns in zip(e["teams"], (range(1, 6), range(6, 11))):
        assert [sorted(b) for b in team["bans"]] == [
            ["championId", "pickTurn"]] * 5, team["bans"]
        assert [b["pickTurn"] for b in team["bans"]] == list(turns)
        assert not rostered & {b["championId"] for b in team["bans"]}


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


def test_the_roster_runs_in_role_slot_order():
    # S144-U-523: each team's slots 1-5 / 6-10 run TOP .. UTILITY, the order
    # pgr_lane_compare.js pairs lanes by (pid +/- 5).
    e = _fixture()["match"]["enriched"]
    roster = sorted(e["roster"], key=lambda r: r["participant_id"])
    assert [r["participant_id"] for r in roster] == list(range(1, 11))
    for team, rows in ((100, roster[:5]), (200, roster[5:])):
        assert {r["team_id"] for r in rows} == {team}
        assert [CHAMP_ROLE[r["champion_id"]] for r in rows] == ROLE_ORDER


def test_the_operator_meets_the_enemy_mid_laner():
    e = _fixture()["match"]["enriched"]
    me = next(r for r in e["roster"] if r["is_me"])
    assert me["participant_id"] == ME_PID
    assert CHAMP_ROLE[me["champion_id"]] == "MIDDLE"
    opp = next(r for r in e["roster"]
               if r["participant_id"] == me["participant_id"] + 5)
    assert opp["team_id"] != me["team_id"]
    assert CHAMP_ROLE[opp["champion_id"]] == "MIDDLE"
    assert (opp["champion_id"], opp["game_name"]) == (238, "ShadowStep")


_CHART = """() => Array.from(
  document.querySelectorAll("#lm-chart-list > .lm-chart-row")
).map((r) => [
  r.querySelector(".lm-chart-label").textContent.trim(),
  r.querySelector(".lm-chart-bar-ally .lm-chart-bar-value").textContent.trim(),
  r.querySelector(".lm-chart-bar-enemy .lm-chart-bar-value").textContent.trim(),
])"""


@pytest.mark.parametrize("height", [1080, 920])
def test_the_sr_mock_chart_shows_recorded_pit_totals(
        mock_server, pw_browser, height):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": height})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    try:
        page.goto(mock_server.url + "/?ui_mock=1&mode=sr#last-match",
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
    assert chart["Heralds"] == ("1", "0"), rows
    assert chart["Void Grubs"] == ("2", "1"), rows
    assert overflow <= 0
