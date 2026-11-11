"""s144 true-audit cycle 334 - core/district_fusion.py hardening.

S144-T-968: the live presence rows (core.minimap_presence.presence_payload)
key the district as ``district``, not ``id``, so structure / objective
forcing never found a row and was inert on every live tick.
S144-T-969: a non-finite / overflowing / bool presence count raised
OverflowError (or counted True as 1) and one bad row emptied the whole
fused vector.
S144-T-970: an unhashable objective name raised TypeError and emptied the
whole fused vector.
S144-T-971: a huge-int / bool / non-finite event time or game clock raised
OverflowError (or read True as 1 s) and emptied the whole fused vector.
S144-T-972: the catastrophic fallback returned [] silently; it now logs a
throttled WARNING naming the exception class only.
"""

import logging

import pytest

import core.district_fusion as df
from core.district_fusion import fuse_districts


def _live_row(did, ally=0, enemy=0):
    """The live presence_payload row shape (core/minimap_presence.py)."""
    return {
        "district": did,
        "ally": ally,
        "enemy": enemy,
        "ally_missing_since_s": None,
        "enemy_missing_since_s": None,
    }


def _live_sr():
    return [_live_row(d) for d in (
        "blue_base", "red_base", "baron_pit", "dragon_pit", "mid_lane",
        "top_lane", "bot_lane")]


def _players(ally_side="ORDER"):
    enemy_side = "CHAOS" if ally_side == "ORDER" else "ORDER"
    rows = [{"team": ally_side, "is_active": True}]
    rows += [{"team": ally_side, "is_active": False} for _ in range(4)]
    rows += [{"team": enemy_side, "is_active": False} for _ in range(5)]
    return rows


def _by(fused, key="district"):
    return {r.get(key): r for r in fused}


# --- S144-T-968: live rows keyed by "district" --------------------------------

def test_objective_forces_presence_on_live_district_rows():
    lc = {"objective_events": [
        {"name": "dragon", "killer_team": "enemy", "down_at_s": 598.0}]}
    fused = _by(fuse_districts(_live_sr(), lc, "sr", 600.0))
    pit = fused["dragon_pit"]
    assert pit["fused_present"] == {"ally": 0, "enemy": 1}
    assert pit["fusion_notes"] == ["objective:dragon:enemy"]


def test_structure_forces_presence_on_live_district_rows():
    lc = {"players": _players("ORDER"),
          "turret_events": [{"name": "Turret_T2_C_05_A", "down_at_s": 597.0}]}
    fused = _by(fuse_districts(_live_sr(), lc, "sr", 600.0))
    mid = fused["mid_lane"]
    assert mid["fused_present"]["ally"] == 1
    assert mid["fusion_notes"] == ["structure:turret:ally"]


def test_aram_bridge_pins_on_live_district_rows():
    rows = [_live_row(d) for d in ("blue_base", "red_base", "aram_bridge")]
    lc = {"players": _players("CHAOS"),
          "turret_events": [{"name": "Turret_T1_C_07_A", "down_at_s": 99.0}]}
    fused = _by(fuse_districts(rows, lc, "aram", 100.0))
    assert fused["aram_bridge"]["fused_present"]["ally"] == 1


def test_live_rows_keep_their_shape_and_no_id_key_is_invented():
    fused = fuse_districts(_live_sr(), {}, "sr", 600.0)
    for row in fused:
        assert "id" not in row
        assert set(row) == {
            "district", "ally", "enemy", "ally_missing_since_s",
            "enemy_missing_since_s", "fused_present", "fusion_notes"}


def test_id_key_still_wins_when_both_present():
    rows = [{"id": "dragon_pit", "district": "baron_pit", "ally": 0, "enemy": 0}]
    lc = {"objective_events": [
        {"name": "dragon", "killer_team": "ally", "down_at_s": 599.0}]}
    fused = fuse_districts(rows, lc, "sr", 600.0)
    assert fused[0]["fusion_notes"] == ["objective:dragon:ally"]


def test_non_str_district_key_is_not_a_district():
    rows = [{"district": ["dragon_pit"], "ally": 0, "enemy": 0}]
    lc = {"objective_events": [
        {"name": "dragon", "killer_team": "ally", "down_at_s": 599.0}]}
    fused = fuse_districts(rows, lc, "sr", 600.0)
    assert len(fused) == 1
    assert fused[0]["fusion_notes"] == []


# --- S144-T-969: junk presence counts -------------------------------------------

