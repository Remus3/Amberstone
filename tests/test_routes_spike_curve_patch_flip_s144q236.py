"""/api/spike-curve follows a DS patch flip without a restart (S144-Q-236).

Defect (measured at lane/queue 38965b736): ``dashboard/routes_spike_curve.py``
``_load_snapshot`` memoized ``DataSnapshot.load()`` in the module global
``_SNAPSHOT`` for the process lifetime, and the two caches built from it
(``_CHAMP_CURVE_CACHE``, 24 h; ``_RESPONSE_CACHE``, 5 min) carried no record
of the patch they were computed from. ``tools/daemon_slayer_extract.py``
rewrites ``data/daemon_slayer/current.txt`` from another process, so after an
extract the route kept answering from the OLD patch until RC restarted (same
root as S144-R-34 (f) / S144-Q-235). ``_load_id_to_slug`` had the same shape
over ``data/meta/ddragon_champions.json``, and memoized a FAILED read as an
empty map, which pinned the route at 503 until a restart.

Contract pinned here:
  * a flip of current.txt is served on the next request with no
    ``_reset_caches()`` call: the snapshot, the per-champ curves and the
    team response all follow it;
  * an unchanged pointer does not re-load the snapshot, and a repeated
    request is still a response-cache hit;
  * a failed rebuild keeps serving the loaded snapshot, warns once per
    failure streak and backs off through a FailedLoadGate (RM-443 shape);
  * an unreadable or blank pointer keeps serving the loaded snapshot;
  * a snapshot assigned to ``_SNAPSHOT`` from outside (the test seam) is
    served as set;
  * with nothing loaded, a failed load still answers the route's 503;
  * the id->slug map is re-read when its file changes, a missing file is
    retried once it appears, and a torn rewrite keeps the loaded map.

The temp DS tree holds two patch directories built from the four files
``DataSnapshot.load`` requires, copied from the real current patch; patch B
raises the carry build's first item's flat AD so a carry curve must move.

ASCII only - use " - " for a clause break (repo hard rule).
"""
from __future__ import annotations

import json
import logging
import os
import shutil
from pathlib import Path

import pytest

from core.failed_load_gate import FailedLoadGate
from dashboard import routes_spike_curve as rsc

_REAL_DS = Path(__file__).resolve().parent.parent / "data" / "daemon_slayer"
_REQUIRED = ("manifest.json", "champions.json", "items.json", "scenarios.json")
_PATCH_A = "91.1.1"
_PATCH_B = "91.2.1"
_BOOSTED_AD = 1045
_CARRY_BUILD_ITEM = "3094"  # first item of the carry build (minute 8)

_ALLY = "222,22,51,145,67"
_ENEMY = "54,33,113,154,31"


class _Harness:
    def __init__(self, qs: str):
        self.path = f"/api/spike-curve?{qs}"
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
    doc["data"][_CARRY_BUILD_ITEM]["stats"]["FlatPhysicalDamageMod"] = _BOOSTED_AD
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
    monkeypatch.setattr(rsc, "_DS_DIR", ds_tree, raising=False)
    monkeypatch.setattr(rsc, "_SNAPSHOT_GATE", FailedLoadGate(), raising=False)
    monkeypatch.setattr(rsc, "_SNAPSHOT", None)
    monkeypatch.setattr(rsc, "_SNAPSHOT_BUILT", None, raising=False)
    _point(ds_tree, _PATCH_A)
    rsc._reset_caches()
    yield rsc
    rsc._reset_caches()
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


def _request(mod) -> dict:
    h = _Harness(f"ally={_ALLY}&enemy={_ENEMY}&mode=SR")
    mod._serve_spike_curve(h)
    assert h.status == 200, h.body
    return h.parsed()


# --- the DS snapshot ------------------------------------------------------


