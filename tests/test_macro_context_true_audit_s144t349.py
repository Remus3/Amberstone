"""True-audit regressions for core/macro_context.py (s144 cycle 349).

core.macro_context builds the frozen fog snapshot the SR macro decision tree
reads on every live coaching tick (dashboard/_deterministic_coaching.py
build_macro_context -> core.macro_decision_tree.evaluate). Its per-enemy
``missing_for_s`` arrives raw from vision_state.json (_stamp_vision_summary
copies it unchecked), so every value here is one a JSON file can carry.

S144-T-1054: a non-finite missing_for_s / clock was admitted (only NaN was
  rejected), so two enemies "missing for Infinity seconds" fired a live gank
  warning, and an infinite clock left a non-JSON number in the context.
S144-T-1055: one integer too large for a float in ONE enemy row (or in the
  clock) raised OverflowError out of the coercion and the catch-all dropped
  the WHOLE context - every enemy, both ETAs and the lead - and the fallback
  claimed mode "sr" for any input mode, with no log line at all.
S144-T-1056: missing_enemies documented "() on bad threshold" but a string
  threshold read as 0.0 (every MIA enemy) and an oversize int raised.
S144-T-1057: a non-str champion / last_seen_zone was str()-ed into its repr,
  so a list zone ["river"] read as the gank zone "['river']".
"""
from __future__ import annotations

import dataclasses
import json
import logging

import pytest

import core.macro_context as mc
from core.macro_context import MacroContext, build_macro_context
from core.macro_decision_tree import evaluate, rules_for

INF = float("inf")
HUGE = 10 ** 400  # an int no float can hold: float(HUGE) raises OverflowError
HUGE_P = pytest.param(HUGE, id="huge_int")


def _enemy(champ, *, missing_for_s=None, zone="", visible=False,
           is_dead=False):
    """A core.vision_tracker per-enemy track subset (the fog_enemies row
    dashboard/_deterministic_coaching.py _stamp_vision_summary stamps)."""
    return {"champion": champ, "visible": visible, "is_dead": is_dead,
            "missing_for_s": missing_for_s, "last_seen_zone": zone}


# --- S144-T-1054: non-finite numbers are not readings ------------------------

@pytest.mark.parametrize("bad", [INF, -INF])
def test_non_finite_missing_for_s_is_no_reading(bad):
    ctx = build_macro_context("sr", 400.0,
                              enemies=[_enemy("Jinx", missing_for_s=bad)])
    assert ctx.enemies[0].missing_for_s is None
    assert ctx.missing_enemies() == ()


def test_infinite_mia_does_not_fire_a_gank_warning():
    fog = [_enemy("Jinx", missing_for_s=INF, zone="top_river"),
           _enemy("Vi", missing_for_s=INF, zone="bot_river")]
    ctx = build_macro_context("sr", 400.0, enemies=fog, objective_events=[])
    assert evaluate(ctx) is None


def test_finite_mia_still_fires_the_gank_warning():
    # Characterization: the real reading keeps working.
    fog = [_enemy("Jinx", missing_for_s=20.0, zone="top_river"),
           _enemy("Vi", missing_for_s=15, zone="bot_jungle")]
    ctx = build_macro_context("sr", 400.0, enemies=fog, objective_events=[])
    row = evaluate(ctx)
    assert row is not None and row["tag"] == "macro_gank_warning"


def test_negative_missing_for_s_is_no_reading():
    ctx = build_macro_context("sr", 400.0,
                              enemies=[_enemy("Jinx", missing_for_s=-50.0)])
    assert ctx.enemies[0].missing_for_s is None
    assert ctx.missing_enemies(-100.0) == ()


def test_zero_missing_for_s_is_kept():
    ctx = build_macro_context("sr", 400.0,
                              enemies=[_enemy("Jinx", missing_for_s=0)])
    assert ctx.enemies[0].missing_for_s == 0.0


@pytest.mark.parametrize("bad", [INF, HUGE_P])
def test_unusable_clock_reads_zero_and_keeps_finite_etas(bad):
    ctx = build_macro_context("sr", bad, objective_events=[])
    assert ctx.game_time_s == 0.0
    assert ctx.phase == "early"
    assert ctx.next_dragon_eta_s == mc.SR_DRAGON_FIRST_S
    assert ctx.next_baron_eta_s == mc.SR_BARON_FIRST_S


@pytest.mark.parametrize("clock, missing", [
    (INF, 20.0), (-INF, INF), pytest.param(HUGE, HUGE, id="huge-huge"),
    (400.0, -INF), ("x", INF),
])
def test_every_context_number_is_strict_json(clock, missing):
    ctx = build_macro_context("sr", clock,
                              enemies=[_enemy("Jinx", missing_for_s=missing)],
                              objective_events=[])
    json.dumps(dataclasses.asdict(ctx), allow_nan=False)  # must not raise


# --- S144-T-1055: one bad field never drops the whole context ----------------

def test_oversize_missing_for_s_drops_only_that_field():
    fog = [_enemy("Jinx", missing_for_s=HUGE), _enemy("Vi", missing_for_s=20.0)]
    ctx = build_macro_context("aram", 400.0, enemies=fog, objective_events=[],
                              lead={"state": "ahead"})
    assert [e.champion for e in ctx.enemies] == ["Jinx", "Vi"]
    assert ctx.enemies[0].missing_for_s is None
    assert ctx.enemies[1].missing_for_s == 20.0
    assert ctx.mode == "aram"
    assert ctx.lead_state == "ahead"
    assert ctx.game_time_s == 400.0


