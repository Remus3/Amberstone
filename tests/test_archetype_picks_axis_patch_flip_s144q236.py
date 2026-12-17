"""S144-Q-236 (core/archetype_picks.py): the kit damage-axis map follows a DS patch flip.

``core/archetype_picks.py`` ``_load_damage_axes`` builds champion -> kit damage
axis ("ad" / "ap") from ``data/daemon_slayer/<patch>/champions.json``, the
patch ``current.txt`` names, and kept it in ``_DAMAGE_AXIS_CACHE`` for the
process lifetime. ``_invalidate_axis_cache`` has no non-test caller, while
``tools/daemon_slayer_extract.py`` rewrites ``current.txt`` from another
process. So after an extract RC kept the old patch's axes until it restarted:
a champion new in that patch got no axis correction at all, and a kit whose
damage split moved across the axis gates kept its old default archetype
(``default_for_champion`` -> ``get_archetype_for`` -> the scorer the coach
reads each tick).

The map now remembers the patch it was built from (the shared
``core.ds_snapshot_cache.still_current`` predicate) and rebuilds when
``current.txt`` names another patch, with no reset call.

Fail-soft directions pinned as well: an unreadable pointer, or a failed build
for the new patch, keeps serving the axes already loaded (a half-done extract
never blanks a working correction); a failed rebuild backs off through
``_AXIS_GATE`` and warns once; a map assigned from outside the loader (the
test seam the RM-439 site table uses) is served as set.

Out of this row's root, measured: ``_TAGS_CACHE`` / ``_KEY_NAME_CACHE`` /
``_ID_CACHE`` read the fixed path ``data/meta/ddragon_champions.json`` (not a
patch ``current.txt`` names), ``_PICKS_CACHE`` is patch-independent runtime
state, and ``_ARAM_OVERRIDE_CACHE`` reads a tracked file beside the module.
"""
from __future__ import annotations

import json
import logging
import time
from pathlib import Path

import pytest

import core.archetype_picks as ap
from core.failed_load_gate import FailedLoadGate

_OLD = "90.1.1"
_NEW = "90.2.1"
_GONE = "90.3.1"
# Synthetic champions only (RM-906); neither is on any curated roster.
_REWORKED = "Qorvathqq"
_NEWCHAMP = "Zorblaxqq"
_LOGGER = "rc.archetype_picks"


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
def _isolate(monkeypatch):
    # Fresh caches and gates for every loader the consumer path reads;
    # monkeypatch restores the module's own objects afterwards.
    for name in ("_TAGS_CACHE", "_KEY_NAME_CACHE", "_ID_CACHE"):
        monkeypatch.setattr(ap, name, None)
    for name in ("_TAGS_GATE", "_KEY_NAME_GATE", "_ID_GATE"):
        monkeypatch.setattr(ap, name, FailedLoadGate())
    ap._invalidate_axis_cache()
    yield
    ap._invalidate_axis_cache()


def _champ(cid: str, magical: float) -> dict:
    return {
        "id": cid, "name": cid, "key": "1",
        "lolmath": {"damage_distribution": {
            "magical": magical, "physical": round(1.0 - magical, 2)}},
    }


def _write(ds: Path, patch: str, champs: dict) -> None:
    (ds / patch).mkdir(parents=True, exist_ok=True)
    (ds / patch / "champions.json").write_text(
        json.dumps({"data": champs}), encoding="utf-8")


def _tree(tmp_path: Path, monkeypatch) -> Path:
    ds = tmp_path / "daemon_slayer"
    # Old patch: the reworked champion is a physical kit; no new champion.
    _write(ds, _OLD, {_REWORKED: _champ(_REWORKED, 0.1)})
    # New patch: the rework moved the kit to magic damage; a new champion.
    _write(ds, _NEW, {
        _REWORKED: _champ(_REWORKED, 0.9),
        _NEWCHAMP: _champ(_NEWCHAMP, 0.9),
    })
    (ds / "current.txt").write_text(_OLD, encoding="utf-8")
    monkeypatch.setattr(ap, "_DS_DIR", ds)
    # DDragon tags: both are Fighter-tagged (bruiser, an AD archetype).
    ddragon = tmp_path / "ddragon_champions.json"
    ddragon.write_text(json.dumps({"data": {
        cid: {"id": cid, "key": key, "name": cid, "tags": ["Fighter"]}
        for cid, key in ((_REWORKED, "9001"), (_NEWCHAMP, "9002"))
    }}), encoding="utf-8")
    monkeypatch.setattr(ap, "_CHAMPS_PATH", ddragon)
    return ds


def _flip(ds: Path, patch: str) -> None:
    (ds / "current.txt").write_text(patch, encoding="utf-8")


def _assert_built(patch: str, obj: dict) -> None:
    built = ap._AXIS_BUILT
    assert built is not None
    assert built[0] == patch
    assert built[1] is obj


# --------------------------------------------------------------------------- #
# The defect: a patch flip is not seen until a restart.
# --------------------------------------------------------------------------- #
def test_new_champion_axis_resolves_after_flip_without_reset(tmp_path, monkeypatch):
    ds = _tree(tmp_path, monkeypatch)
    assert ap.kit_damage_axis(_NEWCHAMP) is None  # absent on the old patch
    _flip(ds, _NEW)
    assert ap.kit_damage_axis(_NEWCHAMP) == "ap"


def test_reworked_kit_reads_the_new_axis_after_flip(tmp_path, monkeypatch):
    ds = _tree(tmp_path, monkeypatch)
    assert ap.kit_damage_axis(_REWORKED) == "ad"
    _flip(ds, _NEW)
    assert ap.kit_damage_axis(_REWORKED) == "ap"


