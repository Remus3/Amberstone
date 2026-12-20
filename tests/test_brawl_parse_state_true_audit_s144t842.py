"""s144 true-audit cycle 842: coaches/brawl_coach.py _parse_brawl_state.

The parser turns the foreign Live Client envelope into the Brawl coach state
(URF, ARURF, One For All, Nexus Blitz). All names are synthetic.

- S144-T-3308: the operator was the first row sharing the game name with the
  tag removed, and that row also set the team, so a twin swapped allies and
  enemies. A nameless active player adopted the first nameless row.
- S144-T-3311: in One For All every ally shares the operator's champion, so
  the ally list, filtered by champion name, was always empty.
- S144-T-3312: a wrong-typed container raised out of the parse (the poll loop
  swallows it and the tick is lost), percents were unclamped and junk scores
  reached the prompt.
"""

from __future__ import annotations

import pytest

from coaches.brawl_coach import _parse_brawl_state

JUNK = [None, 7, "x", True, [], ["x"], {}, {"a": 1}]


def _row(name, champ, team, **extra):
    row = {"summonerName": name, "riotId": name, "championName": champ,
           "riotIdGameName": name.split("#")[0], "team": team}
    row.update(extra)
    return row


def _raw(me, rows, **active):
    ap = {"summonerName": me, "riotId": me, "level": 5}
    ap.update(active)
    return {"activePlayer": ap,
            "gameData": {"gameTime": 65.0, "gameMode": "URF"},
            "allPlayers": rows, "events": {"Events": []}}


def test_twin_with_another_tag_does_not_supply_the_operator_or_the_team():
    state = _parse_brawl_state(_raw("Sam#ONE", [
        _row("Sam#TWO", "Zed", "ORDER", scores={"kills": 9}),
        _row("Sam#ONE", "Lux", "CHAOS", scores={"kills": 1}),
        _row("Ally#A", "Ashe", "CHAOS"),
    ]))
    assert state["champion"] == "Lux"
    assert state["kda"] == "1/0/0"
    assert state["ally_comp"] == ["Ashe"]
    assert state["enemy_comp"] == ["Zed"]


def _tagless_twins(team_a, team_b, champ_a="Zed", champ_b="Lux"):
    return _raw("Sam", [
        _row("Sam#TWO", champ_a, team_a, scores={"kills": 9}),
        _row("Sam#ONE", champ_b, team_b, scores={"kills": 1}),
        _row("Foe#F", "Jinx", "CHAOS", isDead=True),
    ], riotId="")


def test_ambiguous_name_on_both_teams_claims_no_player_and_no_side():
    state = _parse_brawl_state(_tagless_twins("ORDER", "CHAOS"))
    assert state["champion"] == "Unknown"
    assert state["kda"] == "0/0/0"
    for key in ("items", "ally_comp", "enemy_comp", "enemies",
                "dead_enemies", "alive_enemies"):
        assert state[key] == [], key


def test_ambiguous_name_on_one_team_keeps_the_side():
    state = _parse_brawl_state(_tagless_twins("ORDER", "ORDER"))
    assert state["champion"] == "Unknown"
    assert state["enemy_comp"] == ["Jinx"]
    assert state["ally_comp"] == ["Zed", "Lux"]


def test_ambiguous_rows_that_agree_on_the_champion_keep_it():
    state = _parse_brawl_state(_tagless_twins("ORDER", "ORDER", "Lux", "Lux"))
    assert state["champion"] == "Lux"


def test_active_champion_settles_an_ambiguous_name():
    raw = _tagless_twins("ORDER", "CHAOS")
    raw["activePlayer"]["championName"] = "Lux"
    state = _parse_brawl_state(raw)
    assert (state["champion"], state["kda"]) == ("Lux", "1/0/0")
    assert state["enemy_comp"] == ["Zed"]


def test_nameless_active_player_does_not_adopt_a_nameless_row():
    state = _parse_brawl_state({
        "activePlayer": {"level": 3},
        "allPlayers": [{"team": "CHAOS", "championName": "Zed",
                        "scores": {"kills": 9}}],
    })
    assert state["champion"] == "Unknown"
    assert state["kda"] == "0/0/0"
    assert state["enemy_comp"] == []


def test_champion_name_alone_matches_only_a_unique_row():
    rows = [_row("A#1", "Lux", "CHAOS"), _row("B#1", "Zed", "ORDER")]
    raw = _raw("", rows, championName="Lux")
    assert _parse_brawl_state(raw)["enemy_comp"] == ["Zed"]
    rows.append(_row("C#1", "Lux", "ORDER"))
    state = _parse_brawl_state(raw)
    assert state["champion"] == "Lux"
    assert state["enemy_comp"] == []


def test_one_for_all_lists_the_four_allies():
    rows = [_row(f"P{i}#A", "Lux", "ORDER") for i in range(5)]
    rows += [_row(f"E{i}#A", "Zed", "CHAOS") for i in range(5)]
    state = _parse_brawl_state(_raw("P2#A", rows))
    assert state["ally_comp"] == ["Lux"] * 4
    assert state["enemy_comp"] == ["Zed"] * 5


@pytest.mark.parametrize("junk", JUNK)
@pytest.mark.parametrize("key", ["activePlayer", "gameData", "allPlayers", "events"])
def test_junk_container_never_raises(key, junk):
    raw = _raw("Sam#ONE", [_row("Sam#ONE", "Lux", "ORDER")])
    raw[key] = junk
    assert isinstance(_parse_brawl_state(raw), dict)


