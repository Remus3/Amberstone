"""S144-D-667..671: measured counts in DS engine docstrings match the live data.

``ability_hps`` said 24 champions carry split ARAM heal / shield multipliers "at
16.10.1+"; it is 23 now. The wiki damage registry said the two CommunityDragon
sidecars cover 9 and 13 champions and the wiki sidecar holds no ``leveling``
text; they cover 171 each, and the text has been captured since RM-95b B2. The
AD-axis term kept Vayne Q's pre-16.24 ratio, counted one champion too many in
the dual-scaling set and one TRUE row too few. The mode-split count in
``matchup`` and the lifeline census were right and unguarded. Every expected
value comes from the engine or the live snapshot.
"""
from __future__ import annotations

import functools
import json
import re

import pytest

from agents.daemon_slayer import (
    _ability_wiki_damage_registry,
    _ad_axis_ability,
    _lifeline_target_shield,
    ability_hps,
    matchup,
)
from agents.daemon_slayer._effects_data import ITEM_EFFECTS
from agents.daemon_slayer.ability_dps import AbilitySpellDps, compute_ability_dps
from agents.daemon_slayer.data_loader import DataSnapshot
from agents.daemon_slayer.hps import _aram_heal_shield_modifiers
from agents.daemon_slayer.tests import (
    test_ad_axis_dual_scaling_split_rm36 as split_tests,
)
from agents.daemon_slayer.tests import test_kit_axis_ap_scaling_guard as guard_tests
from tests.test_ds_cc_reader_prose_s144d646 import _ENGINE, _ROOT, _doc, _prose

# Keep pytest from collecting the two imported modules' names as tests.
_SPLIT_DOC = _doc(split_tests)
_GUARD_DOC = _doc(guard_tests)
_AXIS = f"{_ENGINE}/_ad_axis_ability.py"


@functools.cache
def _snapshot() -> DataSnapshot:
    return DataSnapshot.load()


def _roster() -> int:
    return len(_snapshot().champions)


def _sidecar(name: str) -> dict:
    data = _ROOT / "data" / "daemon_slayer"
    patch = (data / "current.txt").read_text(encoding="utf-8").strip()
    return json.loads((data / patch / name).read_text(encoding="utf-8"))


@functools.cache
def _rows() -> dict[tuple[str, str], AbilitySpellDps]:
    """Every per-spell row at the state the AD-axis docs name: level 16, tanky, no items."""
    rows = {
        (cid, row.key): row
        for cid in _snapshot().champions
        for row in compute_ability_dps(_snapshot(), cid, split_tests.LEVEL, [], mode="SR", **split_tests.TARGET).per_spell
    }
    assert len(rows) > 4 * 150
    return rows


# ---------------- S144-D-667: split ARAM heal / shield multipliers ----------------


def test_ability_hps_states_the_live_split_count() -> None:
    pairs = [_aram_heal_shield_modifiers(_snapshot(), cid, "ARAM") for cid in _snapshot().champions]
    split = sum(heal != shield for heal, shield in pairs)
    written = re.findall(r"(\d+) of (\d+) champions carry split values", _doc(ability_hps))
    assert written == [(str(split), str(_roster()))]
    assert "24 champs" not in _doc(ability_hps)


# ---------------- S144-D-668: what the sidecars hold for Locke and Zaahen ----------------


def test_registry_doc_states_the_live_sidecar_coverage() -> None:
    counts = {_sidecar(f"cdragon_{n}.json")["_champ_count"] for n in ("ability_ratios", "spell_stats")}
    assert len(counts) == 1
    written = re.findall(r"cover (\d+) champions each - neither includes them", _doc(_ability_wiki_damage_registry))
    assert written == [str(counts.pop())]


def test_registry_doc_says_the_wiki_sidecar_has_leveling_but_not_these_two() -> None:
    sidecar = _sidecar("wiki_ability_stats.json")
    abilities = sidecar["abilities"]
    with_text = sum(any(k.startswith("leveling") for k in row) for row in abilities.values())
    assert with_text == sidecar["_with_leveling"] > 0
    owners = {row["apiname"] for row in abilities.values()}
    assert len(owners) > 150
    assert not owners & set(_ability_wiki_damage_registry.WIKI_ABILITY_DAMAGE_CHAMPIONS)
    doc = _doc(_ability_wiki_damage_registry)
    assert "key for ANY champion" not in doc
    assert re.findall(r"``leveling`` text for (\d+) of its (\d+) abilities", doc) == [
        (str(with_text), str(len(abilities)))
    ]


# ---------------- S144-D-669: the AD-axis term ----------------


def _dual_rows() -> list[tuple[str, str]]:
    return [k for k, row in _rows().items() if _ad_axis_ability._dual_scaling_ad_share(row) > 0]  # noqa: SLF001


