# arch: regression - snapshot_normalizer objective clock (soul, Elder, bad event times) | section=vision | frozen=no
"""S144-T-2948 - the objective text and timers of the snapshot normalizer.

After a Dragon Soul (four elemental drakes by one side) or any Elder take the
pit spawns Elder, so no elemental drake may be timed. An event whose time is
not a finite number used to raise out of ``_process_game`` on the unwrapped
relay path. The rule is the one ``core/event_callouts.py`` serves, and one test
here holds the two equal over every short take history.
"""

import itertools

import pytest

from coach_integration._coach import CoachIntegration
from core import event_callouts as ec
from core import sr_schedule as sched
from game_reader.snapshot_normalizer import _NormalizerMixin


class _Host(_NormalizerMixin):
    def __init__(self):
        self._enemy_last_seen: dict = {}
        self._enemy_death_time: dict = {}

    def _try_lcu_game_id(self):
        return None

    def _get(self, url):
        raise RuntimeError("subresource not available in this test")


def _kill(t, killer="Me", dtype="Fire", name="DragonKill"):
    ev = {"EventName": name, "EventTime": t, "KillerName": killer}
    if name == "DragonKill":
        ev["DragonType"] = dtype
    return ev


def _baron(t):
    return _kill(t, name="BaronKill")


def _state(events, game_time, my_pos=None):
    def player(champ, name, team, pos=None):
        return {"championName": champ, "riotIdGameName": name, "team": team,
                "level": 16, "isDead": False, "scores": {}, "items": [],
                "position": pos or {"x": 0.0, "z": 0.0}}

    return _Host()._process_game({
        "activePlayer": {"level": 16, "riotIdGameName": "Me",
                         "championName": "Ahri", "championStats": {}},
        "gameData": {"gameMode": "CLASSIC", "gameTime": game_time,
                     "mapNumber": 11},
        "allPlayers": [player("Ahri", "Me", "ORDER", my_pos),
                       player("Zed", "En", "CHAOS")],
        "events": {"Events": events},
    })


_SOUL = [_kill(t) for t in (400.0, 710.0, 1020.0, 1330.0)]


# ----------------------------------------------------------------------
# soul / Elder
# ----------------------------------------------------------------------

def test_soul_gives_elder_not_a_fifth_drake():
    st = _state(_SOUL, 1600.0)
    assert st["obj_timers_dict"] == {"dragon": None, "baron": 0, "elder": 90}
    assert st["objectives"].splitlines() == ["Elder in 1:30", "Baron UP"]


def test_elder_stands_until_taken():
    st = _state(_SOUL, 1900.0)
    assert st["obj_timers_dict"]["elder"] == 0
    assert st["objectives"].splitlines()[0] == "Elder UP"


def test_elder_take_times_the_next_elder_even_without_a_visible_soul():
    st = _state([_kill(1700.0, dtype="Elder")], 1750.0)
    assert st["obj_timers_dict"]["dragon"] is None
    assert st["obj_timers_dict"]["elder"] == 310
    assert "Drake" not in st["objectives"]


def test_last_elder_take_is_the_anchor_after_a_soul():
    st = _state([*_SOUL, _kill(1700.0, dtype="elder")], 1760.0)
    assert st["obj_timers_dict"]["elder"] == 300


def test_two_two_split_keeps_the_drake_and_has_no_elder():
    events = [_kill(400.0), _kill(710.0, "En"), _kill(1020.0),
              _kill(1330.0, "En")]
    st = _state(events, 1600.0)
    assert st["obj_timers_dict"] == {"dragon": 30, "baron": 0}
    assert st["objectives"].splitlines()[0] == "Drake #5 in 0:30 [drakes 2-2]"


def test_unattributed_fourth_drake_keeps_the_drake():
    st = _state([*_SOUL[:3], _kill(1330.0, "SRU_Baron")], 1600.0)
    assert st["obj_timers_dict"]["dragon"] == 30


def test_enemy_soul_also_ends_the_drakes():
    st = _state([_kill(e["EventTime"], "En") for e in _SOUL], 1600.0)
    assert st["obj_timers_dict"]["dragon"] is None
    assert "Drake" not in st["objectives"]


def test_elder_about_to_spawn_drives_the_ward_and_camp_hints():
    near_raptors = {"x": 9050.0, "z": 3700.0}
    busy = _state([*_SOUL, _baron(1650.0)], 1680.0, near_raptors)
    assert busy["obj_timers_dict"] == {"dragon": None, "baron": 330,
                                       "elder": 10}
    assert busy["ward_hint"] == "Ward elder pit entrance - spawns in 10s"
    assert busy["camp_hint"] == ""
    free = _state([*_SOUL, _baron(1400.0)], 1450.0, near_raptors)
    assert free["camp_hint"].startswith("Raptors")


