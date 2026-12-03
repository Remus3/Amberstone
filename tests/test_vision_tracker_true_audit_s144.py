# arch: s144 true-audit tests for core/vision_tracker | section=tests
"""s144 true-audit (lane 8) - core/vision_tracker.py.

Ground truth (read before writing; symbols, not line numbers):
  - ``VisionTracker.ingest`` reads ``gameData.gameTime`` / ``gameMode``,
    ``activePlayer`` and ``allPlayers`` from one Live Client snapshot and
    publishes ``state()`` = {t_now, game_time, game_mode, active_team,
    enemies, summary}.
  - ``VisionTracker._compute_enemies`` keys each enemy row by
    ``championName`` and derives visible / missing_for_s / last_seen_* from
    position freshness; ``_write_atomic`` dumps ``state()`` to
    data/vision_state.json, which dashboard/routes_diag.py
    ``_serve_vision_state`` re-serves to the browser as /api/vision-state.
  - ``VisionTracker._identify_team`` resolves the active player's team.

Findings pinned here (each red against the pre-fix module):
  - S144-T-660: after a real sighting, a position that is not a reading
    ("NONE", {}, a missing or junk coordinate, the (0, 0) parse default)
    was accepted as a MOVE to (0, 0): it faked a sighting (visible=True),
    stamped last_seen_t and destroyed the real last-seen position.
  - S144-T-950: a junk or non-finite number (gameTime, x / z, level,
    respawnTimer) raised out of ingest (the whole tick lost, every tick) or
    reached vision_state.json as a bare NaN / Infinity token, which the
    browser's JSON parser refuses; a string "false" isDead read as dead;
    a JSON int past float range (10**400) raised OverflowError, and an
    absurd coordinate (1e308) was accepted as a map reading (round-1
    verifier finding).
  - S144-T-951: a junk envelope shape (gameData / activePlayer not a dict,
    allPlayers not a list, an unhashable championName) raised out of ingest.
  - S144-T-952: ``_identify_team`` returned the team of the FIRST player
    sharing the active champion, before a later exact name match, so a
    duplicate-champion lobby (ONE FOR ALL) could flip "enemies" to my own
    team; a null / junk team value was adopted as the active team.
  - S144-T-953: ``state()`` handed out the live inner dicts, so a caller's
    mutation changed the published state.
  - S144-T-954: a poll-loop failure was logged at DEBUG only, so a tracker
    failing on every tick was invisible in logs/.
  - S144-T-955: a sighting at gameTime 0.0 (load screen) never fogged - the
    stall clock read the falsy 0.0 last_seen_t as "no sighting".
"""
from __future__ import annotations

import json
import logging

import pytest

from core import vision_tracker as vt_mod
from core.vision_tracker import VisionTracker
from tests._asyncio_isolation import run_coro

ME = {"championName": "Lux", "team": "ORDER", "riotIdGameName": "Me",
      "position": "MIDDLE"}
ACTIVE = {"riotIdGameName": "Me", "championName": "Lux"}


def _enemy(champ="Ahri", pos=None, **kw):
    row = {"championName": champ, "team": "CHAOS", "summonerName": "E1",
           "level": 9, "isDead": False,
           "position": {"x": 7400.0, "z": 3700.0} if pos is None else pos}
    row.update(kw)
    return row


def _snap(players, game_time=100.0, mode="CLASSIC", active=None):
    return {"gameData": {"gameTime": game_time, "gameMode": mode},
            "activePlayer": ACTIVE if active is None else active,
            "allPlayers": players}


@pytest.fixture
def vt(tmp_path):
    return VisionTracker(output_path=tmp_path / "vision_state.json")


def _row(tracker, champ="Ahri"):
    return tracker.state()["enemies"][champ]


def _strict_loads(text):
    def _refuse(tok):
        raise ValueError(f"non-standard JSON token {tok}")
    return json.loads(text, parse_constant=_refuse)


# -- characterization (green before and after) --------------------------------

