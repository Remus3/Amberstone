"""S144-T-3119: a game recovered from Match-V5 keeps its two teams.

``tools/recover_match_via_match_v5.py`` stored ``teamId`` only inside
``stats`` and no ``teams`` block, and ``_enrich_from_lcu`` read only the
top-level ``teamId``: all ten players came out with team_id None, so the
review listed the whole lobby under ALLY and nobody under ENEMY. Synthetic
ids only; no network and no live database.
"""
from __future__ import annotations

import pytest

from dashboard.builders_last_match import _compute_quick_review
from dashboard.builders_lcu_enrich import _enrich_from_lcu, _enrich_match_timeline
from tools.recover_match_via_match_v5 import _synth_lcu_detail

_ME = "puuid-1"


def _m5(teams: object = None) -> dict:
    """Build a synthetic ten-player Match-V5 detail; team 100 (the operator's) lost."""
    info = {
        "gameId": 9001, "gameCreation": 1_700_000_000_000, "gameDuration": 1800,
        "gameEndTimestamp": 1_700_000_001_800, "gameMode": "CLASSIC", "queueId": 420, "mapId": 11,
        "participants": [
            {"participantId": n, "puuid": f"puuid-{n}", "championId": 60 + n,
             "teamId": 100 if n <= 5 else 200, "win": n > 5,
             "kills": 1 if n <= 5 else 4, "goldEarned": 8000 if n <= 5 else 12000}
            for n in range(1, 11)
        ],
    }
    if teams is not None:
        info["teams"] = teams
    return {"info": info}


def _stored(**synth: object) -> dict:
    """Build the blob the tool stored before the fix: teamId in stats only, no teams."""
    detail = _synth_lcu_detail(_m5(**synth), _ME)
    for part in detail["participants"]:
        part.pop("teamId", None)
    detail.pop("teams", None)
    return detail


def _team(tid: int, *, win: bool, kills: int) -> dict:
    """Build one Match-V5 ``info.teams`` row."""
    names = ("baron", "champion", "dragon", "horde", "inhibitor", "riftHerald", "tower")
    return {"teamId": tid, "win": win, "bans": [{"championId": 7, "pickTurn": 1}],
            "objectives": {n: {"first": win, "kills": kills + i} for i, n in enumerate(names)}}


# --- the reader: the rows already stored -------------------------------------


def test_stored_recovery_roster_has_two_teams():
    out = _enrich_from_lcu(_stored(), _ME)
    assert out["team_id"] == 100
    assert [r["team_id"] for r in out["roster"]] == [100] * 5 + [200] * 5


def test_stored_recovery_names_each_teams_result_and_claims_no_objective():
    teams = _enrich_from_lcu(_stored(), _ME)["teams"]
    assert [(t["team_id"], t["win"]) for t in teams] == [(100, False), (200, True)]
    for team in teams:
        unknown = {k: v for k, v in team.items() if k not in {"team_id", "win", "bans"}}
        assert len(unknown) == 11
        assert set(unknown.values()) == {None}, "an unrecorded objective must not read as 0"
        assert team["bans"] == []


def test_derived_team_row_has_the_keys_of_a_recorded_one():
    derived = _enrich_from_lcu(_stored(), _ME)["teams"][0]
    detail = {**_stored(), "teams": [{"teamId": 100, "win": "Fail"}]}
    assert list(derived) == list(_enrich_from_lcu(detail, _ME)["teams"][0])


def test_quick_review_reads_a_stored_recovery():
    enriched = _enrich_from_lcu(_stored(), _ME)
    match = {"mode": "SR", "kills": 1, "deaths": 1, "assists": 1, "cs": 100, "cs_per_min": 5.0,
             "grade": "B", "duration_s": 1800, "enriched": enriched}
    texts = [row["text"] for row in _compute_quick_review(match, [])["wrong_team"]]
    assert "Team kill deficit (5-20)" in texts
    assert not [t for t in texts if "tower" in t.lower() or "dragon" in t.lower()]


def _quiet_review(detail: dict) -> list[dict]:
    """Build the team section of a game in which no check trips."""
    for part in detail["participants"]:
        part["stats"].update(kills=2, goldEarned=9000)
    match = {"mode": "SR", "kills": 2, "deaths": 1, "assists": 1, "cs": 100, "cs_per_min": 5.0,
             "grade": "B", "duration_s": 1800, "enriched": _enrich_from_lcu(detail, _ME)}
    return _compute_quick_review(match, [])["wrong_team"]


def test_quick_review_never_calls_unrecorded_objectives_clean():
    (row,) = _quiet_review(_stored())
    assert row["text"].startswith("Team data unavailable"), "the prefix the page treats as a placeholder"
    assert "No team-level red flags" not in row["text"]
    assert "not recorded" in row["why"]


def test_quick_review_still_calls_recorded_objectives_clean():
    detail = _synth_lcu_detail(_m5([_team(100, win=False, kills=1), _team(200, win=False, kills=1)]), _ME)
    (row,) = _quiet_review(detail)
    assert row["text"] == "No team-level red flags this match"


