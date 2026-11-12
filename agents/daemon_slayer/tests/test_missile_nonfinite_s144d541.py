"""S144-D-541..545: missile.py never reads a non-finite number as data, and
/v2/fight-report's missile section stays strict JSON.

Measured before the fix (stub snapshots below):

* S144-D-541: a +inf missile speed (a float, or the strings "inf",
  "Infinity" and "+inf" a stub can hand back) passed ``speed >= 400`` and
  ``speed >= 5000``, so is_projectile said True and spell_travel_time said
  0.0 (instant). compute_fight_report then copied the raw speed into
  missile_slots, and the DS encoder uses allow_nan=True, so the reply
  carried a bare ``Infinity`` token. The real instant sentinel is the
  finite 1e9; a non-finite speed is not a speed at all, so it now reads
  like an absent one (False / None, the slot is dropped).
* S144-D-542: _distance_from_geometry returned +inf for an inf
  cone_distance or cast_radius (inf passes the sentinel and floor tests),
  so spell_travel_time computed inf travel, its last guard returned None
  and a REAL projectile vanished from missile_slots. A float-overflowing
  int datum raised OverflowError (not caught there), and a non-dict
  geometry raised AttributeError; both dropped the slot the same way. A
  non-finite or unreadable datum is now skipped like an unparsable one,
  so the next source (cast_radius, then _DEFAULT_DISTANCE) is used.
* S144-D-543: an explicit ``distance`` that math.isfinite cannot take (a
  numeric string, an int too large for a float) raised into the except
  and the whole call returned None; a bool distance was read as 1 unit.
  The explicit distance is now read like every other number in the
  module (float() coercion, bool refused, non-finite refused); a refused
  one falls back to geometry, as a non-positive one already did.
* S144-D-544: spell_missile_width returned NaN for a NaN line_width (NaN
  <= 0 is False) and inf for an inf one, read a bool True as a 1-unit
  width, and let an OverflowError or any non-(TypeError, ValueError,
  AttributeError) error from the snapshot escape. Its docstring promises a
  positive float or None; it now returns only a finite positive float.
* S144-D-545: the served boundary. compute_fight_report over snapshots
  carrying the shapes above serialises missile_slots with allow_nan=False
  and keeps a real projectile whose geometry is bad.

Valid input is unchanged: every live CDragon slot reads the same before and
after (measured over all slots in the cycle report, not pinned here).
"""
from __future__ import annotations

import json
import math

import pytest
from agents.daemon_slayer.data_loader import DataSnapshot
from agents.daemon_slayer.fight_report import compute_fight_report
from agents.daemon_slayer.missile import (
    _DEFAULT_DISTANCE,
    _distance_from_geometry,
    is_projectile,
    spell_missile_width,
    spell_travel_time,
)

_POS_INF = (math.inf, "inf", "Infinity", "+inf")
_NAN = (math.nan, "nan", "NaN")
_NEG_INF = (-math.inf, "-inf")
_HUGE_INT = 10 ** 400


class _Snap:
    """Minimal snapshot: one speed and one geometry for every champ / slot."""

    def __init__(self, speed=None, geometry=None):
        self._speed = speed
        self._geometry = geometry

    def spell_missile_speed(self, champ_id, slot):
        return self._speed

    def spell_geometry(self, champ_id, slot):
        return self._geometry


class _RaisingGeometry(_Snap):
    def __init__(self, exc):
        super().__init__(speed=1200.0)
        self._exc = exc

    def spell_geometry(self, champ_id, slot):
        raise self._exc


def _ids(value):
    # A 400-digit int makes an unreadable test id.
    return "huge_int" if value is _HUGE_INT else None


def _strict(value) -> str:
    return json.dumps(value, allow_nan=False)