@pytest.mark.parametrize("prose", [_prose(_AXIS), _SPLIT_DOC], ids=["engine", "split_tests"])
def test_the_dual_scaling_population_is_live(prose: str) -> None:
    dual = _dual_rows()
    written = re.findall(r"(\d+) PHYSICAL dual-scaling rows across (\d+) champions", prose)
    assert written == [(str(len(dual)), str(len({cid for cid, _ in dual})))]


def test_the_engine_states_the_live_true_row_counts() -> None:
    true = [row for row in _rows().values() if (row.damage_type or "").upper() == "TRUE"]
    scaling = [row for row in true if row.ap_pct_sum > 0]
    written = re.findall(r"there are (\d+) TRUE rows \(Yone E scores 0\.0\) and (\d+) of them DO scale", _prose(_AXIS))
    assert written == [(str(len(true)), str(len(scaling)))]
    yone = _rows()["Yone", "E"]
    assert (yone.damage_type, yone.dps) == ("TRUE", 0.0)
    assert [row for row in true if row.dps == 0.0] == [yone]


@pytest.mark.parametrize(
    ("champion", "key", "prose", "pattern"),
    [
        ("Ezreal", "Q", _prose(_AXIS), r"share is ([\d.]+) for Ezreal Q"),
        ("Vayne", "Q", _prose(_AXIS), r"and ([\d.]+) for Vayne Q Tumble"),
        ("Vayne", "Q", _SPLIT_DOC, r"so she takes a ([\d.]+) share"),
        ("Pantheon", "Q", _SPLIT_DOC, r"Pantheon Q \(share ([\d.]+)\)"),
    ],
)
def test_a_written_share_is_the_rows_own(champion: str, key: str, prose: str, pattern: str) -> None:
    share = _ad_axis_ability._dual_scaling_ad_share(_rows()[champion, key])  # noqa: SLF001
    assert re.findall(pattern, prose) == [f"{share:.4f}"]


def test_the_three_largest_shares_are_the_ones_named() -> None:
    ranked = sorted(_dual_rows(), key=lambda k: -_ad_axis_ability._dual_scaling_ad_share(_rows()[k]))  # noqa: SLF001
    shares = [f"{_ad_axis_ability._dual_scaling_ad_share(_rows()[k]):.4f}" for k in ranked[:3]]  # noqa: SLF001
    start = _SPLIT_DOC.index("The largest are")
    sentence = _SPLIT_DOC[start : _SPLIT_DOC.index("VAYNE Q TUMBLE", start)]
    assert re.findall(r"0\.\d{4}", sentence) == shares
    for (champion, key) in ranked[:3]:
        assert re.search(rf"{champion[:4]}\w*(?: \w+)? {key} \(", sentence), (champion, key)


@pytest.mark.parametrize("prose", [_prose(_AXIS), _SPLIT_DOC, _GUARD_DOC], ids=["engine", "split_tests", "guard_tests"])
def test_tumble_ratio_range_sums_to_the_live_row(prose: str) -> None:
    ranges = re.findall(r"``total_ad_pct`` \(?(\d+)\.\.(\d+)", prose)
    assert len(ranges) == 1
    low, high = map(int, ranges[0])
    assert (low + high) / 2 * 5 == pytest.approx(_rows()["Vayne", "Q"].ad_pct_sum)


def test_the_split_doc_states_tumbles_live_sums_and_dps() -> None:
    row = _rows()["Vayne", "Q"]
    assert f"(sums {row.ad_pct_sum:.1f} AD / {row.ap_pct_sum:.1f} AP)" in _SPLIT_DOC
    assert f"share of her {row.dps:.4f} dps" in _SPLIT_DOC


# ---------------- S144-D-670: the per-mode cast-rate split ----------------


def test_matchup_states_how_many_champions_differ_by_mode() -> None:
    def total(cid: str, mode: str) -> float:
        return compute_ability_dps(_snapshot(), cid, 2, mode=mode).total_ability_dps

    differ = sum(total(cid, "SR") != total(cid, "ARENA") for cid in _snapshot().champions)
    written = re.findall(r"DOES differ by mode \((\d+) of (\d+) champions at level 2 itemless\)", _doc(matchup))
    assert written == [(str(differ), str(_roster()))]


# ---------------- S144-D-671: the lifeline family census ----------------


def test_the_lifeline_comment_states_the_live_family() -> None:
    family = {iid: e for iid, e in ITEM_EFFECTS.items() if e.unique_passive_key == "lifeline"}
    shielded = {iid for iid, e in family.items() if e.shield is not None}
    prose = _prose(f"{_ENGINE}/_lifeline_target_shield.py")
    written = re.findall(
        r"family is (\d+) items today .{0,40}?: (\d+) carry an ItemShield, and (\d+) - Protoplasm Harness (\d+) / (\d+) -", prose
    )
    bare = sorted(set(family) - shielded, key=int)
    assert written == [(str(len(family)), str(len(shielded)), str(len(bare)), *bare)]
    assert set(_lifeline_target_shield.LIFELINE_ITEM_IDS) <= shielded