def test_first_sighting_is_visible_with_zone(vt):
    vt.ingest(_snap([ME, _enemy()]), t_now=1.0)
    r = _row(vt)
    assert r["visible"] is True
    assert r["last_seen_pos"] == {"x": 7400.0, "z": 3700.0}
    assert r["last_seen_t"] == 100.0
    assert r["last_seen_zone"] == vt_mod._sr_zone(7400.0, 3700.0)
    assert vt.state()["active_team"] == "ORDER"


def test_stall_under_threshold_visible_then_fogged(vt):
    vt.ingest(_snap([ME, _enemy()], game_time=100.0))
    vt.ingest(_snap([ME, _enemy()], game_time=101.0))
    assert _row(vt)["visible"] is True
    vt.ingest(_snap([ME, _enemy()], game_time=104.0))
    r = _row(vt)
    assert r["visible"] is False
    assert r["missing_for_s"] == 4.0
    assert vt.state()["summary"] == {"visible_count": 0, "missing_count": 1,
                                     "dead_count": 0, "total": 1}


def test_real_move_restamps(vt):
    vt.ingest(_snap([ME, _enemy()], game_time=100.0))
    vt.ingest(_snap([ME, _enemy(pos={"x": 8000.0, "z": 4000.0})], game_time=105.0))
    r = _row(vt)
    assert r["visible"] is True
    assert r["last_seen_pos"] == {"x": 8000.0, "z": 4000.0}
    assert r["last_seen_t"] == 105.0


def test_shared_vision_mode_is_always_on_bridge(vt):
    vt.ingest(_snap([ME, _enemy(pos="NONE")], mode="KIWI"))
    r = _row(vt)
    assert r["visible"] is True
    assert r["last_seen_zone"] == "on_bridge"


def test_dead_enemy_reports_respawn(vt):
    vt.ingest(_snap([ME, _enemy(isDead=True, respawnTimer=12.5)]))
    r = _row(vt)
    assert r["is_dead"] is True
    assert r["visible"] is False
    assert r["respawn_in_s"] == 12.5


def test_role_string_position_on_sr_never_starts_a_clock(vt):
    vt.ingest(_snap([ME, _enemy(pos="MIDDLE")], game_time=100.0))
    vt.ingest(_snap([ME, _enemy(pos="MIDDLE")], game_time=200.0))
    r = _row(vt)
    assert r["visible"] is False
    assert r["last_seen_pos"] is None
    assert r["missing_for_s"] is None


def test_missing_game_data_reads_time_zero(vt):
    vt.ingest({"activePlayer": ACTIVE, "allPlayers": [ME, _enemy()]})
    assert vt.state()["game_time"] == 0.0
    assert vt.state()["game_mode"] == "CLASSIC"


def test_written_file_round_trips(vt, tmp_path):
    vt.ingest(_snap([ME, _enemy()]), t_now=5.0)
    vt._write_atomic()
    doc = _strict_loads((tmp_path / "vision_state.json").read_text(encoding="utf-8"))
    assert doc["enemies"]["Ahri"]["visible"] is True
    assert doc["t_now"] == 5.0


# -- S144-T-660: a non-reading after a sighting is not a move -----------------

@pytest.mark.parametrize("pos", [
    "NONE", {}, {"x": None, "z": None}, {"x": 0.0, "z": 0.0},
    {"x": 0, "z": 0}, {"z": 3700.0}, None,
], ids=["NONE", "empty", "nulls", "zero-float", "zero-int", "no-x", "null"])
def test_non_reading_after_sighting_keeps_last_seen(vt, pos):
    vt.ingest(_snap([ME, _enemy()], game_time=100.0))
    row = _enemy()
    row["position"] = pos
    vt.ingest(_snap([ME, row], game_time=110.0))
    r = _row(vt)
    assert r["last_seen_pos"] == {"x": 7400.0, "z": 3700.0}
    assert r["last_seen_t"] == 100.0
    assert r["visible"] is False
    assert r["missing_for_s"] == 10.0
    assert r["last_seen_zone"] == vt_mod._sr_zone(7400.0, 3700.0)


