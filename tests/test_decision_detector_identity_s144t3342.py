"""core/decision_detector.py identity lookups (S144-T-3305, S144-T-3342..3344).

Measured before the fix, on synthetic snapshots shaped like the documented
envelope (roster ``Name#TAG``, kill events the game name alone):

1. The operator's deaths and every killer were compared as whole strings, so
   two deaths in 30 s gave no "reset?" prompt, a won fight gave no objective
   prompt, and "back or stay?" fired 30 s after a death.
2. A player with the operator's game name could supply the operator's row.
3. A jungler named like another enemy's champion read that champion's fog, and
   a jungler last seen nowhere counted as seen outside his jungle.

Which name form the live client sends is still gated (G2-46), so every form
is accepted. All names here are made up.
"""
from __future__ import annotations

import pytest

import core.decision_detector as dd


def _row(name: str, tag: str, team: str, champ: str, *, smite: bool = False) -> dict:
    row = {"summonerName": f"{name}#{tag}", "riotId": f"{name}#{tag}",
           "riotIdGameName": name, "riotIdTagLine": tag, "team": team,
           "championName": champ, "isDead": False}
    if smite:
        row["summonerSpells"] = {"summonerSpellOne": {"displayName": "Smite"}}
    return row


ME = _row("Me", "T1", "ORDER", "Ahri")
PAL = _row("Pal", "T1", "ORDER", "Jinx")
FOE_A = _row("FoeA", "T1", "CHAOS", "Zed", smite=True)
FOE_B = _row("FoeB", "T1", "CHAOS", "Lux")
ROSTER = [ME, PAL, FOE_A, FOE_B]
TWIN = _row("Me", "T2", "CHAOS", "Garen")

FORMS = {
    "game_name": {"me": "Me", "pal": "Pal", "a": "FoeA", "b": "FoeB"},
    "riot_id": {"me": "Me#T1", "pal": "Pal#T1", "a": "FoeA#T1", "b": "FoeB#T1"},
    "champion": {"me": "Ahri", "pal": "Jinx", "a": "Zed", "b": "Lux"},
}


def _snap(game_time: float, events: list, *, hp: float = 1000.0,
          roster: list | None = None, active: dict | None = None) -> dict:
    who = active if active is not None else {
        "summonerName": "Me#T1", "riotId": "Me#T1",
        "riotIdGameName": "Me", "riotIdTagLine": "T1"}
    return {"gameData": {"gameTime": game_time, "gameMode": "CLASSIC"},
            "activePlayer": dict(who, championStats={
                "currentHealth": hp, "maxHealth": 1000.0}),
            "allPlayers": ROSTER if roster is None else roster,
            "events": {"Events": events}}


def _kill(t: float, killer: str, victim: str) -> dict:
    return {"EventName": "ChampionKill", "EventTime": t,
            "KillerName": killer, "VictimName": victim}


@pytest.mark.parametrize("form", list(FORMS))
class TestEveryNameForm:

    def test_two_quick_deaths_prompt_a_reset(self, form):
        n = FORMS[form]
        d = dd.detect_throwing_lead(
            _snap(900, [_kill(850, n["a"], n["me"]), _kill(880, n["b"], n["me"])]), {})
        assert d is not None
        assert d.context["death_count"] == 2

    def test_another_players_deaths_do_not(self, form):
        n = FORMS[form]
        snap = _snap(900, [_kill(850, n["a"], n["pal"]), _kill(880, n["b"], n["pal"])])
        assert dd.detect_throwing_lead(snap, {}) is None

    def test_no_back_prompt_right_after_a_death(self, form):
        n = FORMS[form]
        snap = _snap(900, [_kill(870, n["a"], n["me"])], hp=100)
        assert dd.detect_low_hp_backable(snap, {}) is None

    def test_back_prompt_counts_from_the_last_death(self, form):
        n = FORMS[form]
        d = dd.detect_low_hp_backable(
            _snap(900, [_kill(700, n["a"], n["me"])], hp=100), {})
        assert d is not None
        assert d.context["alive_for_s"] == 200

    def test_a_won_fight_prompts_the_objective(self, form):
        n = FORMS[form]
        d = dd.detect_postfight_objective(_snap(1195, [
            _kill(1180, n["me"], n["a"]), _kill(1182, n["pal"], n["b"]),
            _kill(1184, n["me"], n["a"])]), {})
        assert d is not None
        assert d.context["kill_diff"] == 3

    def test_a_lost_fight_does_not(self, form):
        n = FORMS[form]
        snap = _snap(1195, [_kill(t, n["a"], n["me"]) for t in (1180, 1182, 1184)])
        assert dd.detect_postfight_objective(snap, {}) is None