def test_patch_flip_serves_new_snapshot_without_reset(route, ds_tree):
    first = route._load_snapshot()
    assert first.patch == _PATCH_A
    _point(ds_tree, _PATCH_B)
    second = route._load_snapshot()
    assert second.patch == _PATCH_B
    stats = second.items[_CARRY_BUILD_ITEM]["stats"]
    assert stats["FlatPhysicalDamageMod"] == _BOOSTED_AD


def test_unchanged_pointer_loads_once(route, load_count):
    a = route._load_snapshot()
    b = route._load_snapshot()
    assert a is b
    assert load_count["n"] == 1


def test_failed_rebuild_serves_loaded_and_backs_off(route, ds_tree, load_count,
                                                    caplog):
    loaded = route._load_snapshot()
    _point(ds_tree, "91.9.1")  # no such directory
    with caplog.at_level(logging.WARNING, logger="rc.web_dashboard"):
        assert route._load_snapshot() is loaded
        assert route._load_snapshot() is loaded
    assert load_count["n"] == 2  # the first load + ONE failed rebuild
    warnings = [r for r in caplog.records if r.levelno >= logging.WARNING]
    assert len(warnings) == 1


def test_failed_rebuild_recovers_when_gate_reopens(route, ds_tree, monkeypatch,
                                                   caplog):
    monkeypatch.setattr(route, "_SNAPSHOT_GATE", FailedLoadGate(retry_after_s=0))
    loaded = route._load_snapshot()
    _point(ds_tree, "91.9.1")
    with caplog.at_level(logging.WARNING, logger="rc.web_dashboard"):
        assert route._load_snapshot() is loaded
        assert route._load_snapshot() is loaded  # retried: the gate is open
    # One warning per failure streak, not one per failed attempt.
    assert len([r for r in caplog.records if r.levelno >= logging.WARNING]) == 1
    _point(ds_tree, _PATCH_B)
    assert route._load_snapshot().patch == _PATCH_B


def test_unreadable_pointer_serves_loaded(route, ds_tree, load_count):
    loaded = route._load_snapshot()
    (ds_tree / "current.txt").unlink()
    assert route._load_snapshot() is loaded
    (ds_tree / "current.txt").write_bytes(b"   \n")
    assert route._load_snapshot() is loaded
    assert load_count["n"] == 1


def test_injected_snapshot_served_as_set(route, ds_tree):
    route._load_snapshot()
    injected = object()
    route._SNAPSHOT = injected
    _point(ds_tree, _PATCH_B)
    assert route._load_snapshot() is injected


def test_nothing_loaded_and_load_fails_answers_503(route, ds_tree):
    _point(ds_tree, "91.9.1")
    with pytest.raises(FileNotFoundError):
        route._load_snapshot()
    h = _Harness(f"ally={_ALLY}&enemy={_ENEMY}&mode=SR")
    route._serve_spike_curve(h)
    assert h.status == 503
    assert h.parsed() == {"ok": False, "error": "DS engine unavailable"}


def test_pointer_dir_is_the_loader_default_root():
    """The route reads the pointer from ``_DS_DIR`` and loads with
    ``data_root=_DS_DIR``; that is the loader's own default, so the patch the
    route compares is the one ``DataSnapshot.load()`` would pick."""
    from agents.daemon_slayer import data_loader

    assert rsc._DS_DIR.resolve() == Path(data_loader._DEFAULT_DATA_ROOT).resolve()


def test_reset_clears_the_build_record(route, load_count):
    route._load_snapshot()
    route._reset_caches()
    assert route._SNAPSHOT is None
    assert route._SNAPSHOT_BUILT is None
    route._load_snapshot()
    assert load_count["n"] == 2


# --- the caches computed from the snapshot --------------------------------


def test_champ_curve_follows_the_flip(route, ds_tree):
    before = route._build_champ_curve("Jinx", "carry", "SR")
    _point(ds_tree, _PATCH_B)
    after = route._build_champ_curve("Jinx", "carry", "SR")
    assert after is not before
    assert after != before
    # Flipping back serves patch A's numbers again, not B's cached curve.
    _point(ds_tree, _PATCH_A)
    assert route._build_champ_curve("Jinx", "carry", "SR") == before


