"""S144-Q-235 (S144-R-34 (f)): the three DS snapshot indexes follow a patch flip.

``core/daemon_slayer_client.py`` caches three indexes read from the patch that
``data/daemon_slayer/current.txt`` names: the champion attackrange index, the
ability-data presence index and the wiki staleness report index. They were
filled once and kept for the process lifetime, and ``reset_snapshot_indexes()``
had no non-test caller, while ``current.txt`` is rewritten by the separate
``tools/daemon_slayer_extract.py``. So after an extract RC kept the old patch's
indexes until it restarted: a champion new in that patch read attack range 0.0
(the melee fallback) and "no ability data".

Each index now remembers the patch it was built from and rebuilds when
``current.txt`` names another one, with no reset call. These tests point
``_DS_DATA_DIR`` at a temp tree, load an index, flip ``current.txt`` to a
second patch holding a new champion, and read again.

Fail-soft directions pinned here as well: an unreadable pointer or a failed
build for the new patch keeps serving the index already loaded (a half-done
extract never blanks a working index), and the failed build backs off through
the index's ``FailedLoadGate`` and warns once, as RM-443 does for a first load.
"""
from __future__ import annotations

import json
import logging
import time
from pathlib import Path

import pytest

import core.daemon_slayer_client as M

_OLD = "90.1.1"
_NEW = "90.2.1"
# A name no canonical resolver knows, so it passes through to a plain key.
_NEWCHAMP = "Zorblaxqq"


class _Clock:
    def __init__(self) -> None:
        self.now = 2_000_000.0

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
    M.reset_snapshot_indexes()
    yield
    M.reset_snapshot_indexes()


def _champions(rows: dict[str, float]) -> str:
    return json.dumps({"data": {
        cid: {"name": cid, "stats": {"attackrange": rng}}
        for cid, rng in rows.items()
    }})


def _tree(tmp_path: Path, monkeypatch) -> Path:
    ds = tmp_path / "daemon_slayer"
    (ds / _OLD).mkdir(parents=True)
    (ds / _NEW).mkdir(parents=True)
    (ds / "current.txt").write_text(_OLD, encoding="utf-8")
    monkeypatch.setattr(M, "_DS_DATA_DIR", ds)
    M.reset_snapshot_indexes()
    return ds


def _flip(ds: Path, patch: str = _NEW) -> None:
    (ds / "current.txt").write_text(patch, encoding="utf-8")


def _warnings(caplog) -> list[str]:
    return [r.getMessage() for r in caplog.records
            if r.name == M.logger.name and r.levelno >= logging.WARNING]


# -- the filed acceptance: a flip rebuilds with no reset call ---------------


def test_attackrange_follows_a_patch_flip(tmp_path, monkeypatch):
    ds = _tree(tmp_path, monkeypatch)
    (ds / _OLD / "champions.json").write_text(
        _champions({"Lux": 550.0}), encoding="utf-8")
    (ds / _NEW / "champions.json").write_text(
        _champions({"Lux": 550.0, _NEWCHAMP: 175.0}), encoding="utf-8")

    assert M.champion_attackrange("Lux") == 550.0
    assert M.champion_attackrange(_NEWCHAMP) == 0.0

    _flip(ds)
    assert M.champion_attackrange(_NEWCHAMP) == 175.0


def test_attackrange_value_change_follows_a_flip(tmp_path, monkeypatch):
    """A champion present in both patches with a new range reads the new one."""
    ds = _tree(tmp_path, monkeypatch)
    (ds / _OLD / "champions.json").write_text(
        _champions({"Lux": 550.0}), encoding="utf-8")
    (ds / _NEW / "champions.json").write_text(
        _champions({"Lux": 600.0}), encoding="utf-8")
    assert M.champion_attackrange("Lux") == 550.0
    _flip(ds)
    assert M.champion_attackrange("Lux") == 600.0


def test_ability_presence_follows_a_patch_flip(tmp_path, monkeypatch):
    ds = _tree(tmp_path, monkeypatch)
    (ds / _OLD / "champion_abilities.json").write_text(
        json.dumps({"Lux": {"q": {}}}), encoding="utf-8")
    (ds / _NEW / "champion_abilities.json").write_text(
        json.dumps({"Lux": {"q": {}}, _NEWCHAMP: {"q": {}}}), encoding="utf-8")

    assert M.champion_has_ability_data(_NEWCHAMP) is False
    _flip(ds)
    assert M.champion_has_ability_data(_NEWCHAMP) is True


def test_staleness_report_follows_a_patch_flip(tmp_path, monkeypatch):
    """The old patch's report names Lux; the new patch has no report, which is
    the legitimate empty index, so Lux is no longer stale."""
    ds = _tree(tmp_path, monkeypatch)
    (ds / _OLD / "ability_staleness.json").write_text(
        json.dumps({"stale_champions": ["Lux"]}), encoding="utf-8")

    assert M._champion_is_stale("Lux") is True
    _flip(ds)
    assert M._champion_is_stale("Lux") is False


def test_tri_state_status_follows_a_patch_flip(tmp_path, monkeypatch):
    """The public composition reads both refreshed indexes."""
    ds = _tree(tmp_path, monkeypatch)
    (ds / _OLD / "champion_abilities.json").write_text(
        json.dumps({"Lux": {"q": {}}}), encoding="utf-8")
    (ds / _NEW / "champion_abilities.json").write_text(
        json.dumps({"Lux": {"q": {}}, _NEWCHAMP: {"q": {}}}), encoding="utf-8")
    (ds / _NEW / "ability_staleness.json").write_text(
        json.dumps({"stale_champions": [_NEWCHAMP]}), encoding="utf-8")

    assert M.champion_ability_data_status(_NEWCHAMP) == M.ABILITY_DATA_ABSENT
    _flip(ds)
    assert M.champion_ability_data_status(_NEWCHAMP) == M.ABILITY_DATA_STALE


