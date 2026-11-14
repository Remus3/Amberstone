"""s144 true-audit cycle 425 - core/build_planner/situational.py hardening.

One regression test (or a small group) per finding, S144-T-1474..1480:

  F1 (S144-T-1474) _load_catalog: one malformed row (non-dict entry, an
     unhashable tag member) used to fail the WHOLE catalog, and a str ``tags``
     was split per character.
  F2 (S144-T-1475) situational_fit: a non-finite or out-of-range EnemyProfile
     field leaked NaN / a negative term / an over-range term into the [0, 1)
     score; a None field, a None profile or a junk ally_state raised.
  F3 (S144-T-1476) counter_build_hints: an inf field raised OverflowError out
     of round() / int() (the route then dropped EVERY chip), and a NaN ad_share
     masked an AP-dominant MR hint through max().
  F4 (S144-T-1477) build_enemy_profile: a junk heal_sources / cc_score raised,
     a caller-supplied share passed through unclamped (NaN / inf / negative /
     above 1), and a non-bool ``fed`` such as "false" read as True.
  F5 (S144-T-1478) a str build / plan / enemy row was iterated per character,
     and a scalar int build raised TypeError.
  F6 (S144-T-1479) classify_item read an integral float id (3075.0) and a
     padded str id (" 3075 ") as unknown items.
  F7 (S144-T-1480) reanchor_plan's tail repeated an id the plan listed twice,
     against its docstring's "no id duplicated".
"""
from __future__ import annotations

import json
import math

import pytest

import core.build_planner.situational as sit
from core.build_planner.situational import (
    AllyState,
    EnemyProfile,
    ItemProps,
    build_enemy_profile,
    classify_item,
    counter_build_hints,
    reanchor_plan,
    situational_fit,
)
from core.failed_load_gate import FailedLoadGate

INF = float("inf")
NAN = float("nan")
THORNMAIL = "3075"      # armor + hp
YOUMUU = "3142"         # lethality
MORTAL = "3033"         # antiheal + %armor pen
MERC = "3111"           # tenacity + mr


def _in_band(x) -> bool:
    return isinstance(x, float) and math.isfinite(x) and 0.0 <= x < 1.0


# --------------------------------------------------------------------------- #
# F1 - catalog rows
# --------------------------------------------------------------------------- #
@pytest.fixture()
def fresh_catalog(monkeypatch, tmp_path):
    path = tmp_path / "ddragon_items.json"
    monkeypatch.setattr(sit, "_ITEMS_PATH", path)
    monkeypatch.setattr(sit, "_CATALOG", None)
    monkeypatch.setattr(sit, "_CATALOG_GATE", FailedLoadGate())
    return path


def _write(path, data):
    path.write_bytes(json.dumps(data).encode("ascii"))


def test_f1_non_dict_row_does_not_disable_catalog(fresh_catalog):
    _write(fresh_catalog, {"data": {
        "3075": {"name": "Thornmail", "tags": ["Armor"]},
        "9999": "junk row",
    }})
    cat = sit._load_catalog()
    assert cat.get("3075", {}).get("name") == "Thornmail"
    assert "9999" not in cat


def test_f1_unhashable_tag_does_not_disable_catalog(fresh_catalog):
    _write(fresh_catalog, {"data": {
        "3075": {"name": "Thornmail", "tags": ["Armor"]},
        "3111": {"name": "Mercury's Treads", "tags": ["Tenacity", ["x"]]},
    }})
    cat = sit._load_catalog()
    assert cat.get("3075", {}).get("name") == "Thornmail"
    assert "Tenacity" in cat.get("3111", {}).get("tags", ())


def test_f1_str_tags_not_split_per_character(fresh_catalog):
    _write(fresh_catalog, {"data": {
        "3111": {"name": "Mercury's Treads", "tags": "Tenacity"},
    }})
    tags = sit._load_catalog()["3111"]["tags"]
    assert "T" not in tags


def test_f1_non_str_name_reads_empty(fresh_catalog):
    _write(fresh_catalog, {"data": {"3033": {"name": ["Mortal Reminder"]}}})
    assert sit._load_catalog()["3033"]["name"] == ""


