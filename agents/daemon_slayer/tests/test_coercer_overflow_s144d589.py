"""S144-D-589..594 - DS input coercers read an int past the float range as
the signed infinity instead of leaking OverflowError.

Each coercer below wraps ``float(x)`` / ``int(x)`` in a ``(TypeError,
ValueError)`` handler. ``float(10**400)`` (and a past-range Fraction) raises
OverflowError, and ``int(inf)`` raises OverflowError, so the documented
fail-soft (or documented ValueError) contract leaked an OverflowError.
Measured at HEAD c68826419 before the fix, by direct calls:
  * hps._normalized_targets_override(10**400) raised OverflowError; its
    docstring promises ValueError for a non-finite value (S144-D-589).
  * _rune_self_heal._coerce_pool / _coerce_share raised on +-10**400 while
    +-inf reads 0.0 (pool) or clamps to 1.0 / 0.0 (share) (S144-D-590).
  * ability_hps._clamped_hp_fraction(10**400) and
    compute_ability_hps(target_max_hp=10**400) raised; inf reads 0.0
    (S144-D-591).
  * _item_ally_grant._coerce_ap, antitank._finite_float and
    _kit_penetration._clamp01 raised on +-10**400; +-inf reads 0.0 /
    default / the clamp end (S144-D-592).
  * boot_utility.comp_cc_signal(lockdown_ref=+-10**400) raised; +-inf
    returns None (S144-D-593).
  * compute_fight_report(runes=[+-inf, ...]) and
    rank._augment_forces_melee([{"id": +-inf}]) raised; a NaN id is skipped
    (S144-D-594).

The rule is the S144-D-573 pool rule: a past-range value takes the site's
existing inf path. Every value float() / int() accepts is unchanged.
"""

from __future__ import annotations

import math
from fractions import Fraction

import pytest

from agents.daemon_slayer import _item_ally_grant as iag
from agents.daemon_slayer import _kit_penetration as kp
from agents.daemon_slayer import _rune_self_heal as rsh
from agents.daemon_slayer import ability_hps as ah
from agents.daemon_slayer import antitank as at
from agents.daemon_slayer import boot_utility as bu
from agents.daemon_slayer import hps
from agents.daemon_slayer import rank
from agents.daemon_slayer.data_loader import DataSnapshot

INF = float("inf")
BIG = 10**400
POS_BIG = (BIG, Fraction(BIG))
NEG_BIG = (-BIG, Fraction(-BIG))
ALL_BIG = POS_BIG + NEG_BIG


@pytest.fixture(scope="module")
def snap():
    return DataSnapshot.load()


# --- S144-D-589: hps targets override -------------------------------------


class TestHpsTargetsOverride:
    @pytest.mark.parametrize("value", ALL_BIG, ids=["big", "frac", "-big", "-frac"])
    def test_past_range_raises_value_error(self, value):
        with pytest.raises(ValueError, match="must be finite") as exc:
            hps._normalized_targets_override(value)
        # The message never echoes the 401 digits.
        assert len(str(exc.value)) < 200

    def test_inf_still_value_error(self):
        with pytest.raises(ValueError, match="must be finite"):
            hps._normalized_targets_override(INF)

    @pytest.mark.parametrize("value", [0, 3, 2.5, 1e308])
    def test_finite_unchanged(self, value):
        assert hps._normalized_targets_override(value) == value

    def test_negative_finite_reads_zero(self):
        assert hps._normalized_targets_override(-1e308) == 0.0


# --- S144-D-590: rune self-heal pool and share ----------------------------


class TestRuneSelfHeal:
    @pytest.mark.parametrize("value", ALL_BIG, ids=["big", "frac", "-big", "-frac"])
    def test_pool_past_range_reads_zero(self, value):
        assert rsh._coerce_pool(value) == 0.0

    @pytest.mark.parametrize("value", POS_BIG, ids=["big", "frac"])
    def test_share_past_range_clamps_high(self, value):
        assert rsh._coerce_share(value) == rsh._coerce_share(INF) == 1.0

    @pytest.mark.parametrize("value", NEG_BIG, ids=["-big", "-frac"])
    def test_share_past_range_clamps_low(self, value):
        assert rsh._coerce_share(value) == rsh._coerce_share(-INF) == 0.0

    def test_second_wind_matches_inf(self):
        assert rsh.second_wind_heal(max_health=BIG) == rsh.second_wind_heal(
            max_health=INF) == 0.0
        assert rsh.second_wind_heal(max_health=2000.0, missing_hp_share=BIG) == (
            rsh.second_wind_heal(max_health=2000.0, missing_hp_share=INF))
        assert rsh.second_wind_heal(max_health=2000.0, missing_hp_share=-BIG) == 0.0

    def test_finite_unchanged(self):
        assert rsh._coerce_pool(2000) == 2000.0
        assert rsh._coerce_share(0.25) == 0.25
        assert rsh._coerce_share("0.5") == 0.5


# --- S144-D-591: ability_hps HP assumptions -------------------------------


