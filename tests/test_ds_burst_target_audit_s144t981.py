"""True-audit characterization + drift guards for core/ds_burst_target.py.

S144-T-981 (lane 8, true-audit cycle 336). ``squishy_carry_target`` feeds the
live per-tick carry ranking (``core.daemon_slayer_client
.rank_for_primary_archetype``, the L4 squishy-carry swap) and had NO direct
test: the only coverage was the dispatcher's ``assertLess(target_armor, 120)``
and the golden growth-curve parity in ``tests/test_math_core_golden.py``. Every
number the module docstring states was hand-typed with nothing pinning it to
its source. These tests pin each docstring claim to a measured value:

* the level 1 row, which no timeline holds, is the 19-champion set means from the
  DDragon 16.13.1 ``champions.json`` the docstring cites;
* every axis rises with the level, the clamp is [1, 18], and a fractional
  level truncates exactly as the caller's ``rank_for`` body does (``int(level)``),
  so for any level in [1, 18] the swapped target and the request level describe the
  same level (outside that range rank_for sends the raw int while the target clamps);
* the full target at levels between and beyond the measured rows (S144-R-191; the
  measured rows themselves are in ``test_measured_enemy_stats_s144r191_r192.py``);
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


def test_level_one_is_the_set_mean_of_ddragon_16_13_1():
    data = json.loads(_DDRAGON_16_13_1.read_text(encoding="utf-8"))["data"]
    missing = [c for c in _SQUISHY_SET if c not in data]
    assert missing == [], f"squishy set champions absent from DDragon 16.13.1: {missing}"
    stats = [data[c]["stats"] for c in _SQUISHY_SET]
    means = [round(sum(float(s[k]) for s in stats) / len(stats), 1) for k in ("armor", "spellblock", "hp")]
    assert dbt.squishy_carry_target("SR", 1) == dict(zip(_KEYS, (*means, 0.0)))


# Rows between the measured levels 9 / 11 / 14 / 16, and beyond them. The former
# target read 32.8 / 53.6 / 57.5 / 78.9 armor at levels 6 / 12 / 13 / 18.
@pytest.mark.parametrize(
    ("level", "expected"),
    [
        (6, (45.8, 36.2, 1164.2, 124.4)),
        (12, (76.0, 46.3, 1890.3, 265.3)),
        (13, (82.0, 48.7, 2029.7, 289.7)),
        (18, (122.0, 65.0, 2753.0, 396.0)),
    ],
)
def test_full_target_golden_between_the_measured_levels(level, expected):
    assert dbt.squishy_carry_target("SR", level) == dict(zip(_KEYS, expected))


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


def test_every_axis_rises_with_the_level():
    rows = [dbt.squishy_carry_target("SR", lvl) for lvl in range(1, 19)]
    for key in _KEYS:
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


@pytest.mark.parametrize(("frac", "whole"), [(11.9, 11), (11.1, 11), (16.99, 16), (1.5, 1)])
def test_fractional_level_truncates_like_the_rank_for_body(frac, whole):
    # rank_for sends "level": int(level) (core/daemon_slayer_client.py rank_for
    # body), so the swapped target must describe the same truncated level, not
    # a rounded one.
    assert int(frac) == whole
    assert dbt.squishy_carry_target("SR", frac) == dbt.squishy_carry_target("SR", whole)


@pytest.mark.parametrize("mode", ["SR", "sr", "ARAM", "ARENA", "BRAWL", "", "unknown-mode"])
def test_mode_is_inert(mode):
    for lvl in (1, 11, 16, 18):
        assert dbt.squishy_carry_target(mode, lvl) == dbt.squishy_carry_target("SR", lvl)


def test_result_is_a_fresh_dict_per_call():
    a = dbt.squishy_carry_target("SR", 16)
    a["target_armor"] = -1.0
    assert dbt.squishy_carry_target("SR", 16)["target_armor"] == 105.0


@pytest.mark.parametrize(
    ("bad", "exc"),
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
