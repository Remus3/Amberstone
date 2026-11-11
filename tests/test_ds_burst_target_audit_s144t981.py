"""True-audit characterization + drift guards for core/ds_burst_target.py.

S144-T-981 (lane 8, true-audit cycle 336). ``squishy_carry_target`` feeds the
live per-tick carry ranking (``core.daemon_slayer_client
.rank_for_primary_archetype``, the L4 squishy-carry swap) and had NO direct
test: the only coverage was the dispatcher's ``assertLess(target_armor, 120)``
and the golden growth-curve parity in ``tests/test_math_core_golden.py``. Every
number the module docstring states was hand-typed with nothing pinning it to
its source. These tests pin each docstring claim to a measured value:

* the 19-champion representative set means reproduce from the DDragon 16.13.1
  ``champions.json`` the docstring cites (a hand edit of a ``_SET_*`` constant
  now fails);
* the docstring's level table (L11 / L12 / L13 / L16) and the "scaled(_, _, 16)
  reproduces the L16 means" claim;
* the L16 anchor is returned exactly, every axis is non-decreasing in level,
  the clamp is [1, 18], and a fractional level truncates exactly as the
  caller's ``rank_for`` body does (``int(level)``), so for any level in
  [1, 18] the swapped target and the request level describe the same level
  (outside that range rank_for sends the raw int while the target clamps);
* ``bonus_hp = max(0, max_hp - 600)`` and the 600 still mirrors
  ``coach_integration.enemy_stats._CHAMP_BASE_HP_AVG`` (the docstring's "so both
  target derivations agree" claim had no guard);
* ``mode`` is inert (docstring: accepted for parity, currently unused);
* the module stays engine-free (its whole reason to exist outside
  ``agents.daemon_slayer``): importing it pulls in no ``agents`` module.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from core import ds_burst_target as dbt

_REPO = Path(__file__).resolve().parent.parent
_DDRAGON_16_13_1 = _REPO / "data" / "daemon_slayer" / "16.13.1" / "champions.json"

# The 19-champion set, verbatim from the module docstring (DDragon ids).
_SQUISHY_SET = (
    "Caitlyn", "Jinx", "Ashe", "Kaisa", "Ezreal", "Jhin", "Zeri", "Xayah",
    "Aphelios", "Lucian", "Lux", "Syndra", "Ziggs", "Xerath", "Vex", "Orianna",
    "Zoe", "Veigar", "Brand",
)

_KEYS = ("target_armor", "target_mr", "target_max_hp", "target_bonus_hp")


def _set_means() -> dict:
    data = json.loads(_DDRAGON_16_13_1.read_text(encoding="utf-8"))["data"]
    missing = [c for c in _SQUISHY_SET if c not in data]
    assert missing == [], f"squishy set champions absent from DDragon 16.13.1: {missing}"
    stats = [data[c]["stats"] for c in _SQUISHY_SET]

    def mean(key: str) -> float:
        return sum(float(s[key]) for s in stats) / len(stats)

    return {
        "armor": mean("armor"), "armorperlevel": mean("armorperlevel"),
        "spellblock": mean("spellblock"), "spellblockperlevel": mean("spellblockperlevel"),
        "hp": mean("hp"), "hpperlevel": mean("hpperlevel"),
    }


def test_set_constants_reproduce_from_ddragon_16_13_1():
    m = _set_means()
    # (constant, measured mean, decimals the constant is written to). Each
    # constant must equal the measured mean rounded to its OWN precision, so a
    # one-unit change in the last written digit fails.
    triples = [
        (dbt._SET_ARMOR_BASE, m["armor"], 2), (dbt._SET_ARMOR_PER, m["armorperlevel"], 3),
        (dbt._SET_MR_BASE, m["spellblock"], 2), (dbt._SET_MR_PER, m["spellblockperlevel"], 3),
        (dbt._SET_HP_BASE, m["hp"], 2), (dbt._SET_HP_PER, m["hpperlevel"], 3),
    ]
    for const, measured, ndigits in triples:
        assert const == round(measured, ndigits), (const, measured, ndigits)


@pytest.mark.parametrize(
    "level, armor, mr, hp",
    [(11, 62.8, 41.2, 1522), (12, 67.6, 42.6, 1634), (13, 72.5, 44.0, 1750), (16, 88.3, 48.6, 2118)],
)
def test_docstring_level_table_matches_scaled_set(level, armor, mr, hp):
    assert round(dbt._scaled(dbt._SET_ARMOR_BASE, dbt._SET_ARMOR_PER, level), 1) == armor
    assert round(dbt._scaled(dbt._SET_MR_BASE, dbt._SET_MR_PER, level), 1) == mr
    assert round(dbt._scaled(dbt._SET_HP_BASE, dbt._SET_HP_PER, level)) == hp


def test_l16_set_means_are_the_documented_values():
    assert round(dbt._scaled(dbt._SET_ARMOR_BASE, dbt._SET_ARMOR_PER, 16), 1) == 88.3
    assert round(dbt._scaled(dbt._SET_MR_BASE, dbt._SET_MR_PER, 16), 1) == 48.6
    assert round(dbt._scaled(dbt._SET_HP_BASE, dbt._SET_HP_PER, 16), 1) == 2118.3


def test_l16_returns_the_anchor_exactly():
    assert dbt.squishy_carry_target("SR", 16) == {
        "target_armor": 70.0, "target_mr": 50.0,
        "target_max_hp": 2050.0, "target_bonus_hp": 1450.0,
    }


@pytest.mark.parametrize(
    "level, expected",
    [
        (1, (18.8, 30.6, 585.0, 0.0)),
        (6, (32.8, 35.9, 984.8, 384.8)),
        (11, (49.8, 42.4, 1473.1, 873.1)),
        (18, (78.9, 53.4, 2305.5, 1705.5)),
    ],
)
def test_full_target_golden_off_anchor(level, expected):
    # Every axis pinned away from L16, so an axis scaled by the WRONG set's
    # growth (equal to the anchor only at L16) fails.
    assert dbt.squishy_carry_target("SR", level) == dict(zip(_KEYS, expected))


@pytest.mark.parametrize(
    "level, armor",
    [(12, 53.6), (13, 57.5), (17, 74.4), (18, 78.9)],
)
def test_module_docstring_delivered_armor_values(level, armor):
    # The values the module docstring states for the L12-13 deletion window and
    # the L17 / L18 extrapolation above the L16 anchor.
    assert dbt.squishy_carry_target("SR", level)["target_armor"] == armor


def test_returns_exactly_the_rank_for_target_keys_as_floats():
    import inspect

    from core import daemon_slayer_client

    out = dbt.squishy_carry_target("SR", 11)
    assert tuple(out) == _KEYS
    assert all(type(v) is float for v in out.values())
    # Every key is a keyword rank_for (the call the swapped target feeds)
    # actually accepts, so a renamed rank_for kwarg fails here.
    params = inspect.signature(daemon_slayer_client.rank_for).parameters
    for key in _KEYS:
        assert key in params, key
        assert params[key].kind is inspect.Parameter.KEYWORD_ONLY, key


def test_every_axis_non_decreasing_in_level():
    rows = [dbt.squishy_carry_target("SR", lvl) for lvl in range(1, 19)]
    for key in _KEYS:
        seq = [r[key] for r in rows]
        assert seq == sorted(seq), (key, seq)
    # strictly increasing on the three scaled axes
    for key in ("target_armor", "target_mr", "target_max_hp"):
        seq = [r[key] for r in rows]
        assert all(b > a for a, b in zip(seq, seq[1:])), (key, seq)


@pytest.mark.parametrize("low", [1, 0, -1, -50])
def test_level_below_one_clamps_to_level_one(low):
    assert dbt.squishy_carry_target("SR", low) == dbt.squishy_carry_target("SR", 1)


@pytest.mark.parametrize("high", [18, 19, 30, 10**6])
def test_level_above_eighteen_clamps_to_level_eighteen(high):
    assert dbt.squishy_carry_target("SR", high) == dbt.squishy_carry_target("SR", 18)


def test_clamp_ends_differ_from_their_neighbours():
    # Guards the clamp bounds themselves: L1 != L2 and L17 != L18, so a clamp
    # narrowed to [2, 17] fails the two tests above AND this one.
    assert dbt.squishy_carry_target("SR", 1) != dbt.squishy_carry_target("SR", 2)
    assert dbt.squishy_carry_target("SR", 17) != dbt.squishy_carry_target("SR", 18)


@pytest.mark.parametrize("frac, whole", [(11.9, 11), (11.1, 11), (16.99, 16), (1.5, 1)])
def test_fractional_level_truncates_like_the_rank_for_body(frac, whole):
    # rank_for sends "level": int(level) (core/daemon_slayer_client.py rank_for
    # body), so the swapped target must describe the same truncated level, not
    # a rounded one.
    assert int(frac) == whole
    assert dbt.squishy_carry_target("SR", frac) == dbt.squishy_carry_target("SR", whole)


def test_bonus_hp_is_max_hp_minus_base_champ_hp_floored_at_zero():
    for lvl in range(1, 19):
        out = dbt.squishy_carry_target("SR", lvl)
        assert out["target_bonus_hp"] == round(max(0.0, out["target_max_hp"] - 600.0), 1), lvl
    # L1 max_hp (585.0) sits below the 600 baseline: the floor is exercised.
    assert dbt.squishy_carry_target("SR", 1)["target_max_hp"] < 600.0
    assert dbt.squishy_carry_target("SR", 1)["target_bonus_hp"] == 0.0


def test_base_champ_hp_still_mirrors_enemy_stats():
    from coach_integration import enemy_stats

    assert dbt._BASE_CHAMP_HP == enemy_stats._CHAMP_BASE_HP_AVG == 600.0


@pytest.mark.parametrize("mode", ["SR", "sr", "ARAM", "ARENA", "BRAWL", "", "unknown-mode"])
def test_mode_is_inert(mode):
    for lvl in (1, 11, 16, 18):
        assert dbt.squishy_carry_target(mode, lvl) == dbt.squishy_carry_target("SR", lvl)


def test_result_is_a_fresh_dict_per_call():
    a = dbt.squishy_carry_target("SR", 16)
    a["target_armor"] = -1.0
    assert dbt.squishy_carry_target("SR", 16)["target_armor"] == 70.0


@pytest.mark.parametrize(
    "bad, exc",
    [(None, TypeError), ("x", ValueError), (float("nan"), ValueError),
     (float("inf"), OverflowError), ([16], TypeError)],
)
def test_uncoercible_level_raises_like_the_rank_for_body(bad, exc):
    # Same contract as rank_for's own int(level): a level that int() cannot
    # coerce raises the same exception class, never a silent default target.
    with pytest.raises(exc):
        int(bad)
    with pytest.raises(exc):
        dbt.squishy_carry_target("SR", bad)


def test_module_import_pulls_in_no_engine_package():
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
    code = (
        "import sys; import core.ds_burst_target; "
        "print(sorted(m for m in sys.modules if m == 'agents' or m.startswith('agents.')))"
    )
    out = subprocess.run(
        [sys.executable, "-c", code], cwd=str(_REPO), capture_output=True, text=True,
        timeout=60, creationflags=flags, check=True,
    )
    assert out.stdout.strip() == "[]", out.stdout
