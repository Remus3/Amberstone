"""S144-D-579..583 - DS grant leaves never overflow a pool difference or raise on a junk pool.

* S144-D-579 - ``_rune_shield_grants._entry_shield`` checked each HP pool for
  finiteness but not their difference: ``total_hp=1e308`` with ``base_hp=-1e308``
  overflowed ``total - base`` to inf, so ``rune_shield_grants`` and
  ``guardian_self_shield`` returned inf (a non-strict JSON token). An
  overflowed bonus now drops the bonus term, as a non-finite pool already does.
* S144-D-580 / S144-D-581 - ``rune_resist_grants`` / ``item_resist_grants``
  raised TypeError on a None / str / object / Decimal resist pool and
  OverflowError on an int past the float range.
* S144-D-582 / S144-D-583 - the champion ``resist_grants`` and
  ``ally_resist_grant`` raised the same way through a bare ``float()``, and
  ``resist_grants`` also on a junk ``caster_current_hp_pct``.

The S144-D-573 pool rule: anything ``float()`` refuses reads NaN and an int past
the float range reads the signed infinity, so a junk pool returns exactly what
the matching NaN / inf pool returns. A float or in-range int pool is unchanged.
"""
from __future__ import annotations

import math
from decimal import Decimal
from fractions import Fraction

import pytest

from agents.daemon_slayer import (
    _item_resist_grants as irg,
    _passive_ally_grant_overrides as pag,
    _passive_resist_overrides as pro,
    _rune_resist_grants as rrg,
    _rune_shield_grants as rsg,
)

_BIG = 1.7976931348623157e308

# (label, junk pool, the float it must read as)
_JUNK = [
    ("None", None, math.nan),
    ("junk-str", "x", math.nan),
    ("empty-str", "", math.nan),
    ("object", object(), math.nan),
    ("past-range-int", 10**400, math.inf),
    ("neg-past-range-int", -(10**400), -math.inf),
]

_OVERFLOW_PAIRS = [
    (1e308, -1e308),
    (_BIG, -_BIG),
    (_BIG, -1e308),
]


def _same(a, b) -> bool:
    a = a if isinstance(a, tuple) else (a,)
    b = b if isinstance(b, tuple) else (b,)
    return len(a) == len(b) and all(
        (math.isnan(x) and math.isnan(y)) or x == y for x, y in zip(a, b)
    )


def _all_finite(r) -> bool:
    r = r if isinstance(r, tuple) else (r,)
    return all(isinstance(v, float) and math.isfinite(v) for v in r)


# ---------------------------------------------------------------- S144-D-579
_SHIELD_RUNES = sorted(rsg._RUNE_SHIELD_GRANTS)


def _rune_shield(total, base):
    return rsg.rune_shield_grants(
        _SHIELD_RUNES, level=10, total_hp=total, base_hp=base,
        apply_rune_shield_grants=True,
    )


def _guardian(total, base):
    return rsg.guardian_self_shield(level=10, total_hp=total, base_hp=base)


_SHIELD_LEAVES = [("rune_shield_grants", _rune_shield), ("guardian_self_shield", _guardian)]


@pytest.mark.parametrize(("name", "fn"), _SHIELD_LEAVES, ids=[n for n, _ in _SHIELD_LEAVES])
@pytest.mark.parametrize(("total", "base"), _OVERFLOW_PAIRS)
def test_overflowed_bonus_hp_drops_the_bonus_term(name, fn, total, base):
    got = fn(total, base)
    assert _all_finite(got), f"{name}({total!r}, {base!r}) -> {got!r}"
    assert got == fn(math.nan, math.nan), name


@pytest.mark.parametrize(("name", "fn"), _SHIELD_LEAVES, ids=[n for n, _ in _SHIELD_LEAVES])
def test_finite_bonus_hp_still_credits_the_bonus_term(name, fn):
    assert fn(3000.0, 1000.0) > fn(math.nan, math.nan) > 0.0
    assert fn(3000, 1000) == fn(3000.0, 1000.0)


# ------------------------------------------------------ S144-D-580 / 581
_RESIST_RUNES = sorted(rrg._RUNE_RESIST_GRANTS)
_RESIST_ITEMS = sorted(irg._ITEM_RESIST_GRANTS)


def _rune_resist(total, base):
    return rrg.rune_resist_grants(
        _RESIST_RUNES, level=10, total_armor=total, total_mr=total,
        base_armor=base, base_mr=base, game_minute=30.0,
    )


def _item_resist(total, base):
    return irg.item_resist_grants(
        _RESIST_ITEMS, total_armor=total, total_mr=total,
        base_armor=base, base_mr=base, level=10,
    )


# ------------------------------------------------------ S144-D-582 / 583
_RESIST_CHAMPS = sorted({k[0] for k in pro._PASSIVE_RESIST_OVERRIDES})
_ALLY_CHAMPS = sorted({k[0] for k in pag._PASSIVE_ALLY_GRANT_OVERRIDES})


