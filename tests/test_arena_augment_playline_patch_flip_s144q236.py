"""S144-Q-236 (site core/arena_augment_playline.py): the Arena augment table
follows a DS patch flip.

``play_line`` describes the augments an Arena player owns from the
``arena_augments.json`` of the patch ``data/daemon_slayer/current.txt``
names; ``core/arena_deterministic_coach.build_block`` reaches it through
``_safe_augment_advice``. The row table (``_ROWS_CACHE``) and the name index
derived from it (``_INDEX_CACHE``) were filled on the first successful load
and kept for the process lifetime, while ``tools/daemon_slayer_extract.py``
rewrites ``current.txt`` from another process. So after an extract an augment
new in that patch resolved to nothing, and a changed effect text read back the
old patch's sentence, until RC restarted.

The table now records the patch it was built from (the shared
``core.ds_snapshot_cache.still_current`` predicate) and is rebuilt when
``current.txt`` names another patch, with no reset call; the index records the
rows it was derived from and is re-derived when they change.

Fail-soft directions pinned as well: an unreadable, blank or path-segment
pointer, or a failed load of the new patch's table, keeps serving the table
already loaded; a failed rebuild backs off through the RM-439
``FailedLoadGate`` and warns once per streak; a table or index assigned from
outside the loader (the test seam) is served as set; a first-load failure is
still not cached.

Synthetic augment names and patch tokens only; the live data file is never
touched.
"""
from __future__ import annotations

import json
import logging
import time
from pathlib import Path

import pytest

from core import arena_augment_playline as apl
from core import arena_deterministic_coach as adc

_OLD = "90.1.1"
_NEW = "90.2.1"
_LOGGER = "core.arena_augment_playline"

_SHARED = {"apiName": "QqTankEngine", "name": "Qq Tank Engine",
           "desc": "Gain bonus health after every round you win."}
_OLD_ROWS = [
    _SHARED,
    {"apiName": "QqSniper", "name": "Qq Sniper",
     "desc": "Deal more damage to enemies far away from you."},
    {"apiName": "QqRetired", "name": "Qq Retired",
     "desc": "This augment leaves the pool next patch."},
]
_NEW_ROWS = [
    _SHARED,
    {"apiName": "QqSniper", "name": "Qq Sniper",
     "desc": "Deal much more damage to enemies standing very far away."},
    {"apiName": "QqBrandNew", "name": "Qq Brand New",
     "desc": "Your shields grow stronger with every takedown."},
]


class _Clock:
    def __init__(self) -> None:
        self.now = 5_000_000.0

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
    apl.reset_cache()
    yield
    apl.reset_cache()


def _write(ds: Path, patch: str, rows: object, *, raw: str | None = None) -> None:
    (ds / patch).mkdir(parents=True, exist_ok=True)
    body = raw if raw is not None else json.dumps({"augments": rows})
    (ds / patch / "arena_augments.json").write_text(body, encoding="utf-8")


def _flip(ds: Path, patch: str) -> None:
    (ds / "current.txt").write_text(patch, encoding="utf-8")


@pytest.fixture
def ds(tmp_path, monkeypatch) -> Path:
    root = tmp_path / "daemon_slayer"
    _write(root, _OLD, _OLD_ROWS)
    _write(root, _NEW, _NEW_ROWS)
    _flip(root, _OLD)
    monkeypatch.setattr(apl, "_DS_DIR", root)
    return root


def _effect(line: str, name: str) -> str:
    for seg in line.split(apl.SEPARATOR):
        if seg.startswith(f"Playing {name}"):
            return seg
    return ""


# --------------------------------------------------------------------------- #
# The defect: a patch flip is not seen until a restart.
# --------------------------------------------------------------------------- #
def test_new_augment_resolves_after_flip_without_reset(ds):
    assert apl.play_line(["QqBrandNew"]) == ""
    _flip(ds, _NEW)
    assert apl.play_line(["QqBrandNew"]) == (
        "Playing Qq Brand New: Your shields grow stronger with every takedown.")