# ------------------------------------------------------------- S144-D-541
class TestNonFiniteSpeed:
    @pytest.mark.parametrize("speed", _POS_INF)
    def test_positive_inf_speed_is_not_a_projectile(self, speed):
        snap = _Snap(speed=speed)
        assert is_projectile(snap, "X", "Q") is False
        assert spell_travel_time(snap, "X", "Q") is None
        assert spell_travel_time(snap, "X", "Q", distance=800.0) is None

    @pytest.mark.parametrize("speed", _NAN + _NEG_INF)
    def test_nan_and_negative_inf_stay_non_projectiles(self, speed):
        snap = _Snap(speed=speed)
        assert is_projectile(snap, "X", "Q") is False
        assert spell_travel_time(snap, "X", "Q") is None

    def test_finite_instant_sentinel_is_unchanged(self):
        # Swain Q's 1e9 sentinel is the real "instant" marker.
        snap = _Snap(speed=1e9)
        assert is_projectile(snap, "X", "Q") is True
        assert spell_travel_time(snap, "X", "Q") == 0.0

    def test_huge_int_speed_is_not_a_projectile(self):
        snap = _Snap(speed=_HUGE_INT)
        assert is_projectile(snap, "X", "Q") is False
        assert spell_travel_time(snap, "X", "Q") is None

    @pytest.mark.parametrize("speed", [1200.0, 1200, "1200"])
    def test_real_speed_unchanged(self, speed):
        snap = _Snap(speed=speed)
        assert is_projectile(snap, "X", "Q") is True
        assert spell_travel_time(snap, "X", "Q") == round(
            _DEFAULT_DISTANCE / 1200.0, 4)


# ------------------------------------------------------------- S144-D-542
class TestNonFiniteGeometry:
    @pytest.mark.parametrize("bad", _POS_INF + _NAN + _NEG_INF + (_HUGE_INT,),
                             ids=_ids)
    def test_bad_cone_distance_falls_to_cast_radius(self, bad):
        geo = {"cone_distance": bad, "cast_radius": 600.0,
               "cast_radius_conflated": False}
        assert _distance_from_geometry(geo) == 600.0

    @pytest.mark.parametrize("bad", _POS_INF + _NAN + _NEG_INF + (_HUGE_INT,),
                             ids=_ids)
    def test_bad_cast_radius_falls_to_none(self, bad):
        geo = {"cone_distance": None, "cast_radius": bad,
               "cast_radius_conflated": False}
        assert _distance_from_geometry(geo) is None

    @pytest.mark.parametrize("bad", [["cone_distance"], "geometry", 7, (1, 2)])
    def test_non_mapping_geometry_is_no_geometry(self, bad):
        assert _distance_from_geometry(bad) is None

    def test_returned_distance_is_always_finite(self):
        for cone in _POS_INF + _NAN + _NEG_INF + (_HUGE_INT, 1e308, 900.0):
            for rad in _POS_INF + _NAN + (_HUGE_INT, 1e308, 400.0, None):
                geo = {"cone_distance": cone, "cast_radius": rad,
                       "cast_radius_conflated": False}
                got = _distance_from_geometry(geo)
                assert got is None or math.isfinite(got), (cone, rad, got)

    @pytest.mark.parametrize("bad", _POS_INF + (_HUGE_INT,), ids=_ids)
    def test_real_projectile_keeps_a_finite_travel_time(self, bad):
        snap = _Snap(speed=1200.0, geometry={
            "cone_distance": bad, "cast_radius": bad,
            "cast_radius_conflated": False})
        assert spell_travel_time(snap, "X", "Q") == round(
            _DEFAULT_DISTANCE / 1200.0, 4)

    def test_real_projectile_with_list_geometry_uses_default(self):
        snap = _Snap(speed=1200.0, geometry=["not", "a", "dict"])
        assert spell_travel_time(snap, "X", "Q") == round(
            _DEFAULT_DISTANCE / 1200.0, 4)

    def test_valid_geometry_unchanged(self):
        geo = {"cone_distance": 100.0, "cast_radius": 295.0,
               "cast_radius_conflated": False}
        assert _distance_from_geometry(geo) == 295.0
        geo = {"cone_distance": "1100", "cast_radius": None}
        assert _distance_from_geometry(geo) == 1100.0