def test_non_reading_within_stall_window_stays_visible(vt):
    vt.ingest(_snap([ME, _enemy()], game_time=100.0))
    vt.ingest(_snap([ME, _enemy(pos="NONE")], game_time=101.0))
    r = _row(vt)
    assert r["visible"] is True
    assert r["last_seen_pos"] == {"x": 7400.0, "z": 3700.0}


# -- S144-T-950: junk or non-finite numbers -----------------------------------

@pytest.mark.parametrize("gt", ["abc", None, float("nan"), float("inf"),
                                -5.0, True, {"t": 1}, [1]],
                         ids=["str", "null", "nan", "inf", "neg", "bool", "dict", "list"])
def test_junk_game_time_skips_the_tick(vt, gt):
    vt.ingest(_snap([ME, _enemy()], game_time=100.0), t_now=1.0)
    before = vt.state()
    vt.ingest(_snap([ME, _enemy(pos={"x": 9000.0, "z": 9000.0})], game_time=gt), t_now=2.0)
    assert vt.state() == before


@pytest.mark.parametrize("x", ["abc", float("nan"), float("inf"), True, [1], {"a": 1}],
                         ids=["str", "nan", "inf", "bool", "list", "dict"])
def test_junk_coordinate_is_not_a_reading(vt, x):
    vt.ingest(_snap([ME, _enemy()], game_time=100.0))
    vt.ingest(_snap([ME, _enemy(pos={"x": x, "z": 3700.0})], game_time=110.0))
    r = _row(vt)
    assert r["last_seen_pos"] == {"x": 7400.0, "z": 3700.0}
    assert r["visible"] is False


def test_junk_coordinate_on_first_tick_is_no_sighting(vt):
    vt.ingest(_snap([ME, _enemy(pos={"x": float("nan"), "z": 3700.0})]))
    r = _row(vt)
    assert r["last_seen_pos"] is None
    assert r["visible"] is False


@pytest.mark.parametrize("lvl", ["abc", float("nan"), float("inf"), True, [3], -2, 9.7],
                         ids=["str", "nan", "inf", "bool", "list", "neg", "float"])
def test_junk_level_is_coerced(vt, lvl):
    vt.ingest(_snap([ME, _enemy(level=lvl)]))
    level = _row(vt)["level"]
    assert type(level) is int
    assert level == (9 if lvl == 9.7 else 0)


@pytest.mark.parametrize("rt", [True, float("nan"), float("inf"), "12", -1.0],
                         ids=["bool", "nan", "inf", "str", "neg"])
def test_junk_respawn_timer_is_none(vt, rt):
    vt.ingest(_snap([ME, _enemy(isDead=True, respawnTimer=rt)]))
    assert _row(vt)["respawn_in_s"] is None


@pytest.mark.parametrize("dead", ["false", "true", 1, [], None],
                         ids=["str-false", "str-true", "int", "list", "null"])
def test_is_dead_is_strict_bool(vt, dead):
    vt.ingest(_snap([ME, _enemy(isDead=dead)]))
    assert _row(vt)["is_dead"] is False


def test_nan_inputs_never_reach_the_file(vt, tmp_path):
    vt.ingest(_snap([ME, _enemy(pos={"x": float("inf"), "z": float("nan")},
                                isDead=False, level=float("nan"))],
                    game_time=100.0))
    vt.ingest(_snap([ME, _enemy(isDead=True, respawnTimer=float("inf"))],
                    game_time=float("nan")))
    vt._write_atomic()
    _strict_loads((tmp_path / "vision_state.json").read_text(encoding="utf-8"))


def test_write_refuses_a_non_finite_state(vt, tmp_path, caplog):
    out = tmp_path / "vision_state.json"
    vt.ingest(_snap([ME, _enemy()]), t_now=1.0)
    vt._write_atomic()
    good = out.read_text(encoding="utf-8")
    with vt._lock:
        vt._state["game_time"] = float("nan")
    with caplog.at_level(logging.WARNING, logger="rc.vision_tracker"):
        vt._write_atomic()
    assert out.read_text(encoding="utf-8") == good
    assert any(r.levelno >= logging.WARNING for r in caplog.records)


