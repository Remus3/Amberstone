"""S144-R-191 and S144-R-192: every assumed enemy is one that exists in real games.

The figures below are typed from the two BACKLOG rows (local match cache, probed
2026-12-18), not read from ``core.measured_enemy_stats``, so an edit of that module
fails here.
"""
from __future__ import annotations

import pytest

from coach_integration.enemy_stats import _MODE_ANCHORS, compute_enemy_stats
from core import build_order_precompute as bop
from core import measured_enemy_stats as mes
from core.build_order import _DEFAULT_BOOTS_BY_ARCHETYPE, _select_boots
from core.ds_burst_target import squishy_carry_target
from core.enemy_aware_stats import roster_base_hp
from tools import champion_loadout_align as align
from tools import daemon_slayer_build_orders_generate as gen
from tools import regen_ranged_marksman_builds_item213 as item213

_RIFT = {
    1: (30, 31, 708, 93), 6: (51, 39, 1241, 208), 9: (69, 47, 1688, 363),
    11: (84, 54, 2017, 479), 14: (112, 65, 2517, 633), 16: (133, 74, 2851, 722),
    18: (155, 84, 3245, 866),
}
_ARENA = {
    5: (59, 54, 1448, 513), 9: (90, 72, 2359, 1041), 11: (104, 80, 2771, 1243),
    14: (133, 97, 3733, 1856), 16: (160, 113, 4556, 2432), 18: (195, 139, 5549, 3196),
}
_MARKSMAN = {
    9: (59, 40, 1500, 199), 11: (70, 44, 1751, 241), 14: (88, 51, 2169, 314),
    16: (105, 58, 2461, 355),
}
_CLASSES = {
    "SR": {
        "mixed": (81, 53, 1948, 450), "frontline_heavy": (101, 63, 2170, 628),
        "burst_heavy": (68, 46, 1818, 314), "poke": (69, 46, 1941, 409),
    },
    "ARENA": {
        "mixed": (102, 78, 2722, 1198), "frontline_heavy": (126, 99, 3037, 1476),
        "burst_heavy": (88, 65, 2547, 1026), "poke": (87, 65, 2711, 1192),
    },
    # S144-R-176: rebuilt from the inventories of 2034 ARAM games, 2026-12-21.
    "ARAM": {
        "mixed": (77, 54, 2003, 491), "frontline_heavy": (95, 68, 2352, 840),
        "burst_heavy": (67, 46, 1785, 279), "poke": (67, 46, 1856, 362),
    },
}
_TARGET_KEYS = ("target_armor", "target_mr", "target_max_hp", "target_bonus_hp")


def _line(stats):
    return (stats.armor, stats.mr, stats.max_hp, stats.bonus_hp)


def _cases(table):
    return [pytest.param(level, want, id=f"L{level}") for level, want in table.items()]


# --- S144-R-191: the curve by level ----------------------------------------


@pytest.mark.parametrize(("level", "want"), _cases(_RIFT))
def test_rift_curve_is_the_measured_enemy(level, want):
    assert _line(compute_enemy_stats("sr", level=level)) == want


@pytest.mark.parametrize(("level", "want"), _cases(_ARENA))
def test_arena_curve_is_the_measured_enemy_and_no_cap_cuts_it(level, want):
    assert _line(compute_enemy_stats("arena", level=level)) == want


def test_a_level_between_two_rows_is_on_the_straight_line():
    low, mid, high = (_line(compute_enemy_stats("sr", enemy_levels=lv)) for lv in ([11], [12, 13], [14]))
    assert mid == pytest.approx([(a + b) / 2 for a, b in zip(low, high)], abs=0.05)


@pytest.mark.parametrize("mode", ["sr", "arena"])
def test_every_axis_rises_with_the_level(mode):
    rows = [_line(compute_enemy_stats(mode, level=lv)) for lv in range(1, 19)]
    for axis in zip(*rows):
        assert all(b > a for a, b in zip(axis, axis[1:])), axis


@pytest.mark.parametrize("mode", ["sr", "arena"])
def test_measured_maximum_minus_bonus_is_the_base_health_of_the_roster(mode):
    # Two independent sources (match timelines and DDragon) agree on the rows the
    # timelines hold, so no row is a typing error.
    # Widest gap: Arena level 18, 1.35 percent.
    for level in _RIFT if mode == "sr" else _ARENA:
        got = compute_enemy_stats(mode, level=level)
        assert got.max_hp - got.bonus_hp == pytest.approx(roster_base_hp(level), rel=0.015), level


def test_aram_and_brawl_keep_their_curve():
    assert _line(compute_enemy_stats("aram", level=11))[:3] == (116.0, 79.0, 2420.0)
    assert _line(compute_enemy_stats("brawl", level=11))[:3] == (100.0, 68.5, 2310.0)
    assert set(_MODE_ANCHORS) == {"aram", "brawl"}


def test_comp_scale_moves_the_health_and_leaves_the_base():
    flat = compute_enemy_stats("arena", level=18)
    wall = compute_enemy_stats(
        "arena", level=18, comp_hp_lean=True, enemy_champions=["Malphite", "Ornn", "Sion"],
    )
    assert wall.hp_scale == 1.2
    assert wall.max_hp == round(flat.max_hp * 1.2, 1)
    assert wall.bonus_hp == 3500.0  # 3196 + 1109.8, at the bonus cap


# --- S144-R-191: the target of the burst carries ---------------------------


