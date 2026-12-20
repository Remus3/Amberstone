"""S144-Q-487 (Q-483 slice C): the DS patch pointer read in dashboard/_deterministic_coaching.py.

``_current_patch`` read ``data/daemon_slayer/current.txt`` as plain utf-8 and
returned any non-blank token, which ``_read_items_data`` and
``_load_build_orders`` join onto the DS data root:

  * A pointer saved with a UTF-8 BOM (PS 5.1 ``-Encoding UTF8``) kept U+FEFF in
    the token, so every load looked under a U+FEFF-prefixed patch dir and failed:
    item spikes, RM-604 item_completed and the recall callout went dark, even
    though the patch data was on disk.
  * A token that is not one patch name (``../evil``) read items.json and
    build_orders_<mode>.json from OUTSIDE the DS data root.

Contract now: the pointer is read utf-8-sig, and only a
``core.ds_patch_resolver.is_patch_name`` token is used; anything else is "no
patch" (the loaders' existing fail-soft path), never a read outside the root.
Hermetic: ``_DS_DATA`` points at tmp_path, caches and gates are fresh.
"""
from __future__ import annotations

import json

import pytest

import dashboard._deterministic_coaching as dc
from core.failed_load_gate import FailedLoadGate

_PATCH = "99.1.1"
_ITEMS = {"data": {
    "3078": {"name": "Trinity Force", "gold": {"total": 3333, "purchasable": True},
             "tags": ["Damage"]},
    "1036": {"name": "Long Sword", "gold": {"total": 350, "purchasable": True},
             "tags": ["Damage"], "into": ["3078"]},
}}
_ORDERS = {"build_orders": {"Aatrox": {"balanced": ["3078"]}}}


@pytest.fixture
def ds(tmp_path, monkeypatch):
    """A DS data root under tmp_path holding one good patch dir, fresh caches."""
    root = tmp_path / "daemon_slayer"
    patch_dir = root / _PATCH
    patch_dir.mkdir(parents=True)
    (patch_dir / "items.json").write_text(json.dumps(_ITEMS), encoding="utf-8")
    (patch_dir / "build_orders_sr.json").write_text(json.dumps(_ORDERS), encoding="utf-8")
    monkeypatch.setattr(dc, "_DS_DATA", root)
    monkeypatch.setattr(dc, "_BUILD_ORDERS_CACHE", {})
    monkeypatch.setattr(dc, "_ITEM_COST_CACHE", {})
    monkeypatch.setattr(dc, "_LEGENDARY_CATALOG_CACHE", None)
    monkeypatch.setattr(dc, "_BUILD_ORDERS_GATES", {})
    monkeypatch.setattr(dc, "_ITEM_COST_GATE", FailedLoadGate())
    monkeypatch.setattr(dc, "_LEGENDARY_CATALOG_GATE", FailedLoadGate())
    return root


def _pointer(root, raw: bytes) -> None:
    (root / "current.txt").write_bytes(raw)


def test_plain_pointer_is_the_patch(ds):
    # Characterization: the ordinary pointer (with a trailing newline) works.
    _pointer(ds, (_PATCH + "\n").encode("ascii"))
    assert dc._current_patch() == _PATCH
    assert dc._load_item_costs()["3078"] == ("Trinity Force", 3333)


def test_bom_pointer_is_the_patch(ds):
    _pointer(ds, b"\xef\xbb\xbf" + (_PATCH + "\r\n").encode("ascii"))
    assert dc._current_patch() == _PATCH


def test_bom_pointer_loads_item_costs(ds):
    _pointer(ds, b"\xef\xbb\xbf" + _PATCH.encode("ascii"))
    assert dc._load_item_costs()["3078"] == ("Trinity Force", 3333)


def test_bom_pointer_loads_build_orders(ds):
    _pointer(ds, b"\xef\xbb\xbf" + _PATCH.encode("ascii"))
    assert dc._load_build_orders("sr") == _ORDERS["build_orders"]


def test_bom_pointer_loads_legendary_catalog(ds):
    _pointer(ds, b"\xef\xbb\xbf" + _PATCH.encode("ascii"))
    assert dc._legendary_catalog()[0] == frozenset({"3078"})


@pytest.fixture
def planted(ds):
    """Patch-shaped data planted OUTSIDE the DS data root, beside it."""
    evil = ds.parent / "evil"
    evil.mkdir()
    (evil / "items.json").write_text(json.dumps(_ITEMS), encoding="utf-8")
    (evil / "build_orders_sr.json").write_text(json.dumps(_ORDERS), encoding="utf-8")
    return ds


@pytest.mark.parametrize("token", ["../evil", "..\\evil", f"{_PATCH}/../../evil"])
def test_path_token_is_no_patch(planted, token):
    _pointer(planted, token.encode("ascii"))
    assert dc._current_patch() == ""


@pytest.mark.parametrize("token", ["../evil", "..\\evil", f"{_PATCH}/../../evil"])
def test_path_token_never_reads_outside_the_root(planted, token):
    _pointer(planted, token.encode("ascii"))
    assert dc._load_item_costs() == {}
    assert dc._load_build_orders("sr") == {}
    assert dc._legendary_catalog() == (frozenset(), frozenset())


@pytest.mark.parametrize("token", ["latest", "16.24", "16.24.1 extra", "\u0661\u0666.1.1"])
def test_non_patch_token_is_no_patch(ds, token):
    _pointer(ds, token.encode("utf-8"))
    expected = token if token == "16.24" else ""
    assert dc._current_patch() == expected
