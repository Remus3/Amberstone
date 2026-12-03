"""S144-D-573, S144-D-575..577 - DS grant leaves never raise on a junk level or pool.

The S144-D-115 / S144-D-119 / S144-D-568 rule: a level of +inf reads 18; -inf,
NaN and anything ``int()`` refuses (None, "x") read 1. Every int-convertible
level is unchanged, since each leaf already clamps an out-of-range index to its
table bounds.

* S144-D-575 - the champion-keyed tenacity / spell-shield / ally-grant leaves
  ran a bare ``int(level)`` and raised ValueError / OverflowError / TypeError,
  although ``ally_flat_hp_grant`` documents "never raises".
* S144-D-576 - the champion-keyed flat-mitigation / health-stack / mitigation /
  resist / revive / survival-window leaves, same defect.
* S144-D-577 - the standalone item / rune registries (Heartsteel stack, item
  resist grants, rune health grants and the public ``stacks_at_level``) raised
  the same way, and ``ally_grant_hp`` raised OverflowError on an int level past
  the float range (it read +inf as 0.0, so a past-range level read 0.0 too;
  since S144-D-604/605 both read the level-18 grant).
* S144-D-573 - ``target_lifeline_shield`` and ``guardian_self_shield`` raised on
  a junk or past-float-range HP / AD pool. A junk pool now reads like a NaN
  pool (unusable: no bonus term), a past-range int like the infinite pool.
"""
from __future__ import annotations

import math

import pytest

from agents.daemon_slayer import (
    _champion_cc_mitigation_overrides as ccm,
    _champion_spell_shield_overrides as sso,
    _item_ally_grant as iag,
    _item_health_stack as ihs,
    _item_resist_grants as irg,
    _lifeline_target_shield as lts,
    _passive_ally_grant_overrides as pag,
    _passive_flat_mitigation_overrides as pfm,
    _passive_health_overrides as phs,
    _passive_mitigation_overrides as pmo,
    _passive_resist_overrides as pro,
    _passive_revive_overrides as prv,
    _passive_survival_window_overrides as psw,
    _rune_health_grants as rhg,
    _rune_shield_grants as rsg,
)

_HIGH = [("+inf", float("inf"))]
_LOW = [
    ("-inf", float("-inf")),
    ("nan", float("nan")),
    ("None", None),
    ("junk-str", "x"),
    ("empty-str", ""),
    ("object", object()),
]


def _champion_ids() -> list[str]:
    ids: set[str] = set()
    for reg in (
        ccm._CHAMPION_CC_MITIGATION_OVERRIDES,
        sso._CHAMPION_SPELL_SHIELD_OVERRIDES,
        pag._PASSIVE_ALLY_GRANT_OVERRIDES,
        pag._ALLY_FLAT_HP_GRANT_OVERRIDES,
        pfm._PASSIVE_FLAT_MITIGATION_OVERRIDES,
        phs._PASSIVE_HEALTH_OVERRIDES,
        pmo._PASSIVE_MITIGATION_OVERRIDES,
        pro._PASSIVE_RESIST_OVERRIDES,
        prv._PASSIVE_REVIVE_OVERRIDES,
        psw._PASSIVE_SURVIVAL_WINDOW_OVERRIDES,
    ):
        ids.update(k[0] for k in reg)
    return sorted(ids)


_CHAMPS = _champion_ids()

_CHAMPION_LEAVES = [
    # S144-D-575
    ("champion_cc_tenacity_fraction", ccm.champion_cc_tenacity_fraction),
    ("champion_spell_shield_fraction", sso.champion_spell_shield_fraction),
    ("ally_resist_grant", lambda c, lv, on: pag.ally_resist_grant(
        c, lv, on, granter_total_armor=120.0, granter_total_mr=90.0,
        granter_base_armor=40.0, granter_base_mr=32.0)),
    ("ally_revive_multiplier", pag.ally_revive_multiplier),
    ("ally_flat_hp_grant", pag.ally_flat_hp_grant),
    # S144-D-576
    ("flat_mitigation_hp", pfm.flat_mitigation_hp),
    ("passive_health_stack_hp", phs.passive_health_stack_hp),
    ("mitigation_multipliers", pmo.mitigation_multipliers),
    ("resist_grants", lambda c, lv, on: pro.resist_grants(
        c, lv, on, total_armor=120.0, total_mr=90.0, base_armor=40.0,
        base_mr=32.0, caster_current_hp_pct=0.5)),
    ("revive_egg_resist", prv.revive_egg_resist),
    ("revive_multiplier", prv.revive_multiplier),
    ("survival_window_multiplier", psw.survival_window_multiplier),
]


