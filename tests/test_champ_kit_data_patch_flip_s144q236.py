"""S144-Q-236 (first module): champ_kit_data follows a DS patch flip.

``core/build_planner/champ_kit_data.py`` caches the champions.json index and
the cdragon_ability_ratios.json map read from the patch that
``data/daemon_slayer/current.txt`` names. Both were filled once and kept for
the process lifetime, and ``invalidate_cache()`` has no non-test caller, while
``tools/daemon_slayer_extract.py`` rewrites ``current.txt`` from another
process. So after an extract RC kept the old patch's kit data until it
restarted: a champion new in that patch derived no kit weights at all (the
flat archetype fallback) and a reworked one kept its old weights.

Each cache now remembers the patch it was built from (the shared
``core.ds_snapshot_cache.still_current`` predicate, lifted from S144-Q-235)
and rebuilds when ``current.txt`` names another patch, with no reset call.

Fail-soft directions pinned as well: an unreadable pointer, or a failed build
for the new patch, keeps serving the data already loaded (a half-done extract
never blanks working kit data); a failed rebuild backs off through the cache's
``FailedLoadGate`` and warns once; a cache assigned from outside the loader
(the test seam) is served as set.
"""
from __future__ import annotations

import json
import logging
import time
from pathlib import Path

import pytest

import core.build_planner.champ_kit_data as ckd
from core.ds_snapshot_cache import still_current

_OLD = "90.1.1"
_NEW = "90.2.1"
_GONE = "90.3.1"
# A champion only the new patch carries.
_NEWCHAMP = "Zorblaxqq"


class _Clock:
    def __init__(self) -> None:
        self.now = 3_000_000.0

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
    ckd.invalidate_cache()
    yield
    ckd.invalidate_cache()


def _champ(cid: str, tags: list[str], rng: float) -> dict:
    return {
        "id": cid, "name": cid, "key": "1", "tags": tags,
        "stats": {"attackrange": rng, "attackspeedperlevel": 2.0},
        "lolmath": {"damage_distribution": {
            "physical": 0.9, "magical": 0.05, "trued": 0.05}},
    }


def _write(ds: Path, patch: str, champs: dict, ratios: dict) -> None:
    (ds / patch).mkdir(parents=True, exist_ok=True)
    (ds / patch / "champions.json").write_text(
        json.dumps({"data": champs}), encoding="utf-8")
    (ds / patch / "cdragon_ability_ratios.json").write_text(
        json.dumps({"champions": ratios}), encoding="utf-8")


def _tree(tmp_path: Path, monkeypatch) -> Path:
    ds = tmp_path / "daemon_slayer"
    # Old patch: Garen is a melee Fighter; no new champion.
    _write(ds, _OLD, {"Garen": _champ("Garen", ["Fighter"], 175.0)},
           {"Garen": {"q": {"ap": 0.0}}})
    # New patch: Garen reworked to a Tank; the new champion exists.
    _write(ds, _NEW, {
        "Garen": _champ("Garen", ["Tank"], 175.0),
        _NEWCHAMP: _champ(_NEWCHAMP, ["Marksman"], 550.0),
    }, {"Garen": {"q": {"ap": 0.5}}, _NEWCHAMP: {"q": {"ap": 0.1}}})
    (ds / "current.txt").write_text(_OLD, encoding="utf-8")
    monkeypatch.setattr(ckd, "_DS_DIR", ds)
    return ds


def _flip(ds: Path, patch: str) -> None:
    (ds / "current.txt").write_text(patch, encoding="utf-8")


# --------------------------------------------------------------------------- #
# The defect: a patch flip is not seen until a restart.
# --------------------------------------------------------------------------- #
def test_new_champion_resolves_after_flip_without_reset(tmp_path, monkeypatch):
    ds = _tree(tmp_path, monkeypatch)
    assert ckd.derive_kit_weights(_NEWCHAMP) is None  # absent on the old patch
    _flip(ds, _NEW)
    weights = ckd.derive_kit_weights(_NEWCHAMP)
    assert weights is not None
    assert weights["crit"] == pytest.approx(1.1)  # a crit marksman


def test_reworked_champion_reads_new_weights_after_flip(tmp_path, monkeypatch):
    ds = _tree(tmp_path, monkeypatch)
    old = ckd.derive_kit_weights("Garen")
    assert old is not None and old["HP-scaling"] == pytest.approx(0.4)
    _flip(ds, _NEW)
    new = ckd.derive_kit_weights("Garen")
    assert new is not None and new["HP-scaling"] == pytest.approx(1.1)


def test_ability_ratios_follow_the_flip(tmp_path, monkeypatch):
    ds = _tree(tmp_path, monkeypatch)
    assert ckd._load_ability_ratios() == {"Garen": {"q": {"ap": 0.0}}}
    _flip(ds, _NEW)
    assert ckd._load_ability_ratios()["Garen"] == {"q": {"ap": 0.5}}