def test_oversize_clock_keeps_enemies_and_lead():
    ctx = build_macro_context("sr", HUGE,
                              enemies=[_enemy("Jinx", missing_for_s=9.0)],
                              lead={"state": "behind"})
    assert [e.champion for e in ctx.enemies] == ["Jinx"]
    assert ctx.lead_state == "behind"


@pytest.fixture()
def broken_phase(monkeypatch):
    def _raise(_gt):
        raise RuntimeError("payload-text-must-not-be-logged")
    monkeypatch.setattr(mc, "phase_for", _raise)
    monkeypatch.setattr(mc, "_last_warn_at", None)


def _warnings(caplog):
    return [r for r in caplog.records
            if r.name == "core.macro_context" and r.levelno == logging.WARNING]


def test_fallback_is_mode_unknown_so_no_rule_can_run(broken_phase, caplog):
    caplog.set_level(logging.WARNING, logger="core.macro_context")
    ctx = build_macro_context("aram", 400.0)
    assert isinstance(ctx, MacroContext)
    assert ctx.mode == ""
    assert rules_for(ctx.mode) == ()


def test_fallback_logs_one_throttled_warning_naming_the_class(broken_phase,
                                                              caplog):
    caplog.set_level(logging.WARNING, logger="core.macro_context")
    build_macro_context("sr", 400.0)
    build_macro_context("sr", 400.0)
    recs = _warnings(caplog)
    assert len(recs) == 1
    text = recs[0].getMessage()
    assert "RuntimeError" in text
    assert "payload-text-must-not-be-logged" not in text


def test_warning_is_rearmed_after_the_window(broken_phase, caplog,
                                             monkeypatch):
    caplog.set_level(logging.WARNING, logger="core.macro_context")
    build_macro_context("sr", 400.0)
    assert len(_warnings(caplog)) == 1
    monkeypatch.setattr(mc, "_last_warn_at",
                        mc._last_warn_at - mc._WARN_EVERY_S - 1.0)
    build_macro_context("sr", 400.0)
    assert len(_warnings(caplog)) == 2


def test_spawn_eta_failure_is_none_and_warns(monkeypatch, caplog):
    def _raise(*_a, **_k):
        raise KeyError("x")
    monkeypatch.setattr(mc, "_last_kill_t", _raise)
    monkeypatch.setattr(mc, "_last_warn_at", None)
    caplog.set_level(logging.WARNING, logger="core.macro_context")
    ctx = build_macro_context("sr", 400.0,
                              enemies=[_enemy("Jinx", missing_for_s=9.0)])
    assert ctx.next_dragon_eta_s is None
    assert ctx.next_baron_eta_s is None
    assert [e.champion for e in ctx.enemies] == ["Jinx"]
    recs = _warnings(caplog)
    assert len(recs) == 1 and "KeyError" in recs[0].getMessage()


def test_a_failing_log_call_never_raises(broken_phase, monkeypatch):
    def _bad(*_a, **_k):
        raise OSError("log sink gone")
    monkeypatch.setattr(mc._log, "warning", _bad)
    assert build_macro_context("sr", 400.0).mode == ""


# --- S144-T-1056: a bad threshold claims nobody is missing --------------------

@pytest.mark.parametrize("bad", ["junk", None, float("nan"), INF, -INF, HUGE_P,
                                 True, [8.0]])
def test_bad_threshold_returns_empty(bad):
    ctx = build_macro_context("sr", 400.0,
                              enemies=[_enemy("Jinx", missing_for_s=30.0)])
    assert ctx.missing_enemies(bad) == ()


@pytest.mark.parametrize("floor, n", [(8.0, 1), (8, 1), (30, 1), (31.0, 0),
                                      (0.0, 1), (-5, 1)])
def test_finite_threshold_still_filters(floor, n):
    ctx = build_macro_context("sr", 400.0,
                              enemies=[_enemy("Jinx", missing_for_s=30.0)])
    assert len(ctx.missing_enemies(floor)) == n


# --- S144-T-1057: a non-str name / zone is not text --------------------------

@pytest.mark.parametrize("bad", [["river"], {"jungle": 1}, ("pit",), 5, True])
def test_non_str_zone_reads_empty_and_cannot_fire_gank(bad):
    fog = [_enemy("Jinx", missing_for_s=20.0, zone=bad),
           _enemy("Vi", missing_for_s=20.0, zone=bad)]
    ctx = build_macro_context("sr", 400.0, enemies=fog, objective_events=[])
    assert [e.last_seen_zone for e in ctx.enemies] == ["", ""]
    assert evaluate(ctx) is None


@pytest.mark.parametrize("bad", [{"x": 1}, ["Jinx"], 7, True])
def test_non_str_champion_reads_empty(bad):
    ctx = build_macro_context("sr", 400.0,
                              enemies=[_enemy(bad, missing_for_s=20.0)])
    assert ctx.enemies[0].champion == ""
    assert ctx.enemies[0].missing_for_s == 20.0


def test_str_champion_and_zone_are_kept_verbatim():
    ctx = build_macro_context(
        "sr", 400.0, enemies=[_enemy("Kai'Sa", missing_for_s=20.0,
                                     zone="dragon_pit")])
    assert ctx.enemies[0].champion == "Kai'Sa"
    assert ctx.enemies[0].last_seen_zone == "dragon_pit"


def test_spawn_eta_that_overflows_is_none_not_minus_infinity():
    # Both operands finite (event_callouts._finite admits -1.7e308), but the
    # difference overflows to -Infinity; the ETA is then no reading.
    ctx = build_macro_context(
        "sr", 1.7e308,
        objective_events=[{"name": "baron", "killer_team": "ORDER",
                           "down_at_s": -1.7e308}])
    assert ctx.next_baron_eta_s is None
    json.dumps(dataclasses.asdict(ctx), allow_nan=False)
