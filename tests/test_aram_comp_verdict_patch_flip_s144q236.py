"""S144-Q-236 (core/aram_comp_verdict.py): the champion index follows a DS patch flip.

``core/aram_comp_verdict.py`` ``_load_index`` builds norm(display name) ->
champion (``_champ_index``) and norm(DDragon id) -> champion
(``_alias_index``) from ``data/daemon_slayer/<patch>/champions.json``, the
patch ``current.txt`` names, and kept both for the process lifetime behind
``_index_loaded``. ``_reset_cache`` has no non-test caller, while
``tools/daemon_slayer_extract.py`` rewrites ``current.txt`` from another
process. So after an extract every consumer of ``_lookup`` /
``compute_factors`` (the ARAM comp verdict, comp coverage, the ARAM item
interaction shape, the next-buy fallback, the champ-select advisor) read the
old patch's range / damage lean / frontline facts until RC restarted, and a
champion new in that patch did not resolve at all.

The index now records the patch it was built from (``_INDEX_BUILT``, the
shared ``core.ds_snapshot_cache.still_current`` predicate) and is rebuilt
when ``current.txt`` names another patch, with no reset call.

Fail-soft directions pinned as well: an unreadable, blank or refused
pointer, or a failed build for the new patch, keeps serving the index
already loaded (a half-done extract never blanks working lookups); a failed
rebuild backs off through ``_GATE`` and warns once per streak; an index
assigned from outside the loader is served as set; a first-ever failure
still answers {} and caches nothing (RM-1471).

Synthetic champions only (RM-906); no live ports.
"""
from __future__ import annotations

import json
import logging

import pytest

from core import aram_comp_verdict as cv
from core import failed_load_gate

_A = "91.1.1"
_B = "91.2.1"
_GONE = "91.3.1"
_LOGGER = "rc.core.aram_comp_verdict"


def _champ(name, *, cid=None, rng=125, attack=7, magic=2, tags=("Fighter",)):
    return {
        "id": cid or name.replace(" ", ""),
        "name": name,
        "stats": {"attackrange": rng},
        "info": {"attack": attack, "magic": magic},
        "tags": list(tags),
    }


# Patch A: Vexqq is a melee fighter. Patch B: Vexqq is reworked into a
# ranged mage, and Nuvqq (DDragon id NuvqqPrime) is new.
_DATA_A = {
    "Vexqq": _champ("Vexqq"),
    "Brolqq": _champ("Brolqq", tags=("Tank",), attack=5, magic=5),
    "Tirqq": _champ("Tirqq", rng=600, tags=("Marksman",)),
}
_DATA_B = {
    "Vexqq": _champ("Vexqq", rng=550, attack=2, magic=9, tags=("Mage",)),
    "Brolqq": _champ("Brolqq", tags=("Tank",), attack=5, magic=5),
    "Tirqq": _champ("Tirqq", rng=600, tags=("Marksman",)),
    "NuvqqPrime": _champ("Nuvqq", cid="NuvqqPrime", rng=500, attack=3,
                         magic=8, tags=("Mage",)),
}


def _plant(root, patch, data):
    pdir = root / patch
    pdir.mkdir(parents=True, exist_ok=True)
    (pdir / "champions.json").write_text(
        json.dumps({"data": data}), encoding="utf-8")


def _point(root, token):
    (root / "current.txt").write_text(token, encoding="utf-8")


@pytest.fixture
def clock(monkeypatch):
    now = [5_000_000.0]
    monkeypatch.setattr(failed_load_gate.time, "monotonic", lambda: now[0])
    return now


@pytest.fixture
def ds(tmp_path, monkeypatch, clock):
    """A tmp DS dir holding patches A and B, pointed at A, fresh cache."""
    root = tmp_path / "ds"
    root.mkdir()
    _plant(root, _A, _DATA_A)
    _plant(root, _B, _DATA_B)
    _point(root, _A)
    monkeypatch.setattr(cv, "_DS_DATA_DIR", root)
    cv._reset_cache()
    yield root
    cv._reset_cache()


def _count_reads(monkeypatch):
    calls = []
    real = cv._read_champions

    def counting(path):
        calls.append(path.parent.name)
        return real(path)

    monkeypatch.setattr(cv, "_read_champions", counting)
    return calls


def _vex_lean():
    return cv._damage_lean(cv._lookup("Vexqq"))


# --- the defect -------------------------------------------------------------

def test_lookup_follows_the_flip_with_no_reset(ds):
    assert cv._stat_range(cv._lookup("Vexqq")) == 125
    assert _vex_lean() == "ad"
    _point(ds, _B)
    assert cv._stat_range(cv._lookup("Vexqq")) == 550
    assert _vex_lean() == "ap"


def test_champion_new_in_the_flipped_patch_resolves(ds):
    assert cv._lookup("Nuvqq") is None
    _point(ds, _B)
    assert cv._lookup("Nuvqq")["id"] == "NuvqqPrime"


