"""S144-D-597..599 - the DS ``_clamp_level`` helpers return a plain int, read a
finite number past the float range like the int of the same size, and never
raise on a level whose int() overflows but which does not compare to 0.

Measured at HEAD 154dd237b (direct calls):
  * S144-D-597: ``enemy_runes._clamp_level(True)`` returned the bool ``True``
    (its ``isinstance(level, int)`` branch passed the bool through), so a
    ``-> int`` helper handed back a bool. Every sibling int clamp
    (rune_procs / summoners / spike_markers / _rune_resist_grants /
    _rune_shield_grants) already returned int 1.
  * S144-D-598: ``enemy_runes._clamp_level`` read ``Fraction(10**400)``,
    ``Decimal("1e400")`` and a 401-digit numeric string as level 1, while the
    int ``10**400`` reads 18. ``float()`` either raised OverflowError (the
    Fraction, caught as "junk") or returned inf (the Decimal and the digit
    string, read under the "+inf reads 1" policy). Those values are finite:
    each now reads like ``int(value)``. A TRUE infinity (float or Decimal)
    still read 1 here; S144-D-603 (the S144-D-596 ruling) later moved +inf
    to 18, the S144-D-115 family rule.
  * S144-D-599: ``spike_markers._clamp_level`` and the ``item_count_done``
    read in ``compute_spike_markers`` compared ``value > 0`` after int()
    raised OverflowError with no guard, so a value whose int() overflows but
    which does not compare to 0 raised TypeError out of the public function.
    Every sibling (rune_procs / summoners / _rune_*_grants / combo /
    mana_sim) wraps that comparison and reads junk as level 1.
"""

from __future__ import annotations

from decimal import Decimal
from fractions import Fraction

import pytest

from agents.daemon_slayer import _rune_resist_grants as rrg
from agents.daemon_slayer import _rune_shield_grants as rsg
from agents.daemon_slayer import enemy_runes as er
from agents.daemon_slayer import rune_procs as rp
from agents.daemon_slayer import spike_markers as sm
from agents.daemon_slayer import summoners as su

INF = float("inf")
BIG = 10**400
DIGITS = "1" + "0" * 400

INT_CLAMPS = {
    "enemy_runes": er._clamp_level,
    "rune_procs": rp._clamp_level,
    "summoners": su._clamp_level,
    "spike_markers": sm._clamp_level,
    "_rune_resist_grants": rrg._clamp_level,
    "_rune_shield_grants": rsg._clamp_level,
}


class _OverflowNoCompare:
    """int() / float() / index() overflow, and ``> 0`` raises TypeError."""

    def __int__(self):
        raise OverflowError("past range")

    def __float__(self):
        raise OverflowError("past range")

    def __index__(self):
        raise OverflowError("past range")


# ---------------------------------------------------------------- S144-D-597


@pytest.mark.parametrize("name", sorted(INT_CLAMPS))
@pytest.mark.parametrize(("level", "want"), [(True, 1), (False, 1), (5, 5), (40, 18)])
def test_int_clamp_returns_plain_int(name, level, want):
    got = INT_CLAMPS[name](level)
    assert type(got) is int, (name, level, type(got))
    assert got == want


def test_enemy_runes_bool_level_reads_int_1():
    got = er._clamp_level(True)
    assert type(got) is int
    assert got == 1


def test_enemy_runes_int_subclass_reads_plain_int():
    class Lvl(int):
        pass

    got = er._clamp_level(Lvl(7))
    assert type(got) is int
    assert got == 7


# ---------------------------------------------------------------- S144-D-598


@pytest.mark.parametrize(
    "value",
    [
        Fraction(BIG),
        -Fraction(BIG),
        Fraction(BIG) + Fraction(1, 2),
        Decimal("1e400"),
        Decimal("-1e400"),
        Decimal("1.5e400"),
        DIGITS,
        "-" + DIGITS,
    ],
)
def test_enemy_runes_past_float_range_reads_like_its_int(value):
    assert er._clamp_level(value) == er._clamp_level(int(value))


def test_enemy_runes_past_float_range_band_ends():
    assert er._clamp_level(Fraction(BIG)) == 18
    assert er._clamp_level(-Fraction(BIG)) == 1
    assert er._clamp_level(Decimal("1e400")) == 18
    assert er._clamp_level(Decimal("-1e400")) == 1
    assert er._clamp_level(DIGITS) == 18


