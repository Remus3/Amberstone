"""S144-D-607..610 - DS level leaves read a numeric text level by its value.

Measured at HEAD 9652181b3 (direct calls, ``_scratch`` probe of every DS level
coercer):
  * S144-D-607: the seven int()-based ``_clamp_level`` leaves (rune_procs,
    summoners, spike_markers, _rune_resist_grants, _rune_shield_grants,
    _item_ally_grant, _rune_flat_mitigation) read "9" as 9 but "9.7" as 1,
    "18.0" as 1 and "inf" / "1e400" as 1, while ``enemy_runes._clamp_level``
    (the leaf they mirror, S144-D-603) reads them 9 / 18 / 18 / 18. Not
    monotone: "17" read 17, "17.5" read 1, "18" read 18.
  * S144-D-608: the four ``_level_int`` registry leaves (_passive_damage_overrides,
    _item_health_stack, _item_resist_grants, _lifeline_target_shield) read the
    same text as 1 while the float it spells read its int.
  * S144-D-609: ``combo._coerce_level`` and ``mana_sim._coerce_level``, the same.
  * S144-D-610: ``scenario_matrix._coerce_level`` read "9.7" as None although its
    docstring says "A numeric string or a float truncates, as before".
The rule for text: a str / bytes / bytearray ``int()`` refuses is read through
``float()``, so it takes exactly the path of the float it spells; text float()
refuses too is still junk. Every int, float and int-text level is unchanged.
"""

from __future__ import annotations

import pytest

from agents.daemon_slayer import _item_ally_grant as iag
from agents.daemon_slayer import _item_health_stack as ihs
from agents.daemon_slayer import _item_resist_grants as irg
from agents.daemon_slayer import _lifeline_target_shield as lts
from agents.daemon_slayer import _passive_damage_overrides as pdo
from agents.daemon_slayer import _rune_flat_mitigation as rfm
from agents.daemon_slayer import _rune_resist_grants as rrg
from agents.daemon_slayer import _rune_shield_grants as rsg
from agents.daemon_slayer import combo
from agents.daemon_slayer import enemy_runes as er
from agents.daemon_slayer import mana_sim
from agents.daemon_slayer import rune_procs as rp
from agents.daemon_slayer import scenario_matrix as sm
from agents.daemon_slayer import spike_markers as spk
from agents.daemon_slayer import summoners as su

CLAMPS = {
    "rune_procs": rp._clamp_level,
    "summoners": su._clamp_level,
    "spike_markers": spk._clamp_level,
    "_rune_resist_grants": rrg._clamp_level,
    "_rune_shield_grants": rsg._clamp_level,
    "_item_ally_grant": iag._clamp_level,
    "_rune_flat_mitigation": rfm._clamp_level,
}
LEVEL_INTS = {
    "_passive_damage_overrides": pdo._level_int,
    "_item_health_stack": ihs._level_int,
    "_item_resist_grants": irg._level_int,
    "_lifeline_target_shield": lts._level_int,
    "combo": combo._coerce_level,
    "mana_sim": mana_sim._coerce_level,
}

# (text, the level the family rule reads it as)
TEXT_LEVELS = [
    ("9.7", 9),
    ("9.0", 9),
    ("17.5", 17),
    ("18.0", 18),
    (" 12.25 ", 12),
    ("1e1", 10),
    ("0.5", 1),
    ("-3.5", 1),
    ("25.5", 18),
    ("inf", 18),
    ("Infinity", 18),
    ("1e400", 18),
    ("-inf", 1),
    ("-1e400", 1),
    ("nan", 1),
    (b"9.7", 9),
    (bytearray(b"18.0"), 18),
    # past int()'s 4300-digit text limit, so int() refuses it; float() reads inf
    ("1" + "0" * 5000, 18),
]
# int()-accepted text and true junk: unchanged by this fix
UNCHANGED = [("9", 9), (" 18 ", 18), ("1_0", 10), (b"7", 7), ("x", 1), ("", 1),
             ("0x10", 1), ("9.7.1", 1)]


def _ids(rows):
    return [repr(v)[:14] for v, _ in rows]


# ---------------------------------------------------------------- S144-D-607


@pytest.mark.parametrize("name", sorted(CLAMPS))
@pytest.mark.parametrize(("text", "want"), TEXT_LEVELS + UNCHANGED,
                         ids=_ids(TEXT_LEVELS + UNCHANGED))
def test_clamp_leaf_reads_numeric_text_by_value(name, text, want):
    got = CLAMPS[name](text)
    assert type(got) is int
    assert got == want


@pytest.mark.parametrize("name", sorted(CLAMPS))
@pytest.mark.parametrize(("text", "want"), TEXT_LEVELS + UNCHANGED,
                         ids=_ids(TEXT_LEVELS + UNCHANGED))
def test_clamp_leaf_matches_enemy_runes(name, text, want):
    assert CLAMPS[name](text) == er._clamp_level(text) == want