def test_alias_index_follows_the_flip(ds):
    assert cv._lookup("NuvqqPrime") is None
    _point(ds, _B)
    # The DDragon id differs from every display name, so it resolves only
    # through the alias index, which must be rebuilt with the names.
    assert cv._lookup("NuvqqPrime")["name"] == "Nuvqq"


def test_compute_factors_follows_the_flip(ds):
    team = ["Vexqq", "Brolqq", "Tirqq"]
    before = cv.compute_factors(team)
    assert (before["n"], before["ranged_count"], before["ap_count"]) == (3, 1, 0)
    _point(ds, _B)
    after = cv.compute_factors(team)
    assert (after["n"], after["ranged_count"], after["ap_count"]) == (3, 2, 1)


def test_build_records_the_patch_and_the_published_index(ds):
    index = cv._load_index()
    assert index
    assert cv._INDEX_BUILT is not None
    assert cv._INDEX_BUILT[0] == _A
    assert cv._INDEX_BUILT[1] is index
    assert cv._champ_index is index
    _point(ds, _B)
    flipped = cv._load_index()
    assert flipped is not index
    assert cv._INDEX_BUILT[0] == _B
    assert cv._INDEX_BUILT[1] is flipped


# --- the cache still holds ----------------------------------------------------

def test_same_patch_is_served_by_identity_with_no_reread(ds, monkeypatch):
    calls = _count_reads(monkeypatch)
    first = cv._load_index()
    for _ in range(5):
        assert cv._load_index() is first
    assert calls == [_A]


def test_flip_rebuilds_once_then_holds(ds, monkeypatch):
    calls = _count_reads(monkeypatch)
    cv._load_index()
    _point(ds, _B)
    flipped = cv._load_index()
    for _ in range(3):
        assert cv._load_index() is flipped
    assert calls == [_A, _B]


# --- fail-soft directions -------------------------------------------------------

def test_failed_rebuild_serves_the_loaded_index_and_warns_once(
        ds, clock, monkeypatch, caplog):
    caplog.set_level(logging.WARNING, logger=_LOGGER)
    calls = _count_reads(monkeypatch)
    loaded = cv._load_index()
    _point(ds, _GONE)
    assert cv._load_index() is loaded
    assert cv._stat_range(cv._lookup("Vexqq")) == 125
    # Inside the backoff window the loader stays off the disk.
    assert cv._load_index() is loaded
    assert calls == [_A, _GONE]
    clock[0] += 60.0
    assert cv._load_index() is loaded
    assert calls == [_A, _GONE, _GONE]
    warns = [r for r in caplog.records if r.levelno >= logging.WARNING]
    assert len(warns) == 1, [r.getMessage() for r in warns]


def test_failed_rebuild_keeps_the_alias_index_paired(ds):
    cv._load_index()
    _point(ds, _GONE)
    cv._load_index()
    # Patch A's ids still resolve; B's never leaked in half-built.
    assert cv._lookup("NuvqqPrime") is None
    assert cv._lookup("Vexqq")["stats"]["attackrange"] == 125


def test_rebuild_lands_once_the_new_patch_appears(ds, clock):
    loaded = cv._load_index()
    _point(ds, _GONE)
    assert cv._load_index() is loaded
    _plant(ds, _GONE, _DATA_B)
    clock[0] += 60.0
    healed = cv._load_index()
    assert healed is not loaded
    assert cv._INDEX_BUILT[0] == _GONE
    assert cv._lookup("Nuvqq") is not None


def test_junk_rebuild_serves_the_loaded_index(ds):
    loaded = cv._load_index()
    (ds / _B / "champions.json").write_text("[1, 2]", encoding="utf-8")
    _point(ds, _B)
    assert cv._load_index() is loaded


@pytest.mark.parametrize("token", ["", "   ", "../escape", "a/b", "c:x"])
def test_unreadable_or_refused_pointer_serves_the_loaded_index(
        ds, monkeypatch, token):
    calls = _count_reads(monkeypatch)
    loaded = cv._load_index()
    _point(ds, token)
    assert cv._load_index() is loaded
    assert calls == [_A]


def test_missing_pointer_serves_the_loaded_index(ds, monkeypatch):
    calls = _count_reads(monkeypatch)
    loaded = cv._load_index()
    (ds / "current.txt").unlink()
    assert cv._load_index() is loaded
    assert calls == [_A]


def test_first_ever_failure_answers_empty_and_caches_nothing(ds, clock):
    _point(ds, _GONE)
    assert cv._load_index() == {}
    assert cv._INDEX_BUILT is None
    _point(ds, _A)
    clock[0] += 60.0
    assert cv._load_index()


# --- seams ------------------------------------------------------------------------

def test_injected_index_is_served_as_set(ds, monkeypatch):
    cv._load_index()
    injected = {"vexqq": _champ("Vexqq", rng=777)}
    monkeypatch.setattr(cv, "_champ_index", injected)
    _point(ds, _B)
    assert cv._load_index() is injected


def test_reset_cache_clears_the_build_record(ds):
    cv._load_index()
    assert cv._INDEX_BUILT is not None
    cv._reset_cache()
    assert cv._INDEX_BUILT is None
    assert cv._champ_index == {}
    assert cv._alias_index == {}
