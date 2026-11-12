"""/api/damage-mix follows a DS patch flip without a restart (S144-Q-236).

Defect (measured at lane/queue a823484ac): ``dashboard/routes_damage_mix.py``
``_get_snapshot`` memoized ``DataSnapshot.load()`` in the module global
``_SNAPSHOT`` for the process lifetime. ``tools/daemon_slayer_extract.py``
rewrites ``data/daemon_slayer/current.txt`` from another process, so after an
extract the route kept answering from the OLD patch's champions and items
until RC restarted (same root as S144-R-34 (f) / S144-Q-235).

Contract pinned here:
  * a flip of current.txt to another patch is served on the next request,
    with no ``_reset_caches()`` call;
  * an unchanged pointer does not re-load the snapshot (the RM-memo the
    route was built for stays);
  * a failed rebuild keeps serving the loaded snapshot, warns once per
    failure streak and backs off through a FailedLoadGate (RM-443 shape);
  * an unreadable or blank pointer keeps serving the loaded snapshot;
  * a snapshot assigned to ``_SNAPSHOT`` from outside (the test seam) is
    served as set;
  * with nothing loaded, a failed load still raises (the route's fixed
    500), exactly as before.

The temp DS tree holds two patch directories built from the four files
``DataSnapshot.load`` requires, copied from the real current patch; patch B
raises Black Cleaver's flat AD so the route's physical DPS must move.

ASCII only - use " - " for a clause break (repo hard rule).
"""
from __future__ import annotations

import json
import logging
import shutil
from pathlib import Path

import pytest

from core.failed_load_gate import FailedLoadGate
from dashboard import routes_damage_mix as rdm

_REAL_DS = Path(__file__).resolve().parent.parent / "data" / "daemon_slayer"
_REQUIRED = ("manifest.json", "champions.json", "items.json", "scenarios.json")
_PATCH_A = "91.1.1"
_PATCH_B = "91.2.1"
_ITEM = "3071"  # Black Cleaver
_BOOSTED_AD = 1045


class _Harness:
    def __init__(self, qs: str):
        self.path = f"/api/damage-mix?{qs}"
        self.status = None
        self.body = b""

    def _send(self, status, body, content_type):
        self.status = status
        self.body = body

    def parsed(self) -> dict:
        return json.loads(self.body.decode("utf-8"))


@pytest.fixture(scope="module")
def ds_tree(tmp_path_factory) -> Path:
    real_patch = (_REAL_DS / "current.txt").read_text(encoding="utf-8").strip()
    src = _REAL_DS / real_patch
    root = tmp_path_factory.mktemp("ds_flip")
    for patch in (_PATCH_A, _PATCH_B):
        dst = root / patch
        dst.mkdir()
        for name in _REQUIRED:
            shutil.copyfile(src / name, dst / name)
    items_b = root / _PATCH_B / "items.json"
    doc = json.loads(items_b.read_text(encoding="utf-8"))
    doc["data"][_ITEM]["stats"]["FlatPhysicalDamageMod"] = _BOOSTED_AD
    items_b.write_bytes(json.dumps(doc).encode("utf-8"))
    return root


def _point(root: Path, patch: str) -> None:
    (root / "current.txt").write_bytes(patch.encode("ascii") + b"\n")


@pytest.fixture
def route(ds_tree, monkeypatch):
    """The route module pointed at the temp tree, caches clear, pointer A.

    The loader's own default root is pointed there too, so the pre-fix
    route (which had no ``_DS_DIR`` and no gate; hence ``raising=False``)
    loads the temp tree and fails these tests on behaviour, not on setup.
    """
    from agents.daemon_slayer import data_loader

    monkeypatch.setattr(data_loader, "_DEFAULT_DATA_ROOT", ds_tree)
    monkeypatch.setattr(rdm, "_DS_DIR", ds_tree, raising=False)
    monkeypatch.setattr(rdm, "_SNAPSHOT_GATE", FailedLoadGate(), raising=False)
    _point(ds_tree, _PATCH_A)
    rdm._reset_caches()
    yield rdm
    rdm._reset_caches()
    _point(ds_tree, _PATCH_A)


@pytest.fixture
def load_count(monkeypatch):
    from agents.daemon_slayer.data_loader import DataSnapshot

    calls = {"n": 0}
    orig = DataSnapshot.load.__func__

    def _counting(cls, *a, **kw):
        calls["n"] += 1
        return orig(cls, *a, **kw)

    monkeypatch.setattr(DataSnapshot, "load", classmethod(_counting))
    return calls


