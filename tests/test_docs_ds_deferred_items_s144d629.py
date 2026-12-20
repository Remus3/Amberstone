"""S144-D-629: docs/DAEMON_SLAYER.md "Permanently deferred items" holds at the live patch.

The three entries rest on DDragon `maps`, Meraki presence and the engine rows.
A patch that puts Lightning Braid on a map, ships an Arena Mejai's or models one
of the items must fail here instead of leaving the deferral standing.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from agents.daemon_slayer._effects_data import ITEM_EFFECTS

_ROOT = Path(__file__).resolve().parent.parent
_DATA = _ROOT / "data" / "daemon_slayer"
_HEAD = "## Permanently deferred items"
_ARENA_MAP = "30"


def _section() -> str:
    text = (_ROOT / "docs" / "DAEMON_SLAYER.md").read_text(encoding="utf-8")
    assert text.count(_HEAD) == 1
    return text.split(_HEAD, 1)[1].split("\n## ", 1)[0]


def _entries() -> list[str]:
    return re.findall(r"^\d+\. (.+)$", _section(), flags=re.MULTILINE)


def _entry(item_id: str) -> str:
    hits = [e for e in _entries() if item_id in e]
    assert len(hits) == 1, (item_id, hits)
    return hits[0]


@pytest.fixture(scope="module")
def patch_dir() -> Path:
    return _DATA / (_DATA / "current.txt").read_text(encoding="utf-8").strip()


@pytest.fixture(scope="module")
def items(patch_dir: Path) -> dict:
    raw = json.loads((patch_dir / "items.json").read_text(encoding="utf-8"))
    return raw.get("data", raw)


@pytest.fixture(scope="module")
def meraki(patch_dir: Path) -> dict:
    return json.loads((patch_dir / "items_meraki.json").read_text(encoding="utf-8"))["items"]


def _maps_on(row: dict) -> list[str]:
    return sorted(m for m, on in row["maps"].items() if on)


def test_heading_count_matches_the_entries() -> None:
    m = re.match(r" \((\d+)\)", _section())
    assert m is not None
    assert int(m.group(1)) == len(_entries()) == 3


def test_lightning_braid_is_on_no_map_and_absent_from_meraki(items: dict, meraki: dict) -> None:
    entry = _entry("4013")
    assert items["4013"]["name"] == "Lightning Braid"
    assert "Lightning Braid" in entry
    assert "not on any map" in entry
    assert items["4013"]["maps"]
    assert _maps_on(items["4013"]) == []
    assert "no formula in Meraki" in entry
    assert "4013" not in meraki


def test_kinkou_jitte_is_arena_only(items: dict) -> None:
    entry = _entry("447116")
    assert items["447116"]["name"] == "Kinkou Jitte"
    assert "Kinkou Jitte" in entry
    assert "Arena-only" in entry
    assert _maps_on(items["447116"]) == [_ARENA_MAP]


def test_mejais_has_one_row_and_it_is_not_arena(items: dict) -> None:
    entry = _entry("3041")
    assert "3041 is the only Mejai's row" in entry
    assert [i for i, row in items.items() if "Mejai" in row["name"]] == ["3041"]
    assert _ARENA_MAP not in _maps_on(items["3041"])


@pytest.mark.parametrize("item_id", ["4013", "447116"])
def test_deferred_item_credits_no_damage_in_the_engine(item_id: str) -> None:
    eff = ITEM_EFFECTS[item_id]
    assert eff.defensive_only
    assert eff.periodics == ()
    assert eff.damage_amp_pct == 0.0
