"""
tests/snapshot_panels/test_ui_mock_arena_enriched_shape.py
The Arena Post Game Review ui_mock fixture's enriched block has the team
shape dashboard/builders_lcu_enrich.py _enrich_from_lcu() really returns
for an Arena game (session 144, lane uiux, S144-U-526; closes the shape
half of S144-U-500 and the Arena slice of S144-U-510).

THE DEFECT. web/data/ui_mock/last_match_arena.json match.enriched was
hand-written against a sub-team model the LCU detail does not send. The one
recorded Arena LCU detail in match_history.db (queue 1750, map 30, CHERRY,
re-measured read-only) carries:
  - teamId only as a 100 / 200 HALF of the lobby: every sub-team placed in
    the top half (1..3 of 6) on 100 with stats.win true, the bottom half on
    200 with win false; the real team is stats.playerSubteamId (1..6) with
    stats.subteamPlacement, which the enricher appends to every roster row
    since S144-U-515;
  - two team rows, teamId 100 "Win" (first blood, one ban entry per player
    as {championId, pickTurn}) and teamId 0 "Fail" (bans []);
  - totalMinionsKilled 0..1 and neutralMinionsKilled 0 on every row;
  - a four-part gameVersion and a millisecond gameCreationDate.
The fixture instead put each duo on its own team id 100..600 with six team
rows, sent a top-level enriched.subteam_placement the enricher never sends,
lost at placement 2 (win false on every row), carried roster cs 8..24, a
champion_name key on one row (the enricher sends none), four
runes.secondary slots (the enricher sends perk4, perk5) and a three-part
version with a 2024 creation stamp against a 2026 creation date.

THE FIX. The block is exactly _enrich_from_lcu(_detail(), TRACKED) for the
synthetic detail below: the fixture's own twelve stat lines (K / D / A,
gold, damage, level, items, augments, spells, the operator's damage and
rune lines) on the recorded team shape, with the duo placements the S144-U-518
live-shape pin already used (duo 2 first, the operator's duo 3 second, 4
third, 1 fourth, 6 fifth, 5 sixth). Synthetic names, puuids and game id
only (RM-906). The Arena VALUE re-root (22xxxx / 44xxxx item ids, Arena
augment ids, an 8-duo lobby) is the separate row S144-U-527.

S144-U-533 (the spell and rune half of S144-U-527): every recorded map-30
participant in rewind_history.db (2414 rows, read-only) casts 2201 (Flee) and
2202 (Flash), 2202 first in 1293 rows and 2201 first in 1121, and carries
keystone, both styles and every perk 0. The detail below now does the same:
odd participants 2202 / 2201, even 2201 / 2202, the operator's perks 0. The
render half is pinned by test_pgr_arena_summoner_spells.py.

S144-U-535 (the item half of S144-U-527): each player's items0-5 below is the
build of a recorded map-30 participant on the same champion (every id legal
on map 30 in DDragon; the row whose gold_earned is closest to the player's
gold), so the build slots carry 22xxxx / 44xxxx ids; item6 stays 3348. The
render half is pinned by test_pgr_arena_build_item_names.py.

S144-U-558 (the augment half of S144-U-527): each player's augments below
are those of the same recorded participant whose build the row carries, in
pick order (a fourth for the three that picked three: the champion's
most-picked recorded map-30 augment not already in the row). The values and
render are pinned by test_ui_mock_arena_augment_ids.py.
"""
import json
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
FIXTURE = ROOT / "web" / "data" / "ui_mock" / "last_match_arena.json"

TRACKED = "synthetic-tracked-player"
ME_PID = 5

# Duo id -> final placement (1 = first of 6); the S144-U-518 pin's _PLACE.
PLACE = {1: 4, 2: 1, 3: 2, 4: 3, 5: 6, 6: 5}