class TestOperatorRow:

    @pytest.mark.parametrize("active", [
        {"summonerName": "Me#T1"}, {"riotId": "Me#T1"},
        {"summonerName": "Me", "riotId": "Me#T1"},
        {"summonerName": "Me", "riotIdGameName": "Me", "riotIdTagLine": "T1"},
    ])
    @pytest.mark.parametrize("roster", [[TWIN, *ROSTER], [*ROSTER, TWIN]])
    def test_the_full_id_beats_a_game_name_twin(self, active, roster):
        assert dd._self_team(_snap(900, [], roster=roster, active=active)) == "ORDER"

    def test_a_twin_without_a_tag_to_settle_it_is_no_operator(self):
        snap = _snap(900, [], roster=[TWIN, *ROSTER], hp=100,
                     active={"riotIdGameName": "Me"})
        assert dd._self_team(snap) is None
        assert dd.detect_low_hp_backable(snap, {}) is None

    def test_twins_on_one_side_still_give_the_side(self):
        roster = [dict(TWIN, team="ORDER"), *ROSTER]
        snap = _snap(900, [], roster=roster, active={"riotIdGameName": "Me"})
        assert dd._self_team(snap) == "ORDER"

    @pytest.mark.parametrize("active", [
        {"summonerName": "Me"}, {"riotIdGameName": "Me"},
        {"summonerName": 7, "riotIdGameName": "Me"},
    ])
    def test_a_tagless_active_name_finds_a_tagged_row(self, active):
        roster = [{k: v for k, v in r.items() if not k.startswith("riotId")}
                  for r in ROSTER]
        assert dd._self_team(_snap(900, [], roster=roster, active=active)) == "ORDER"

    def test_a_different_tag_is_a_different_player(self):
        assert dd._self_team(_snap(900, [], roster=[TWIN, PAL, FOE_A])) is None

    @pytest.mark.parametrize("team", [None, "", "NONE", 100, ["ORDER"], {}])
    def test_an_unknown_side_is_never_guessed(self, team):
        roster = [dict(ME, team=team), PAL, FOE_A, FOE_B]
        fog = {"enemies": {"Zed": {"summoner_name": "FoeA#T1", "champion": "Zed",
                                   "missing_for_s": 30, "last_seen_zone": "mid"}}}
        snap = _snap(1000, [], roster=roster)
        assert dd._self_team(snap) is None
        assert dd.detect_jungler_gank_likely(snap, fog) is None


    def test_a_dead_operator_gets_no_back_prompt(self):
        alive = _snap(900, [], hp=100)
        assert dd.detect_low_hp_backable(alive, {}) is not None
        dead = _snap(900, [], hp=100, roster=[dict(ME, isDead=True), PAL, FOE_A])
        assert dd.detect_low_hp_backable(dead, {}) is None


class TestSharedGameName:

    def test_an_operator_who_may_be_either_twin_gets_no_reset(self):
        ev = [_kill(850, "Pal", "Me"), _kill(880, "Pal", "Me")]
        snap = _snap(900, ev, roster=[*ROSTER, TWIN], active={"riotIdGameName": "Me"})
        assert dd.detect_throwing_lead(snap, {}) is None

    def test_a_shared_victim_name_is_not_the_operators_death(self):
        ev = [_kill(850, "Pal", "Me"), _kill(880, "Pal", "Me")]
        assert dd.detect_throwing_lead(_snap(900, ev, roster=[*ROSTER, TWIN]), {}) is None

    def test_a_maybe_death_still_holds_back_the_back_prompt(self):
        snap = _snap(900, [_kill(870, "FoeA", "Me")], hp=100, roster=[*ROSTER, TWIN])
        assert dd.detect_low_hp_backable(snap, {}) is None

    def test_a_shared_killer_name_falls_back_to_the_victim(self):
        ev = [_kill(t, "Me", "FoeB") for t in (1180, 1182, 1184)]
        d = dd.detect_postfight_objective(_snap(1195, ev, roster=[*ROSTER, TWIN]), {})
        assert d is not None
        assert d.context["kill_diff"] == 3


