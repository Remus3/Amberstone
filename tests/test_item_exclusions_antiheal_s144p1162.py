"""The anti-heal exclusion groups hold only Wounds items and never block an upgrade (S144-P-1162).

``item_advisor.is_redundant`` drops a suggested item when the player owns
another member of one of its exclusion groups; an ``upgrade_chain`` group
spares a candidate that sits later in the chain than the owned item.
Measured on the 16.24.1 catalog before this slice:

- "antiheal_ad_components" (not a chain) held Executioner's Calling and
  Chempunk Chainsword, which is built from it, so owning Executioner's made
  Chempunk read redundant. "antiheal_ap" (not a chain) held Oblivion Orb and
  Morellonomicon, built from it, so owning the Orb made Morellonomicon read
  redundant (the chain "antiheal_ap_path" already said the opposite).
- "antiheal_ap" also held Cryptbloom, and its rule said Cryptbloom provides
  anti-heal. Its 16.24.1 description applies no Wounds (Life from Death is a
  heal nova), so owning Oblivion Orb or Morellonomicon made Cryptbloom read
  redundant for nothing.

The groups now: "antiheal_finished" holds the three finished Wounds items,
which exclude each other; each component reaches its own upgrade through a
chain ("antiheal_ad_path", the new "antiheal_ad_chempunk_path",
"antiheal_ap_path"); "antiheal_executioners_vs_ap" keeps the one
cross-path pair the old groups held (Executioner's Calling and
Morellonomicon). "antiheal_ap" goes. Truth is the current DS patch catalog.
S144-P-1163 later added Chemtech Putrifier as a fourth finished item, its
Oblivion Orb chain and the mirrored Orb-against-AD pairs
(tests/test_item_exclusions_putrifier_s144p1163.py).
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

import item_advisor as ia

ROOT = Path(__file__).resolve().parents[1]
_EXCLUSIONS = ROOT / "data" / "item_exclusions.json"
_WOUNDS = re.compile(r"\bWounds\b")

_EXEC = "Executioner's Calling"
_MORTAL = "Mortal Reminder"
_CHEMPUNK = "Chempunk Chainsword"
_MORELLO = "Morellonomicon"
_ORB = "Oblivion Orb"
_CRYPTBLOOM = "Cryptbloom"


def _catalog() -> dict:
    patch = (ROOT / "data/daemon_slayer/current.txt").read_text(
        encoding="utf-8").strip()
    path = ROOT / f"data/daemon_slayer/{patch}/items.json"
    if not path.exists():
        pytest.skip(f"no items.json for {patch}")
    data = json.loads(path.read_text(encoding="utf-8"))
    return {k: v for k, v in data.get("data", data).items()
            if isinstance(v, dict)}


def _antiheal_groups() -> dict:
    raw = json.loads(_EXCLUSIONS.read_text(encoding="utf-8"))
    return {k: v for k, v in raw.items() if k.startswith("antiheal_")}


def _sr_descriptions(items: dict) -> dict:
    """Every SR (map 11) description per item name; a name can carry several ids."""
    out: dict = {}
    for it in items.values():
        if (it.get("maps") or {}).get("11"):
            out.setdefault(it["name"], []).append(it.get("description") or "")
    return out


@pytest.fixture
def fresh_exclusions(monkeypatch):
    monkeypatch.setattr(ia, "_EXCLUSIONS_CACHE", None)


def test_every_antiheal_group_item_applies_wounds():
    desc = _sr_descriptions(_catalog())
    groups = _antiheal_groups()
    named = {n for g in groups.values() for n in g["items"]}
    # Anchor: an empty group set would pass vacuously.
    assert {_EXEC, _MORTAL, _CHEMPUNK, _MORELLO, _ORB} <= named
    missing = sorted(n for n in named if n not in desc)
    assert not missing, f"anti-heal group names no SR item: {missing}"
    dry = sorted(n for n in named
                 if not any(_WOUNDS.search(d) for d in desc[n]))
    assert not dry, f"anti-heal group item applies no Wounds: {dry}"


def test_the_wounds_check_rejects_cryptbloom():
    """Self-check: the catalog text the guard reads really lacks Wounds."""
    desc = _sr_descriptions(_catalog())[_CRYPTBLOOM]
    assert desc and not any(_WOUNDS.search(d) for d in desc)
    assert any(_WOUNDS.search(d) for d in _sr_descriptions(_catalog())[_MORELLO])


def test_no_antiheal_rule_text_credits_cryptbloom():
    for key, group in _antiheal_groups().items():
        assert _CRYPTBLOOM not in group.get("rule", ""), key


@pytest.mark.parametrize(("owned", "cand"), [
    (_EXEC, _CHEMPUNK),
    (_EXEC, _MORTAL),
    (_ORB, _MORELLO),
    (_ORB, _CRYPTBLOOM),
    (_MORELLO, _CRYPTBLOOM),
])
def test_an_upgrade_or_a_non_wounds_item_is_not_redundant(
        fresh_exclusions, owned, cand):
    assert ia.is_redundant(cand, [owned]) == (False, "")


@pytest.mark.parametrize(("owned", "cand"), [
    (_MORTAL, _CHEMPUNK),
    (_CHEMPUNK, _MORTAL),
    (_CHEMPUNK, _MORELLO),
    (_MORELLO, _MORTAL),
    (_MORTAL, _EXEC),
    (_CHEMPUNK, _EXEC),
    (_MORELLO, _ORB),
    (_MORELLO, _EXEC),
    (_EXEC, _MORELLO),
])
def test_a_second_wounds_source_stays_redundant(fresh_exclusions, owned,
                                                cand):
    redundant, why = ia.is_redundant(cand, [owned])
    assert redundant, (owned, cand)
    assert why.endswith(f"owned {owned.lower()}"), why
