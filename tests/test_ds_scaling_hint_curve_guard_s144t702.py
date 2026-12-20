"""core/ds_scaling_hint.py second true-audit pass (S144-T-2818..2819).

S144-T-2818: a compute_scaling failure on ONE id escaped build_scaling_hint
despite its "never raises" contract, and core/ds_coach_shadow.py then dropped
the whole shadow record (the antitank hint with it). A failing curve now reads
as an unknown curve.

S144-T-2819: a non-finite curve (NaN / inf power or slope) was averaged and
rounded into the record, so one bad enemy poisoned the enemy averages and the
record failed the caller's json.dumps(allow_nan=False). A non-finite curve now
reads as unknown, and the record is always strict JSON.
"""

from __future__ import annotations

import json
import math

import pytest

import core.ds_scaling_hint as mod
from agents.daemon_slayer.scaling import ScalingResult, compute_scaling
from core.ds_coach_shadow import log_coach_hints


def _fake(early: float, mid: float, late: float, slope: float | None = None):
    real = compute_scaling("Kayle", "SR")
    return ScalingResult(
        champion="X",
        mode="SR",
        early_power=early,
        mid_power=mid,
        late_power=late,
        scaling_score=late,
        scaling_slope=(late - early) if slope is None else slope,
        sources=real.sources,
    )


def _patch(monkeypatch, table: dict):
    """compute_scaling stand-in: table value is a result, or an exception."""

    def stub(champion, mode="SR"):
        val = table.get(champion)
        if val is None:
            return compute_scaling(champion, mode)
        if isinstance(val, BaseException):
            raise val
        return val

    monkeypatch.setattr(mod, "compute_scaling", stub)


def _strict(rec: dict) -> None:
    json.dumps(rec, allow_nan=False)
    for key in ("my_early", "my_mid", "my_late", "my_slope", "scaling_score",
                "enemy_avg_late", "enemy_avg_slope"):
        assert math.isfinite(rec[key]), key


# -- S144-T-2818: a raising curve is an unknown curve -------------------------


def test_raising_enemy_curve_is_counted_unknown(monkeypatch):
    _patch(monkeypatch, {"Boom": RuntimeError("registry broke")})
    rec = mod.build_scaling_hint("Kayle", ["Draven", "Boom"], "SR")
    assert rec["enemy_count"] == 1
    assert rec["enemy_unknown"] == 1
    baseline = mod.build_scaling_hint("Kayle", ["Draven"], "SR")
    assert rec["enemy_avg_late"] == baseline["enemy_avg_late"]
    assert rec["verdict"] == baseline["verdict"]


def test_raising_my_curve_reads_even_and_zero(monkeypatch):
    _patch(monkeypatch, {"Kayle": ValueError("bad")})
    rec = mod.build_scaling_hint("Kayle", ["Draven"], "SR")
    assert rec["verdict"] == "even"
    assert rec["my_late"] == 0.0
    assert rec["my_slope"] == 0.0
    assert rec["my_champion"] == "Kayle"
    _strict(rec)


def test_non_result_return_is_unknown(monkeypatch):
    _patch(monkeypatch, {"Odd": object()})
    rec = mod.build_scaling_hint("Kayle", ["Odd", "Draven"], "SR")
    assert rec["enemy_unknown"] == 1
    assert rec["enemy_count"] == 1


def test_shadow_record_survives_a_raising_curve(monkeypatch, tmp_path):
    _patch(monkeypatch, {"Boom": RuntimeError("registry broke")})
    out = tmp_path / "shadow.jsonl"
    rec = log_coach_hints(
        "SR", "Kayle", ["Draven", "Boom"], game_time_s=600.0,
        scaling_builder=mod.build_scaling_hint, path=out,
        now_iso="2026-01-01T00:00:00+00:00",
    )
    assert rec is not None
    assert rec["scaling"]["enemy_unknown"] == 1
    assert out.read_text(encoding="utf-8").count("\n") == 1


# -- S144-T-2819: a non-finite curve is an unknown curve ----------------------


@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf])
def test_non_finite_enemy_curve_excluded(monkeypatch, bad):
    _patch(monkeypatch, {"Nan": _fake(0.1, 0.2, bad)})
    rec = mod.build_scaling_hint("Kayle", ["Draven", "Nan"], "SR")
    baseline = mod.build_scaling_hint("Kayle", ["Draven"], "SR")
    assert rec["enemy_count"] == 1
    assert rec["enemy_unknown"] == 1
    assert rec["enemy_avg_late"] == baseline["enemy_avg_late"]
    assert rec["verdict"] == baseline["verdict"]
    _strict(rec)


def test_non_finite_slope_only_is_excluded(monkeypatch):
    _patch(monkeypatch, {"Nan": _fake(0.1, 0.2, 0.3, slope=math.nan)})
    rec = mod.build_scaling_hint("Kayle", ["Nan"], "SR")
    assert rec["enemy_count"] == 0
    assert rec["enemy_unknown"] == 1
    assert rec["verdict"] == "even"
    _strict(rec)


@pytest.mark.parametrize("field", ["early", "mid", "late"])
def test_non_finite_my_curve_reads_even_and_zero(monkeypatch, field):
    vals = {"early": 0.1, "mid": 0.2, "late": 0.3}
    vals[field] = math.nan
    _patch(monkeypatch, {"Kayle": _fake(vals["early"], vals["mid"], vals["late"], slope=0.2)})
    rec = mod.build_scaling_hint("Kayle", ["Draven"], "SR")
    assert rec["verdict"] == "even"
    assert rec["my_late"] == 0.0
    assert rec["my_early"] == 0.0
    _strict(rec)


def test_finite_huge_enemies_average_without_overflow(monkeypatch):
    # Two finite curves whose plain sum overflows to inf: the mean stays
    # finite (1.5e308), so the record is strict JSON and the verdict is real.
    big = _fake(0.0, 0.0, 1.5e308, slope=1.5e308)
    _patch(monkeypatch, {"Big1": big, "Big2": big})
    rec = mod.build_scaling_hint("Kayle", ["Big1", "Big2"], "SR")
    assert rec["enemy_count"] == 2
    assert rec["enemy_avg_late"] == 1.5e308
    assert rec["verdict"] == "falloff"
    _strict(rec)


def test_shadow_record_survives_a_nan_curve(monkeypatch, tmp_path):
    _patch(monkeypatch, {"Nan": _fake(0.1, 0.2, math.nan)})
    out = tmp_path / "shadow.jsonl"
    rec = log_coach_hints(
        "SR", "Kayle", ["Draven", "Nan"], game_time_s=600.0,
        scaling_builder=mod.build_scaling_hint, path=out,
        now_iso="2026-01-01T00:00:00+00:00",
    )
    assert rec is not None
    assert rec["scaling"]["enemy_unknown"] == 1


def test_real_registry_path_unchanged():
    rec = mod.build_scaling_hint("Kayle", ["Draven", "Renekton", "LeeSin"], "SR")
    assert rec["verdict"] == "outscale"
    assert rec["enemy_count"] == 3
    assert rec["enemy_unknown"] == 0
    _strict(rec)