@pytest.mark.parametrize("name", sorted(CLAMPS))
def test_clamp_leaf_text_is_monotone(name):
    fn = CLAMPS[name]
    texts = ["-1e400", "0.5", "1", "1.5", "9", "9.7", "17", "17.5", "18",
             "18.5", "1e300", "inf"]
    got = [fn(t) for t in texts]
    assert got == sorted(got)
    assert got[0] == 1
    assert got[-1] == 18


def test_public_leaves_read_text_like_the_level():
    assert rrg.aftershock_resist_cap("18.0") == rrg.aftershock_resist_cap(18)
    assert rrg.aftershock_resist_cap("9.7") == rrg.aftershock_resist_cap(9)
    assert rsg._lerp_by_level(1.0, 18.0, "1e400") == 18.0
    assert iag.ally_grant_hp("3107", "18.0", ap=150.0) == iag.ally_grant_hp(
        "3107", 18, ap=150.0)
    assert rfm.rune_flat_mitigation_hp(
        ["8473"], level="inf", apply_rune_flat_mitigation=True,
    ) == rfm.rune_flat_mitigation_hp(
        ["8473"], level=18, apply_rune_flat_mitigation=True)
    assert su.compute_summoner_value(21, "18.0") == su.compute_summoner_value(21, 18)
    assert su.compute_summoner_value(21, 18) != su.compute_summoner_value(21, 1)


# ---------------------------------------------------------- S144-D-608, -609


@pytest.mark.parametrize("name", sorted(LEVEL_INTS))
@pytest.mark.parametrize(("text", "want"), TEXT_LEVELS + UNCHANGED,
                         ids=_ids(TEXT_LEVELS + UNCHANGED))
def test_level_int_reads_text_as_the_float_it_spells(name, text, want):
    fn = LEVEL_INTS[name]
    got = fn(text)
    assert type(got) is int
    try:
        int(text)
    except ValueError:
        pass
    else:
        assert got == int(text) == want
        return
    try:
        as_float = float(text)
    except ValueError:
        assert got == 1
        return
    assert got == fn(as_float)


@pytest.mark.parametrize("name", sorted(LEVEL_INTS))
def test_level_int_reads_text_past_the_band(name):
    fn = LEVEL_INTS[name]
    assert fn("25.5") == 25
    assert fn("inf") == 18
    assert fn("-inf") == 1
    assert fn("nan") == 1


# ---------------------------------------------------------------- S144-D-610


@pytest.mark.parametrize(("text", "want"), [
    ("9.7", 9), ("18.0", 18), (" 12.25 ", 12), ("25.5", 25), (b"9.7", 9),
    ("9", 9), ("inf", None), ("-inf", None), ("1e400", None), ("nan", None),
    ("x", None), ("", None),
], ids=lambda v: repr(v)[:14])
def test_scenario_matrix_reads_numeric_text_as_documented(text, want):
    assert sm._coerce_level(text) == want


# ------------------------------------------- S144-D-608 (sibling sweep, inline)


@pytest.mark.parametrize(("text", "want"), TEXT_LEVELS + UNCHANGED,
                         ids=_ids(TEXT_LEVELS + UNCHANGED))
def test_inline_level_sites_read_text_like_the_level(text, want):
    from agents.daemon_slayer import _passive_as_lock_overrides as alo
    from agents.daemon_slayer import _rune_health_grants as rhg

    jhin = alo._AS_LOCK_OVERRIDES["Jhin"]
    assert jhin.level_ad_fraction(text) == jhin.level_ad_fraction(want)
    curve = tuple(float(i) for i in range(1, 19))
    assert rhg.stacks_at_level(curve, text) == rhg.stacks_at_level(curve, want)


# ------------------------------------- never raise on a hostile text subclass


class _RaisingFloatStr(str):
    __slots__ = ()

    def __float__(self):
        raise RuntimeError("hostile __float__")


class _OverflowFloatBytes(bytes):
    def __float__(self):
        raise OverflowError("hostile __float__")


class _NonFloatStr(str):
    __slots__ = ()

    def __float__(self):
        return "9.7"


HOSTILE = [_RaisingFloatStr("9.7"), _OverflowFloatBytes(b"9.7"),
           _NonFloatStr("9.7")]


@pytest.mark.parametrize("value", HOSTILE, ids=lambda v: type(v).__name__)
def test_hostile_text_subclass_stays_junk(value):
    from agents.daemon_slayer import _passive_as_lock_overrides as alo
    from agents.daemon_slayer import _rune_health_grants as rhg

    for name, fn in sorted(CLAMPS.items()) + sorted(LEVEL_INTS.items()):
        assert fn(value) == 1, name
    assert sm._coerce_level(value) is None
    jhin = alo._AS_LOCK_OVERRIDES["Jhin"]
    assert jhin.level_ad_fraction(value) == jhin.level_ad_fraction(1)
    curve = tuple(float(i) for i in range(1, 19))
    assert rhg.stacks_at_level(curve, value) == 1.0