@pytest.mark.parametrize(
    "value",
    [
        -INF,
        float("nan"),
        Decimal("-Infinity"),
        Decimal("NaN"),
        Decimal("sNaN"),
        "-1e400",
        "-inf",
        "nan",
        None,
        "x",
        _OverflowNoCompare(),
    ],
)
def test_enemy_runes_neg_infinity_and_junk_still_read_1(value):
    got = er._clamp_level(value)
    assert type(got) is int
    assert got == 1


@pytest.mark.parametrize("value", [INF, Decimal("Infinity"), "1e400", "inf"])
def test_enemy_runes_pos_infinity_reads_18(value):
    # S144-D-603 (the S144-D-596 ruling): +inf reads 18, the S144-D-115
    # family rule, as 10**400 and 1e308 already did.
    got = er._clamp_level(value)
    assert type(got) is int
    assert got == 18


@pytest.mark.parametrize(
    ("value", "want"),
    [(9.7, 9), ("5.5", 5), ("12", 12), (Fraction(23, 2), 11), (Decimal("3.9"), 3), (0, 1), (-3, 1)],
)
def test_enemy_runes_in_range_reads_unchanged(value, want):
    assert er._clamp_level(value) == want


def test_enemy_runes_public_value_at_past_range_fraction_is_level_18():
    conqueror = 8010
    at_18 = er.compute_enemy_rune_value(conqueror, level=18)
    at_1 = er.compute_enemy_rune_value(conqueror, level=1)
    assert at_18 != at_1
    assert er.compute_enemy_rune_value(conqueror, level=Fraction(BIG)) == at_18
    assert er.compute_enemy_rune_value(conqueror, level=Decimal("1e400")) == at_18


# ---------------------------------------------------------------- S144-D-599


def test_spike_markers_clamp_overflow_without_compare_reads_1():
    assert sm._clamp_level(_OverflowNoCompare()) == 1


def test_spike_markers_clamp_signed_inf_unchanged():
    assert sm._clamp_level(INF) == 18
    assert sm._clamp_level(-INF) == 1
    assert sm._clamp_level(Decimal("Infinity")) == 18
    assert sm._clamp_level(Decimal("-Infinity")) == 1


def test_compute_spike_markers_overflow_level_never_raises():
    res = sm.compute_spike_markers("Jinx", _OverflowNoCompare(), annotate_dps=False)
    assert res.level == 1


def test_compute_spike_markers_overflow_item_count_reads_0():
    res = sm.compute_spike_markers(
        "Jinx", 9, item_count_done=_OverflowNoCompare(), annotate_dps=False,
    )
    assert res.item_count_done == 0


def test_compute_spike_markers_inf_item_count_unchanged():
    n = len(sm._ITEM_SPIKES)
    up = sm.compute_spike_markers("Jinx", 9, item_count_done=INF, annotate_dps=False)
    down = sm.compute_spike_markers("Jinx", 9, item_count_done=-INF, annotate_dps=False)
    assert up.item_count_done == n
    assert down.item_count_done == 0


# ---------------------------------------------------- S144-D-600 / S144-D-601
# Sibling sweep of S144-D-599: an AST scan of every ``except OverflowError``
# body in agents/daemon_slayer/*.py found three more unguarded ``value > 0``
# reads. fight_report and self_shred are documented "NEVER raises"; geometry's
# aoe_multiplier documents a non-numeric count as the single-target 1.0.


@pytest.fixture(scope="module")
def snap():
    from agents.daemon_slayer.data_loader import DataSnapshot

    return DataSnapshot.load()


def test_fight_report_overflow_level_reads_1(snap):
    from agents.daemon_slayer import fight_report as fr

    got = fr.compute_fight_report("Ahri", level=_OverflowNoCompare(), snapshot=snap)
    ref = fr.compute_fight_report("Ahri", level=1, snapshot=snap)
    assert got.level == 1
    assert repr(got.to_dict()) == repr(ref.to_dict())


def test_self_shred_overflow_level_reads_1():
    from agents.daemon_slayer import self_shred as ss

    def call(lv):
        return ss.compute_self_shred_uplift("Corki", lv, 100.0, 60.0, 500.0, 300.0)

    got = call(_OverflowNoCompare())
    assert got.level == 1
    assert repr(got.to_dict()) == repr(call(1).to_dict())


def test_geometry_overflow_count_is_single_target():
    from agents.daemon_slayer.geometry import _AOE_TARGET_CAP, aoe_multiplier

    line = {"line_width": 70.0}  # the shape test_geometry_hardening_s144t684 uses
    assert aoe_multiplier(line, 3) == 3.0
    assert aoe_multiplier(line, _OverflowNoCompare()) == 1.0
    assert aoe_multiplier(line, INF) == float(_AOE_TARGET_CAP)
    assert aoe_multiplier(line, -INF) == 1.0