def test_new_augment_resolves_by_display_name_after_flip(ds):
    """The index is re-derived too, not only the row table."""
    assert apl.play_line(["Qq Brand New"]) == ""
    _flip(ds, _NEW)
    assert apl.play_line(["Qq Brand New"]).startswith("Playing Qq Brand New:")


def test_changed_effect_reads_the_new_text_after_flip(ds):
    before = apl.play_line(["QqSniper"])
    assert "far away from you" in before
    _flip(ds, _NEW)
    after = apl.play_line(["QqSniper"])
    assert "standing very far away" in after
    assert "far away from you" not in after


def test_removed_augment_is_no_longer_served_after_flip(ds):
    assert apl.play_line(["QqRetired"]).startswith("Playing Qq Retired")
    _flip(ds, _NEW)
    assert apl.play_line(["QqRetired"]) == ""


def test_flip_back_reads_the_old_patch_again(ds):
    apl.play_line(["QqSniper"])
    _flip(ds, _NEW)
    assert "standing very far away" in apl.play_line(["QqSniper"])
    _flip(ds, _OLD)
    assert "far away from you" in apl.play_line(["QqSniper"])
    assert apl.play_line(["QqBrandNew"]) == ""


def test_live_consumer_serves_the_new_augment_after_flip(ds):
    """The consumer's artifact, not only the loader: the deterministic Arena
    block's augment_advice field."""
    assert adc.build_block(owned_augments=["QqBrandNew"])["augment_advice"] == ""
    _flip(ds, _NEW)
    advice = adc.build_block(owned_augments=["QqBrandNew"])["augment_advice"]
    assert advice.startswith("Playing Qq Brand New:")


# --------------------------------------------------------------------------- #
# No needless rebuild.
# --------------------------------------------------------------------------- #
def test_same_patch_keeps_the_loaded_objects(ds):
    apl.play_line(["QqSniper"])
    rows, index = apl._ROWS_CACHE, apl._INDEX_CACHE
    assert rows is not None and index is not None
    apl.play_line(["QqSniper"])
    assert apl._ROWS_CACHE is rows
    assert apl._INDEX_CACHE is index


def test_pointer_whitespace_and_bom_are_the_same_patch(ds):
    apl.play_line(["QqSniper"])
    rows = apl._ROWS_CACHE
    (ds / "current.txt").write_bytes(b"\xef\xbb\xbf" + _OLD.encode() + b"\r\n")
    apl.play_line(["QqSniper"])
    assert apl._ROWS_CACHE is rows


def test_build_records_pair_with_the_globals(ds):
    apl.play_line(["QqSniper"])
    assert apl._ROWS_BUILT == (_OLD, apl._ROWS_CACHE)
    assert apl._ROWS_BUILT[1] is apl._ROWS_CACHE
    assert apl._INDEX_BUILT[0] is apl._ROWS_CACHE
    assert apl._INDEX_BUILT[1] is apl._INDEX_CACHE
    _flip(ds, _NEW)
    apl.play_line(["QqSniper"])
    assert apl._ROWS_BUILT[0] == _NEW
    assert apl._ROWS_BUILT[1] is apl._ROWS_CACHE
    assert apl._INDEX_BUILT[0] is apl._ROWS_CACHE


# --------------------------------------------------------------------------- #
# A broken pointer or a broken new table never blanks a working table.
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("pointer", [None, "", "   \n", "..", "90.2.1/x", "c:x"])
def test_unreadable_pointer_keeps_the_loaded_table(ds, pointer, caplog):
    apl.play_line(["QqSniper"])
    rows = apl._ROWS_CACHE
    if pointer is None:
        (ds / "current.txt").unlink()
    else:
        (ds / "current.txt").write_text(pointer, encoding="utf-8")
    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        assert "far away from you" in apl.play_line(["QqSniper"])
    assert apl._ROWS_CACHE is rows
    assert not caplog.records