def test_same_patch_serves_the_same_object(tmp_path, monkeypatch):
    _tree(tmp_path, monkeypatch)
    first = ckd._load_champions()
    assert ckd._load_champions() is first
    ratios = ckd._load_ability_ratios()
    assert ckd._load_ability_ratios() is ratios


# --------------------------------------------------------------------------- #
# Fail-soft directions.
# --------------------------------------------------------------------------- #
def test_unreadable_pointer_keeps_the_loaded_data(tmp_path, monkeypatch, caplog):
    ds = _tree(tmp_path, monkeypatch)
    first = ckd._load_champions()
    (ds / "current.txt").unlink()
    with caplog.at_level(logging.WARNING, logger="rc.build_planner.champ_kit_data"):
        assert ckd._load_champions() is first
        assert ckd.derive_kit_weights("Garen") is not None
    assert caplog.records == []


def test_failed_rebuild_keeps_old_data_backs_off_and_warns_once(
        tmp_path, monkeypatch, caplog, clock):
    ds = _tree(tmp_path, monkeypatch)
    first = ckd._load_champions()
    _flip(ds, _GONE)  # the pointer names a patch whose files are not there yet
    with caplog.at_level(logging.WARNING, logger="rc.build_planner.champ_kit_data"):
        assert ckd._load_champions() is first
        assert ckd._load_champions() is first
    assert len(caplog.records) == 1
    # The extract finishes the new patch; within the backoff the old data is
    # still served, after it the rebuild lands.
    _write(ds, _GONE, {_NEWCHAMP: _champ(_NEWCHAMP, ["Marksman"], 550.0)}, {})
    assert ckd._load_champions() is first
    clock.advance(ckd._CHAMP_GATE.retry_after_s + 1.0)
    assert _NEWCHAMP in ckd._load_champions()


def test_rowless_new_patch_keeps_old_data(tmp_path, monkeypatch, clock):
    """A new patch file that parses but holds no champion row (a half-written
    or shape-drifted extract) is a failed rebuild, not an empty success."""
    ds = _tree(tmp_path, monkeypatch)
    first = ckd._load_champions()
    ratios = ckd._load_ability_ratios()
    (ds / _GONE).mkdir()
    (ds / _GONE / "champions.json").write_text('{"data": {}}', encoding="utf-8")
    (ds / _GONE / "cdragon_ability_ratios.json").write_text(
        "[]", encoding="utf-8")
    _flip(ds, _GONE)
    assert ckd._load_champions() is first
    assert ckd._load_ability_ratios() is ratios


def test_failed_ratio_rebuild_keeps_old_ratios(tmp_path, monkeypatch, clock):
    ds = _tree(tmp_path, monkeypatch)
    first = ckd._load_ability_ratios()
    _flip(ds, _GONE)
    assert ckd._load_ability_ratios() is first


def test_injected_cache_is_served_as_set(tmp_path, monkeypatch):
    ds = _tree(tmp_path, monkeypatch)
    injected = {"Garen": _champ("Garen", ["Mage"], 550.0)}
    monkeypatch.setattr(ckd, "_CHAMP_CACHE", injected)
    _flip(ds, _NEW)
    assert ckd._load_champions() is injected


def test_invalidate_cache_drops_the_build_records(tmp_path, monkeypatch):
    _tree(tmp_path, monkeypatch)
    ckd._load_champions()
    ckd._load_ability_ratios()
    ckd.invalidate_cache()
    assert ckd._CHAMP_BUILT is None and ckd._RATIO_BUILT is None


# --------------------------------------------------------------------------- #
# The shared predicate.
# --------------------------------------------------------------------------- #
def _raise_os():
    raise OSError("pointer gone")


def _raise_value():
    raise ValueError("bad bytes")


def test_still_current_predicate():
    obj = {"a": 1}
    other = {"a": 1}
    built = ("1.1.1", obj)
    assert still_current(obj, built, lambda: "1.1.1") is True
    assert still_current(obj, built, lambda: "1.2.1") is False
    # Injected: not the object the loader built, or nothing built at all.
    assert still_current(other, built, lambda: "1.2.1") is True
    assert still_current(obj, None, lambda: "1.2.1") is True
    # An unreadable pointer never blanks a working cache.
    assert still_current(obj, built, lambda: None) is True
    assert still_current(obj, built, _raise_os) is True
    assert still_current(obj, built, _raise_value) is True
    # Nothing cached is never current.
    assert still_current(None, built, lambda: "1.1.1") is False


def test_still_current_reads_the_pointer_only_for_its_own_build():
    calls = []

    def read():
        calls.append(1)
        return "1.1.1"

    still_current({"x": 1}, None, read)
    still_current({"x": 1}, ("1.1.1", {"y": 2}), read)
    assert calls == []