def _finite(value) -> bool:
    if isinstance(value, tuple):
        return all(_finite(v) for v in value)
    return isinstance(value, float) and math.isfinite(value)


def test_registries_are_populated():
    # An empty roster would make every parametrized case below vacuous.
    assert len(_CHAMPS) >= 20
    for name, _fn in _CHAMPION_LEAVES:
        assert name


@pytest.mark.parametrize(("name", "fn"), _CHAMPION_LEAVES, ids=[n for n, _ in _CHAMPION_LEAVES])
@pytest.mark.parametrize(("label", "level"), _HIGH + _LOW, ids=[x for x, _ in _HIGH + _LOW])
def test_champion_leaf_reads_a_junk_level_as_a_band_end(name, fn, label, level):
    want_level = 18 if label == "+inf" else 1
    credited = 0
    for cid in _CHAMPS:
        got = fn(cid, level, True)
        want = fn(cid, want_level, True)
        assert got == want, (name, cid, label, got, want)
        assert _finite(got), (name, cid, label, got)
        if fn(cid, 18, True) != fn(cid, 18, False):
            credited += 1
    # The roster must actually exercise the leaf, not only its flag-off path
    # (read at level 18: a rank-scaled ally grant is unranked, so 0, at level 1).
    assert credited >= 1, name


@pytest.mark.parametrize(("name", "fn"), _CHAMPION_LEAVES, ids=[n for n, _ in _CHAMPION_LEAVES])
def test_champion_leaf_int_levels_unchanged(name, fn):
    # Every in-band int-convertible level resolves as int(level) did before. An
    # out-of-band finite int (0, 25) still raises on a rank-scaled entry through
    # stats.clamp_level; that is RM-848's, not this row's, so it is not pinned.
    for cid in _CHAMPS:
        for lv, as_int in ((7.9, 7), (True, 1), ("12", 12), (18.0, 18), (1.5, 1)):
            assert fn(cid, lv, True) == fn(cid, as_int, True), (name, cid, lv)


# --- S144-D-577: standalone item / rune registries ---------------------------

_HS_IDS = sorted(ihs._ITEM_HEALTH_STACK_PCT)
_IR_IDS = sorted(irg._ITEM_RESIST_GRANTS)
_RH_IDS = sorted(rhg._RUNE_HEALTH_GRANTS)

_ITEM_LEAVES = [
    ("item_health_stack_hp", lambda lv: ihs.item_health_stack_hp(_HS_IDS, 3200.0, lv)),
    ("item_resist_grants", lambda lv: irg.item_resist_grants(
        _IR_IDS, total_armor=150.0, total_mr=110.0, base_armor=60.0,
        base_mr=45.0, level=lv)),
    ("rune_health_grants", lambda lv: rhg.rune_health_grants(
        _RH_IDS, level=lv, max_hp=3200.0, apply_rune_health_grants=True)),
    ("stacks_at_level", lambda lv: rhg.stacks_at_level(
        rhg._RUNE_HEALTH_GRANTS["8451"].assumed_stacks_by_level, lv)),
]


@pytest.mark.parametrize(("name", "fn"), _ITEM_LEAVES, ids=[n for n, _ in _ITEM_LEAVES])
@pytest.mark.parametrize(("label", "level"), _HIGH + _LOW, ids=[x for x, _ in _HIGH + _LOW])
def test_item_rune_leaf_reads_a_junk_level_as_a_band_end(name, fn, label, level):
    want_level = 18 if label == "+inf" else 1
    got = fn(level)
    assert got == fn(want_level), (name, label, got)
    assert _finite(got), (name, label, got)


@pytest.mark.parametrize(("name", "fn"), _ITEM_LEAVES, ids=[n for n, _ in _ITEM_LEAVES])
def test_item_rune_leaf_level_ends_differ(name, fn):
    # The band ends are distinct values, so the junk-level pins above are not vacuous.
    assert fn(18) != fn(1), name


@pytest.mark.parametrize(("name", "fn"), _ITEM_LEAVES, ids=[n for n, _ in _ITEM_LEAVES])
def test_item_rune_leaf_int_levels_unchanged(name, fn):
    for lv, as_int in ((7.9, 7), (True, 1), ("12", 12), (0, 0), (25, 25), (10**400, 10**400)):
        assert fn(lv) == fn(as_int), (name, lv)


