"""s144 true-audit cycle 844: coaches/aram_coach.py operator match and side.

All names are synthetic.

- S144-T-3308 (ARAM half): the operator was the first row sharing the game
  name with the tag removed, so a twin supplied the champion, items, KDA and
  side, and the enemy list held the operator's own team.
- S144-T-3318: an unknown side was guessed as ORDER. The guess picked the
  comps the prompt was built from and overwrote a known CHAOS side in the
  served artifact.
- S144-T-3319: with every enemy dead the prompt read "Alive: all", the
  opposite of the state, at the one moment a full push is free.
"""

from __future__ import annotations

import json
from types import SimpleNamespace as Ns

import pytest

import core.coaching_timestamps as ts_mod
from coaches import aram_coach
from coaches.aram_coach import _parse_state


def _row(name, champ, team, **extra):
    row = {"summonerName": name, "riotId": name, "championName": champ,
           "riotIdGameName": name.split("#")[0], "team": team}
    row.update(extra)
    return row


def _raw(me, rows, **active):
    ap = {"summonerName": me, "riotId": me, "level": 5}
    ap.update(active)
    return {"activePlayer": ap, "allPlayers": rows,
            "gameData": {"gameTime": 65.0, "gameMode": "ARAM"}}


def _tagless_twins(team_a, team_b, **active):
    return _raw("Sam", [
        _row("Sam#TWO", "Zed", team_a, scores={"kills": 9},
             items=[{"displayName": "Boots"}]),
        _row("Sam#ONE", "Lux", team_b, scores={"kills": 1}),
        _row("Foe#F", "Jinx", "CHAOS"),
    ], riotId="", **active)


def _comps(state):
    return (state["my_team"], state["ally_comp"], state["enemy_comp"])


# -- S144-T-3308: the operator row --------------------------------------------


def test_twin_with_another_tag_does_not_supply_the_operator_or_the_side():
    state = _parse_state(_raw("Sam#ONE", [
        _row("Sam#TWO", "Zed", "ORDER", scores={"kills": 9},
             items=[{"displayName": "Boots"}]),
        _row("Foe#F", "Jinx", "ORDER"),
        _row("Sam#ONE", "Lux", "CHAOS", scores={"kills": 1}),
        _row("Ally#A", "Ashe", "CHAOS"),
    ]))
    assert (state["champion"], state["kda"], state["items"]) == ("Lux", "1/0/0", [])
    assert _comps(state) == ("CHAOS", ["Ashe"], ["Zed", "Jinx"])


def test_ambiguous_name_on_both_teams_claims_no_player_and_no_side():
    state = _parse_state(_tagless_twins("ORDER", "CHAOS"))
    assert (state["champion"], state["kda"], state["items"]) == ("Unknown", "0/0/0", [])
    assert _comps(state) == ("", [], [])
    assert (state["enemies"], state["enemy_items"]) == ([], "unknown")


def test_ambiguous_name_on_one_team_keeps_the_side():
    state = _parse_state(_tagless_twins("ORDER", "ORDER"))
    assert (state["champion"], state["kda"]) == ("Unknown", "0/0/0")
    assert _comps(state) == ("ORDER", ["Zed", "Lux"], ["Jinx"])


def test_active_champion_name_settles_a_shared_name():
    state = _parse_state(_tagless_twins("ORDER", "CHAOS", championName="Lux"))
    assert (state["champion"], state["kda"]) == ("Lux", "1/0/0")
    assert _comps(state) == ("CHAOS", ["Jinx"], ["Zed"])


# -- S144-T-3318: an unknown side ---------------------------------------------


def test_unmatched_operator_claims_no_side():
    state = _parse_state(_raw("Sam#ONE", [
        _row("Ally#A", "Ashe", "ORDER"), _row("Foe#F", "Jinx", "CHAOS", isDead=True)]))
    assert _comps(state) == ("", [], [])
    assert (state["dead_enemies"], state["alive_enemies"]) == ([], [])


@pytest.mark.parametrize("team", [None, "", ["CHAOS"]])
def test_operator_without_a_usable_team_claims_no_side(team):
    state = _parse_state(_raw("Sam#ONE", [
        _row("Sam#ONE", "Lux", team), _row("Foe#F", "Zed", team),
        _row("Foe#G", "Jinx", "CHAOS")]))
    assert state["champion"] == "Lux"
    assert _comps(state) == ("", [], [])