def test_default_archetype_follows_the_flip(tmp_path, monkeypatch):
    """The consumer: the resolved default archetype the coach routes on."""
    ds = _tree(tmp_path, monkeypatch)
    assert ap.default_for_champion(_REWORKED) == ("bruiser", "tank")
    assert ap.default_for_champion(_NEWCHAMP) == ("bruiser", "tank")
    _flip(ds, _NEW)
    assert ap.default_for_champion(_REWORKED) == ("mage", "bruiser")
    assert ap.default_for_champion(_NEWCHAMP) == ("mage", "bruiser")


def test_same_patch_serves_the_same_object(tmp_path, monkeypatch):
    _tree(tmp_path, monkeypatch)
    first = ap._load_damage_axes()
    assert first
    assert ap._load_damage_axes() is first


def test_build_record_names_the_patch_and_the_cached_object(tmp_path, monkeypatch):
    ds = _tree(tmp_path, monkeypatch)
    first = ap._load_damage_axes()
    _assert_built(_OLD, first)
    assert ap._DAMAGE_AXIS_CACHE is first
    _flip(ds, _NEW)
    second = ap._load_damage_axes()
    assert second is not first
    _assert_built(_NEW, second)
    assert ap._DAMAGE_AXIS_CACHE is second


# --------------------------------------------------------------------------- #
# Fail-soft directions.
# --------------------------------------------------------------------------- #
def test_unreadable_pointer_keeps_the_loaded_axes(tmp_path, monkeypatch, caplog):
    ds = _tree(tmp_path, monkeypatch)
    first = ap._load_damage_axes()
    (ds / "current.txt").unlink()
    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        assert ap._load_damage_axes() is first
        assert ap.kit_damage_axis(_REWORKED) == "ad"
    assert caplog.records == []


def test_blank_pointer_keeps_the_loaded_axes(tmp_path, monkeypatch, caplog):
    ds = _tree(tmp_path, monkeypatch)
    first = ap._load_damage_axes()
    (ds / "current.txt").write_text("  \n", encoding="utf-8")
    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        assert ap._load_damage_axes() is first
    assert caplog.records == []


def test_failed_rebuild_keeps_old_axes_backs_off_and_warns_once(
        tmp_path, monkeypatch, caplog, clock):
    ds = _tree(tmp_path, monkeypatch)
    first = ap._load_damage_axes()
    _flip(ds, _GONE)  # the pointer names a patch whose files are not there yet
    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        assert ap._load_damage_axes() is first
        assert ap._load_damage_axes() is first
    assert len(caplog.records) == 1
    # The extract finishes the new patch; within the backoff the old axes are
    # still served, after it the rebuild lands.
    _write(ds, _GONE, {_NEWCHAMP: _champ(_NEWCHAMP, 0.9)})
    assert ap._load_damage_axes() is first
    clock.advance(ap._AXIS_GATE.retry_after_s + 1.0)
    rebuilt = ap._load_damage_axes()
    assert rebuilt is not first
    assert rebuilt.get(_NEWCHAMP) == "ap"
    _assert_built(_GONE, rebuilt)


def test_corrupt_new_patch_keeps_old_axes(tmp_path, monkeypatch, caplog, clock):
    ds = _tree(tmp_path, monkeypatch)
    first = ap._load_damage_axes()
    (ds / _GONE).mkdir()
    (ds / _GONE / "champions.json").write_text("{not json", encoding="utf-8")
    _flip(ds, _GONE)
    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        assert ap._load_damage_axes() is first
    assert len(caplog.records) == 1


def test_first_load_failure_still_answers_empty_and_caches_nothing(
        tmp_path, monkeypatch):
    """The RM-439 contract is unchanged: nothing loaded -> {} and no cache."""
    ds = _tree(tmp_path, monkeypatch)
    _flip(ds, _GONE)
    assert ap._load_damage_axes() == {}
    assert ap._DAMAGE_AXIS_CACHE is None
    assert ap._AXIS_BUILT is None


def test_injected_map_is_served_as_set(tmp_path, monkeypatch):
    ds = _tree(tmp_path, monkeypatch)
    ap._load_damage_axes()
    injected = {_REWORKED: "ap"}
    monkeypatch.setattr(ap, "_DAMAGE_AXIS_CACHE", injected)
    _flip(ds, _NEW)
    assert ap._load_damage_axes() is injected


def test_dropped_cache_is_rebuilt_from_the_current_patch(tmp_path, monkeypatch):
    """A cache dropped by bare assignment (the RM-443 tests do this) is None,
    which is never current, so the next read rebuilds."""
    ds = _tree(tmp_path, monkeypatch)
    ap._load_damage_axes()
    _flip(ds, _NEW)
    monkeypatch.setattr(ap, "_DAMAGE_AXIS_CACHE", None)
    assert ap._load_damage_axes().get(_NEWCHAMP) == "ap"


def test_invalidate_drops_the_build_record(tmp_path, monkeypatch):
    _tree(tmp_path, monkeypatch)
    ap._load_damage_axes()
    ap._invalidate_axis_cache()
    assert ap._AXIS_BUILT is None
    assert ap._DAMAGE_AXIS_CACHE is None


def test_loader_uses_the_shared_predicate():
    """The rebuild check is the shared helper, not a per-module copy."""
    import inspect
    src = inspect.getsource(ap._load_damage_axes)
    assert "still_current(" in src
    assert "_resolve_ds_patch" in src
