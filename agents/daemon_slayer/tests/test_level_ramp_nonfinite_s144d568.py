"""S144-D-568..572 - the DS level-ramp leaves read a non-finite or junk level
the way S144-D-112 / S144-D-115 / S144-D-119 set for their siblings: +inf is
level 18, -inf / NaN / anything ``int()`` refuses is level 1. They never raise
and never return NaN; finite, int-convertible levels are byte-identical.

Measured at HEAD before the fix (direct calls; every seam is DEFAULT-OFF or
fed an already-validated level by the engine):
  * _rune_shield_grants: guardian_shield_base / guardian_cooldown /
    guardian_self_shield raised ValueError at level=nan / "x", OverflowError at
    +-inf and TypeError at None (``int(level)`` in ``_lerp_by_level``), and
    rune_shield_grants caught that and zeroed Guardian - 0.0 at level=+inf
    instead of its level-18 value (S144-D-568). This supersedes the S144-D-96
    "an unusable level returns 0.0" reading, which deferred the clamp itself.
  * _rune_resist_grants: aftershock_resist_cap and so rune_resist_grants with
    Aftershock raised on the same levels (S144-D-569).
  * _lifeline_target_shield.target_lifeline_shield raised on the same levels
    (S144-D-570).
  * _passive_as_overrides.passive_as_bonus returned NaN at level=nan, raised
    TypeError at level=None / "x", returned NaN at stack_fraction=nan, and an
    ap of nan / +-inf gave NaN or +-inf (0.0 * inf is NaN even for the
    AP-independent passives) while an int ap past the float range raised
    OverflowError (S144-D-571).
  * _passive_as_lock_overrides.AsLockEntry.level_ad_fraction raised ValueError
    at level=nan and TypeError at None / "x" (S144-D-572).
"""

from __future__ import annotations

import functools
import math

import pytest

from agents.daemon_slayer import _lifeline_target_shield as lt
from agents.daemon_slayer import _passive_as_lock_overrides as pl
from agents.daemon_slayer import _passive_as_overrides as pa
from agents.daemon_slayer import _rune_resist_grants as rg
from agents.daemon_slayer import _rune_shield_grants as sg

NAN = float("nan")
INF = float("inf")
JUNK = [NAN, None, "x", object()]
JUNK_IDS = ["nan", "none", "str", "object"]
HUGE = 10 ** 400

_SHIELD_KW = dict(total_hp=2400.0, base_hp=1800.0)
_RESIST_KW = dict(total_armor=300.0, total_mr=200.0, base_armor=80.0, base_mr=50.0)


def _shield_seam(level):
    return sg.rune_shield_grants(
        ["8465"], level=level, apply_rune_shield_grants=True, **_SHIELD_KW,
    )


def _resist_seam(level):
    return rg.rune_resist_grants(["8439"], level=level, **_RESIST_KW)


# Every level-taking leaf in this batch, as (label, callable).
_LEAVES = [
    ("guardian_shield_base", sg.guardian_shield_base),
    ("guardian_cooldown", sg.guardian_cooldown),
    ("guardian_self_shield", lambda v: sg.guardian_self_shield(level=v, **_SHIELD_KW)),
    ("rune_shield_grants", _shield_seam),
    ("aftershock_resist_cap", rg.aftershock_resist_cap),
    ("rune_resist_grants", _resist_seam),
    ("target_lifeline_shield", lt.target_lifeline_shield),
    ("level_ad_fraction", pl._AS_LOCK_OVERRIDES["Jhin"].level_ad_fraction),
] + [
    (f"passive_as_bonus[{c}]", functools.partial(pa.passive_as_bonus, c))
    for c in sorted(pa._PASSIVE_AS_OVERRIDES)
]
_LEAF_IDS = [label for label, _ in _LEAVES]


def _finite(value) -> bool:
    if isinstance(value, tuple):
        return all(math.isfinite(v) for v in value)
    return math.isfinite(value)


# --- S144-D-568..572: the level rule, at every leaf ---------------------------


@pytest.mark.parametrize(("label", "fn"), _LEAVES, ids=_LEAF_IDS)
def test_infinite_level_reads_the_band_ends(label, fn):
    assert fn(INF) == fn(18)
    assert fn(-INF) == fn(1)


@pytest.mark.parametrize(("label", "fn"), _LEAVES, ids=_LEAF_IDS)
@pytest.mark.parametrize("bad", JUNK, ids=JUNK_IDS)
def test_nan_or_junk_level_reads_level_one(label, fn, bad):
    out = fn(bad)
    assert out == fn(1)
    assert _finite(out)