def test_active_champion_name_is_used_before_the_roster_arrives():
    assert _parse_state(_raw("Sam#ONE", [], championName="Lux"))["champion"] == "Lux"


def _coach(tmp_path, artifact):
    coach = aram_coach.Coach.__new__(aram_coach.Coach)
    coach._out = tmp_path / "aram_coaching_data.json"
    coach._out.write_text(json.dumps(artifact), encoding="utf-8")
    coach._last_state = {}
    coach._update_vision_cadence = lambda _state: None
    return coach


@pytest.mark.parametrize(("parsed", "served"), [("", "CHAOS"), ("ORDER", "ORDER")])
def test_eager_side_write_keeps_the_known_side(tmp_path, parsed, served):
    coach = _coach(tmp_path, {"my_team": "CHAOS"})
    coach._on_state_received({"my_team": parsed})
    assert json.loads(coach._out.read_text(encoding="utf-8"))["my_team"] == served


# -- the coach run: prompt text and served side -------------------------------


_REPLY = ("Action: POKE\nFight rule: trade\nReset / item: Boots\n"
          "Risk: none\nItem build: Boots\nChoices: []\n")


@pytest.fixture
def run(tmp_path, monkeypatch):
    monkeypatch.setattr(aram_coach, "_STATE_DEBOUNCE", False)
    monkeypatch.setattr(aram_coach.live_metrics, "stream", lambda *a, **k: None)
    monkeypatch.setattr(ts_mod, "write_coaching_ts", lambda *a, **k: None)
    prompts = []

    def _create(**kwargs):
        prompts.append(kwargs["messages"][0]["content"])
        usage = Ns(input_tokens=1, output_tokens=1, cache_read_input_tokens=0,
                   cache_creation_input_tokens=0)
        return Ns(model="claude-haiku-4-5-20251001", usage=usage,
                  content=[Ns(text=_REPLY)])

    def _run(raw, artifact):
        coach = _coach(tmp_path, artifact)
        coach._client = Ns(messages=Ns(create=_create))
        coach._vision_state, coach._overlay = {}, {}
        coach._api_key, coach._MODE_NAME = "sk-ant-test", "aram"
        coach._run_coach(_parse_state(raw))
        return prompts[-1], json.loads(coach._out.read_text(encoding="utf-8"))

    return _run


def _fight(dead_a, dead_b):
    return _raw("Sam#ONE", [
        _row("Sam#ONE", "Lux", "ORDER"),
        _row("Foe#F", "Jinx", "CHAOS", isDead=dead_a),
        _row("Foe#G", "Zed", "CHAOS", isDead=dead_b)])


@pytest.mark.parametrize(("raw", "line"), [
    (_fight(True, True), "Dead enemies: Jinx, Zed  Alive: none  "),
    (_fight(True, False), "Dead enemies: Jinx  Alive: Zed  "),
    (_fight(False, False), "Dead enemies: none  Alive: Jinx, Zed  "),
    (_raw("Sam#ONE", []), "Dead enemies: none  Alive: unknown  "),
])
def test_prompt_alive_line_matches_the_state(run, raw, line):
    prompt, _ = run(raw, {"mode": "aram"})
    assert line in prompt


@pytest.mark.parametrize(("raw", "before", "served"), [
    (_raw("Sam#ONE", []), {"my_team": "CHAOS"}, "CHAOS"),
    (_raw("Sam#ONE", []), {}, "ORDER"),
    (_fight(False, False), {"my_team": "CHAOS"}, "ORDER"),
])
def test_coach_write_keeps_the_known_side(run, raw, before, served):
    _, artifact = run(raw, before)
    assert artifact["action"] == "POKE"
    assert artifact["my_team"] == served


# -- the shared field readers -------------------------------------------------


def test_huge_score_reads_as_zero():
    raw = _raw("Sam#ONE", [_row("Sam#ONE", "Lux", "ORDER", scores={"kills": 10 ** 5000})])
    assert _parse_state(raw)["kda"] == "0/0/0"