def test_flip_back_rebuilds_again(tmp_path, monkeypatch):
    ds = _tree(tmp_path, monkeypatch)
    (ds / _OLD / "champions.json").write_text(
        _champions({"Lux": 550.0}), encoding="utf-8")
    (ds / _NEW / "champions.json").write_text(
        _champions({"Lux": 600.0}), encoding="utf-8")
    assert M.champion_attackrange("Lux") == 550.0
    _flip(ds)
    assert M.champion_attackrange("Lux") == 600.0
    _flip(ds, _OLD)
    assert M.champion_attackrange("Lux") == 550.0


# -- controls: what must NOT change -----------------------------------------


def test_unchanged_pointer_keeps_the_cached_index(tmp_path, monkeypatch):
    """A cached success still ignores the data file while the pointer holds."""
    ds = _tree(tmp_path, monkeypatch)
    target = ds / _OLD / "champions.json"
    target.write_text(_champions({"Lux": 550.0}), encoding="utf-8")
    assert M.champion_attackrange("Lux") == 550.0
    target.write_text(_champions({"Lux": 1.0}), encoding="utf-8")
    assert M.champion_attackrange("Lux") == 550.0


def test_pointer_whitespace_is_not_a_flip(tmp_path, monkeypatch, caplog):
    """current.txt is compared stripped, as it is read for the path: a
    trailing newline neither rebuilds nor counts as a failed load."""
    ds = _tree(tmp_path, monkeypatch)
    target = ds / _OLD / "champions.json"
    target.write_text(_champions({"Lux": 550.0}), encoding="utf-8")
    caplog.set_level(logging.DEBUG)
    assert M.champion_attackrange("Lux") == 550.0
    target.write_text(_champions({"Lux": 1.0}), encoding="utf-8")
    (ds / "current.txt").write_text(_OLD + "\n", encoding="utf-8")
    assert M.champion_attackrange("Lux") == 550.0
    assert _warnings(caplog) == []
    assert M._ATTACKRANGE_GATE.should_attempt()


def test_first_load_strips_the_pointer(tmp_path, monkeypatch):
    """A pointer written with a trailing newline (as editors and the extract
    may leave it) still resolves the patch directory on the first load."""
    ds = _tree(tmp_path, monkeypatch)
    (ds / "current.txt").write_text(_OLD + "\r\n", encoding="utf-8")
    (ds / _OLD / "champions.json").write_text(
        _champions({"Lux": 550.0}), encoding="utf-8")
    assert M.champion_attackrange("Lux") == 550.0


def test_unreadable_pointer_keeps_serving_the_loaded_index(
    tmp_path, monkeypatch, caplog,
):
    """A pointer mid-rewrite is not a load failure: the loaded index is served
    silently, with no warning and no gate backoff."""
    ds = _tree(tmp_path, monkeypatch)
    (ds / _OLD / "champions.json").write_text(
        _champions({"Lux": 550.0}), encoding="utf-8")
    caplog.set_level(logging.DEBUG)
    assert M.champion_attackrange("Lux") == 550.0
    (ds / "current.txt").unlink()
    assert M.champion_attackrange("Lux") == 550.0
    assert _warnings(caplog) == []
    assert M._ATTACKRANGE_GATE.should_attempt()


def test_failed_build_for_the_new_patch_keeps_the_old_index_and_backs_off(
    tmp_path, monkeypatch, clock, caplog,
):
    """A flip to a patch whose champions.json is not there yet (an extract in
    flight) serves the old index, warns once, waits out the gate, then
    rebuilds once the file lands."""
    ds = _tree(tmp_path, monkeypatch)
    (ds / _OLD / "champions.json").write_text(
        _champions({"Lux": 550.0}), encoding="utf-8")
    caplog.set_level(logging.DEBUG)
    assert M.champion_attackrange("Lux") == 550.0

    _flip(ds)
    assert M.champion_attackrange("Lux") == 550.0
    assert M.champion_attackrange("Lux") == 550.0
    assert len(_warnings(caplog)) == 1, _warnings(caplog)

    (ds / _NEW / "champions.json").write_text(
        _champions({"Lux": 600.0}), encoding="utf-8")
    assert M.champion_attackrange("Lux") == 550.0  # still inside the backoff
    clock.advance(M._ATTACKRANGE_GATE.retry_after_s + 1.0)
    assert M.champion_attackrange("Lux") == 600.0


def test_injected_index_is_served_as_set(tmp_path, monkeypatch):
    """An index assigned from outside the loader (the test seam several files
    use) carries no build patch and is served as set, even when the pointer
    names a patch it was never built from."""
    ds = _tree(tmp_path, monkeypatch)
    for patch in (_OLD, _NEW):
        (ds / patch / "champion_abilities.json").write_text(
            json.dumps({"Lux": {"q": {}}}), encoding="utf-8")
    assert M.champion_has_ability_data("Lux") is True
    monkeypatch.setattr(M, "_champ_ability_index", {"mel": True})
    _flip(ds)
    assert M.champion_has_ability_data("Mel") is True
    assert M.champion_has_ability_data("Lux") is False


def test_reset_still_drops_every_index(tmp_path, monkeypatch):
    ds = _tree(tmp_path, monkeypatch)
    (ds / _OLD / "champions.json").write_text(
        _champions({"Lux": 550.0}), encoding="utf-8")
    assert M.champion_attackrange("Lux") == 550.0
    M.reset_snapshot_indexes()
    assert M._champ_attackrange_index is None
    assert M._champ_ability_index is None
    assert M._champ_stale_index is None
