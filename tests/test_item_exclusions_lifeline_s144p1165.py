"""Every SR Lifeline item excludes every other one (S144-P-1165).

``item_advisor.is_redundant`` drops a suggested item when the player owns
another member of one of its exclusion groups; an ``upgrade_chain`` group
spares a candidate that sits later in the chain than the owned item, and a
recipe part counts only when the hand ITEMS / COMPONENTS tables name it.
Measured on the 16.24.1 catalog: six SR items carry the Lifeline passive in
their description (Hexdrinker, Maw of Malmortius, Sterak's Gage, Immortal
Shieldbow, Seraph's Embrace, Protoplasm Harness) - the same SR set the DS
engine dedups under ``unique_passive_key="lifeline"`` - yet "lifeline_passive"
named only Maw and Sterak's. Owning Sterak's left Immortal Shieldbow,
Protoplasm Harness and Hexdrinker suggested as a second Lifeline, and the
reverse.

Decision (S144-P-1165, adjudicated in the lane, alternatives in the cycle
report): "lifeline_passive" holds every SR Lifeline item except Hexdrinker,
and a new non-chain "lifeline_hexdrinker_vs_others" holds Hexdrinker against
every one except Maw. Hexdrinker stays out of "lifeline_passive" because the
hand tables carry no Maw recipe, so a non-chain group holding both would block
the Hexdrinker -> Maw upgrade that "lifeline_upgrade" allows. Truth is the
current DS patch catalog.
"""
from __future__ import annotations

import itertools
import json
import re
from pathlib import Path

import pytest

import item_advisor as ia

ROOT = Path(__file__).resolve().parents[1]
_EXCLUSIONS = ROOT / "data" / "item_exclusions.json"
_LIFELINE = re.compile(r"\bLifeline\b")

_HEX = "Hexdrinker"
_MAW = "Maw of Malmortius"
_STERAKS = "Sterak's Gage"
_SHIELDBOW = "Immortal Shieldbow"
_SERAPHS = "Seraph's Embrace"
_HARNESS = "Protoplasm Harness"


def _catalog() -> dict:
    patch = (ROOT / "data/daemon_slayer/current.txt").read_text(
        encoding="utf-8").strip()
    path = ROOT / f"data/daemon_slayer/{patch}/items.json"
    if not path.exists():
        pytest.skip(f"no items.json for {patch}")
    data = json.loads(path.read_text(encoding="utf-8"))
    return {k: v for k, v in data.get("data", data).items()
            if isinstance(v, dict)}


def _sr_lifeline() -> set:
    found = {it["name"] for it in _catalog().values()
             if (it.get("maps") or {}).get("11")
             and _LIFELINE.search(it.get("description") or "")}
    # Anchor: an empty walk would make every check below vacuous.
    assert {_HEX, _MAW, _STERAKS, _SHIELDBOW} <= found, found
    return found


def _groups() -> dict:
    return json.loads(_EXCLUSIONS.read_text(encoding="utf-8"))


@pytest.fixture
def fresh_exclusions(monkeypatch):
    monkeypatch.setattr(ia, "_EXCLUSIONS_CACHE", None)


def test_lifeline_passive_is_every_sr_lifeline_item_but_hexdrinker():
    group = _groups()["lifeline_passive"]
    assert not group.get("upgrade_chain")
    assert set(group["items"]) == _sr_lifeline() - {_HEX}


def test_hexdrinker_group_is_every_sr_lifeline_item_but_maw():
    group = _groups()["lifeline_hexdrinker_vs_others"]
    assert not group.get("upgrade_chain")
    assert group["items"][0] == _HEX
    assert set(group["items"]) == _sr_lifeline() - {_MAW}


def test_hexdrinker_to_maw_stays_the_one_upgrade_chain():
    groups = _groups()
    assert groups["lifeline_upgrade"]["upgrade_chain"] is True
    assert groups["lifeline_upgrade"]["items"] == [_HEX, _MAW]
    # No hand-table recipe spares Maw, so no non-chain group may hold both.
    for key, group in groups.items():
        if key == "_meta" or group.get("upgrade_chain"):
            continue
        assert not {_HEX, _MAW} <= set(group["items"]), key


def test_hexdrinker_upgrades_into_maw(fresh_exclusions):
    assert ia.is_redundant(_MAW, [_HEX]) == (False, "")


def test_every_other_lifeline_pair_is_redundant(fresh_exclusions):
    lifeline = sorted(_sr_lifeline())
    allowed = sorted(
        (owned, cand) for owned, cand in itertools.permutations(lifeline, 2)
        if not ia.is_redundant(cand, [owned])[0])
    assert allowed == [(_HEX, _MAW)], allowed


@pytest.mark.parametrize(("owned", "cand"), [
    (_STERAKS, _SHIELDBOW),
    (_SHIELDBOW, _STERAKS),
    (_STERAKS, _HARNESS),
    (_HARNESS, _MAW),
    (_SERAPHS, _SHIELDBOW),
    (_STERAKS, _HEX),
    (_HEX, _STERAKS),
    (_MAW, _HEX),
])
def test_named_second_lifeline_reads_redundant(fresh_exclusions, owned, cand):
    redundant, why = ia.is_redundant(cand, [owned])
    assert redundant, (owned, cand)
    assert why.startswith("lifeline_"), why
    assert why.endswith(f"owned {owned.lower()}"), why


@pytest.mark.parametrize(("owned", "cand"), [
    # Bloodthirster's shield is a distinct passive (the DS engine keys it
    # apart from Lifeline), and Archangel's Staff carries no Lifeline until
    # it transforms: neither is pulled in.
    (_STERAKS, "Bloodthirster"),
    (_SHIELDBOW, "Bloodthirster"),
    (_STERAKS, "Archangel's Staff"),
])
def test_non_lifeline_items_are_not_pulled_in(fresh_exclusions, owned, cand):
    assert ia.is_redundant(cand, [owned]) == (False, "")
