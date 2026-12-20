"""S144-D-672..676: sidecar counts in DS engine prose match the live data.

``missile`` said 416 spells carry a missile speed (427 now); the sub-missile
accessor said 91 and 52 (120 and 67); the CC-tag accessor said 174 and 12 (181
and 5) and named Ornn R as a swap spell, which it no longer is. The recharge
ledger said the wiki fills in 19 abilities CommunityDragon misses: it fills in
none, because the one slot CommunityDragon lacks is a bare number the accessor
refuses. The augment comments counted 220 augments (225). The cone sentinel
counts were right and unguarded. Every expected value comes from the live
snapshot.
"""
from __future__ import annotations

import collections
import functools
import re
from collections.abc import Iterator

import pytest

from agents.daemon_slayer import augments, geometry, missile, recharge_ledger
from agents.daemon_slayer.data_loader import DataSnapshot
from tests.test_ds_cc_reader_prose_s144d646 import _ENGINE, _calls, _doc, _prose

_HARD = "Trait_ImmobilizingCCSpell"
_SWAP = "Trait_SwapsIntoImmobilizingCCSpell"


@functools.cache
def _snapshot() -> DataSnapshot:
    return DataSnapshot.load()


def _slots() -> Iterator[tuple[str, str]]:
    for champion, row in _snapshot().cdragon_spell_stats.items():
        for slot in row["spells"]:
            yield champion, slot


def test_the_sidecar_population_is_not_empty() -> None:
    assert len(list(_slots())) > 4 * 150


# ---------------- S144-D-672: missile speeds and cone sentinels ----------------


def test_missile_doc_states_the_live_speed_count() -> None:
    count = sum(_snapshot().spell_missile_speed(c, s) is not None for c, s in _slots())
    assert re.findall(r"missile_speed \((\d+) spells at ([\d.]+)\)", _doc(missile)) == [
        (str(count), _snapshot().patch)
    ]


def _cones() -> tuple[int, int, int]:
    """(spells at the 100 sentinel, spells at 0, spells with a real cone length)."""
    values = [(_snapshot().spell_geometry(c, s) or {}).get("cone_distance") for c, s in _slots()]
    tally = collections.Counter(v for v in values if v is not None)
    assert missile._CONE_DISTANCE_SENTINELS == geometry._CONE_DISTANCE_SENTINELS == {0.0, 100.0}  # noqa: SLF001
    return tally[100.0], tally[0.0], sum(n for v, n in tally.items() if v not in (0.0, 100.0))


@pytest.mark.parametrize("module", ["missile", "geometry"])
def test_cone_sentinel_comment_states_the_live_split(module: str) -> None:
    written = re.findall(
        r"At ([\d.]+) cone_distance=100\.0 appears (\d+) times (?:\+|and) 0\.0 (\d+) times.{0,30}?(?:vs|versus) (\d+) spells with a real",
        _prose(f"{_ENGINE}/{module}.py"),
    )
    assert written == [(_snapshot().patch, *map(str, _cones()))]


def test_distance_helper_states_the_live_sentinel_count() -> None:
    doc = _doc(missile._distance_from_geometry)  # noqa: SLF001
    assert re.findall(r"travel time on (\S+) spells", doc) == [str(_cones()[0])]


# ---------------- S144-D-673: second-phase missile speeds ----------------


def test_sub_missile_doc_states_the_live_counts_and_examples() -> None:
    snap = _snapshot()
    doc = _doc(DataSnapshot.spell_sub_missile_speed)
    subs = {k: v for k in _slots() if (v := snap.spell_sub_missile_speed(*k)) is not None}
    differ = sum(v != snap.spell_missile_speed(*k) for k, v in subs.items())
    written = re.findall(r"At patch ([\d.]+), (\d+) spells carry a numeric value and (\d+) of those differ", doc)
    assert written == [(snap.patch, str(len(subs)), str(differ))]
    for champion, slot, pattern in (
        ("Caitlyn", "R", r"Caitlyn R primary (\d+) vs return (\d+)"),
        ("Jinx", "W", r"Jinx W (\d+) vs (\d+)"),
    ):
        pair = (f"{snap.spell_missile_speed(champion, slot):.0f}", f"{subs[champion, slot]:.0f}")
        assert re.findall(pattern, doc) == [pair]


