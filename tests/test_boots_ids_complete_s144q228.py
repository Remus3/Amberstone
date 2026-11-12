"""S144-Q-228 (S144-R-34 (a)): every buyable boot is a known boots id.

``core/build_order._BOOTS_IDS`` is the owned-boots scan of
``plan_build_order`` (``boots_already_owned``): a player who holds an id
missing from it gets a SECOND pair of boots injected into the plan. The
hand-kept set listed Gluttonous Greaves' upgrade (3168 Immortal Path) but
not Gluttonous Greaves itself (3008), nor the Arena mirrors 223008
(Gluttonous) and 223005 (Ghostcrawlers), nor the detect-only 3005.
``core/personal_build_wr._BOOTS_IDS`` (the ``_is_core`` boots pass) missed
3008 / 223008 and every tier-3 id, so those fell back to the 2000-gold
legendary floor and were dropped as components.

The guard reads the CURRENT patch catalog (``data/daemon_slayer/current.txt``
-> ``items.json``) and requires every completed boot that is buyable on
map 11, 12 or 30 to be in both sets. "Completed boot" = the ``Boots`` tag or
a recipe through 1001, the same dual path as
``core/build_planner/replan.is_boots``, minus 1001 itself: holding the
tier-1 Boots must still let the planner recommend a tier-2 pair.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from core import build_order, personal_build_wr
from core.build_order import _BOOTS_IDS, _BOOTS_NAMES, plan_build_order

_ROOT = Path(__file__).resolve().parent.parent
_DS = _ROOT / "data" / "daemon_slayer"
_BASE_BOOTS = "1001"
_MAPS = ("11", "12", "30")


def _catalog() -> dict:
    patch = (_DS / "current.txt").read_text(encoding="utf-8").strip()
    raw = json.loads((_DS / patch / "items.json").read_text(encoding="utf-8"))
    return raw.get("data", raw)


def _reaches_base_boots(items: dict, iid: str) -> bool:
    seen: set[str] = set()
    work = [iid]
    while work:
        for comp in items.get(work.pop(), {}).get("from") or ():
            if comp == _BASE_BOOTS:
                return True
            if comp not in seen:
                seen.add(comp)
                work.append(comp)
    return False


def _buyable_completed_boots() -> dict[str, str]:
    items = _catalog()
    out: dict[str, str] = {}
    for iid, entry in items.items():
        if iid == _BASE_BOOTS:
            continue
        if not ("Boots" in (entry.get("tags") or ())
                or _reaches_base_boots(items, iid)):
            continue
        gold = entry.get("gold") or {}
        if not gold.get("purchasable") or entry.get("inStore") is False:
            continue
        maps = entry.get("maps") or {}
        if any(maps.get(m) for m in _MAPS):
            out[iid] = entry.get("name", "")
    return out


class _FakeRanker:
    """One ranked non-boots row per call, as tests/test_build_order_boots.py."""

    _CATALOG = (
        ("3094", "Rapid Firecannon", 60.0),
        ("6672", "Kraken Slayer", 55.0),
        ("3031", "Infinity Edge", 52.0),
        ("3036", "Lord Dominik's", 48.0),
        ("3072", "Bloodthirster", 45.0),
        ("3026", "Guardian Angel", 40.0),
        ("6676", "The Collector", 38.0),
    )

    def __call__(self, champion, archetype, **kw):
        taken = set(kw.get("item_ids") or ())
        rows = [
            {"item_id": iid, "item_name": name, "delta": delta, "gold": 3000,
             "shares_dead_unique": False, "unique_passive_key": ""}
            for iid, name, delta in self._CATALOG if iid not in taken
        ]
        return {"scorer": "dps", "ranked": rows}


def _boots_in_plan(owned: list[str], mode: str) -> list[str]:
    out = plan_build_order(
        "Jinx", "carry", level=11, owned_item_ids=owned, mode=mode,
        slots=6, rank_fn=_FakeRanker(),
    )
    return [s.item_id for s in out.order if s.item_id in _BOOTS_IDS]


def test_the_catalog_walk_finds_the_known_boots():
    # Anchor: an empty or broken walk must not pass the coverage guards.
    found = _buyable_completed_boots()
    for iid in ("3006", "3047", "3111", "3008", "223006", "223008"):
        assert iid in found
    assert _BASE_BOOTS not in found


@pytest.mark.parametrize("owned, mode", [
    (["3008"], "SR"),
    (["3008"], "ARAM"),
    (["223008"], "CHERRY"),
    (["223005"], "CHERRY"),
])
def test_owned_gluttonous_or_ghostcrawlers_gets_no_second_boots(owned, mode):
    assert _boots_in_plan(owned, mode) == []


def test_owned_tier1_boots_still_gets_a_tier2_pair():
    assert len(_boots_in_plan([_BASE_BOOTS], "SR")) == 1


def test_build_order_boots_ids_cover_every_buyable_boot():
    missing = sorted(set(_buyable_completed_boots()) - build_order._BOOTS_IDS)
    assert missing == []


def test_personal_build_wr_boots_ids_cover_every_buyable_boot():
    missing = sorted(
        set(_buyable_completed_boots()) - personal_build_wr._BOOTS_IDS
    )
    assert missing == []


def test_personal_build_wr_boots_ids_hold_every_build_order_boot():
    # Lock-step: an id the planner treats as owned boots is boots to the
    # personal-build tally too (rune-granted and detect-only forms included).
    missing = sorted(build_order._BOOTS_IDS - personal_build_wr._BOOTS_IDS)
    assert missing == []


def test_every_boots_id_has_its_catalog_name():
    items = _catalog()
    unnamed = sorted(i for i in _BOOTS_IDS if i not in _BOOTS_NAMES)
    assert unnamed == []
    wrong = sorted(
        (i, _BOOTS_NAMES[i], items[i].get("name"))
        for i in _BOOTS_IDS
        if i in items and items[i].get("name") != _BOOTS_NAMES[i]
    )
    assert wrong == []