@pytest.mark.parametrize(("label", "fn"), _LEAVES, ids=_LEAF_IDS)
def test_out_of_range_ints_still_clamp(label, fn):
    # These worked before the fix; pinned so the new path keeps them.
    assert fn(HUGE) == fn(18)
    assert fn(-HUGE) == fn(1)
    assert fn(25) == fn(18)
    assert fn(0) == fn(1)


def test_guardian_seam_is_not_zeroed_by_an_infinite_level():
    # The S144-D-96 seam returned 0.0 here; Guardian's level-18 value stands.
    assert _shield_seam(INF) == pytest.approx(37.2)
    assert _shield_seam(NAN) == pytest.approx(15.2)


def test_lifeline_infinite_level_is_the_level_18_shield():
    assert lt.target_lifeline_shield(INF) == pytest.approx(700.0)
    assert lt.target_lifeline_shield(NAN) == pytest.approx(400.0)


def test_aftershock_cap_band_ends():
    assert rg.aftershock_resist_cap(INF) == pytest.approx(150.0)
    assert rg.aftershock_resist_cap(NAN) == pytest.approx(80.0)


# --- finite levels are byte-identical (pre-fix reference values) --------------


@pytest.mark.parametrize("level", list(range(1, 19)))
def test_finite_levels_keep_the_ramp(level):
    assert sg.guardian_shield_base(level) == 40.0 + 110.0 * (level - 1) / 17.0
    assert sg.guardian_cooldown(level) == 75.0 + (40.0 - 75.0) * (level - 1) / 17.0
    assert rg.aftershock_resist_cap(level) == 80.0 + 70.0 * (level - 1) / 17.0
    assert pl._AS_LOCK_OVERRIDES["Jhin"].level_ad_fraction(level) == (
        pl._AS_LOCK_OVERRIDES["Jhin"].level_ad_pct[level - 1] / 100.0
    )


def test_fractional_level_keeps_its_reading():
    # int() truncation for the int ramps, a float lerp for passive AS.
    assert sg.guardian_shield_base(10.9) == sg.guardian_shield_base(10)
    assert rg.aftershock_resist_cap(10.9) == rg.aftershock_resist_cap(10)
    assert pl._AS_LOCK_OVERRIDES["Jhin"].level_ad_fraction(0.5) == 0.04
    jax = pa._PASSIVE_AS_OVERRIDES["Jax"]
    assert pa.passive_as_bonus("Jax", 9.5) == pytest.approx(
        (jax.per_stack_low + (jax.per_stack_high - jax.per_stack_low) * 8.5 / 17.0)
        * jax.max_stacks
    )


# --- S144-D-571: passive_as_bonus stack_fraction and ap -----------------------


@pytest.mark.parametrize("champ", sorted(pa._PASSIVE_AS_OVERRIDES))
@pytest.mark.parametrize("bad", JUNK, ids=JUNK_IDS)
def test_nan_or_junk_stack_fraction_is_no_stacks(champ, bad):
    assert pa.passive_as_bonus(champ, 11, stack_fraction=bad) == 0.0


@pytest.mark.parametrize("champ", sorted(pa._PASSIVE_AS_OVERRIDES))
def test_infinite_stack_fraction_still_clamps(champ):
    assert pa.passive_as_bonus(champ, 11, stack_fraction=INF) == pa.passive_as_bonus(
        champ, 11, stack_fraction=1.0
    )
    assert pa.passive_as_bonus(champ, 11, stack_fraction=-INF) == 0.0


@pytest.mark.parametrize("champ", sorted(pa._PASSIVE_AS_OVERRIDES))
@pytest.mark.parametrize(
    "bad", [NAN, INF, -INF, HUGE, -HUGE, None, "x", object()],
    ids=["nan", "inf", "-inf", "huge", "-huge", "none", "str", "object"],
)
def test_non_finite_or_junk_ap_reads_zero(champ, bad):
    out = pa.passive_as_bonus(champ, 11, ap=bad)
    assert out == pa.passive_as_bonus(champ, 11, ap=0.0)
    assert math.isfinite(out)


def test_finite_ap_keeps_the_volibear_term():
    vol = pa._PASSIVE_AS_OVERRIDES["Volibear"]
    base = pa.passive_as_bonus("Volibear", 11, ap=0.0)
    assert pa.passive_as_bonus("Volibear", 11, ap=300.0) == pytest.approx(
        base + vol.ap_per_stack_per_100 * 3.0 * vol.max_stacks
    )