@pytest.mark.parametrize("junk", JUNK)
def test_junk_envelope_never_raises(junk):
    assert _parse_brawl_state(junk)["champion"] == "Unknown"


@pytest.mark.parametrize("junk", JUNK)
@pytest.mark.parametrize("key", ["scores", "items", "championName", "team"])
def test_junk_row_field_never_raises_and_names_stay_text(key, junk):
    rows = [_row("Sam#ONE", "Lux", "ORDER"), _row("Foe#F", "Zed", "CHAOS")]
    for row in rows:
        row[key] = junk
    state = _parse_brawl_state(_raw("Sam#ONE", rows))
    assert isinstance(state["champion"], str)
    for key_out in ("items", "ally_comp", "enemy_comp"):
        assert all(isinstance(v, str) for v in state[key_out]), key_out


@pytest.mark.parametrize("junk", JUNK)
def test_junk_stats_names_and_events_never_raise(junk):
    raw = _raw(junk, [_row("Sam#ONE", "Lux", "ORDER")], championStats=junk)
    raw["events"] = {"Events": junk}
    assert isinstance(_parse_brawl_state(raw), dict)


@pytest.mark.parametrize("junk", [None, 7, [], {}, ""])
def test_junk_game_mode_reads_as_the_default(junk):
    raw = _raw("Sam#ONE", [])
    raw["gameData"]["gameMode"] = junk
    assert _parse_brawl_state(raw)["game_mode"] == "NEXUSBLITZ"


def test_non_text_item_names_are_dropped():
    items = [{"displayName": ["x"]}, {"displayName": "Boots"}, {"displayName": ""}]
    rows = [_row("Sam#ONE", "Lux", "ORDER", items=items),
            _row("Foe#F", "Zed", "CHAOS", items=items)]
    state = _parse_brawl_state(_raw("Sam#ONE", rows))
    assert state["items"] == ["Boots"]
    assert state["enemies"][0]["items"] == ["Boots"]


@pytest.mark.parametrize(("cur", "cap", "want"),
                         [(500, 0, 100), (-5, 100, 0), (50, 100, 50), (200, 100, 100)])
def test_percents_are_clamped(cur, cap, want):
    stats = {"currentHealth": cur, "maxHealth": cap,
             "resourceValue": cur, "resourceMax": cap}
    state = _parse_brawl_state(_raw("Sam#ONE", [], championStats=stats))
    assert (state["hp_pct"], state["mana_pct"]) == (want, want)


def test_negative_clock_reads_zero():
    raw = _raw("Sam#ONE", [])
    raw["gameData"]["gameTime"] = -1.0
    state = _parse_brawl_state(raw)
    assert (state["game_time"], state["game_seconds"]) == ("0:00", 0.0)


def test_junk_scores_read_as_zero():
    scores = {"kills": "x", "deaths": True, "assists": float("nan")}
    state = _parse_brawl_state(
        _raw("Sam#ONE", [_row("Sam#ONE", "Lux", "ORDER", scores=scores)]))
    assert state["kda"] == "0/0/0"
    scores.update(kills=3.0, deaths=-2, assists=4)
    state = _parse_brawl_state(
        _raw("Sam#ONE", [_row("Sam#ONE", "Lux", "ORDER", scores=scores)]))
    assert state["kda"] == "3/0/4"


HUGE = 10 ** 400


def test_an_integer_too_large_for_a_float_never_raises():
    # json.loads builds this int; float() raises OverflowError on it.
    stats = {"currentHealth": HUGE, "maxHealth": HUGE,
             "resourceValue": HUGE, "resourceMax": HUGE}
    raw = _raw("Sam#ONE", [_row("Sam#ONE", "Lux", "ORDER",
                                scores={"kills": HUGE, "deaths": -HUGE})],
               championStats=stats, currentGold=HUGE, level=HUGE)
    raw["gameData"]["gameTime"] = HUGE
    state = _parse_brawl_state(raw)
    assert (state["kda"], state["gold"], state["level"]) == ("0/0/0", 0, 1)
    assert state["game_time"] == "0:00"


@pytest.mark.parametrize("active", [{"summonerName": "Sam"}, {"riotIdGameName": "Sam"}])
def test_tagless_active_name_matches_a_row_with_only_a_tagged_name(active):
    rows = [{"summonerName": "Foe#F", "championName": "Zed", "team": "ORDER"},
            {"summonerName": "Sam#ONE", "championName": "Lux", "team": "CHAOS"}]
    raw = {"activePlayer": active, "allPlayers": rows}
    state = _parse_brawl_state(raw)
    assert (state["champion"], state["enemy_comp"]) == ("Lux", ["Zed"])
    rows.append({"summonerName": "Sam#TWO", "championName": "Ashe", "team": "ORDER"})
    state = _parse_brawl_state(raw)
    assert (state["champion"], state["enemy_comp"]) == ("Unknown", [])


def test_tagged_active_name_never_matches_a_row_with_another_tag():
    rows = [{"summonerName": "Sam#TWO", "championName": "Zed", "team": "CHAOS"}]
    state = _parse_brawl_state({"activePlayer": {"summonerName": "Sam#ONE"},
                                "allPlayers": rows})
    assert (state["champion"], state["enemy_comp"]) == ("Unknown", [])