# -- S144-T-951: junk envelope shape ------------------------------------------

@pytest.mark.parametrize("gd", [[1, 2], "x", 5], ids=["list", "str", "int"])
def test_junk_game_data_skips_the_tick(vt, gd):
    vt.ingest(_snap([ME, _enemy()]), t_now=1.0)
    before = vt.state()
    vt.ingest({"gameData": gd, "activePlayer": ACTIVE, "allPlayers": [ME, _enemy()]},
              t_now=2.0)
    assert vt.state() == before


@pytest.mark.parametrize("ap", [[1], "Me", 7], ids=["list", "str", "int"])
def test_junk_active_player_does_not_raise(vt, ap):
    vt.ingest(_snap([ME, _enemy()], active=ap))
    assert vt.state()["game_time"] == 100.0


@pytest.mark.parametrize("ap", [5, "players", {"a": ME}], ids=["int", "str", "dict"])
def test_junk_all_players_reads_as_empty(vt, ap):
    vt.ingest({"gameData": {"gameTime": 50.0}, "activePlayer": ACTIVE, "allPlayers": ap})
    st = vt.state()
    assert st["game_time"] == 50.0
    assert st["enemies"] == {}


@pytest.mark.parametrize("name", [{"n": 1}, ["Ahri"], 5, "  "],
                         ids=["dict", "list", "int", "blank"])
def test_junk_champion_name_is_placeholder(vt, name):
    vt.ingest(_snap([ME, _enemy(champ=name)]))
    assert list(vt.state()["enemies"]) == ["?"]


def test_junk_text_fields_are_coerced(vt):
    vt.ingest(_snap([ME, _enemy(summonerName={"a": 1}, riotIdGameName=None)]))
    r = _row(vt)
    assert r["summoner_name"] == ""
    assert r["team"] == "CHAOS"


def test_junk_game_mode_is_classic(vt):
    snap = _snap([ME, _enemy()])
    snap["gameData"]["gameMode"] = {"m": 1}
    vt.ingest(snap)
    assert vt.state()["game_mode"] == "CLASSIC"


# -- S144-T-952: team identification ------------------------------------------

def test_name_match_beats_an_earlier_same_champion_enemy(vt):
    enemy_lux = _enemy(champ="Lux")
    vt.ingest(_snap([enemy_lux, ME], active={"riotIdGameName": "Me",
                                            "championName": "Lux"}))
    assert vt.state()["active_team"] == "ORDER"


def test_champion_fallback_when_names_absent(vt):
    vt.ingest(_snap([_enemy(), ME], active={"championName": "Lux"}))
    assert vt.state()["active_team"] == "ORDER"


def test_ambiguous_champion_fallback_is_refused(vt):
    vt.ingest(_snap([_enemy(champ="Lux"), ME], active={"championName": "Lux"}))
    assert vt.state()["active_team"] is None
    assert vt.state()["enemies"] == {}


@pytest.mark.parametrize("team", [None, "", ["ORDER"], 3], ids=["null", "blank", "list", "int"])
def test_junk_team_value_is_not_adopted(vt, team):
    me = dict(ME, team=team)
    vt.ingest(_snap([me, _enemy()]))
    assert vt.state()["active_team"] is None


# -- S144-T-953: state() is the caller's own copy -----------------------------

def test_state_mutation_does_not_leak(vt):
    vt.ingest(_snap([ME, _enemy()]))
    st = vt.state()
    st["enemies"]["Ahri"]["visible"] = "tampered"
    st["summary"]["total"] = 99
    st["enemies"]["Ahri"]["last_seen_pos"]["x"] = -1
    fresh = vt.state()
    assert fresh["enemies"]["Ahri"]["visible"] is True
    assert fresh["summary"]["total"] == 1
    assert fresh["enemies"]["Ahri"]["last_seen_pos"]["x"] == 7400.0