# ---------------- S144-D-674: CC trait tags ----------------


def test_cc_tag_doc_states_the_live_counts_and_examples() -> None:
    snap = _snapshot()
    doc = _doc(DataSnapshot.spell_cc_tags)
    tagged: dict[str, set[str]] = collections.defaultdict(set)
    for champion, slot in _slots():
        for tag in snap.spell_cc_tags(champion, slot):
            tagged[tag].add(f"{champion} {slot}")
    assert set(tagged) == {_HARD, _SWAP}
    assert re.findall(r"strings appear at patch ([\d.]+):", doc) == [snap.patch]
    for tag in (_HARD, _SWAP):
        written = re.findall(rf'"{tag}"`` \((\d+) spells - [^)]*?e\.g\. ([^)]+)\)', doc)
        assert len(written) == 1, tag
        count, examples = written[0]
        assert int(count) == len(tagged[tag])
        named = examples.split(", ")
        assert len(named) == 3
        assert set(named) <= tagged[tag]


# ---------------- S144-D-675: where a recharge comes from ----------------


def _wiki_recharge() -> dict[tuple[str, str], bool]:
    """(champion, slot) with a wiki rank value -> whether ``ability_recharge`` returns it."""
    rows = _snapshot().wiki_ability_stats
    return {
        (row["apiname"], row["slot"]): _snapshot().ability_recharge(row["apiname"], title.split("/", 1)[1]) is not None
        for title, row in rows.items()
        if row.get("recharge_ranks") is not None
    }


def test_recharge_doc_states_the_live_source_coverage() -> None:
    doc = _doc(recharge_ledger)
    ammo = {k for k in _slots() if _snapshot().spell_ammo(*k)}
    assert re.findall(r"authoritative: (\d+) slots on (\d+) champions", doc) == [
        (str(len(ammo)), str(len({c for c, _ in ammo})))
    ]
    wiki = _wiki_recharge()
    read = {k for k, returned in wiki.items() if returned}
    written = re.findall(r"At ([\d.]+) it returns a per-rank list for (\d+) slots, all of which CDragon has", doc)
    assert written == [(_snapshot().patch, str(len(read)))]
    assert read <= ammo
    assert sorted(set(wiki) - ammo) == [("Taric", "Q")]
    assert "Taric Q, the one slot CDragon lacks, is a bare number the accessor refuses" in doc


def test_recharge_doc_says_no_production_caller_reaches_the_wiki() -> None:
    callers = [kw for calls in _calls().values() for name, kw in calls if name == "compute_recharge_ledger"]
    assert callers
    assert not any("ability_name" in kw for kw in callers)
    assert "No production caller passes ability_name" in _doc(recharge_ledger)


def test_the_ability_name_example_names_its_own_slot() -> None:
    doc = _doc(recharge_ledger.compute_recharge_ledger)
    assert re.findall(r'Example: "Void Rift" for Vel\'Koz (\w)\.', doc) == [
        _snapshot().wiki_ability_stats["Vel'Koz/Void Rift"]["slot"]
    ]


# ---------------- S144-D-676: augment calculations ----------------


def test_augment_prose_states_the_live_counts() -> None:
    rows = _snapshot().arena_augments_by_id
    total, filled = len(rows), sum(bool(r.get("calculations")) for r in rows.values())
    assert total > filled > 0
    prose = _prose(f"{_ENGINE}/augments.py")
    assert re.findall(r"(\d+)/(\d+) augments ship non-empty calculations as of cdragon ([\d.]+)\.", prose) == [
        (str(filled), str(total), _snapshot().patch)
    ]
    overlays = set(augments._AUGMENT_STAT_OVERLAYS)  # noqa: SLF001
    assert overlays <= set(_snapshot().arena_augments_by_api)
    written = re.findall(r"source of truth for (\d+)/(\d+) augments; (\d+)/(\d+) ship empty calculations", prose)
    assert written == [(str(len(overlays)), str(total), str(total - filled), str(total))]
