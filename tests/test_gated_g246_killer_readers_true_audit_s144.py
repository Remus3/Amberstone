"""True-audit (s144 lane 8) regressions for tools/gated_g246_killer_readers.py.

Every payload is hand-built and name-scrubbed (RM-906): players are
``PlayerN#TST`` and the champions are ordinary champion names. Each test is
named for the weakness it pins (S144-T-2442..2447):

- 2442 a deeply nested capture raised RecursionError out of the deriver
  reader (``copy.deepcopy`` of the whole payload);
- 2443 an int too large for a float raised OverflowError out of the REAL
  ``core.live_event_deriver`` (``_finite``), so a capture carrying one in
  ``gameTime`` / ``EventTime`` / ``respawnTimer`` crashed the grader and the
  live deriver alike;
- 2444 the self / killer gates around the real readers differed from the
  production code on an empty ``team``: the deriver takes the FIRST matching
  row's team and reads an empty one as no team, the post-fight detector
  bails on a falsy self team and counts a killer whose team is not None;
- 2445 the dashboard mirror graded objective events the real reader drops
  (an EventTime that is missing, non-numeric or outside 0..10**6 s);
- 2446 a relay ts span that overflows to inf validated the set and printed a
  bare ``Infinity`` token in --json output;
- 2447 a non-string ``gameMode`` reached the output by ``repr``, so any
  string inside a dict- or list-shaped value (a name included) was printed.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

from core import live_event_deriver
from tools import gated_g246_killer_readers as g246

ROOT = Path(__file__).resolve().parent.parent


def _player(champ: str, game_name: str, team: str) -> dict:
    return {"championName": champ, "summonerName": f"{game_name}#TST",
            "riotId": f"{game_name}#TST", "riotIdGameName": game_name,
            "riotIdTagLine": "TST", "team": team}


ROSTER = [_player("Ashe", "PlayerOne", "ORDER"),
          _player("Leona", "PlayerTwo", "ORDER"),
          _player("Zed", "PlayerThree", "CHAOS"),
          _player("Lux", "PlayerFour", "CHAOS")]


def _payload(events: list, roster: list | None = None, me: str = "PlayerOne#TST",
             game_time: object = 900.0, game_mode: object = "CLASSIC") -> dict:
    return {"activePlayer": {"summonerName": me},
            "allPlayers": roster if roster is not None else ROSTER,
            "events": {"Events": events},
            "gameData": {"gameMode": game_mode, "gameTime": game_time}}


def _kill(eid: int, killer: str, victim: str, t: float = 300.0) -> dict:
    return {"EventID": eid, "EventName": "ChampionKill", "EventTime": t,
            "KillerName": killer, "VictimName": victim, "Assisters": []}


def _obj(eid: int, name: str, killer: str, t: object = 600.0, **extra) -> dict:
    e = {"EventID": eid, "EventName": name, "EventTime": t, "KillerName": killer,
         "Stolen": "False", "Assisters": []}
    e.update(extra)
    return e


def _loaded(events: list, n: int = 2, span: float = 60.0, **kw) -> list:
    return [(_payload(events, game_time=900.0 + i * span, **kw), 1000.0 + i * span,
             f"sha{i}") for i in range(n)]


def _nested(depth: int) -> list:
    v: list = []
    for _ in range(depth):
        v = [v]
    return v


# -- S144-T-2442: deep nesting ----------------------------------------------------

def test_deeply_nested_capture_does_not_raise_and_still_grades():
    ev = [_kill(1, "PlayerThree#TST", "PlayerOne#TST"),
          _obj(2, "DragonKill", "Zed", DragonType="Fire")]
    loaded = _loaded(ev)
    for p, _ts, _sha in loaded:
        p["junk"] = _nested(5000)
    s = g246.check(loaded)
    assert s["valid"] is True
    assert s["readers"]["live_event_deriver"]["counts"] == {"resolved": 2}
    assert s["self_identified"]["live_event_deriver"] == 2


def test_deeply_nested_capture_file_reads_through_main(tmp_path, capsys):
    d = tmp_path / "caps"
    d.mkdir()
    deep = "[" * 1500 + "]" * 1500
    ev = [_kill(1, "PlayerThree#TST", "PlayerOne#TST"),
          _obj(2, "DragonKill", "Zed", DragonType="Fire")]
    for i in range(2):
        body = json.dumps({"ts": 1000.0 + 60 * i,
                           "data": _payload(ev, game_time=900.0 + 60 * i)})
        (d / f"c{i}.json").write_text(body[:-2] + ', "junk": ' + deep + "}}",
                                      encoding="utf-8")
    assert g246.main([str(d), "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["g246"]["verdict"] == "SETTLED"


def test_deriver_reader_leaves_the_capture_unchanged():
    ev = [_obj(2, "DragonKill", "Zed", DragonType="Fire")]
    loaded = _loaded(ev)
    before = json.dumps([p for p, _t, _s in loaded], sort_keys=True)
    g246.check(loaded)
    assert json.dumps([p for p, _t, _s in loaded], sort_keys=True) == before


# -- S144-T-2443: ints too large for a float --------------------------------------

def test_huge_int_game_time_does_not_raise():
    ev = [_obj(2, "DragonKill", "Zed", DragonType="Fire")]
    loaded = _loaded(ev, n=3)
    loaded[2][0]["gameData"]["gameTime"] = 10 ** 400
    s = g246.check(loaded)
    assert s["distinct_game_times"] == 2
    assert s["readers"]["live_event_deriver"]["counts"] == {"resolved": 3}


def test_huge_int_event_time_does_not_raise_and_the_dashboard_drops_it():
    ev = [_obj(2, "DragonKill", "Zed", t=10 ** 400, DragonType="Fire")]
    s = g246.check(_loaded(ev))
    # the real deriver keeps the take (EventTime only feeds at_s)
    assert s["readers"]["live_event_deriver"]["counts"] == {"resolved": 2}
    assert s["readers"]["dashboard_liveclient"]["counts"] == {"no_time": 2}


def test_real_deriver_reads_huge_ints_as_absent():
    prev = _payload([], game_time=10 ** 400)
    cur = _payload([_obj(2, "DragonKill", "Zed", t=10 ** 400, DragonType="Fire")],
                   game_time=10 ** 400)
    out = live_event_deriver.derive_events(prev, cur, completed_ids=())
    assert [e["kind"] for e in out] == [live_event_deriver.OBJECTIVE_TAKEN]
    assert out[0]["game_time"] is None
    assert out[0]["at_s"] is None
    assert out[0]["killer_team"] == "enemy"


def test_real_deriver_reads_a_huge_respawn_timer_as_absent():
    alive = [dict(r, isDead=False) for r in ROSTER]
    dead = [dict(r, isDead=(r["championName"] == "Zed"), respawnTimer=10 ** 400)
            for r in ROSTER]
    out = live_event_deriver.derive_events(_payload([], roster=alive),
                                           _payload([], roster=dead), completed_ids=())
    deaths = [e for e in out if e["kind"] == live_event_deriver.DEATH]
    assert len(deaths) == 1
    assert "respawn_in_s" not in deaths[0]


def test_finite_reads_every_non_finite_or_oversized_number_as_none():
    f = live_event_deriver._finite
    assert f(10 ** 400) is None
    assert f(-(10 ** 400)) is None
    assert f(float("nan")) is None
    assert f(float("inf")) is None
    assert f(True) is None
    assert f(12) == 12.0
    assert f(1.5) == 1.5


# -- S144-T-2444: self / killer gates match the production readers ----------------

def test_empty_self_team_is_no_self_for_the_deriver_and_the_detector():
    roster = [dict(ROSTER[0], team="")] + ROSTER[1:]
    ev = [_kill(1, "PlayerThree#TST", "PlayerOne#TST"),
          _obj(2, "DragonKill", "Zed", DragonType="Fire")]
    s = g246.check(_loaded(ev, roster=roster))
    # production: derive_events reads my_team "" as no team (every killer
    # "unknown"); detect_postfight_objective returns on a falsy self team
    assert s["self_identified"]["live_event_deriver"] == 0
    assert s["self_identified"]["decision_detector"] == 0
    assert s["readers"]["live_event_deriver"]["counts"] == {"no_self": 2}
    assert s["readers"]["decision_detector"]["counts"] == {"no_self": 2}


def test_deriver_self_is_the_first_matching_row_like_production():
    # two rows carry the active player's identity; the FIRST has an empty team,
    # so production derive_events takes "" and reads every killer "unknown"
    first = dict(ROSTER[0], team="")
    twin = _player("Garen", "PlayerOne", "ORDER")
    roster = [first, twin] + ROSTER[1:]
    ev = [_obj(2, "DragonKill", "Zed", DragonType="Fire")]
    loaded = _loaded(ev, roster=roster)
    p = loaded[0][0]
    prev = dict(p, events={"Events": []})
    real = live_event_deriver.derive_events(prev, p, completed_ids=())
    assert real[0]["killer_team"] == "unknown"
    s = g246.check(loaded)
    assert s["self_identified"]["live_event_deriver"] == 0
    assert s["readers"]["live_event_deriver"]["counts"] == {"no_self": 2}


def test_detector_counts_a_killer_whose_team_is_empty_as_resolved():
    # detect_postfight_objective counts any killer_team that is not None
    roster = ROSTER[:2] + [dict(ROSTER[2], team="")] + ROSTER[3:]
    s = g246.check(_loaded([_kill(1, "PlayerThree#TST", "PlayerOne#TST")],
                           roster=roster))
    assert s["readers"]["decision_detector"]["counts"] == {"resolved": 2}


def test_detector_killer_with_no_team_key_is_unresolved():
    roster = ROSTER[:2] + [{k: v for k, v in ROSTER[2].items() if k != "team"}] + ROSTER[3:]
    s = g246.check(_loaded([_kill(1, "PlayerThree#TST", "PlayerOne#TST")],
                           roster=roster))
    assert s["readers"]["decision_detector"]["counts"] == {"unresolved": 2}


# -- S144-T-2445: the dashboard mirror drops what the real reader drops ------------

def test_dashboard_mirror_skips_an_unusable_event_time():
    for bad in (None, "600", True, -1, -0.5, 10 ** 6 + 1, 1e7, float("nan"),
                float("inf")):
        ev = [_obj(2, "DragonKill", "Zed", t=bad, DragonType="Fire")]
        s = g246.check(_loaded(ev))
        assert s["readers"]["dashboard_liveclient"]["counts"] == {"no_time": 2}, bad
        assert s["readers"]["dashboard_liveclient"]["verdict"] == "NO_DATA", bad
        assert s["dashboard_epic_counts"] == {}, bad
        assert s["g246"]["silent_features"] == "UNDETERMINED", bad


def test_dashboard_mirror_keeps_the_event_time_bounds():
    for ok in (0, 0.0, 10 ** 6, 1e6, 600.25):
        ev = [_obj(2, "DragonKill", "Zed", t=ok, DragonType="Fire")]
        s = g246.check(_loaded(ev))
        assert s["readers"]["dashboard_liveclient"]["counts"] == {"resolved": 2}, ok


def test_event_time_missing_key_is_dropped_by_the_dashboard():
    e = _obj(2, "DragonKill", "Zed", DragonType="Fire")
    del e["EventTime"]
    s = g246.check(_loaded([e]))
    assert s["readers"]["dashboard_liveclient"]["counts"] == {"no_time": 2}
    # the other objective readers do not read EventTime
    assert s["readers"]["live_event_deriver"]["counts"] == {"resolved": 2}
    assert s["readers"]["snapshot_normalizer"]["counts"] == {"resolved": 2}


def test_pin_dashboard_event_time_rule():
    s = (ROOT / "dashboard/_liveclient.py").read_text(encoding="utf-8")
    assert "_MAX_GAME_S = 10 ** 6\n" in s
    assert ("    if isinstance(t, bool) or not isinstance(t, (int, float)):\n"
            "        return None\n"
            "    if isinstance(t, int):\n"
            "        return float(t) if 0 <= t <= _MAX_GAME_S else None\n"
            "    return t if 0.0 <= t <= _MAX_GAME_S else None\n") in s
    assert ('                t = _event_time(ev.get("EventTime"))\n'
            "                if t is None:\n"
            "                    continue\n") in s
    assert g246.DASH_MAX_GAME_S == 10 ** 6


# -- S144-T-2446: a span that overflows is no span ---------------------------------

def test_overflowing_ts_span_is_none_and_not_valid():
    ev = [_kill(1, "PlayerThree#TST", "PlayerOne#TST"),
          _obj(2, "DragonKill", "Zed", DragonType="Fire")]
    loaded = [(_payload(ev, game_time=900.0), -1.7e308, "a"),
              (_payload(ev, game_time=960.0), 1.7e308, "b")]
    s = g246.check(loaded)
    assert s["relay_ts_span_s"] is None
    assert s["valid"] is False
    assert s["g246"]["verdict"] == "NO_RESULT"
    json.dumps(s, allow_nan=False)


def test_json_output_is_strict_json(tmp_path, capsys):
    d = tmp_path / "caps"
    d.mkdir()
    ev = [_obj(2, "DragonKill", "Zed", DragonType="Fire")]
    for i, ts in enumerate((-1.7e308, 1.7e308)):
        body = {"ts": ts, "data": _payload(ev, game_time=900.0 + 60 * i)}
        (d / f"c{i}.json").write_text(json.dumps(body), encoding="utf-8")
    assert g246.main([str(d), "--json"]) == 3
    out = capsys.readouterr().out
    assert "Infinity" not in out and "NaN" not in out
    json.loads(out, parse_constant=lambda c: (_ for _ in ()).throw(ValueError(c)))


def test_finite_span_is_unchanged():
    ev = [_obj(2, "DragonKill", "Zed", DragonType="Fire")]
    s = g246.check(_loaded(ev, span=45.0))
    assert s["relay_ts_span_s"] == 45.0
    assert math.isfinite(s["relay_ts_span_s"])


# -- S144-T-2447: a non-string gameMode is reported by type, never by repr ----------

def test_non_string_game_mode_never_prints_its_contents(capsys, tmp_path):
    ev = [_obj(2, "DragonKill", "Zed", DragonType="Fire")]
    modes = ({"PlayerOne": 1}, ["PlayerTwo"], 7, True, None, "ARAM")
    loaded = [(_payload(ev, game_time=900.0 + 60 * i, game_mode=m), 1000.0 + 60 * i,
               f"s{i}") for i, m in enumerate(modes)]
    s = g246.check(loaded)
    assert s["game_modes"] == sorted({"<object>", "<list>", "<number>", "<bool>",
                                      "None", "ARAM"})
    text = g246.render(s) + json.dumps(s)
    assert "PlayerOne" not in text and "PlayerTwo" not in text


def test_missing_game_data_still_reads_none():
    p = _payload([])
    del p["gameData"]
    s = g246.check([(p, 1.0, "a")])
    assert s["game_modes"] == ["None"]