def _physical_dps(mod) -> float:
    h = _Harness(f"champ_id=86&items={_ITEM}&level=11")
    mod._serve_damage_mix(h)
    assert h.status == 200, h.body
    return h.parsed()["physical_dps"]


def test_patch_flip_serves_new_snapshot_without_reset(route, ds_tree):
    first = route._get_snapshot()
    assert first.patch == _PATCH_A
    _point(ds_tree, _PATCH_B)
    second = route._get_snapshot()
    assert second.patch == _PATCH_B
    assert second.items[_ITEM]["stats"]["FlatPhysicalDamageMod"] == _BOOSTED_AD


def test_route_numbers_follow_the_flip(route, ds_tree):
    before = _physical_dps(route)
    _point(ds_tree, _PATCH_B)
    after = _physical_dps(route)
    assert after > before


def test_unchanged_pointer_loads_once(route, load_count):
    a = route._get_snapshot()
    b = route._get_snapshot()
    assert a is b
    assert load_count["n"] == 1


def test_first_load_strips_pointer_whitespace(route, ds_tree, load_count):
    (ds_tree / "current.txt").write_bytes(b"  " + _PATCH_A.encode("ascii") + b" \r\n")
    a = route._get_snapshot()
    b = route._get_snapshot()
    assert a is b and a.patch == _PATCH_A
    assert load_count["n"] == 1


def test_failed_rebuild_serves_loaded_and_backs_off(route, ds_tree, load_count,
                                                    caplog):
    loaded = route._get_snapshot()
    _point(ds_tree, "91.9.1")  # no such directory
    with caplog.at_level(logging.WARNING, logger="rc.web_dashboard"):
        assert route._get_snapshot() is loaded
        assert route._get_snapshot() is loaded
    assert load_count["n"] == 2  # the first load + ONE failed rebuild
    warnings = [r for r in caplog.records if r.levelno >= logging.WARNING]
    assert len(warnings) == 1


def test_failed_rebuild_recovers_when_gate_reopens(route, ds_tree, monkeypatch,
                                                   caplog):
    monkeypatch.setattr(route, "_SNAPSHOT_GATE", FailedLoadGate(retry_after_s=0))
    loaded = route._get_snapshot()
    _point(ds_tree, "91.9.1")
    with caplog.at_level(logging.WARNING, logger="rc.web_dashboard"):
        assert route._get_snapshot() is loaded
        assert route._get_snapshot() is loaded  # retried: the gate is open
    # One warning per failure streak, not one per failed attempt.
    assert len([r for r in caplog.records if r.levelno >= logging.WARNING]) == 1
    _point(ds_tree, _PATCH_B)
    assert route._get_snapshot().patch == _PATCH_B


def test_unreadable_pointer_serves_loaded(route, ds_tree, load_count):
    loaded = route._get_snapshot()
    (ds_tree / "current.txt").unlink()
    assert route._get_snapshot() is loaded
    (ds_tree / "current.txt").write_bytes(b"   \n")
    assert route._get_snapshot() is loaded
    assert load_count["n"] == 1


def test_injected_snapshot_served_as_set(route, ds_tree):
    route._get_snapshot()
    injected = object()
    route._SNAPSHOT = injected
    _point(ds_tree, _PATCH_B)
    assert route._get_snapshot() is injected


def test_nothing_loaded_and_load_fails_raises(route, ds_tree):
    _point(ds_tree, "91.9.1")
    with pytest.raises(FileNotFoundError):
        route._get_snapshot()
    h = _Harness(f"champ_id=86&items={_ITEM}&level=11")
    route._serve_damage_mix(h)
    assert h.status == 500


def test_pointer_dir_is_the_loader_default_root():
    """The route reads the pointer from ``_DS_DIR`` and loads with
    ``data_root=_DS_DIR``; that is the loader's own default, so the patch the
    route compares is the one ``DataSnapshot.load()`` would pick."""
    from agents.daemon_slayer import data_loader

    assert rdm._DS_DIR.resolve() == Path(data_loader._DEFAULT_DATA_ROOT).resolve()


def test_reset_clears_the_build_record(route, ds_tree, load_count):
    route._get_snapshot()
    route._reset_caches()
    assert route._SNAPSHOT is None
    assert route._SNAPSHOT_BUILT is None
    route._get_snapshot()
    assert load_count["n"] == 2