def test_champ_curve_cached_while_pointer_unchanged(route):
    a = route._build_champ_curve("Jinx", "carry", "SR")
    b = route._build_champ_curve("Jinx", "carry", "SR")
    assert a is b


def test_route_response_follows_the_flip(route, ds_tree):
    before = _request(route)
    again = _request(route)
    assert again["cached"] is True  # the 5 min response cache still works
    _point(ds_tree, _PATCH_B)
    after = _request(route)
    assert after["cached"] is False
    assert after["ally"] != before["ally"]
    # Same team ids, same mode: the public cache_key is unchanged.
    assert after["cache_key"] == before["cache_key"]


def test_response_tagged_with_old_patch_is_not_served(route, ds_tree):
    """A response computed under patch A is not served once the pointer
    names patch B, even inside its 5 min TTL (the tag, not a clear, decides,
    so an in-flight request finishing late cannot re-plant an A answer)."""
    _request(route)
    _point(ds_tree, _PATCH_B)
    assert _request(route)["cached"] is False
    assert _request(route)["cached"] is True


# --- the champion id -> slug map ------------------------------------------


def _write_champs(path: Path, entries: dict[str, str], stamp_ns: int) -> None:
    doc = {"data": {slug: {"key": key, "id": slug} for key, slug in entries.items()}}
    path.write_bytes(json.dumps(doc).encode("utf-8"))
    os.utime(path, ns=(stamp_ns, stamp_ns))


@pytest.fixture
def champs_file(tmp_path, monkeypatch):
    path = tmp_path / "ddragon_champions.json"
    monkeypatch.setattr(rsc, "_DDRAGON_CHAMPIONS", path, raising=False)
    monkeypatch.setattr(rsc, "_ID_TO_SLUG", None)
    monkeypatch.setattr(rsc, "_ID_TO_SLUG_SIG", None, raising=False)
    yield path
    rsc._ID_TO_SLUG = None


def test_id_map_reloads_when_the_file_changes(champs_file):
    _write_champs(champs_file, {"1": "Annie"}, 1_700_000_000_000_000_000)
    assert rsc._load_id_to_slug() == {1: "Annie"}
    _write_champs(champs_file, {"1": "Annie", "950": "Newchamp"},
                  1_700_000_100_000_000_000)
    assert rsc._load_id_to_slug() == {1: "Annie", 950: "Newchamp"}


def test_id_map_read_once_while_file_unchanged(champs_file):
    _write_champs(champs_file, {"1": "Annie"}, 1_700_000_000_000_000_000)
    a = rsc._load_id_to_slug()
    b = rsc._load_id_to_slug()
    assert a is b


def test_id_map_missing_file_retried_once_it_appears(champs_file):
    assert rsc._load_id_to_slug() == {}
    _write_champs(champs_file, {"1": "Annie"}, 1_700_000_000_000_000_000)
    assert rsc._load_id_to_slug() == {1: "Annie"}


def test_id_map_torn_rewrite_keeps_loaded_map(champs_file):
    _write_champs(champs_file, {"1": "Annie"}, 1_700_000_000_000_000_000)
    loaded = rsc._load_id_to_slug()
    champs_file.write_bytes(b'{"data": {"Ann')
    os.utime(champs_file, ns=(1_700_000_100_000_000_000,) * 2)
    assert rsc._load_id_to_slug() is loaded
    champs_file.unlink()
    assert rsc._load_id_to_slug() is loaded


def test_id_map_path_is_the_ddragon_mirror():
    expected = (Path(rsc.__file__).resolve().parent.parent / "data" / "meta"
                / "ddragon_champions.json")
    configured = rsc._DDRAGON_CHAMPIONS
    assert configured == expected