def test_f1_wrong_top_level_shape_is_a_failed_load(fresh_catalog):
    _write(fresh_catalog, ["not", "a", "mapping"])
    assert sit._load_catalog() == {}
    assert sit._CATALOG is None  # a failure is never cached


def test_f1_non_mapping_data_key_is_a_failed_load(fresh_catalog):
    _write(fresh_catalog, {"data": [{"name": "Thornmail"}]})
    assert sit._load_catalog() == {}
    assert sit._CATALOG is None


# --------------------------------------------------------------------------- #
# F2 - situational_fit on junk profiles
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("field", [
    "ad_share", "ap_share", "enemy_pen", "cc_score", "kill_target_mr",
])
@pytest.mark.parametrize("value", [INF, -INF, NAN])
def test_f2_non_finite_field_keeps_score_in_band(field, value):
    build = [THORNMAIL, MERC, MORTAL]
    kw = {"ad_share": 0.6, "ap_share": 0.4, "heal_sources": 3,
          "cc_score": 6.0}
    kw[field] = value
    ep = EnemyProfile(**kw)
    assert _in_band(situational_fit(build, ep))


def test_f2_non_finite_field_does_not_erase_other_terms():
    build = [THORNMAIL, MORTAL]
    good = EnemyProfile(heal_sources=3)
    bad = EnemyProfile(heal_sources=3, ad_share=NAN)
    assert situational_fit(build, bad) == situational_fit(build, good) > 0.0


def test_f2_negative_share_does_not_subtract_from_other_terms():
    build = [THORNMAIL, MORTAL]
    zero = EnemyProfile(ad_share=0.0, heal_sources=3)
    neg = EnemyProfile(ad_share=-5.0, heal_sources=3)
    assert situational_fit(build, neg) == situational_fit(build, zero)


def test_f2_over_range_fields_are_clamped():
    build = [THORNMAIL, MERC]
    capped = EnemyProfile(ad_share=1.0, cc_score=10.0)
    over = EnemyProfile(ad_share=1e9, cc_score=1e9)
    assert situational_fit(build, over) == situational_fit(build, capped)


def test_f2_none_fields_do_not_raise():
    ep = EnemyProfile(heal_sources=None, cc_score=None, kill_target_armor=None)
    assert situational_fit([THORNMAIL], ep) == situational_fit(
        [THORNMAIL], EnemyProfile())


def test_f2_bool_heal_sources_is_not_a_count():
    assert sit._view(EnemyProfile(heal_sources=True)).heal_sources == 0
    assert build_enemy_profile(["Darius"], None, ad_share=0.5, ap_share=0.5,
                               heal_sources=True).heal_sources == 0


def test_f2_none_profile_is_zero():
    assert situational_fit([THORNMAIL], None) == 0.0


def test_f2_junk_ally_state_does_not_raise():
    ep = EnemyProfile(heal_sources=3)
    assert situational_fit([MORTAL], ep, {"has_antiheal": True}) == \
        situational_fit([MORTAL], ep)
    assert situational_fit([MORTAL], ep, AllyState(has_antiheal=True)) == 0.0


# --------------------------------------------------------------------------- #
# F3 - counter_build_hints on junk profiles
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("field", [
    "ad_share", "ap_share", "kill_target_armor", "kill_target_mr", "cc_score",
])
def test_f3_inf_field_does_not_raise(field):
    kw = {"ad_share": 0.8, "cc_score": 6.0}
    kw[field] = INF
    ep = EnemyProfile(**kw)
    hints = counter_build_hints([THORNMAIL], ep)
    assert isinstance(hints, tuple)


def test_f3_inf_does_not_drop_the_other_chips():
    ep = EnemyProfile(ad_share=0.8, heal_sources=3, kill_target_armor=INF)
    crits = [h.criterion for h in counter_build_hints([THORNMAIL], ep)]
    assert "resist" in crits and "antiheal" in crits


def test_f3_nan_ad_share_does_not_mask_mr_hint():
    ep = EnemyProfile(ad_share=NAN, ap_share=0.8)
    hints = counter_build_hints([THORNMAIL], ep)
    assert [h.label for h in hints if h.criterion == "resist"] == ["MR"]


def test_f3_none_profile_is_empty():
    assert counter_build_hints([THORNMAIL], None) == ()