@pytest.mark.parametrize(("level", "want"), _cases(_MARKSMAN))
def test_burst_target_is_the_measured_marksman(level, want):
    assert tuple(squishy_carry_target("SR", level)[k] for k in _TARGET_KEYS) == want


def test_burst_target_at_13_agrees_with_the_line_measured_there():
    # Level 13 is not a row; the timelines read 81 armor, 2030 health, 285 bonus.
    got = squishy_carry_target("SR", 13)
    assert got["target_armor"] == pytest.approx(81, rel=0.02)
    assert got["target_max_hp"] == pytest.approx(2030, rel=0.02)
    assert got["target_bonus_hp"] == pytest.approx(285, rel=0.02)


# --- S144-R-192: the enemy of the build-order tables -----------------------


@pytest.mark.parametrize(("mode", "comp"), [(m, c) for m, t in _CLASSES.items() for c in t])
def test_class_enemy_is_measured_per_mode(mode, comp):
    bias = bop.bias_for(comp, mode)
    assert tuple(bias[k] for k in _TARGET_KEYS) == _CLASSES[mode][comp]


@pytest.mark.parametrize("mode", ["SR", "ARAM", "ARENA"])
def test_cell_is_planned_against_the_enemy_of_its_mode(mode):
    seen = []

    def rank(_champion, _archetype, **kwargs):
        seen.append(kwargs)

    cell = bop.compute_cell("Garen", "poke", mode=mode, archetype="bruiser", rank_fn=rank)
    assert cell["bias"] == bop.bias_for("poke", mode)
    assert {k: seen[0][k] for k in _TARGET_KEYS} == {k: cell["bias"][k] for k in _TARGET_KEYS}


@pytest.mark.parametrize("mode", ["sr", "aram", "arena"])
def test_flat_table_enemy_is_the_mixed_team_of_its_mode(mode, monkeypatch):
    seen = {}
    monkeypatch.setattr(gen, "plan_build_order", lambda *_a, **kw: seen.update(kw))
    gen.build_order_for_class("Aatrox", "bruiser", mode, "balanced")
    got = tuple(seen[k] for k in _TARGET_KEYS)
    if mode == "aram":
        assert got[:3] == (80, 60, 2000)
        assert got[3] == pytest.approx(2000 - roster_base_hp(11), abs=25)
    else:
        assert got == _CLASSES[mode.upper()]["mixed"]


def test_the_level_14_loadout_tools_use_the_enemy_of_level_14(monkeypatch):
    calls = []
    monkeypatch.setattr(align, "plan_build_order", lambda *_a, **kw: calls.append(kw))
    monkeypatch.setattr("core.build_order.plan_build_order", lambda *_a, **kw: calls.append(kw))
    align._regenerate_sr("Garen", "bruiser")
    for mode in ("SR", "ARENA", "ARAM"):
        item213._regen_carry_path("Jinx", mode, True)
    got = [tuple(kw[k] for k in _TARGET_KEYS) for kw in calls]
    assert [kw["level"] for kw in calls] == [14] * 4
    assert got[0] == got[1] == (101, 61, 2329, 575)
    assert got[2] == _ARENA[14]
    assert got[3][:3] == (80, 60, 2000)
    assert got[3][3] == pytest.approx(2000 - roster_base_hp(14), abs=25)


# --- S144-R-192: the boots, by the rule of S144-R-193 ----------------------


def test_boots_do_not_follow_the_enemy_resists():
    for arch in _DEFAULT_BOOTS_BY_ARCHETYPE:
        for mode in ("SR", "ARAM", "ARENA"):
            picks = {
                _select_boots(arch, armor, mr, mode, ad, 1 - ad)[0]
                for ad in (0.5,) for armor in (0, 99, 100, 200) for mr in (0, 59, 61, 160)
            }
            assert len(picks) == 1, (arch, mode, picks)


@pytest.mark.parametrize("arch", ["bruiser", "tank"])
def test_the_defensive_pair_follows_the_enemy_magic_share(arch):
    def pick(ap):
        return _select_boots(arch, 81, 53, "SR", 1 - ap, ap)[0]

    assert [pick(ap) for ap in (0.0, 0.4, 0.54, 0.55, 0.6, 1.0)] == ["3047"] * 3 + ["3111"] * 3
    assert _select_boots(arch, 81, 53, "ARENA", 0.4, 0.6)[0] == "223111"


@pytest.mark.parametrize(("arch", "want"), [("carry", "3006"), ("mage", "3020"), ("assassin", "3158")])
def test_the_other_archetypes_keep_their_pair_against_any_team(arch, want):
    assert {_select_boots(arch, 81, 53, "SR", 1 - ap, ap)[0] for ap in (0.0, 0.5, 1.0)} == {want}


def test_poke_gives_a_bruiser_mercurys_and_mixed_does_not():
    for comp, want in (("poke", "3111"), ("mixed", "3047"), ("frontline_heavy", "3047")):
        bias = bop.bias_for(comp)
        got, _name = _select_boots(
            "bruiser", bias["target_armor"], bias["target_mr"], "SR",
            bias["enemy_ad_share"], bias["enemy_ap_share"],
        )
        assert got == want, comp


# --- the interpolation -----------------------------------------------------


def test_at_level_takes_the_end_row_outside_the_table():
    table = {5: (1.0, 2.0, 3.0, 4.0), 9: (5.0, 6.0, 7.0, 8.0)}
    assert mes.at_level(table, 1) == table[5]
    assert mes.at_level(table, 30) == table[9]
    assert mes.at_level(table, 6) == (2.0, 3.0, 4.0, 5.0)