# One row per participant, in participant order:
# (pid, duo, champ, name, tag, k, d, a, gold_earned, dmg_to_champs,
#  dmg_taken, level, items0-6, augments1-4)
PLAYERS = [
    (1, 1, 86, "TeamOneTop", "NA1", 12, 14, 6, 12200, 21800, 19400, 17,
     [223031, 447107, 223084, 223047, 223068, 223039, 3348], [181, 23, 151, 48]),
    (2, 1, 64, "TeamOneSupp", "NA1", 8, 14, 11, 11400, 18200, 22600, 17,
     [443056, 447115, 447112, 223047, 443090, 0, 3348], [17, 67, 138, 84]),
    (3, 2, 122, "TeamTwoTop", "NA1", 15, 9, 10, 13600, 28400, 18200, 18,
     [4017, 223009, 443061, 223071, 226665, 226610, 3348], [1, 71, 82, 84]),
    (4, 2, 99, "TeamTwoSupp", "NA1", 12, 8, 18, 12400, 24800, 16400, 17,
     [224628, 223020, 223157, 223089, 447109, 224645, 3348], [65, 30, 50, 103]),
    (5, 3, 222, "SamplePlayer", "Trist", 18, 6, 4, 14800, 32400, 16800, 18,
     [226673, 223006, 443055, 223031, 223033, 226676, 3348], [51, 150, 170, 250]),
    (6, 3, 117, "LuluEnjoyer", "NA1", 6, 6, 22, 12100, 18400, 14200, 17,
     [226621, 447105, 223107, 223504, 226617, 223158, 3348], [76, 180, 98, 21]),
    (7, 4, 121, "TeamFourTop", "NA1", 11, 10, 8, 12300, 22400, 19800, 17,
     [226694, 226693, 223142, 226699, 4017, 223814, 3348], [154, 310, 13, 211]),
    (8, 4, 157, "TeamFourSupp", "NA1", 9, 10, 12, 11800, 20100, 18600, 17,
     [223172, 223153, 443055, 223031, 223072, 223009, 3348], [23, 195, 138, 52]),
    (9, 5, 145, "TeamFiveTop", "NA1", 14, 11, 7, 13200, 26200, 19200, 18,
     [447108, 223006, 447103, 223124, 223115, 223153, 3348], [79, 87, 28, 41]),
    (10, 5, 412, "TeamFiveSupp", "NA1", 7, 11, 18, 11200, 16400, 21200, 17,
     [447116, 226665, 447109, 223110, 0, 0, 3348], [227, 226, 58, 18]),
    (11, 6, 53, "TeamSixTop", "NA1", 6, 12, 14, 10800, 14800, 23200, 16,
     [443081, 223111, 443061, 223039, 223124, 0, 3348], [71, 48, 29, 103]),
    (12, 6, 36, "TeamSixSupp", "NA1", 4, 12, 16, 10100, 12400, 24800, 16,
     [223084, 447122, 223047, 223068, 443058, 0, 3348], [57, 26, 310, 94]),
]

# The operator's own stat keys beyond the roster columns (the fixture's
# lines; perk4 / perk5 are the two secondary runes the enricher sends). An
# Arena game sends no runes: every perk and both styles 0, as recorded.
ME_EXTRA = {
    "perk0": 0, "perk1": 0, "perk2": 0, "perk3": 0,
    "perk4": 0, "perk5": 0, "perkPrimaryStyle": 0,
    "perkSubStyle": 0,
    "physicalDamageDealtToChampions": 28200,
    "magicDamageDealtToChampions": 2400,
    "trueDamageDealtToChampions": 1800,
    "damageSelfMitigated": 6200, "damageDealtToObjectives": 8400,
    "damageDealtToTurrets": 0, "totalHeal": 4200,
    "totalHealsOnTeammates": 800, "totalDamageShieldedOnTeammates": 0,
    "totalUnitsHealed": 2, "wardsPlaced": 0, "wardsKilled": 0,
    "visionWardsBoughtInGame": 0,
    "gameEndedInSurrender": False, "gameEndedInEarlySurrender": False,
}

# The two CHERRY summoner spells in both recorded orders: 2202 (Flash)
# then 2201 (Flee) on odd participants, the other order on even ones.
def _spells(pid):
    return (2202, 2201) if pid % 2 else (2201, 2202)


# The recorded detail's first twelve ban champion ids (one per player).
BANS = [63, 35, 50, 27, 223, 25, 50, 805, 800, 897, 12, 29]

DURATION_S = 920
CREATION_DATE = "2026-05-25T02:32:40.000Z"


def _creation_ms():
    dt = datetime.strptime(CREATION_DATE, "%Y-%m-%dT%H:%M:%S.%fZ")
    return int(dt.replace(tzinfo=timezone.utc).timestamp() * 1000)


def _half(duo):
    return 100 if PLACE[duo] <= 3 else 200


def _detail():
    """A synthetic Arena LCU match detail in the recorded team shape."""
    idents, parts = [], []
    for (pid, duo, champ, name, tag, k, d, a, gold, dmg, taken, lvl, items,
         augs) in PLAYERS:
        idents.append({"participantId": pid, "player": {
            "gameName": name, "tagLine": tag, "summonerName": "",
            "puuid": (TRACKED if pid == ME_PID
                      else f"synthetic-player-{pid}"),
            "platformId": "NA1"}})
        stats = {"participantId": pid, "win": _half(duo) == 100,
                 "champLevel": lvl, "kills": k, "deaths": d, "assists": a,
                 "totalMinionsKilled": 0, "neutralMinionsKilled": 0,
                 "goldEarned": gold, "totalDamageDealtToChampions": dmg,
                 "totalDamageTaken": taken, "visionScore": 0}
        stats.update({f"item{i}": v for i, v in enumerate(items)})
        stats.update({f"playerAugment{i}": v
                      for i, v in enumerate(augs + [0, 0], start=1)})
        stats.update({"playerSubteamId": duo,
                      "subteamPlacement": PLACE[duo]})
        if pid == ME_PID:
            stats.update(ME_EXTRA)
        parts.append({"participantId": pid, "teamId": _half(duo),
                      "championId": champ, "spell1Id": _spells(pid)[0],
                      "spell2Id": _spells(pid)[1],
                      "stats": stats,
                      "timeline": {"lane": "NONE", "role": "NONE"}})
    base = {"firstTower": False, "firstBaron": False, "firstDargon": False,
            "firstInhibitor": False, "baronKills": 0, "dragonKills": 0,
            "towerKills": 0, "inhibitorKills": 0, "riftHeraldKills": 0,
            "hordeKills": 0, "vilemawKills": 0, "dominionVictoryScore": 0}
    teams = [
        dict(base, teamId=100, win="Win", firstBlood=True,
             bans=[{"championId": c, "pickTurn": i}
                   for i, c in enumerate(BANS, start=1)]),
        dict(base, teamId=0, win="Fail", firstBlood=False, bans=[]),
    ]
    return {
        "gameId": 9002, "platformId": "NA1", "gameMode": "CHERRY",
        "gameType": "MATCHED_GAME", "queueId": 1750, "mapId": 30,
        "seasonId": 0, "gameDuration": DURATION_S,
        "gameCreation": _creation_ms(), "gameCreationDate": CREATION_DATE,
        "gameVersion": "16.10.775.4180", "gameModeMutators": [],
        "endOfGameResult": "GameComplete",
        "participantIdentities": idents, "participants": parts,
        "teams": teams,
    }