def test_f3_detail_text_uses_clamped_values():
    ep = EnemyProfile(ad_share=7.0, cc_score=99.0)
    by = {h.criterion: h.detail for h in counter_build_hints([], ep)}
    assert by["resist"] == "enemy 100% physical"
    assert by["tenacity"] == "enemy CC 10/10"


# --------------------------------------------------------------------------- #
# F4 - build_enemy_profile caller inputs
# --------------------------------------------------------------------------- #
def _profile(**kw):
    kw.setdefault("ad_share", 0.5)
    kw.setdefault("ap_share", 0.5)
    return build_enemy_profile(["Darius"], None, **kw)


@pytest.mark.parametrize("junk", [NAN, INF, "x", None, [], -3])
def test_f4_junk_heal_sources_reads_zero(junk):
    assert _profile(heal_sources=junk).heal_sources == 0


@pytest.mark.parametrize("junk", [NAN, INF, "x", None, -2.0])
def test_f4_junk_cc_score_reads_zero(junk):
    assert _profile(cc_score=junk).cc_score == 0.0


def test_f4_cc_score_clamped_to_ten():
    assert _profile(cc_score=40.0).cc_score == 10.0


@pytest.mark.parametrize("raw,want", [
    (NAN, 0.0), (INF, 0.0), (-0.4, 0.0), (7.0, 1.0), ("0.5", 0.0), (0.25, 0.25),
])
def test_f4_caller_shares_are_finite_and_clamped(raw, want):
    p = _profile(ad_share=raw, ap_share=raw)
    assert (p.ad_share, p.ap_share) == (want, want)


@pytest.mark.parametrize("raw,want", [
    (True, True), (False, False), ("false", False), ("yes", False),
    (None, False), (1, True), (0, False),
])
def test_f4_fed_reads_only_a_real_flag(raw, want):
    assert _profile(fed=raw).fed is want


def test_f4_heal_sources_integral_float_kept():
    assert _profile(heal_sources=3.0).heal_sources == 3


# --------------------------------------------------------------------------- #
# F5 - str / scalar builds are one id, never characters
# --------------------------------------------------------------------------- #
def test_f5_str_build_is_one_id_in_fit():
    ep = EnemyProfile(ad_share=1.0)
    assert situational_fit(THORNMAIL, ep) == situational_fit([THORNMAIL], ep) > 0.0


def test_f5_int_build_is_one_id_in_fit():
    ep = EnemyProfile(ad_share=1.0)
    assert situational_fit(3075, ep) == situational_fit([THORNMAIL], ep)


def test_f5_str_build_is_one_id_in_hints():
    ep = EnemyProfile(ad_share=1.0)
    (hint,) = counter_build_hints(THORNMAIL, ep)
    assert hint.satisfied is True


def test_f5_str_plan_is_one_id_in_reanchor():
    r = reanchor_plan("abc", "ab")
    assert r.deviated is True
    assert r.anchored_ids == ("ab", "abc")


def test_f5_str_enemy_row_is_one_id():
    p = build_enemy_profile(["Darius"], [YOUMUU], ad_share=1.0, ap_share=0.0)
    assert p.enemy_pen == 1.0 / sit.PEN_SAT_ITEMS


# --------------------------------------------------------------------------- #
# F6 - id normalisation in classify_item
# --------------------------------------------------------------------------- #
def test_f6_integral_float_id():
    assert classify_item(3075.0) == classify_item(THORNMAIL)
    assert classify_item(3075.0).is_armor


def test_f6_padded_str_id():
    assert classify_item(" 3075 ") == classify_item(THORNMAIL)


@pytest.mark.parametrize("junk", [True, None, 3075.5, NAN, INF, b"3075"])
def test_f6_junk_id_is_unknown(junk):
    assert classify_item(junk) == ItemProps()


# --------------------------------------------------------------------------- #
# F7 - reanchor tail never repeats an id
# --------------------------------------------------------------------------- #
def test_f7_tail_dedup():
    r = reanchor_plan(["a", "b", "b", "c"], ["a"])
    assert r.anchored_ids == ("a", "b", "c")


def test_f7_observed_kept_verbatim():
    r = reanchor_plan(["a", "b"], ["x", "x"])
    assert r.anchored_ids == ("x", "x", "a", "b")
    assert r.deviated is True