def test_ally_grant_hp_reads_a_past_float_level_like_inf():
    # S144-D-604/605: the leaf clamps to [1, 18] and +inf reads 18, so a
    # past-float level and +inf both read the level-18 grant (they read 0.0).
    ids = sorted(iag._ALLY_GRANT_MIRROR_SOURCE) + ["3107", "6617", "3504", "2065"]
    for iid in ids:
        assert iag.ally_grant_hp(iid, 10**400, ap=150.0) == iag.ally_grant_hp(
            iid, float("inf"), ap=150.0) == iag.ally_grant_hp(iid, 18, ap=150.0)
        assert iag.ally_grant_hp(iid, -(10**400), ap=150.0) == iag.ally_grant_hp(
            iid, 1, ap=150.0)
    assert iag.total_item_ally_grant_hp(ids, 10**400, ap=150.0) == (
        iag.total_item_ally_grant_hp(ids, 18, ap=150.0))
    # A real level credits, so the equality pins are not vacuous.
    assert iag.total_item_ally_grant_hp(ids, 18, ap=150.0) > 0.0


# --- S144-D-573: junk pools ---------------------------------------------------

_JUNK_POOLS = [("None", None), ("junk-str", "x"), ("object", object()), ("list", [1.0])]


@pytest.mark.parametrize("arg", ["target_bonus_hp", "target_bonus_ad"])
@pytest.mark.parametrize(("label", "pool"), _JUNK_POOLS, ids=[x for x, _ in _JUNK_POOLS])
def test_lifeline_junk_pool_reads_like_nan(arg, label, pool):
    for item_id in ("6673", "3053", "3156"):
        for level in (1, 9, 18):
            got = lts.target_lifeline_shield(level, item_id, **{arg: pool})
            want = lts.target_lifeline_shield(level, item_id, **{arg: float("nan")})
            assert got == want, (item_id, level, arg, label)
            assert math.isfinite(got)


@pytest.mark.parametrize("arg", ["target_bonus_hp", "target_bonus_ad"])
def test_lifeline_past_float_pool_reads_like_inf(arg):
    for item_id in ("6673", "3053", "3156"):
        for sign in (1, -1):
            got = lts.target_lifeline_shield(9, item_id, **{arg: sign * 10**400})
            want = lts.target_lifeline_shield(9, item_id, **{arg: sign * float("inf")})
            assert got == want, (item_id, arg, sign)


@pytest.mark.parametrize("arg", ["total_hp", "base_hp"])
@pytest.mark.parametrize(("label", "pool"), _JUNK_POOLS, ids=[x for x, _ in _JUNK_POOLS])
def test_guardian_junk_pool_reads_like_nan(arg, label, pool):
    for level in (1, 9, 18):
        kw = {"level": level, "total_hp": 2600.0, "base_hp": 1100.0}
        nan_kw = dict(kw)
        kw[arg] = pool
        nan_kw[arg] = float("nan")
        got = rsg.guardian_self_shield(**kw)
        assert got == rsg.guardian_self_shield(**nan_kw), (arg, label, level)
        assert math.isfinite(got)


@pytest.mark.parametrize("arg", ["total_hp", "base_hp"])
def test_guardian_past_float_pool_reads_like_inf(arg):
    for sign in (1, -1):
        kw = {"level": 9, "total_hp": 2600.0, "base_hp": 1100.0}
        inf_kw = dict(kw)
        kw[arg] = sign * 10**400
        inf_kw[arg] = sign * float("inf")
        assert rsg.guardian_self_shield(**kw) == rsg.guardian_self_shield(**inf_kw)


def test_finite_pools_unchanged():
    # The bonus term still credits at a real pool (the pins above are not vacuous).
    assert rsg.guardian_self_shield(level=9, total_hp=2600.0, base_hp=1100.0) > (
        rsg.guardian_self_shield(level=9, total_hp=float("nan"), base_hp=1100.0))
    assert lts.target_lifeline_shield(9, "6673", target_bonus_hp=800.0) >= (
        lts.target_lifeline_shield(9, "6673", target_bonus_hp=float("nan")))
    assert rsg.guardian_self_shield(level=9, total_hp="2600", base_hp=1100) == (
        rsg.guardian_self_shield(level=9, total_hp=2600.0, base_hp=1100.0))
