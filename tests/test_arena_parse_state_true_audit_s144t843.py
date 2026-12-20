"""s144 true-audit cycle 843: coaches/arena_coach.py _parse_arena_state.

The parser turns the foreign Live Client envelope into the Arena coach state.
All names are synthetic.

- S144-T-3308 (Arena half): the operator was the first row sharing the game
  name with the tag removed, so a twin supplied the champion, items, KDA and
  partner. A nameless active player adopted the first nameless row.
- S144-T-3315: with no operator row the side was guessed as ORDER, so every
  ORDER player was served as a partner; a wrong-typed container raised out of
  the parse (the poll loop swallows it and the tick is lost); the HP percent
  was unclamped and junk scores and names reached the prompt.
"""

from __future__ import annotations

import pytest

from coaches.arena_coach import _parse_arena_state

JUNK = [None, 7, "x", True, [], ["x"], {}, {"a": 1}]
HUGE = 10 ** 400


def _row(name, champ, team, **extra):
    row = {"summonerName": name, "riotId": name, "championName": champ,
           "riotIdGameName": name.split("#")[0], "team": team}
    row.update(extra)
    return row


def _raw(me, rows, **active):
    ap = {"summonerName": me, "riotId": me, "level": 5}
    ap.update(active)
    return {"activePlayer": ap,
            "gameData": {"gameTime": 65.0, "gameMode": "CHERRY"},
            "allPlayers": rows, "events": {"Events": []}}


def _flagged(state, key):
    return [t["name"] for t in state["teams"] if t[key]]


def test_twin_with_another_tag_does_not_supply_the_operator_or_the_partner():
    boots = [{"displayName": "Boots"}]
    state = _parse_arena_state(_raw("Sam#ONE", [
        _row("Sam#TWO", "Zed", "ORDER", scores={"kills": 9}, items=boots),
        _row("Foe#F", "Jinx", "ORDER"),
        _row("Sam#ONE", "Lux", "CHAOS", scores={"kills": 1}),
        _row("Ally#A", "Ashe", "CHAOS"),
    ]))
    assert (state["champion"], state["kda"], state["items"]) == ("Lux", "1/0/0", [])
    assert (state["wins"], state["losses"]) == (1, 0)
    assert _flagged(state, "is_you") == ["Lux"]
    assert _flagged(state, "is_partner") == ["Ashe"]


def _tagless_twins(team_a, team_b):
    return _raw("Sam", [
        _row("Sam#TWO", "Zed", team_a, scores={"kills": 9}),
        _row("Sam#ONE", "Lux", team_b, scores={"kills": 1}),
        _row("Foe#F", "Jinx", "CHAOS", isDead=True),
    ], riotId="")


def test_ambiguous_name_on_both_teams_claims_no_player_and_lists_no_teams():
    state = _parse_arena_state(_tagless_twins("ORDER", "CHAOS"))
    assert (state["champion"], state["kda"], state["items"]) == ("Unknown", "0/0/0", [])
    assert state["teams"] == []
    assert state["alive_teams"] == 1


def test_ambiguous_name_on_one_team_keeps_the_side():
    state = _parse_arena_state(_tagless_twins("ORDER", "ORDER"))
    assert state["champion"] == "Unknown"
    assert _flagged(state, "is_you") == []
    assert _flagged(state, "is_partner") == ["Zed", "Lux"]
    assert len(state["teams"]) == 3


def test_nameless_active_player_does_not_adopt_a_nameless_row():
    state = _parse_arena_state({
        "activePlayer": {"level": 3},
        "allPlayers": [{"team": "ORDER", "championName": "Zed",
                        "scores": {"kills": 9}},
                       {"team": "ORDER", "championName": "Ashe"}],
    })
    assert (state["champion"], state["kda"], state["teams"]) == ("Unknown", "0/0/0", [])


@pytest.mark.parametrize("team", [None, ""])
def test_a_known_operator_without_a_team_claims_no_partner(team):
    state = _parse_arena_state(_raw("Sam#ONE", [
        _row("Sam#ONE", "Lux", team), _row("Foe#F", "Zed", team),
        _row("Foe#G", "Jinx", "ORDER")]))
    assert _flagged(state, "is_you") == ["Lux"]
    assert _flagged(state, "is_partner") == []
    assert len(state["teams"]) == 3


