"""S144-Q-236 (kit_synergy module): the item catalog follows a DS patch flip.

``core/build_planner/kit_synergy.py`` caches the items.json catalog read from
the patch ``data/daemon_slayer/current.txt`` names (``_ITEM_CACHE``) and a
mirror-id alias index derived from it (``_ALIAS_INDEX``). Both were filled
once and kept for the process lifetime; ``_invalidate_item_cache()`` has no
non-test caller, while ``tools/daemon_slayer_extract.py`` rewrites
``current.txt`` from another process. So after an extract RC scored items
against the old patch's stat lines until it restarted: an item new in the
patch had no item vector, and a re-statted one kept its old one.

The catalog now remembers the patch it was built from (the shared
``core.ds_snapshot_cache.still_current`` predicate) and rebuilds when
``current.txt`` names another patch, with no reset call; the alias index
remembers the catalog object it was derived from and is rebuilt with it.

Fail-soft directions pinned as well: an unreadable or blank pointer, or a
failed build for the new patch, keeps serving the catalog already loaded (a
half-done extract never blanks working item data); a failed rebuild backs off
through ``_ITEM_GATE`` and warns once; a catalog or alias index assigned from
outside the loader (the test seam) is served as set.
"""
from __future__ import annotations

import json
import logging
import time
from pathlib import Path

import pytest

import core.build_planner.kit_synergy as ks

_OLD = "90.1.1"
_NEW = "90.2.1"
_GONE = "90.3.1"
# An item id only the new patch carries.
_NEWITEM = "9901"


class _Clock:
    def __init__(self) -> None:
        self.now = 4_000_000.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


@pytest.fixture
def clock(monkeypatch):
    c = _Clock()
    monkeypatch.setattr(time, "monotonic", c)
    return c


@pytest.fixture(autouse=True)
def _isolate():
    ks._invalidate_item_cache()
    yield
    ks._invalidate_item_cache()


def _item(name: str, tags: list[str], ap: float = 0.0) -> dict:
    return {"name": name, "tags": tags, "stats": {"FlatMagicDamageMod": ap}}


def _write(ds: Path, patch: str, items: dict) -> None:
    (ds / patch).mkdir(parents=True, exist_ok=True)
    (ds / patch / "items.json").write_text(
        json.dumps({"data": items}), encoding="utf-8")


def _tree(tmp_path: Path, monkeypatch) -> Path:
    ds = tmp_path / "daemon_slayer"
    # Old patch: Rabadon's at 120 AP; The Collector's alias 667666 folds to
    # 6676 (its trailing 4 digits "7666" are no catalog id).
    _write(ds, _OLD, {
        "3089": _item("Rabadon's Deathcap", ["SpellDamage"], 120.0),
        "6676": _item("The Collector", ["Damage", "CriticalStrike"]),
        "667666": _item("The Collector", ["Damage", "CriticalStrike"]),
    })
    # New patch: Rabadon's re-statted to 140 AP, a new item exists, and The
    # Collector's SR id moved to 6677, so 667666 must fold to 6677 now.
    _write(ds, _NEW, {
        "3089": _item("Rabadon's Deathcap", ["SpellDamage"], 140.0),
        _NEWITEM: _item("Novel Item", ["SpellDamage"], 60.0),
        "6677": _item("The Collector", ["Damage", "CriticalStrike"]),
        "667666": _item("The Collector", ["Damage", "CriticalStrike"]),
    })
    (ds / "current.txt").write_text(_OLD, encoding="utf-8")
    monkeypatch.setattr(ks, "_DS_DIR", ds)
    return ds


def _flip(ds: Path, patch: str) -> None:
    (ds / "current.txt").write_text(patch, encoding="utf-8")


def _ap(entry: dict) -> float:
    return entry["stats"]["FlatMagicDamageMod"]


# --------------------------------------------------------------------------- #
# The defect: a patch flip is not seen until a restart.
# --------------------------------------------------------------------------- #
def test_new_item_resolves_after_flip_without_reset(tmp_path, monkeypatch):
    ds = _tree(tmp_path, monkeypatch)
    assert ks._resolve_item(_NEWITEM) == {}  # absent on the old patch
    _flip(ds, _NEW)
    assert ks._resolve_item(_NEWITEM)["name"] == "Novel Item"


def test_restatted_item_reads_new_stats_after_flip(tmp_path, monkeypatch):
    ds = _tree(tmp_path, monkeypatch)
    assert _ap(ks._resolve_item("3089")) == 120.0
    old_vec = ks.item_vector("3089")
    _flip(ds, _NEW)
    assert _ap(ks._resolve_item("3089")) == 140.0
    new_vec = ks.item_vector("3089")
    assert new_vec["AP"] > old_vec["AP"]


def test_alias_index_follows_the_flip(tmp_path, monkeypatch):
    """The alias index is a projection of the catalog: once the catalog
    rebuilds, an index derived from the old one must not be served."""
    ds = _tree(tmp_path, monkeypatch)
    assert ks.canonical_item_id("667666") == "6676"
    _flip(ds, _NEW)
    assert ks.canonical_item_id("667666") == "6677"