# ------------------------------------------------------------- S144-D-543
class TestExplicitDistance:
    def test_numeric_string_distance_is_read(self):
        snap = _Snap(speed=1200.0)
        assert spell_travel_time(snap, "X", "Q", distance="2400") == 2.0

    @pytest.mark.parametrize("bad", [_HUGE_INT, True, False, "far", [1],
                                     "inf", "nan", math.inf, math.nan],
                             ids=_ids)
    def test_unreadable_distance_falls_back_to_geometry(self, bad):
        snap = _Snap(speed=1200.0, geometry={
            "cone_distance": 600.0, "cast_radius": None})
        assert spell_travel_time(snap, "X", "Q", distance=bad) == 0.5

    @pytest.mark.parametrize("distance", [1200.0, 1200, 2400.5])
    def test_valid_distance_unchanged(self, distance):
        snap = _Snap(speed=1200.0)
        assert spell_travel_time(snap, "X", "Q", distance=distance) == round(
            float(distance) / 1200.0, 4)

    @pytest.mark.parametrize("distance", [0, 0.0, -5.0, None])
    def test_non_positive_or_omitted_distance_unchanged(self, distance):
        snap = _Snap(speed=1200.0)
        assert spell_travel_time(snap, "X", "Q", distance=distance) == round(
            _DEFAULT_DISTANCE / 1200.0, 4)


# ------------------------------------------------------------- S144-D-544
class TestMissileWidth:
    @pytest.mark.parametrize("bad", _POS_INF + _NAN + _NEG_INF
                             + (_HUGE_INT, True, False), ids=_ids)
    def test_unreadable_width_is_none(self, bad):
        assert spell_missile_width(
            _Snap(geometry={"line_width": bad}), "X", "Q") is None

    @pytest.mark.parametrize("exc", [KeyError("x"), RuntimeError("x"),
                                     OverflowError("x"), OSError("x")])
    def test_snapshot_error_is_none(self, exc):
        assert spell_missile_width(_RaisingGeometry(exc), "X", "Q") is None

    @pytest.mark.parametrize("width", [70.0, 70, "70", 1e-3])
    def test_valid_width_unchanged(self, width):
        assert spell_missile_width(
            _Snap(geometry={"line_width": width}), "X", "Q") == float(width)

    def test_width_is_always_finite_and_positive(self):
        for w in _POS_INF + _NAN + _NEG_INF + (_HUGE_INT, 1e308, 0, -1, 40):
            got = spell_missile_width(
                _Snap(geometry={"line_width": w}), "X", "Q")
            assert got is None or (math.isfinite(got) and got > 0), (w, got)
            _strict(got)


# ------------------------------------------------------------- S144-D-545
@pytest.fixture(scope="module")
def snap():
    return DataSnapshot.load()


def _report(snap, monkeypatch, speed, geometry):
    monkeypatch.setattr(DataSnapshot, "spell_missile_speed",
                        lambda self, champ_id, slot: speed)
    monkeypatch.setattr(DataSnapshot, "spell_geometry",
                        lambda self, champ_id, slot: geometry)
    return compute_fight_report("Lux", 11, snapshot=snap)


@pytest.mark.parametrize("speed", [math.inf, _HUGE_INT, math.nan, -math.inf],
                         ids=_ids)
def test_fight_report_drops_a_non_finite_speed(snap, monkeypatch, speed):
    report = _report(snap, monkeypatch, speed, None)
    _strict(report.to_dict()["missile_slots"])
    assert report.missile_slots == ()
    assert not any("missile" in n for n in report.notes), report.notes


@pytest.mark.parametrize("geometry", [
    {"cone_distance": math.inf, "cast_radius": math.inf,
     "cast_radius_conflated": False},
    {"cone_distance": _HUGE_INT, "cast_radius": None},
    ["not", "a", "dict"],
])
def test_fight_report_keeps_a_real_projectile_with_bad_geometry(
        snap, monkeypatch, geometry):
    report = _report(snap, monkeypatch, 1200.0, geometry)
    _strict(report.to_dict()["missile_slots"])
    assert [row["slot"] for row in report.missile_slots] == [
        "Q", "W", "E", "R"]
    for row in report.missile_slots:
        assert row["missile_speed"] == 1200.0
        assert row["travel_time_s"] == round(_DEFAULT_DISTANCE / 1200.0, 4)


def test_fight_report_live_lux_missile_section_unchanged(snap):
    report = compute_fight_report("Lux", 11, snapshot=snap)
    _strict(report.to_dict()["missile_slots"])
    for row in report.missile_slots:
        assert row["missile_speed"] == snap.spell_missile_speed(
            "Lux", row["slot"])
        assert row["travel_time_s"] == spell_travel_time(
            snap, "Lux", row["slot"])
