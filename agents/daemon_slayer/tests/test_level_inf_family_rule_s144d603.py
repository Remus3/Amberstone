"""S144-D-603..606 - three DS level leaves follow the S144-D-115 family rule:
+inf reads level 18, -inf / NaN / junk read level 1, and a finite level clamps
into [1, 18].

Ruling (adjudicator, s144 ds cycle 1068, closing decision rows S144-D-596 and
S144-D-578): the family rule wins. Reading +inf as level 1 or as a zero grant
was never chosen as a level policy (S144-D-123 / S144-D-109 / S144-D-110 were
never-raise fixes), and it is non-monotone next to 10**400 and 1e308, which
already read 18.

Measured at HEAD a5cde6ee4 (direct calls):
  * S144-D-603: ``enemy_runes._clamp_level`` read +inf, Decimal("Infinity"),
    "inf" and "1e400" as 1 while 1e308 and 10**400 read 18.
  * S144-D-604: ``_item_ally_grant.ally_grant_hp`` applied no upper clamp:
    Redemption (3107) at level 10**6 credited 35280414.72 HP, and Echoes of
    Helia (6620) at 1e308 credited a finite 1.76e308.
  * S144-D-605: ``ally_grant_hp`` read +inf as 0.0 while 10**6 read millions.
  * S144-D-606: ``_rune_flat_mitigation.rune_flat_mitigation_hp`` (Bone
    Plating 8473) read +inf as (0, 0, 0) while 10**400 read the level-18
    (45, 45, 45).
No engine or HTTP answer changes: every engine caller validates or finite-maps
the level first (``stats.clamp_level`` in ehp.py, ``_finite_or`` in
dsp_live_consumers.py).
"""

from __future__ import annotations

from decimal import Decimal
from fractions import Fraction

import pytest

from agents.daemon_slayer import _item_ally_grant as iag
from agents.daemon_slayer import _rune_flat_mitigation as rfm
from agents.daemon_slayer import enemy_runes as er

INF = float("inf")
NAN = float("nan")
CONQ = 8010
ALLY_IDS = ("3107", "3222", "6620", "3190")


class _OverflowNoCompare:
    """int() / float() overflow, and ``> 0`` raises TypeError."""

    def __int__(self):
        raise OverflowError("past range")

    def __float__(self):
        raise OverflowError("past range")

    def __gt__(self, other):
        raise TypeError("no order")

    __lt__ = __ge__ = __le__ = __gt__


HIGH = [INF, Decimal("Infinity"), 1e308, 10**400, 10**6, 19]
LOW = [-INF, Decimal("-Infinity"), -(10**400), -5, 0]
# enemy_runes reads a numeric string through float(); the int()-based family
# leaves read every non-int string as junk (level 1).
STR_HIGH = ["inf", "1e400"]
STR_LOW = ["-inf", "-1e400"]
JUNK = [NAN, Decimal("NaN"), Decimal("sNaN"), "nan", None, "x", object(),
        _OverflowNoCompare()]


def _ids(values):
    return [type(v).__name__ + ":" + repr(v)[:12] for v in values]


# ---------------------------------------------------------------- S144-D-603


@pytest.mark.parametrize("value", HIGH + STR_HIGH, ids=_ids(HIGH + STR_HIGH))
def test_enemy_runes_high_level_reads_18(value):
    got = er._clamp_level(value)
    assert type(got) is int
    assert got == 18
    assert er.compute_enemy_rune_value(CONQ, value) == pytest.approx(48.0)
    assert er.enemy_damage_ramp([CONQ], value) == pytest.approx(48.0)


@pytest.mark.parametrize("value", LOW + STR_LOW + JUNK, ids=_ids(LOW + STR_LOW + JUNK))
def test_enemy_runes_low_or_junk_level_reads_1(value):
    got = er._clamp_level(value)
    assert type(got) is int
    assert got == 1
    assert er.compute_enemy_rune_value(CONQ, value) == pytest.approx(21.6)


def test_enemy_runes_matches_the_family_clamp():
    from agents.daemon_slayer import rune_procs as rp

    for value in HIGH + LOW + [NAN, None, "x", 9.7, 12, Fraction(23, 2), _OverflowNoCompare()]:
        assert er._clamp_level(value) == rp._clamp_level(value), value


# ---------------------------------------------------------- S144-D-604, -605


@pytest.mark.parametrize("iid", ALLY_IDS)
@pytest.mark.parametrize("value", HIGH, ids=_ids(HIGH))
def test_ally_grant_high_level_is_the_level_18_grant(value, iid):
    want = iag.ally_grant_hp(iid, 18, ap=150.0)
    assert want > 0.0
    assert iag.ally_grant_hp(iid, value, ap=150.0) == want


@pytest.mark.parametrize("iid", ALLY_IDS)
@pytest.mark.parametrize("value", LOW + JUNK, ids=_ids(LOW + JUNK))
def test_ally_grant_low_or_junk_level_is_the_level_1_grant(value, iid):
    want = iag.ally_grant_hp(iid, 1, ap=150.0)
    assert want > 0.0
    assert iag.ally_grant_hp(iid, value, ap=150.0) == want


def test_ally_grant_in_band_is_unchanged_and_monotone():
    for iid in ALLY_IDS:
        prev = None
        for level in range(1, 19):
            got = iag.ally_grant_hp(iid, level)
            assert got == iag.ally_grant_hp(iid, float(level))
            if prev is not None:
                assert got >= prev
            prev = got
    # Redemption's per-level heal: 450 + 11.76 * 17 at level 18, one target
    # pinned by the formula snapshot.
    assert iag.ally_grant_hp("3107", 18) == pytest.approx(1049.76)


def test_ally_grant_total_follows_the_leaf():
    ids = list(ALLY_IDS)
    assert iag.total_item_ally_grant_hp(ids, INF) == iag.total_item_ally_grant_hp(ids, 18)
    assert iag.total_item_ally_grant_hp(ids, 10**6) == iag.total_item_ally_grant_hp(ids, 18)
    assert iag.total_item_ally_grant_hp(ids, NAN) == iag.total_item_ally_grant_hp(ids, 1)


# ---------------------------------------------------------------- S144-D-606


def _bone(level):
    return rfm.rune_flat_mitigation_hp(
        ["8473"], level=level, apply_rune_flat_mitigation=True)


@pytest.mark.parametrize("value", HIGH, ids=_ids(HIGH))
def test_bone_plating_high_level_is_the_level_18_value(value):
    assert _bone(18) == (45.0, 45.0, 45.0)
    assert _bone(value) == _bone(18)


@pytest.mark.parametrize("value", LOW + JUNK, ids=_ids(LOW + JUNK))
def test_bone_plating_low_or_junk_level_is_the_level_1_value(value):
    assert _bone(1) == (22.5, 22.5, 22.5)
    assert _bone(value) == _bone(1)


def test_bone_plating_in_band_unchanged_and_gate_still_inert():
    for level in range(1, 19):
        assert _bone(level) == _bone(float(level) + 0.5)
    assert rfm.rune_flat_mitigation_hp(["8473"], level=INF) == (0.0, 0.0, 0.0)
