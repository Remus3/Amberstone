"""Chemtech Putrifier joins the anti-heal groups, and the cross-path pairs mirror (S144-P-1163).

``item_advisor.is_redundant`` drops a suggested item when the player owns
another member of one of its exclusion groups; an ``upgrade_chain`` group
spares a candidate that sits later in the chain than the owned item.
Measured on the 16.24.1 catalog after S144-P-1162:

- Chemtech Putrifier (3011) applies Wounds in its SR description and builds
  from Oblivion Orb, yet no anti-heal group named it, so with Mortal
  Reminder, Chempunk Chainsword or Morellonomicon owned it was still
  suggested as a second Wounds source, and the reverse.
- Executioner's Calling was exclusive with Morellonomicon (the AP finished
  Wounds item) but Oblivion Orb was exclusive with neither AD finished Wounds
  item (Mortal Reminder, Chempunk Chainsword): owning the Orb left both
  suggested, and owning either left the Orb suggested.

Decision (S144-P-1163, adjudicated in the lane, alternatives in the cycle
report): Putrifier joins "antiheal_finished"; a new chain
"antiheal_ap_putrifier_path" orders Oblivion Orb before Putrifier, so the
Orb still upgrades; "antiheal_executioners_vs_ap" gains Putrifier, and a new
non-chain "antiheal_orb_vs_ad" mirrors it (Oblivion Orb against Mortal
Reminder and Chempunk Chainsword). Executioner's Calling against Oblivion
Orb (two components) stays unpaired, as it was. Truth is the current DS
patch catalog.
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
_PUTRIFIER = "Chemtech Putrifier"


def _catalog() -> dict:
    patch = (ROOT / "data/daemon_slayer/current.txt").read_text(
        encoding="utf-8").strip()
    path = ROOT / f"data/daemon_slayer/{patch}/items.json"
    if not path.exists():
        pytest.skip(f"no items.json for {patch}")
    data = json.loads(path.read_text(encoding="utf-8"))
    return {k: v for k, v in data.get("data", data).items()
            if isinstance(v, dict)}


def _groups() -> dict:
    return json.loads(_EXCLUSIONS.read_text(encoding="utf-8"))


@pytest.fixture
def fresh_exclusions(monkeypatch):
    monkeypatch.setattr(ia, "_EXCLUSIONS_CACHE", None)


def test_every_sr_wounds_item_sits_in_an_antiheal_group():
    """Every SR item whose catalog text applies Wounds is grouped, Thornmail
    and Bramble Vest included (their chain is "antiheal_tank")."""
    sr_wounds = {it["name"] for it in _catalog().values()
                 if (it.get("maps") or {}).get("11")
                 and _WOUNDS.search(it.get("description") or "")}
    # Anchor: an empty walk would pass vacuously.
    assert {_EXEC, _MORTAL, _CHEMPUNK, _MORELLO, _ORB, _PUTRIFIER} <= sr_wounds
    named = {n for k, g in _groups().items() if k.startswith("antiheal_")
             for n in g["items"]}
    assert not sorted(sr_wounds - named), sorted(sr_wounds - named)


def test_putrifier_is_a_finished_wounds_item_built_from_the_orb():
    catalog = _catalog()
    by_name = {it["name"]: k for k, it in catalog.items()
               if (it.get("maps") or {}).get("11")}
    assert by_name[_ORB] in catalog[by_name[_PUTRIFIER]].get("from", [])
    groups = _groups()
    assert _PUTRIFIER in groups["antiheal_finished"]["items"]
    chain = groups["antiheal_ap_putrifier_path"]
    assert chain.get("upgrade_chain") is True
    assert chain["items"] == [_ORB, _PUTRIFIER]


@pytest.mark.parametrize(("owned", "cand"), [
    (_ORB, _PUTRIFIER),
    (_ORB, _MORELLO),
    (_EXEC, _MORTAL),
    (_EXEC, _CHEMPUNK),
    # Two components stay unpaired, as before this slice.
    (_EXEC, _ORB),
    (_ORB, _EXEC),
])
def test_an_upgrade_or_a_component_pair_is_not_redundant(
        fresh_exclusions, owned, cand):
    assert ia.is_redundant(cand, [owned]) == (False, "")


@pytest.mark.parametrize(("owned", "cand"), [
    (_PUTRIFIER, _MORELLO),
    (_MORELLO, _PUTRIFIER),
    (_PUTRIFIER, _MORTAL),
    (_MORTAL, _PUTRIFIER),
    (_PUTRIFIER, _CHEMPUNK),
    (_CHEMPUNK, _PUTRIFIER),
    (_PUTRIFIER, _ORB),
    (_PUTRIFIER, _EXEC),
    (_EXEC, _PUTRIFIER),
    (_ORB, _MORTAL),
    (_MORTAL, _ORB),
    (_ORB, _CHEMPUNK),
    (_CHEMPUNK, _ORB),
])
def test_a_second_wounds_source_is_redundant(fresh_exclusions, owned, cand):
    redundant, why = ia.is_redundant(cand, [owned])
    assert redundant, (owned, cand)
    assert why.endswith(f"owned {owned.lower()}"), why