# -- S144-T-954: poll-loop failures are visible -------------------------------

def _raising_fetch(tracker, n_fail):
    calls = {"n": 0}

    def _fetch():
        calls["n"] += 1
        if calls["n"] > n_fail:
            tracker._stop.set()
            return None, 0.0
        raise RuntimeError("relay exploded")
    return _fetch


def test_thread_loop_failure_logs_one_warning(vt, caplog):
    vt._poll_s = 0.0
    vt._fetch_snapshot = _raising_fetch(vt, 3)
    with caplog.at_level(logging.DEBUG, logger="rc.vision_tracker"):
        vt._loop()
    warns = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warns) == 1
    assert "RuntimeError" in warns[0].getMessage()


def test_async_loop_failure_logs_one_warning(vt, caplog):
    vt._poll_s = 0.0
    vt._fetch_snapshot = _raising_fetch(vt, 3)
    with caplog.at_level(logging.DEBUG, logger="rc.vision_tracker"):
        run_coro(vt._loop_async())
    warns = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warns) == 1
    assert "RuntimeError" in warns[0].getMessage()


def test_loop_warns_again_after_a_recovery(vt, caplog):
    seq = iter(["boom", "ok", "boom", "stop"])

    def _fetch():
        step = next(seq)
        if step == "boom":
            raise RuntimeError("relay exploded")
        if step == "stop":
            vt._stop.set()
        return None, 0.0
    vt._poll_s = 0.0
    vt._fetch_snapshot = _fetch
    with caplog.at_level(logging.DEBUG, logger="rc.vision_tracker"):
        vt._loop()
    warns = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warns) == 2



def test_sighting_at_game_time_zero_still_fogs(vt):
    # last_seen_t == 0.0 is falsy; the stall clock used to read it as
    # "no sighting" and keep a load-screen sighting visible forever.
    vt.ingest(_snap([ME, _enemy()], game_time=0.0))
    vt.ingest(_snap([ME, _enemy()], game_time=30.0))
    r = _row(vt)
    assert r["visible"] is False
    assert r["missing_for_s"] == 30.0


_HUGE = json.loads("1" + "0" * 400)  # a valid JSON int no float can hold


def test_huge_int_game_time_skips_the_tick(vt):
    vt.ingest(_snap([ME, _enemy()], game_time=100.0), t_now=1.0)
    before = vt.state()
    vt.ingest(_snap([ME, _enemy()], game_time=_HUGE), t_now=2.0)
    assert vt.state() == before


def test_huge_int_fields_never_raise(vt):
    vt.ingest(_snap([ME, _enemy()], game_time=100.0))
    vt.ingest(_snap([ME, _enemy(pos={"x": _HUGE, "z": 3700.0}, level=_HUGE)],
                    game_time=110.0))
    r = _row(vt)
    assert r["last_seen_pos"] == {"x": 7400.0, "z": 3700.0}
    assert r["level"] == 0
    vt.ingest(_snap([ME, _enemy(isDead=True, respawnTimer=_HUGE)], game_time=111.0))
    assert _row(vt)["respawn_in_s"] is None


@pytest.mark.parametrize("x", [1e308, -1e308, 2.0e6], ids=["max", "min", "off-map"])
def test_absurd_coordinate_is_not_a_reading(vt, x):
    vt.ingest(_snap([ME, _enemy()], game_time=100.0))
    vt.ingest(_snap([ME, _enemy(pos={"x": x, "z": x})], game_time=110.0))
    r = _row(vt)
    assert r["last_seen_pos"] == {"x": 7400.0, "z": 3700.0}
    assert r["visible"] is False


def test_bridge_zone_survives_an_overflowing_sum():
    # Unreachable from ingest (shared-vision modes never zone a position),
    # pinned so a direct caller cannot hit int(inf).
    from core.vision_tracker import _zone_for
    assert _zone_for("ARAM", 1e308, 1e308) == "red_side_bridge"