class TestTeamOf:

    def test_a_player_name_wins_over_a_champion_name(self):
        rows = [ME, PAL, FOE_A, _row("Jinx", "T9", "CHAOS", "Lux")]
        assert dd._team_of(rows, "Jinx") == "CHAOS"

    def test_a_tagged_event_name_finds_a_tagless_row(self):
        rows = [{"summonerName": "FoeA", "team": "CHAOS"}]
        assert dd._team_of(rows, "FoeA#T1") == "CHAOS"

    def test_a_champion_on_both_sides_is_nobody(self):
        assert dd._team_of([ME, _row("X", "T1", "CHAOS", "Ahri")], "Ahri") is None

    @pytest.mark.parametrize("name", [None, "", 7, [], {}, "#", "#T1",
                                      "Turret_T2_C_05_A", "SRU_Baron"])
    def test_junk_and_structures_are_nobody(self, name):
        assert dd._team_of(ROSTER, name) is None

    def test_junk_rows_are_skipped(self):
        junk = [None, "Me", 5, {"summonerName": ["Me"], "championName": {}}, {}]
        assert dd._team_of([*junk, *ROSTER], "FoeA") == "CHAOS"

    @pytest.mark.parametrize("team", [["CHAOS"], {}, 200, None])
    def test_a_junk_team_is_no_team(self, team):
        assert dd._team_of([dict(FOE_A, team=team)], "FoeA") is None


class TestJunglerFog:

    @staticmethod
    def _fog(champ: str, name: str, secs: float, zone: object = "mid") -> dict:
        return {"champion": champ, "summoner_name": name, "is_dead": False,
                "visible": False, "missing_for_s": secs, "last_seen_zone": zone}

    def test_a_jungler_named_like_a_champion_reads_his_own_fog(self):
        jungler = dict(_row("Lux", "T1", "CHAOS", "Zed", smite=True), summonerName="Lux")
        roster = [ME, PAL, jungler, FOE_B]
        fog = {"enemies": {"Lux": self._fog("Lux", "FoeB#T1", 99),
                           "Zed": self._fog("Zed", "Lux", 5)}}
        assert dd.detect_jungler_gank_likely(_snap(1000, [], roster=roster), fog) is None
        fog["enemies"]["Zed"]["missing_for_s"] = 40
        d = dd.detect_jungler_gank_likely(_snap(1000, [], roster=roster), fog)
        assert d.context["missing_for_s"] == 40
        assert d.subtitle == "Zed last seen mid"

    def test_the_champion_key_beats_another_champions_key(self):
        jungler = dict(FOE_A, summonerName="Lux")
        fog = {"enemies": {"Lux": self._fog("Lux", "", 99),
                           "Zed": self._fog("Zed", "", 5)}}
        snap = _snap(1000, [], roster=[ME, PAL, jungler, FOE_B])
        assert dd.detect_jungler_gank_likely(snap, fog) is None

    def test_a_name_keyed_map_still_works(self):
        fog = {"enemies": {"FoeA#T1": self._fog("Zed", "", 40)}}
        assert dd.detect_jungler_gank_likely(_snap(1000, []), fog) is not None

    def test_a_champion_keyed_row_without_a_name_is_found(self):
        fog = {"enemies": {"Zed": self._fog("Zed", "", 40)}}
        assert dd.detect_jungler_gank_likely(_snap(1000, []), fog) is not None

    @pytest.mark.parametrize("zone", [None, "", 5])
    def test_no_last_seen_zone_is_not_outside_the_jungle(self, zone):
        fog = {"enemies": {"Zed": self._fog("Zed", "FoeA#T1", 40, zone)}}
        assert dd.detect_jungler_gank_likely(_snap(1000, []), fog) is None

    @pytest.mark.parametrize("name", [["FoeA"], {"a": 1}, 7])
    def test_a_junk_jungler_name_does_not_raise(self, name):
        roster = [ME, PAL, {**FOE_A, "summonerName": name}, FOE_B]
        fog = {"enemies": {"Zed": self._fog("Zed", "FoeA", 40)}}
        d = dd.detect_jungler_gank_likely(_snap(1000, [], roster=roster), fog)
        assert d is not None
        assert d.context["jungler_name"] == "FoeA"