def test_top_level_team_id_wins_over_stats():
    detail = _stored()
    for part in detail["participants"]:
        part["teamId"] = 300 - part["stats"]["teamId"]
    assert _enrich_from_lcu(detail, _ME)["team_id"] == 200


@pytest.mark.parametrize("junk", [None, 0, "", True, {"a": 1}, [100]])
def test_unusable_top_level_team_id_falls_back_to_stats(junk):
    detail = _stored()
    for part in detail["participants"]:
        part["teamId"] = junk
    assert {r["team_id"] for r in _enrich_from_lcu(detail, _ME)["roster"]} == {100, 200}


def test_a_sent_zero_stays_zero_when_stats_hold_no_team_id():
    detail = {**_stored(), "teams": [{"teamId": 0, "win": "Fail"}, {"teamId": 200, "win": "Win"}]}
    for part in detail["participants"]:
        tid = part["stats"].pop("teamId")
        part["teamId"] = 0 if tid == 100 else tid
    out = _enrich_from_lcu(detail, _ME)
    assert out["team_id"] == 0
    assert [r["team_id"] for r in out["roster"]] == [0] * 5 + [200] * 5


@pytest.mark.parametrize("junk", [None, True, {"a": 1}, [100]])
def test_no_usable_team_id_anywhere_is_none_and_names_no_team(junk):
    detail = _stored()
    for part in detail["participants"]:
        part["teamId"] = part["stats"]["teamId"] = junk
    out = _enrich_from_lcu(detail, _ME)
    assert out["team_id"] is None
    assert {r["team_id"] for r in out["roster"]} == {None}
    assert out["teams"] == []


@pytest.mark.parametrize("bad", [True, None, "Win"])
def test_a_team_whose_players_disagree_or_do_not_say_gets_no_result(bad):
    detail = _stored()
    detail["participants"][0]["stats"]["win"] = bad
    assert [t["team_id"] for t in _enrich_from_lcu(detail, _ME)["teams"]] == [200]


@pytest.mark.parametrize("same", [None, "Win", 1])
def test_a_team_agreeing_on_a_non_result_gets_no_row(same):
    detail = _stored()
    for part in detail["participants"][:5]:
        part["stats"]["win"] = same
    assert [t["team_id"] for t in _enrich_from_lcu(detail, _ME)["teams"]] == [200]


def test_recorded_teams_are_never_replaced():
    detail = {**_stored(), "teams": [{"teamId": 100, "win": "Fail", "towerKills": 3}]}
    teams = _enrich_from_lcu(detail, _ME)["teams"]
    assert [(t["team_id"], t["tower_kills"]) for t in teams] == [(100, 3)]


def test_timeline_splits_a_stored_recovery_into_two_teams():
    frames = {str(n): {"participantId": n, "totalGold": 1000 if n <= 5 else 900} for n in range(1, 11)}
    timeline = {"info": {"frameInterval": 60000, "frames": [{"timestamp": 0, "participantFrames": frames}]}}
    assert _enrich_match_timeline(timeline, _stored(), 100)["series"]["gold"] == [500]


# --- the writer: the next recovery -------------------------------------------


def test_writer_sends_the_lcu_team_shape():
    detail = _synth_lcu_detail(_m5([_team(100, win=False, kills=1), _team(200, win=True, kills=10)]), _ME)
    assert [p["teamId"] for p in detail["participants"]] == [100] * 5 + [200] * 5
    lost, won = _enrich_from_lcu(detail, _ME)["teams"]
    assert (lost["team_id"], lost["win"]) == (100, False)
    assert won == {
        "team_id": 200, "win": True, "first_blood": True, "first_tower": True, "first_baron": True,
        "first_dragon": True, "first_inhibitor": True, "baron_kills": 10, "dragon_kills": 12,
        "tower_kills": 16, "inhibitor_kills": 14, "rift_herald_kills": 15, "horde_kills": 13,
        "bans": [{"championId": 7, "pickTurn": 1}],
    }
    assert not lost["first_blood"]


@pytest.mark.parametrize("teams", [None, "x", [], [None, 7], [{"win": True}], [{"teamId": 100, "objectives": "x"}]])
def test_writer_sends_no_team_row_it_cannot_fill(teams):
    detail = _synth_lcu_detail(_m5(teams), _ME)
    assert detail["teams"] == []
    assert [t["win"] for t in _enrich_from_lcu(detail, _ME)["teams"]] == [False, True]


def test_writer_junk_objective_reads_as_nothing_taken():
    team = _team(100, win=True, kills=2)
    team["objectives"].update(tower="x", baron={"first": "yes", "kills": "many"})
    team["bans"] = None
    row = _synth_lcu_detail(_m5([team]), _ME)["teams"][0]
    assert (row["towerKills"], row["firstTower"], row["baronKills"], row["firstBaron"]) == (0, False, 0, False)
    assert row["dragonKills"] == 4
    assert row["bans"] == []