def _champ_resist(total, base):
    out: list[float] = []
    for cid in _RESIST_CHAMPS:
        out.extend(pro.resist_grants(
            cid, 10, True, total_armor=total, total_mr=total,
            base_armor=base, base_mr=base, caster_current_hp_pct=0.1,
        ))
    return tuple(out)


def _ally_resist(total, base):
    out: list[float] = []
    for cid in _ALLY_CHAMPS:
        out.extend(pag.ally_resist_grant(
            cid, 10, True, granter_total_armor=total, granter_total_mr=total,
            granter_base_armor=base, granter_base_mr=base,
        ))
    return tuple(out)


_RESIST_LEAVES = [
    ("rune_resist_grants", _rune_resist),
    ("item_resist_grants", _item_resist),
    ("resist_grants", _champ_resist),
    ("ally_resist_grant", _ally_resist),
]
_POOL_LEAVES = _RESIST_LEAVES + _SHIELD_LEAVES
_OTHER = [0.0, 40.0, 300.0, math.nan, math.inf, -math.inf]


@pytest.mark.parametrize(("name", "fn"), _POOL_LEAVES, ids=[n for n, _ in _POOL_LEAVES])
@pytest.mark.parametrize(("label", "junk", "image"), _JUNK, ids=[j[0] for j in _JUNK])
@pytest.mark.parametrize("slot", ["total", "base"])
def test_junk_pool_reads_like_its_float_image(name, fn, label, junk, image, slot):
    for other in _OTHER:
        args = (junk, other) if slot == "total" else (other, junk)
        want_args = (image, other) if slot == "total" else (other, image)
        got = fn(*args)
        want = fn(*want_args)
        assert _all_finite(got), f"{name} {slot}={label} other={other!r} -> {got!r}"
        assert _same(got, want), f"{name} {slot}={label} other={other!r}: {got!r} != {want!r}"


@pytest.mark.parametrize(("name", "fn"), _RESIST_LEAVES, ids=[n for n, _ in _RESIST_LEAVES])
@pytest.mark.parametrize(("total", "base"), _OVERFLOW_PAIRS)
def test_resist_leaves_never_return_inf_on_an_overflowed_bonus(name, fn, total, base):
    assert _all_finite(fn(total, base)), name


@pytest.mark.parametrize(("name", "fn"), _RESIST_LEAVES, ids=[n for n, _ in _RESIST_LEAVES])
def test_in_range_int_pools_match_float_pools(name, fn):
    assert _same(fn(150, 60), fn(150.0, 60.0)), name
    assert _same(fn(True, False), fn(1.0, 0.0)), name


@pytest.mark.parametrize(("name", "fn"), _POOL_LEAVES, ids=[n for n, _ in _POOL_LEAVES])
def test_numeric_non_float_pools_read_their_float_value(name, fn):
    # A Decimal passed the HEAD subtraction and then raised in the float product.
    want = fn(150.0, 60.0)
    for total, base in (
        (Decimal(150), Decimal(60)),
        (Decimal(150), 60.0),
        (150.0, Decimal(60)),
        ("150", 60.0),
        (150.0, "60"),
        (Fraction(300, 2), 60),
    ):
        got = fn(total, base)
        assert _all_finite(got), f"{name}({total!r}, {base!r}) -> {got!r}"
        assert _same(got, want), f"{name}({total!r}, {base!r}): {got!r} != {want!r}"


def test_registries_carry_percent_rows_so_the_pool_paths_run():
    # An empty registry or a pool-free one would pass every case above vacuously.
    assert any(e.bonus_hp_pct for e in rsg._RUNE_SHIELD_GRANTS.values())
    assert any(e.armor_pct or e.mr_pct for e in rrg._RUNE_RESIST_GRANTS.values())
    assert any(e.armor_pct or e.mr_pct for e in irg._ITEM_RESIST_GRANTS.values())
    assert any(e.armor_pct or e.mr_pct for e in pro._PASSIVE_RESIST_OVERRIDES.values())
    assert any(e.armor_pct or e.mr_pct for e in pag._PASSIVE_ALLY_GRANT_OVERRIDES.values())
    assert any(e.low_hp_threshold for e in pro._PASSIVE_RESIST_OVERRIDES.values())
    assert _champ_resist(300.0, 100.0) != _champ_resist(math.nan, math.nan)
    assert _ally_resist(300.0, 100.0) != _ally_resist(math.nan, math.nan)
    assert _rune_resist(300.0, 100.0) != _rune_resist(math.nan, math.nan)
    assert _item_resist(300.0, 100.0) != _item_resist(math.nan, math.nan)


@pytest.mark.parametrize(("label", "junk", "image"), _JUNK, ids=[j[0] for j in _JUNK])
def test_junk_caster_hp_pct_reads_like_its_float_image(label, junk, image):
    def call(hp_pct):
        out: list[float] = []
        for cid in _RESIST_CHAMPS:
            out.extend(pro.resist_grants(
                cid, 10, True, total_armor=300.0, total_mr=200.0,
                base_armor=100.0, base_mr=60.0, caster_current_hp_pct=hp_pct,
            ))
        return tuple(out)

    got = call(junk)
    assert _all_finite(got), label
    assert _same(got, call(image)), label