def test_same_rule_as_the_served_callouts():
    names = {"Me": "ally", "En": "enemy", "SRU_Baron": "unknown"}
    checked = overs = 0
    for n in range(6):
        for sides in itertools.product(names, repeat=n):
            for elder in (False, True):
                raw = [_kill(400.0 + 310.0 * i, s)
                       for i, s in enumerate(sides)]
                if elder:
                    raw.append(_kill(2300.0, dtype="Elder"))
                rows = [{"name": "dragon", "killer_team": names[e["KillerName"]],
                         "down_at_s": e["EventTime"],
                         "dragon_type": e["DragonType"]} for e in raw]
                got = _Host()._calc_obj_dict(raw, 2350.0, ally_keys={"me"},
                                             enemy_keys={"en"})
                served = {r["tag"]: r["eta_s"]
                          for r in ec._objective_callouts(2350.0, rows)}
                assert (got["dragon"] is None) == ("dragon" not in served)
                if got["dragon"] is None:
                    overs += 1
                    assert got["elder"] == max(0, int(served["elder"]))
                else:
                    assert got["dragon"] == max(0, int(served["dragon"]))
                    assert "elder" not in got
                checked += 1
    assert checked == 2 * sum(3 ** n for n in range(6))
    assert 0 < overs < checked


# ----------------------------------------------------------------------
# event times
# ----------------------------------------------------------------------

@pytest.mark.parametrize("bad", [None, "x", [1], {}, True, float("inf"),
                                 float("-inf"), float("nan"), 10 ** 400])
def test_unusable_event_time_is_skipped_and_never_raises(bad):
    events = [_kill(1020.0), _baron(1250.0), _kill(bad), _baron(bad),
              _kill(bad, dtype="Elder")]
    st = _state(events, 1300.0)
    assert st["obj_timers_dict"] == {"dragon": 20, "baron": 310}
    assert st["objectives"].splitlines() == ["Drake #2 in 0:20",
                                             "Baron in 5:10"]


def test_a_numeric_string_time_is_read():
    assert _state([_kill("1020.0")], 1300.0)["obj_timers_dict"]["dragon"] == 20


def test_the_latest_take_wins_whatever_the_list_order():
    st = _state([_kill(1000.0), _kill(650.0), _baron(1700.0), _baron(1300.0)],
                1200.0 + 520.0)
    assert st["obj_timers_dict"] == {"dragon": 0, "baron": 340}


def test_a_take_after_the_clock_gives_no_timer_and_no_line():
    st = _state([_kill(1700.0), _baron(1700.0)], 1300.0)
    assert st["obj_timers_dict"] == {"dragon": None, "baron": None}
    assert st["objectives"] == ""


def test_a_take_inside_the_clock_slack_still_counts():
    st = _state([_kill(1301.0)], 1300.0)
    assert st["obj_timers_dict"]["dragon"] == 301


def test_a_take_without_a_clock_is_not_the_first_spawn():
    st = _state([_kill(400.0)], 0.0)
    assert st["obj_timers_dict"]["dragon"] is None
    assert "First drake" not in st["objectives"]


def test_no_takes_is_unchanged():
    st = _state([], 200.0)
    assert st["obj_timers_dict"] == {"dragon": 100, "baron": 1000}
    assert st["objectives"].splitlines() == ["First drake in 1:40",
                                             "Baron in 16:40"]
    assert _state([], 1300.0)["objectives"].splitlines() == ["Drake UP",
                                                             "Baron UP"]


def test_elder_constants_come_from_the_schedule():
    assert (sched.ELDER_AFTER_SOUL_S, sched.ELDER_RESPAWN_S) == (360.0, 360.0)


# ----------------------------------------------------------------------
# reader: the SR coach wakes for Elder too
# ----------------------------------------------------------------------

def _coach(last_timers):
    c = CoachIntegration.__new__(CoachIntegration)
    c._last_coach_time = 0.0
    c._debounce_s = 0.0
    c._last_submitted_state = {"hp_pct": 50, "gold": 0,
                               "obj_timers_dict": last_timers}
    return c


def test_coach_triggers_when_elder_comes_inside_the_window():
    now = {"hp_pct": 50, "gold": 0,
           "obj_timers_dict": {"dragon": None, "baron": 200, "elder": 80}}
    assert _coach({"dragon": None, "baron": 300, "elder": 95})._should_coach(now)
    assert not _coach({"dragon": None, "baron": 300, "elder": 85})._should_coach(now)


def test_coach_state_signature_changes_when_elder_is_near():
    c = CoachIntegration.__new__(CoachIntegration)

    def signature(elder):
        return c._state_signature({"champion": "Ahri", "objective_timers": {
            "dragon": None, "baron": 200, "elder": elder}})

    assert signature(200) == signature(150)
    assert signature(80) not in {"", signature(200)}