def _enriched():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))["match"][
        "enriched"]


def test_the_enriched_block_is_the_enricher_output():
    from dashboard.builders_lcu_enrich import _enrich_from_lcu

    want = _enrich_from_lcu(_detail(), TRACKED)
    got = _enriched()
    # json.dumps keeps key order, so order drift fails too.
    assert json.dumps(got) == json.dumps(want), (
        sorted(k for k in want if got.get(k) != want.get(k)))


def test_team_id_is_the_placement_half_and_the_duo_is_the_subteam():
    e = _enriched()
    roster = e["roster"]
    assert len(roster) == 12
    duos = {}
    for r in roster:
        assert list(r)[-2:] == ["subteam_id", "subteam_placement"], r
        duos.setdefault(r["subteam_id"], set()).add(r["subteam_placement"])
        top = r["subteam_placement"] <= 3
        assert r["team_id"] == (100 if top else 200), r["participant_id"]
        assert r["win"] is top, r["participant_id"]
    # Six duos, one placement each, the placements 1..6 once each.
    assert sorted(duos) == [1, 2, 3, 4, 5, 6]
    assert sorted(p for (p,) in duos.values()) == [1, 2, 3, 4, 5, 6]
    assert all(sum(r["subteam_id"] == d for r in roster) == 2 for d in duos)
    # The enricher sends no top-level placement and no champion_name.
    assert "subteam_placement" not in e
    assert all("champion_name" not in r for r in roster)


def test_the_operator_finished_second_and_won_the_half():
    e = _enriched()
    me = [r for r in e["roster"] if r["is_me"]]
    assert len(me) == 1 and me[0]["participant_id"] == ME_PID
    me = me[0]
    assert (me["subteam_id"], me["subteam_placement"]) == (3, 2)
    assert (e["team_id"], e["win"]) == (100, True)
    for key in ("champion_id", "team_id", "win", "champ_level", "items"):
        assert me[key] == e[key], key
    assert me["augments"] == e["arena_augments"]


def test_two_team_rows_win_half_and_fail_zero():
    teams = _enriched()["teams"]
    assert [(t["team_id"], t["win"]) for t in teams] == [(100, True),
                                                         (0, False)]
    assert teams[0]["first_blood"] and not teams[1]["first_blood"]
    assert [b["pickTurn"] for b in teams[0]["bans"]] == list(range(1, 13))
    assert teams[1]["bans"] == []
    # Arena has no towers, dragons, barons or heralds.
    for t in teams:
        assert (t["tower_kills"], t["dragon_kills"], t["baron_kills"],
                t["rift_herald_kills"]) == (0, 0, 0, 0)


def test_arena_rows_carry_no_creep_score_and_two_secondary_runes():
    e = _enriched()
    # Recorded: totalMinionsKilled 0..1, neutralMinionsKilled 0.
    assert all(0 <= r["cs"] <= 1 for r in e["roster"])
    assert len(e["runes"]["secondary"]) == 2, e["runes"]


def test_creation_stamp_agrees_with_the_store_row():
    m = json.loads(FIXTURE.read_text(encoding="utf-8"))["match"]
    e = m["enriched"]
    assert e["game_creation_ts"] == _creation_ms()
    assert e["game_creation_date"] == CREATION_DATE
    assert e["game_duration_s"] == m["duration_s"]
    assert len(e["game_version"].split(".")) == 4
    # The store stamps the game end; creation + duration lands on it to a
    # whole-hour zone offset (here 0).
    end = datetime.strptime(m["timestamp"], "%Y-%m-%d %H:%M:%S")
    store_ms = int(end.replace(tzinfo=timezone.utc).timestamp() * 1000)
    gap = e["game_creation_ts"] + e["game_duration_s"] * 1000 - store_ms
    assert gap % 3_600_000 == 0 and abs(gap) <= 14 * 3_600_000, gap