@pytest.mark.parametrize("raw", ["{not json", json.dumps({"rows": []})])
def test_failed_rebuild_keeps_the_loaded_table_and_warns_once(
        ds, raw, clock, caplog):
    apl.play_line(["QqSniper"])
    _write(ds, _NEW, None, raw=raw)
    _flip(ds, _NEW)
    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        for _ in range(3):
            assert "far away from you" in apl.play_line(["QqSniper"])
        clock.advance(3600.0)
        assert "far away from you" in apl.play_line(["QqSniper"])
    assert apl._ROWS_BUILT[0] == _OLD
    assert len(caplog.records) == 1


def test_missing_new_table_keeps_the_loaded_table(ds, clock):
    apl.play_line(["QqSniper"])
    _flip(ds, "90.9.1")
    assert "far away from you" in apl.play_line(["QqSniper"])
    assert apl._ROWS_BUILT[0] == _OLD


def test_failed_rebuild_backs_off_through_the_gate(ds, clock, monkeypatch):
    apl.play_line(["QqSniper"])
    _write(ds, _NEW, None, raw="{not json")
    _flip(ds, _NEW)
    reads: list[Path] = []
    real = Path.read_text

    def _spy(self, *a, **k):
        if self.name == "arena_augments.json":
            reads.append(self)
        return real(self, *a, **k)

    monkeypatch.setattr(Path, "read_text", _spy)
    apl.play_line(["QqSniper"])
    apl.play_line(["QqSniper"])
    apl.play_line(["QqSniper"])
    assert len(reads) == 1
    clock.advance(3600.0)
    apl.play_line(["QqSniper"])
    assert len(reads) == 2


def test_rebuild_heals_once_the_new_table_is_fixed(ds, clock):
    apl.play_line(["QqSniper"])
    _write(ds, _NEW, None, raw="{not json")
    _flip(ds, _NEW)
    assert "far away from you" in apl.play_line(["QqSniper"])
    _write(ds, _NEW, _NEW_ROWS)
    clock.advance(3600.0)
    assert "standing very far away" in apl.play_line(["QqSniper"])
    assert apl._ROWS_BUILT[0] == _NEW


def test_first_load_failure_is_still_not_cached(ds, clock):
    _write(ds, _OLD, None, raw="{not json")
    assert apl.play_line(["QqSniper"]) == ""
    assert apl._ROWS_CACHE is None
    assert apl._INDEX_CACHE is None
    _write(ds, _OLD, _OLD_ROWS)
    clock.advance(3600.0)
    assert "far away from you" in apl.play_line(["QqSniper"])


# --------------------------------------------------------------------------- #
# The test seam: objects assigned from outside are served as set.
# --------------------------------------------------------------------------- #
def test_rows_assigned_from_outside_are_served_as_set(ds):
    apl.play_line(["QqSniper"])
    injected = [{"apiName": "QqInjected", "name": "Qq Injected",
                 "desc": "Served exactly as the test planted it."}]
    apl._ROWS_CACHE = injected
    _flip(ds, _NEW)
    assert apl.play_line(["QqInjected"]).startswith("Playing Qq Injected:")
    assert apl._ROWS_CACHE is injected


def test_index_assigned_from_outside_is_served_as_set(ds):
    apl.play_line(["QqSniper"])
    row = {"apiName": "QqPlanted", "name": "Qq Planted",
           "desc": "An index entry the test planted directly."}
    planted = {"qqplanted": row}
    apl._INDEX_CACHE = planted
    _flip(ds, _NEW)
    assert apl.play_line(["QqPlanted"]).startswith("Playing Qq Planted:")
    assert apl._INDEX_CACHE is planted


def test_reset_cache_drops_the_build_records(ds):
    apl.play_line(["QqSniper"])
    apl.reset_cache()
    assert apl._ROWS_BUILT is None
    assert apl._INDEX_BUILT is None
    assert apl._ROWS_CACHE is None
    assert apl._INDEX_CACHE is None


def test_bare_cache_drop_rebuilds_from_the_current_patch(ds):
    """tests/test_rm443_core_loader_retry.py drops caches by bare assignment
    and leaves the build records behind; the next call must still load."""
    apl.play_line(["QqSniper"])
    apl._ROWS_CACHE = None
    apl._INDEX_CACHE = None
    _flip(ds, _NEW)
    assert apl.play_line(["QqBrandNew"]).startswith("Playing Qq Brand New:")