@pytest.mark.parametrize("junk", [
    float("inf"), float("-inf"), float("nan"), 1e308 * 10, True, False,
])
def test_junk_count_is_zero_and_other_rows_survive(junk):
    rows = [_live_row("mid_lane"), _live_row("top_lane", ally=2)]
    rows[0]["ally"] = junk
    fused = _by(fuse_districts(rows, {}, "sr", 600.0))
    assert len(fused) == 2
    assert fused["mid_lane"]["fused_present"]["ally"] == 0
    assert fused["top_lane"]["fused_present"]["ally"] == 2


def test_junk_count_in_team_present_dict_does_not_empty_vector():
    rows = [{"id": "mid_lane", "team_present": {"ally": float("inf"), "enemy": 2}},
            {"id": "top_lane", "team_present": {"ally": 1, "enemy": 0}}]
    fused = _by(fuse_districts(rows, {}, "tft", 0.0), "id")
    assert fused["mid_lane"]["fused_present"] == {"ally": 0, "enemy": 2}
    assert fused["top_lane"]["fused_present"] == {"ally": 1, "enemy": 0}


def test_valid_counts_unchanged():
    assert df._int0(3) == 3
    assert df._int0(3.0) == 3
    assert df._int0(-2) == 0
    assert df._int0(None) == 0


# --- S144-T-970: unhashable objective name ---------------------------------------

@pytest.mark.parametrize("name", [["dragon"], {"a": 1}, {"dragon"}])
def test_unhashable_objective_name_skips_that_event_only(name):
    lc = {"objective_events": [
        {"name": name, "killer_team": "enemy", "down_at_s": 599.0},
        {"name": "baron", "killer_team": "ally", "down_at_s": 599.0}]}
    fused = _by(fuse_districts(_live_sr(), lc, "sr", 600.0))
    assert len(fused) == 7
    assert fused["baron_pit"]["fusion_notes"] == ["objective:baron:ally"]
    assert fused["dragon_pit"]["fusion_notes"] == []


# --- S144-T-971: junk times ------------------------------------------------------

@pytest.mark.parametrize("down", [10 ** 400, -(10 ** 400), True, False,
                                  float("nan"), float("inf")],
                         ids=["huge", "neg-huge", "true", "false", "nan", "inf"])
def test_junk_event_time_skips_that_event_only(down):
    lc = {"players": _players("ORDER"),
          "turret_events": [{"name": "Turret_T2_C_05_A", "down_at_s": down},
                            {"name": "Turret_T2_L_03_A", "down_at_s": 599.0}]}
    fused = _by(fuse_districts(_live_sr(), lc, "sr", 1.0 if down is True else 600.0))
    assert len(fused) == 7
    assert fused["mid_lane"]["fusion_notes"] == []
    if down is not True:
        assert fused["top_lane"]["fusion_notes"] == ["structure:turret:ally"]


@pytest.mark.parametrize("clock", [10 ** 400, True, float("nan"), float("inf")],
                         ids=["huge", "true", "nan", "inf"])
def test_junk_game_clock_forces_nothing_and_keeps_rows(clock):
    lc = {"objective_events": [
        {"name": "dragon", "killer_team": "enemy", "down_at_s": 1.0}]}
    fused = fuse_districts(_live_sr(), lc, "sr", clock)
    assert len(fused) == 7
    assert all(r["fusion_notes"] == [] for r in fused)


def test_bool_window_values_are_not_seconds():
    assert df._within_window(True, 1.0) is False
    assert df._within_window(0.0, True) is False
    assert df._within_window(595.0, 600.0) is True
    assert df._within_window("595", "600") is True


# --- S144-T-972: catastrophic fallback logs -------------------------------------

def test_catastrophic_failure_logs_class_only_and_is_throttled(monkeypatch, caplog):
    secret = "SENTINEL-EXCEPTION-DETAIL-zzz"  # rc-credential-scan: allow-fixture

    def _boom(_lc):
        raise RuntimeError(secret)

    monkeypatch.setattr(df, "_alive_counts", _boom)
    monkeypatch.setattr(df, "_last_warn_at", None)
    with caplog.at_level(logging.WARNING, logger="core.district_fusion"):
        assert fuse_districts(_live_sr(), {}, "sr", 600.0) == []
        assert fuse_districts(_live_sr(), {}, "sr", 600.0) == []
    recs = [r for r in caplog.records if r.name == "core.district_fusion"]
    assert len(recs) == 1
    text = recs[0].getMessage()
    assert "RuntimeError" in text
    assert secret not in text
    assert recs[0].exc_info is None