class TestAbilityHps:
    @pytest.mark.parametrize("value", ALL_BIG, ids=["big", "frac", "-big", "-frac"])
    def test_hp_fraction_past_range_reads_zero(self, value):
        assert ah._clamped_hp_fraction(value) == 0.0

    def test_hp_fraction_finite_unchanged(self):
        assert ah._clamped_hp_fraction(0.4) == 0.4
        assert ah._clamped_hp_fraction(1e308) == 1.0

    def test_target_max_hp_past_range_matches_inf(self, snap):
        ref = ah.compute_ability_hps(snap, "Soraka", 11, target_max_hp=INF)
        assert ah.compute_ability_hps(snap, "Soraka", 11, target_max_hp=BIG) == ref
        assert ah.compute_ability_hps(
            snap, "Soraka", 11, target_max_hp=Fraction(-BIG)) == ref

    def test_caster_missing_past_range_matches_inf(self, snap):
        ref = ah.compute_ability_hps(snap, "Soraka", 11, caster_missing_hp_pct=INF)
        assert ah.compute_ability_hps(
            snap, "Soraka", 11, caster_missing_hp_pct=BIG) == ref


# --- S144-D-592: ally-grant AP, antitank stat read, kit-pen clamp ----------


class TestLeafCoercers:
    @pytest.mark.parametrize("value", ALL_BIG, ids=["big", "frac", "-big", "-frac"])
    def test_ally_grant_ap_reads_zero(self, value):
        assert iag._coerce_ap(value) == 0.0

    def test_ally_grant_total_matches_inf(self):
        ref = iag.total_item_ally_grant_hp(["3107", "6617"], 11, ap=INF)
        assert iag.total_item_ally_grant_hp(["3107", "6617"], 11, ap=BIG) == ref
        assert iag.total_item_ally_grant_hp(["3107", "6617"], 11, ap=0.0) == ref

    @pytest.mark.parametrize("value", ALL_BIG, ids=["big", "frac", "-big", "-frac"])
    def test_antitank_finite_float_reads_default(self, value):
        assert at._finite_float(value, 7.0) == 7.0
        assert at._finite_float(value) == 0.0

    @pytest.mark.parametrize("value", POS_BIG, ids=["big", "frac"])
    def test_clamp01_past_range_high(self, value):
        assert kp._clamp01(value) == kp._clamp01(INF) == 1.0

    @pytest.mark.parametrize("value", NEG_BIG, ids=["-big", "-frac"])
    def test_clamp01_past_range_low(self, value):
        assert kp._clamp01(value) == kp._clamp01(-INF) == 0.0

    def test_resolve_kit_penetration_matches_inf(self):
        ref = kp.resolve_kit_penetration(None, extra_pct=[INF])
        assert kp.resolve_kit_penetration(None, extra_pct=[BIG]) == ref
        assert ref.pct == 1.0
        ref_crit = kp.resolve_kit_penetration("Nilah", crit_chance=INF)
        assert kp.resolve_kit_penetration("Nilah", crit_chance=BIG) == ref_crit

    def test_finite_unchanged(self):
        assert iag._coerce_ap(120) == 120.0
        assert at._finite_float(-1e308, 7.0) == -1e308
        assert kp._clamp01(0.3) == 0.3


# --- S144-D-593: comp_cc_signal reference ---------------------------------


class TestCompCcSignalRef:
    @pytest.mark.parametrize("value", ALL_BIG, ids=["big", "frac", "-big", "-frac"])
    def test_past_range_ref_reads_none(self, value):
        assert bu.comp_cc_signal(["Leona"], lockdown_ref=value) is None
        assert bu.comp_cc_signal(["Leona"], lockdown_ref=INF) is None

    def test_finite_ref_unchanged(self):
        got = bu.comp_cc_signal(["Leona"], lockdown_ref=18)
        assert got is not None and 0.0 < got <= 1.0


# --- S144-D-594: integral ids parsed with int() ----------------------------


class TestIntIdParse:
    @pytest.mark.parametrize("bad", [INF, -INF], ids=["inf", "-inf"])
    def test_augment_inf_id_reads_not_melee(self, bad):
        nan_read = rank._augment_forces_melee([{"id": float("nan")}])
        assert rank._augment_forces_melee([{"id": bad}]) is nan_read is False

    def test_augment_inf_id_does_not_hide_a_later_entry(self):
        ids = sorted(rank._MELEE_CONVERSION_AUGMENT_IDS)
        assert ids, "registry empty"
        assert rank._augment_forces_melee([{"id": INF}, {"id": ids[0]}]) is True

    @pytest.mark.parametrize("bad", [INF, -INF], ids=["inf", "-inf"])
    def test_fight_report_inf_rune_skipped_like_nan(self, snap, bad):
        from agents.daemon_slayer.fight_report import compute_fight_report

        ref = compute_fight_report("Ahri", 11, runes=[8112], snapshot=snap)
        got = compute_fight_report("Ahri", 11, runes=[bad, 8112], snapshot=snap)
        assert got == ref
        nan_got = compute_fight_report(
            "Ahri", 11, runes=[float("nan"), 8112], snapshot=snap)
        assert nan_got == ref

    def test_math_sanity(self):
        # The fixtures really are past the float range.
        with pytest.raises(OverflowError):
            float(BIG)
        with pytest.raises(OverflowError):
            int(INF)
        assert math.isinf(INF)