@pytest.mark.parametrize("junk", JUNK)
@pytest.mark.parametrize("key", ["activePlayer", "gameData", "allPlayers", "events"])
def test_junk_container_never_raises(key, junk):
    raw = _raw("Sam#ONE", [_row("Sam#ONE", "Lux", "ORDER")])
    raw[key] = junk
    assert isinstance(_parse_arena_state(raw), dict)


@pytest.mark.parametrize("junk", JUNK)
def test_junk_envelope_never_raises(junk):
    assert _parse_arena_state(junk)["champion"] == "Unknown"


@pytest.mark.parametrize("junk", JUNK)
@pytest.mark.parametrize("key", ["scores", "items", "championName", "team", "isDead"])
def test_junk_row_field_never_raises_and_types_hold(key, junk):
    rows = [_row("Sam#ONE", "Lux", "ORDER"), _row("Foe#F", "Zed", "CHAOS")]
    for row in rows:
        row[key] = junk
    state = _parse_arena_state(_raw("Sam#ONE", rows))
    assert isinstance(state["champion"], str)
    assert len(state["teams"]) == 2
    for team in state["teams"]:
        assert isinstance(team["name"], str)
        assert isinstance(team["is_dead"], bool)
        assert all(isinstance(v, str) for v in team["items"])


def test_a_row_without_a_champion_name_gets_its_placeholder():
    rows = [_row("Sam#ONE", "Lux", "ORDER"), _row("Foe#F", None, "CHAOS")]
    state = _parse_arena_state(_raw("Sam#ONE", rows))
    assert [t["name"] for t in state["teams"]] == ["Lux", "Player1"]


@pytest.mark.parametrize("junk", JUNK)
def test_junk_stats_names_and_events_never_raise(junk):
    raw = _raw(junk, [_row("Sam#ONE", "Lux", "ORDER")], championStats=junk)
    raw["events"] = {"Events": junk}
    assert isinstance(_parse_arena_state(raw), dict)


@pytest.mark.parametrize("junk", [None, 7, [], {}, ""])
def test_junk_game_mode_reads_as_the_default(junk):
    raw = _raw("Sam#ONE", [])
    raw["gameData"]["gameMode"] = junk
    assert _parse_arena_state(raw)["game_mode"] == "ARENA"


@pytest.mark.parametrize(("cur", "cap", "want"),
                         [(500, 0, 100), (-5, 100, 0), (50, 100, 50), (200, 100, 100)])
def test_hp_percent_is_clamped(cur, cap, want):
    stats = {"currentHealth": cur, "maxHealth": cap}
    assert _parse_arena_state(_raw("Sam#ONE", [], championStats=stats))["hp_pct"] == want


def test_junk_scores_and_numbers_read_as_the_default():
    scores = {"kills": HUGE, "deaths": True, "assists": "x"}
    raw = _raw("Sam#ONE", [_row("Sam#ONE", "Lux", "ORDER", scores=scores)],
               currentGold=HUGE, level=HUGE)
    raw["gameData"]["gameTime"] = -1.0
    state = _parse_arena_state(raw)
    assert (state["kda"], state["wins"], state["losses"]) == ("0/0/0", 0, 0)
    assert (state["gold"], state["level"], state["game_seconds"]) == (0, 1, 0.0)


def test_combat_events_are_counted_and_other_rows_ignored():
    raw = _raw("Sam#ONE", [])
    raw["events"] = {"Events": [{"EventName": "ChampionKill"}, {"EventName": "Ace"},
                                "x", {"EventName": ["y"]}, {"EventName": "FirstBlood"},
                                {"EventName": "TurretKilled"}]}
    assert _parse_arena_state(raw)["_raw_event_count"] == 3


def test_rank_stays_unknown_without_per_team_health():
    # The Live Client carries no HP for other players, so no rank is claimed.
    rows = [_row("Sam#ONE", "Lux", "ORDER"), _row("Foe#F", "Zed", "CHAOS", isDead=True)]
    assert _parse_arena_state(_raw("Sam#ONE", rows))["rank"] == "?"
