"""S144-D-584..588 - the rune grant leaves read a past-range int as the signed
infinity and never raise on a junk game minute.

Measured at HEAD b2fc0de7f before the fix (direct calls; every seam is
DEFAULT-OFF):
  * rune_resist_grants raised ValueError on game_minute="x", TypeError on an
    object() or [] minute and OverflowError on +-10**400 (S144-D-584).
  * rune_offense_grants read game_minute=10**400 as the assumed 15th minute
    (64 AP from Gathering Storm) while 1e308 and +inf read the 60-minute row
    (224 AP); -10**400 also read minute 15 where -inf reads nothing
    (S144-D-585).
  * gathering_storm_step(10**400) returned (0.0, 0.0) while
    gathering_storm_step(1e308) returned the 60-minute row (S144-D-586).
  * conqueror_grant / legend_alacrity_grant read stacks=-10**400 as the
    assumed full stack count where -inf and -1e308 clamp to 0 (S144-D-587).
  * the offense _clamp_level read level=10**400 as 1.0 where 1e308 and +inf
    read 18.0, so Absolute Focus and Conqueror paid their level-1 walk
    (S144-D-588).

The rule is the S144-D-573 pool rule: an int past the float range reads as
the signed infinity and takes the leaf's existing inf path; anything float()
refuses keeps its existing junk reading. Every float()-convertible value is
unchanged.
"""

from __future__ import annotations

import math
from fractions import Fraction

import pytest

from agents.daemon_slayer import _rune_offense_grants as rog
from agents.daemon_slayer import _rune_resist_grants as rrg

INF = float("inf")
BIG = 10**400
OFFENSE_IDS = tuple(rog._RUNE_OFFENSE_GRANTS)
RESIST_IDS = tuple(rrg._RUNE_RESIST_GRANTS)


class _RaisingFloat:
    def __float__(self):
        raise RuntimeError("no float")


def _resist(game_minute):
    return rrg.rune_resist_grants(
        RESIST_IDS,
        level=11,
        total_armor=100.0,
        total_mr=80.0,
        base_armor=60.0,
        base_mr=40.0,
        game_minute=game_minute,
    )


def _offense(**kw):
    args = dict(level=11, bonus_ad=0.0, ap=60.0)
    args.update(kw)
    return rog.rune_offense_grants(OFFENSE_IDS, **args)


# --- S144-D-584: rune_resist_grants game_minute ---------------------------


@pytest.mark.parametrize("junk", ["x", object(), [], _RaisingFloat()])
def test_resist_junk_minute_reads_the_default(junk):
    assert _resist(junk) == _resist(None)


def test_resist_past_range_minute_reads_signed_inf():
    assert _resist(BIG) == _resist(INF) == _resist(1e308)
    assert _resist(-BIG) == _resist(-INF) == _resist(-1e308)
    assert _resist(Fraction(BIG)) == _resist(INF)


def test_resist_conditioning_gate_still_reads_the_minute():
    # Conditioning comes online at its stated minute: a pre-gate minute pays
    # less than a post-gate one, so the gate is still read, not bypassed.
    before = _resist(5)
    after = _resist(25)
    assert before[0] < after[0] and before[1] < after[1]
    assert _resist(-BIG) == before


@pytest.mark.parametrize("minute", [0, 5, 11, 12, 13, 30, 61])
def test_resist_finite_int_minute_matches_its_float(minute):
    assert _resist(minute) == _resist(float(minute))


# --- S144-D-585: rune_offense_grants game_minute ---------------------------


def test_offense_past_range_minute_reads_signed_inf():
    assert _offense(game_minute=BIG) == _offense(game_minute=INF)
    assert _offense(game_minute=BIG) == _offense(game_minute=1e308)
    assert _offense(game_minute=-BIG) == _offense(game_minute=-INF)
    assert _offense(game_minute=BIG) != _offense(game_minute=None)


@pytest.mark.parametrize("junk", ["x", object(), [], _RaisingFloat(), math.nan])
def test_offense_junk_minute_still_reads_the_default(junk):
    assert _offense(game_minute=junk) == _offense(game_minute=None)


# --- S144-D-586: gathering_storm_step --------------------------------------


def test_gathering_storm_past_range_minute_reads_the_last_row():
    last = rog._GATHERING_STORM_STEPS[-1]
    assert rog.gathering_storm_step(BIG) == (last[1], last[2])
    assert rog.gathering_storm_step(BIG) == rog.gathering_storm_step(INF)
    assert rog.gathering_storm_step(Fraction(BIG)) == (last[1], last[2])
    assert rog.gathering_storm_step(-BIG) == (0.0, 0.0)


@pytest.mark.parametrize("junk", ["x", object(), None, _RaisingFloat(), math.nan])
def test_gathering_storm_junk_minute_still_grants_nothing(junk):
    assert rog.gathering_storm_step(junk) == (0.0, 0.0)


# --- S144-D-587: conqueror / legend stack counts ---------------------------


def test_conqueror_past_range_stacks_read_signed_inf():
    assert rog.conqueror_grant(11, -BIG) == rog.conqueror_grant(11, -INF)
    assert rog.conqueror_grant(11, -BIG) == (0.0, 0.0)
    assert rog.conqueror_grant(11, BIG) == rog.conqueror_grant(11, INF)


def test_legend_past_range_stacks_read_signed_inf():
    assert rog.legend_alacrity_grant(-BIG) == rog.legend_alacrity_grant(-INF)
    assert rog.legend_alacrity_grant(-BIG) == rog.legend_alacrity_grant(0)
    assert rog.legend_alacrity_grant(BIG) == rog.legend_alacrity_grant(INF)


def test_full_seam_past_range_stacks_read_signed_inf():
    assert _offense(conqueror_stacks=-BIG, legend_stacks=-BIG) == _offense(
        conqueror_stacks=-INF, legend_stacks=-INF
    )


@pytest.mark.parametrize("junk", ["x", object(), _RaisingFloat(), math.nan])
def test_junk_stacks_still_read_the_default(junk):
    assert rog.conqueror_grant(11, junk) == rog.conqueror_grant(11, None)
    assert rog.legend_alacrity_grant(junk) == rog.legend_alacrity_grant(None)


# --- S144-D-588: offense _clamp_level --------------------------------------


def test_clamp_level_past_range_int_reads_the_band_end():
    assert rog._clamp_level(BIG) == 18.0
    assert rog._clamp_level(-BIG) == 1.0
    assert rog._clamp_level(Fraction(BIG)) == 18.0


def test_level_walks_read_a_past_range_level_as_level_18():
    assert rog.absolute_focus_grant(BIG, 0.9) == rog.absolute_focus_grant(18, 0.9)
    assert rog.conqueror_grant(BIG, 12) == rog.conqueror_grant(18, 12)
    assert rog.conqueror_grant(-BIG, 12) == rog.conqueror_grant(1, 12)
    assert _offense(level=BIG, caster_hp_pct=0.9) == _offense(
        level=18, caster_hp_pct=0.9
    )


@pytest.mark.parametrize("junk", ["x", object(), None, _RaisingFloat(), math.nan])
def test_clamp_level_junk_still_reads_level_1(junk):
    assert rog._clamp_level(junk) == 1.0