def test_alias_index_is_rebuilt_when_the_catalog_object_changes(
        tmp_path, monkeypatch):
    """Pin the alias half on its own: a catalog swapped in by the loader
    (not by a patch read in this test) still drops the old projection."""
    ds = _tree(tmp_path, monkeypatch)
    first = ks._alias_index()
    assert first.get("667666") == "6676"
    assert ks._alias_index() is first  # same catalog, same index
    _flip(ds, _NEW)
    ks._load_items()  # the catalog rebuilds for the new patch
    second = ks._alias_index()
    assert second is not first
    assert second.get("667666") == "6677"


def test_same_patch_serves_the_same_object(tmp_path, monkeypatch):
    _tree(tmp_path, monkeypatch)
    first = ks._load_items()
    assert ks._load_items() is first


# --------------------------------------------------------------------------- #
# Fail-soft directions.
# --------------------------------------------------------------------------- #
def test_unreadable_pointer_keeps_the_loaded_catalog(
        tmp_path, monkeypatch, caplog):
    ds = _tree(tmp_path, monkeypatch)
    first = ks._load_items()
    index = ks._alias_index()
    (ds / "current.txt").unlink()
    with caplog.at_level(logging.WARNING, logger="rc.build_planner.kit_synergy"):
        assert ks._load_items() is first
        assert ks._alias_index() is index
        assert ks.canonical_item_id("667666") == "6676"
    assert caplog.records == []


def test_blank_pointer_keeps_the_loaded_catalog(tmp_path, monkeypatch, caplog):
    ds = _tree(tmp_path, monkeypatch)
    first = ks._load_items()
    (ds / "current.txt").write_text("  \n", encoding="utf-8")
    with caplog.at_level(logging.WARNING, logger="rc.build_planner.kit_synergy"):
        assert ks._load_items() is first
    assert caplog.records == []


def test_failed_rebuild_keeps_old_catalog_backs_off_and_warns_once(
        tmp_path, monkeypatch, caplog, clock):
    ds = _tree(tmp_path, monkeypatch)
    first = ks._load_items()
    _flip(ds, _GONE)  # the pointer names a patch whose files are not there yet
    with caplog.at_level(logging.WARNING, logger="rc.build_planner.kit_synergy"):
        assert ks._load_items() is first
        assert ks._load_items() is first
    assert len(caplog.records) == 1
    # The extract finishes the new patch; within the backoff the old catalog
    # is still served, after it the rebuild lands.
    _write(ds, _GONE, {_NEWITEM: _item("Novel Item", ["SpellDamage"], 60.0)})
    assert ks._load_items() is first
    clock.advance(ks._ITEM_GATE.retry_after_s + 1.0)
    assert _NEWITEM in ks._load_items()


def test_pointer_vanishing_mid_rebuild_keeps_old_catalog(
        tmp_path, monkeypatch, clock):
    """The staleness check reads a new patch, then the loader's own read of
    the pointer fails (an extract rewriting current.txt between the two
    reads): the loaded catalog is served, never a blank one."""
    _tree(tmp_path, monkeypatch)
    first = ks._load_items()
    answers = iter([_NEW, None])
    monkeypatch.setattr(ks, "_resolve_ds_patch", lambda: next(answers))
    assert ks._load_items() is first


def test_unparsable_new_patch_keeps_old_catalog(tmp_path, monkeypatch, clock):
    ds = _tree(tmp_path, monkeypatch)
    first = ks._load_items()
    (ds / _GONE).mkdir()
    (ds / _GONE / "items.json").write_text("{not json", encoding="utf-8")
    _flip(ds, _GONE)
    assert ks._load_items() is first


def test_first_load_failure_still_answers_empty(tmp_path, monkeypatch, clock):
    """No catalog loaded yet and none readable: the old {} answer stands."""
    ds = tmp_path / "daemon_slayer"
    ds.mkdir()
    monkeypatch.setattr(ks, "_DS_DIR", ds)
    assert ks._load_items() == {}
    assert ks._ITEM_CACHE is None


def test_injected_catalog_is_served_as_set(tmp_path, monkeypatch):
    ds = _tree(tmp_path, monkeypatch)
    injected = {"3089": _item("Injected", ["SpellDamage"], 1.0)}
    monkeypatch.setattr(ks, "_ITEM_CACHE", injected)
    _flip(ds, _NEW)
    assert ks._load_items() is injected


def test_injected_alias_index_is_served_as_set(tmp_path, monkeypatch):
    ds = _tree(tmp_path, monkeypatch)
    ks._alias_index()
    injected = {"667666": "1234"}
    monkeypatch.setattr(ks, "_ALIAS_INDEX", injected)
    _flip(ds, _NEW)
    assert ks._alias_index() is injected


def test_invalidate_drops_the_build_records(tmp_path, monkeypatch):
    _tree(tmp_path, monkeypatch)
    ks._load_items()
    ks._alias_index()
    assert ks._ITEM_BUILT is not None
    assert ks._ALIAS_BUILT is not None
    ks._invalidate_item_cache()
    assert ks._ITEM_CACHE is None and ks._ITEM_BUILT is None
    assert ks._ALIAS_INDEX is None and ks._ALIAS_BUILT is None
