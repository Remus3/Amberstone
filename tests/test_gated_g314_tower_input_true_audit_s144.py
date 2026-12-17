"""tools/gated_g314_tower_input.py - s144 true-audit regressions (S144-T-2436..2440).

One test group per finding, each written red before the fix:
  S144-T-2436 a sampling run that spans two games (80 x 25 s is about 33 min,
              longer than an ARAM Mayhem game) or holds one junk-clock sample
              (dashboard/_liveclient.py reads a junk gameTime as 0) graded
              both as one game: the start came from the first sample only, so
              a junk sample could turn a live writer into a false writer FAIL
              (exit 2) and a second game's kill could pick the first game's
              window.
  S144-T-2437 a saved evidence file with a non-numeric tower field, a
              non-list turret_events or an unhashable turret name raised
              TypeError out of --grade instead of grading.
  S144-T-2438 a tower field outside 0..100 (the coach's own schema range,
              coaches/aram_coach.py validators) counted as a reading, so a
              junk -1 next to the 100 seed graded PASS.
  S144-T-2439 a deeply nested JSON document in the artifact, the shadow log
              or an evidence file raised RecursionError (json.loads) instead
              of reading as unreadable.
  S144-T-2440 the CLI: --interval inf raised after the first sample and 1e9
              slept for decades; an argparse usage error exited 2 (the writer
              FAIL code) and a missing or unreadable --grade file exited 1
              (the NO_GAME code) or raised - all are now exit 3 REFUSED before
              any sampling.
All data is synthetic: no Riot id, no champion name.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from tools import gated_g314_tower_input as g

START = 1_000_000.0
KILL = 400.0
ENEMY_TURRET = "Turret_T2_R_03_A"
DEEP = "[" * 100_000 + "]" * 100_000


def _iso(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, timezone.utc).isoformat()


def _s(gt: float, *, start: float = START, en: object = 100.0, my: object = 100.0,
       turrets: object = (), shadow_ts: float | None = None) -> dict:
    t = start + gt
    events = turrets if not isinstance(turrets, tuple) else [
        {"down_at_s": d, "name": n} for d, n in turrets]
    return {
        "t": t, "state_ok": True, "mode_key": "aram", "liveclient": True, "game_time_s": gt,
        "hp": 900.0, "turret_events": events, "file_mtime": t - 1.0, "file_mode": "aram",
        "my_team": "ORDER", "my_tower_hp": my, "enemy_tower_hp": en,
        "shadow_last": {"ts": _iso(t - 5.0 if shadow_ts is None else shadow_ts),
                        "mode": "aram", "n_enemy": 5},
        "frame_ts": t - 2.0, "frame_age_s": 2.0,
    }


def _game(values: dict[float, object] | None = None, *, start: float = START,
          kill: float = KILL, **kw) -> list[dict]:
    values = values or {}
    out = []
    for gt in range(300, 476, 25):
        ev = ((kill, ENEMY_TURRET),) if gt >= kill else ()
        out.append(_s(float(gt), start=start, en=values.get(float(gt), 100.0), turrets=ev, **kw))
    return out


# --- S144-T-2436: one game per grade ----------------------------------------------

def test_second_game_in_the_run_does_not_mix_into_the_first():
    first = _game()  # HELD_100 on its own: 8 samples, kill at 400
    later = START + 3000.0  # the next game, started 50 min of wall clock later
    second = [_s(float(gt), start=later, en=40.0 if gt >= 125 else 100.0,
                 turrets=((120.0, ENEMY_TURRET),) if gt >= 120 else ())
              for gt in (100, 125, 150)]
    r = g.grade(first + second)
    tower = r["checks"]["tower"]
    assert tower["down_at_s"] == KILL, tower
    assert r["verdict"] == "HELD_100"
    assert r["checks"]["game"]["games_seen"] == 2
    assert r["checks"]["game"]["in_game_samples"] == len(first)


def test_a_junk_zero_clock_sample_does_not_move_the_game_start():
    # The shadow writer wrote its last row 20 s into the game; a junk sample
    # (game_time_s 0 at wall clock START+290) used to set the start to
    # START+290, so that row read as stale and the writer FAILed (exit 2).
    game = _game(shadow_ts=START + 20.0)
    junk = _s(0.0, start=START + 290.0, shadow_ts=START + 20.0)
    r = g.grade([junk, *game])
    assert r["checks"]["writer"]["state"] == "PASS", r["checks"]["writer"]
    assert r["verdict"] != "FAIL"
    assert r["checks"]["game"]["dropped_samples"] == 1
    assert r["checks"]["game"]["games_seen"] == 1


def test_a_remake_inside_the_pause_allowance_is_still_split():
    # The next game starts 500 s of wall clock after the first (inside
    # MAX_PAUSE_S), but its game clock runs back, so it is a new game.
    first = _game()
    second = [_s(float(gt), start=START + 500.0) for gt in (100, 125, 150)]
    r = g.grade(first + second)
    assert r["checks"]["game"]["games_seen"] == 2
    assert r["checks"]["tower"]["down_at_s"] == KILL and r["verdict"] == "HELD_100"


def test_a_later_game_sampled_past_the_first_games_clock_is_split():
    # Sampling joined the next game late, so its clock is AHEAD of the first
    # game's last sample; only the wall-clock start tells them apart.
    first = _game()
    second = [_s(float(gt), start=START + 3000.0) for gt in (600, 625, 650)]
    r = g.grade(first + second)
    assert r["checks"]["game"]["games_seen"] == 2
    assert r["checks"]["game"]["in_game_samples"] == len(first)


def test_equal_sized_games_grade_the_earliest():
    a = _game()
    b = _game(start=START + 4000.0)
    r = g.grade(b + a)
    assert r["checks"]["game"]["games_seen"] == 2
    assert r["checks"]["game"]["game_start"] == pytest.approx(START)


def test_a_pause_inside_one_game_stays_one_game():
    game = _game({375.0: 40.0})
    for s in game[4:]:
        s["t"] += 120.0  # a two-minute pause: wall clock ran, game clock did not
    r = g.grade(game)
    assert r["checks"]["game"]["games_seen"] == 1 and r["verdict"] == "PASS"


# --- S144-T-2437: wrong-typed evidence grades instead of raising ------------------

def test_string_tower_value_in_an_evidence_file_grades():
    r = g.grade(_game({375.0: "40", 425.0: "0"}))
    assert r["verdict"] == "PASS"
    assert r["checks"]["tower"]["window_values"] == [0.0, 40.0, 100.0]
    assert r["checks"]["tower"]["record"] == {"after_kill_values": [0.0, 100.0],
                                             "reached_zero": True}


def test_string_seed_values_still_grade_held_100():
    game = _game()
    for s in game:
        s["my_tower_hp"] = s["enemy_tower_hp"] = "100"
    assert g.grade(game)["verdict"] == "HELD_100"


def test_bool_and_list_tower_values_read_as_no_reading():
    game = _game({375.0: True, 400.0: [1]})
    r = g.grade(game)
    assert r["checks"]["tower"]["state"] == "NO_RESULT"
    assert r["checks"]["tower"]["window_values"] == [100.0]


def test_huge_integers_in_an_evidence_file_read_as_no_reading(tmp_path):
    huge = 10 ** 400  # JSON ints have no size limit; float() overflows on this
    game = _game({375.0: huge})
    game[0]["t"] = huge
    game[1]["game_time_s"] = huge
    game[2]["hp"] = huge
    r = g.grade(game)
    assert r["checks"]["game"]["in_game_samples"] == len(game) - 2
    assert r["checks"]["tower"]["window_values"] == [100.0]
    p = tmp_path / "a.json"
    p.write_text('{"mode": "aram", "my_tower_hp": ' + str(huge) + "}", encoding="utf-8")
    assert g.read_coach(p)["my_tower_hp"] is None


def test_non_list_turret_events_read_as_none():
    game = _game()
    game[2]["turret_events"] = 7
    r = g.grade(game)
    assert r["checks"]["tower"]["down_at_s"] == KILL


def test_unhashable_turret_name_reads_as_no_side():
    game = [_s(float(gt), turrets=[{"down_at_s": KILL, "name": ["Turret_T2_"]}])
            for gt in range(400, 476, 25)]
    r = g.grade(game)
    assert r["checks"]["tower"]["state"] == "NO_RESULT"
    assert "side" in r["checks"]["tower"]["reason"]


def test_string_and_float_down_at_are_one_kill():
    game = _game()
    game[-1]["turret_events"] = [{"down_at_s": "400", "name": ENEMY_TURRET}]
    r = g.grade(game)
    assert r["checks"]["tower"]["down_at_s"] == KILL and r["verdict"] == "HELD_100"


# --- S144-T-2438: a tower value outside 0..100 is not a reading -------------------

def test_out_of_range_value_is_not_a_pass():
    r = g.grade(_game({375.0: -1.0}))
    assert r["verdict"] != "PASS"
    assert r["checks"]["tower"]["window_values"] == [100.0]
    r = g.grade(_game({375.0: 150.0, 400.0: 100.5}))
    assert r["checks"]["tower"]["window_values"] == [100.0]


def test_in_range_edges_still_read():
    r = g.grade(_game({375.0: 0.0}))
    assert r["verdict"] == "PASS" and r["checks"]["tower"]["window_values"] == [0.0, 100.0]


def test_read_coach_refuses_out_of_range_tower_fields(tmp_path):
    p = tmp_path / "a.json"
    p.write_text(json.dumps({"mode": "aram", "my_tower_hp": 150, "enemy_tower_hp": -1}),
                 encoding="utf-8")
    r = g.read_coach(p)
    assert r["my_tower_hp"] is None and r["enemy_tower_hp"] is None
    p.write_text(json.dumps({"mode": "aram", "my_tower_hp": 0, "enemy_tower_hp": 100}),
                 encoding="utf-8")
    r = g.read_coach(p)
    assert r["my_tower_hp"] == 0.0 and r["enemy_tower_hp"] == 100.0


# --- S144-T-2439: deep JSON reads as unreadable ------------------------------------

def test_read_coach_deep_document_is_unreadable(tmp_path):
    p = tmp_path / "a.json"
    p.write_text(DEEP, encoding="utf-8")
    assert g.read_coach(p) == {}


def test_read_shadow_tail_skips_a_deep_last_row(tmp_path):
    p = tmp_path / "s.jsonl"
    good = json.dumps({"ts": "2026-01-01T00:00:00+00:00", "mode": "aram",
                       "enemy_comp": list("abcde")})
    p.write_text(good + "\n" + "[" * 20_000 + "]" * 20_000 + "\n", encoding="utf-8")
    r = g.read_shadow_tail(p, tail_bytes=1_000_000)
    assert r is not None and r["n_enemy"] == 5


def test_load_samples_skips_a_deep_line(tmp_path):
    p = tmp_path / "ev.jsonl"
    p.write_text(json.dumps(_s(300.0)) + "\n" + DEEP + "\n", encoding="utf-8")
    assert len(g.load_samples(p)) == 1


# --- S144-T-2440: the CLI refuses before sampling with exit 3 ----------------------

@pytest.fixture
def no_sampling(monkeypatch):
    calls = []
    monkeypatch.setattr(g, "sample", lambda data_root=None: calls.append(1) or _s(300.0))
    monkeypatch.setattr(g.time, "sleep", lambda s: calls.append(("sleep", s)))
    return calls


@pytest.mark.parametrize("interval", ["inf", "-inf", "nan", "1e9", "601", "-1"])
def test_bad_interval_is_refused_before_sampling(no_sampling, capsys, interval):
    assert g.main(["--samples", "3", "--interval", interval]) == g.REFUSED
    assert no_sampling == []
    assert "interval" in capsys.readouterr().err


def test_good_interval_still_samples(no_sampling):
    assert g.main(["--samples", "2", "--interval", "600"]) == 1
    assert no_sampling == [1, ("sleep", 600.0), 1]


def test_usage_error_is_refused_not_the_fail_code(capsys):
    assert g.REFUSED == 3 and g.REFUSED not in g.EXIT.values()
    assert g.main(["--no-such-flag"]) == g.REFUSED
    assert g.main(["--samples", "x"]) == g.REFUSED
    capsys.readouterr()


def test_help_still_exits_zero(capsys):
    with pytest.raises(SystemExit) as e:
        g.main(["--help"])
    assert e.value.code == 0
    capsys.readouterr()


def test_missing_or_unreadable_grade_file_is_refused(tmp_path, monkeypatch, capsys):
    assert g.main(["--grade", str(tmp_path / "missing.jsonl")]) == g.REFUSED
    assert g.main(["--grade", str(tmp_path)]) == g.REFUSED
    p = tmp_path / "ev.jsonl"
    p.write_text(json.dumps(_s(300.0)) + "\n", encoding="utf-8")

    def boom(path: Path) -> list:
        raise PermissionError(13, "denied", str(path))

    monkeypatch.setattr(g, "load_samples", boom)
    assert g.main(["--grade", str(p)]) == g.REFUSED
    err = capsys.readouterr().err
    assert str(tmp_path) not in err
