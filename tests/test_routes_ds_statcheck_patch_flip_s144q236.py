"""/api/ds-statcheck follows a DS patch flip without a restart (S144-Q-236).

Defect (measured at lane/queue 8637f4c3a): ``dashboard/routes_ds_statcheck.py``
``_load_engine`` memoized ``DataSnapshot.load()`` in the module global
``_SNAPSHOT`` for the process lifetime, and its 300 s response cache was keyed
without the DS patch. ``tools/daemon_slayer_extract.py`` rewrites
``data/daemon_slayer/current.txt`` from another process, so after an extract
the stat sandbox kept answering from the OLD patch's champion stats until RC
restarted, and a cached old-patch answer was served for up to the TTL (same
root as S144-R-34 (f) / S144-Q-235; sibling sites routes_damage_mix and
routes_draft_score already ship the fix).

Contract pinned here:
  * a flip of current.txt to another patch is served on the next request,
    with no ``_reset_caches()`` call;
  * an unchanged pointer does not re-load the snapshot;
  * a failed rebuild keeps serving the loaded snapshot, warns once per
    failure streak and backs off through a FailedLoadGate (RM-443 shape);
  * an unreadable or blank pointer keeps serving the loaded snapshot;
  * a snapshot assigned to ``_SNAPSHOT`` from outside is served as set;
  * with nothing loaded, a failed load still raises (the route's 503);
  * the response cache key carries the patch current.txt named when the
    request began, so an old-patch answer is a miss after the flip and an
    answer computed across a flip is a miss afterwards.

The temp DS tree holds two patch directories built from the four files
``DataSnapshot.load`` requires, copied from the real current patch; patch B
raises Annie's base attack damage, so the resolved ``stats.ad`` must move.

ASCII only - use " - " for a clause break (repo hard rule).
"""
from __future__ import annotations

import json
import logging
import shutil
from pathlib import Path

import pytest

from core.failed_load_gate import FailedLoadGate
from dashboard import routes_ds_statcheck as R

_REAL_DS = Path(__file__).resolve().parent.parent / "data" / "daemon_slayer"
_REQUIRED = ("manifest.json", "champions.json", "items.json", "scenarios.json")
_PATCH_A = "91.1.1"
_PATCH_B = "91.2.1"
_MISSING = "91.9.1"
_CHAMP = "Annie"
_BOOSTED_AD = 3000
_QUERY = "/api/ds-statcheck?champion=Annie&level=1&target_armor=50&target_mr=50"


class _WFile:
    def __init__(self) -> None:
        self.chunks: list[bytes] = []

    def write(self, b: bytes) -> None:
        self.chunks.append(b)


class _Handler:
    def __init__(self, path: str) -> None:
        self.path = path
        self.wfile = _WFile()
        self.status: int | None = None

    def send_response(self, code: int) -> None:
        self.status = code

    def send_header(self, k: str, v: str) -> None:
        pass

    def end_headers(self) -> None:
        pass


def _serve(path: str = _QUERY) -> dict:
    h = _Handler(path)
    R._serve_ds_statcheck(h)
    body = json.loads(b"".join(h.wfile.chunks).decode("utf-8"))
    assert h.status == 200, body
    assert body["ok"] is True, body
    return body


@pytest.fixture(scope="module")
def ds_tree(tmp_path_factory) -> Path:
    real_patch = (_REAL_DS / "current.txt").read_text(encoding="utf-8").strip()
    src = _REAL_DS / real_patch
    root = tmp_path_factory.mktemp("ds_flip_statcheck")
    for patch in (_PATCH_A, _PATCH_B):
        dst = root / patch
        dst.mkdir()
        for name in _REQUIRED:
            shutil.copyfile(src / name, dst / name)
    champs_b = root / _PATCH_B / "champions.json"
    doc = json.loads(champs_b.read_text(encoding="utf-8"))
    doc["data"][_CHAMP]["stats"]["attackdamage"] = _BOOSTED_AD
    champs_b.write_bytes(json.dumps(doc).encode("utf-8"))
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
    monkeypatch.setattr(R, "_DS_DIR", ds_tree, raising=False)
    monkeypatch.setattr(R, "_SNAPSHOT_GATE", FailedLoadGate(), raising=False)
    _point(ds_tree, _PATCH_A)
    R._reset_caches()
    yield R
    R._reset_caches()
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


@pytest.fixture
def dps_spy(monkeypatch):
    """compute_dps wrapped: counts calls and can run a hook mid-compute.

    Installed before the route's first engine load (the ``route`` fixture
    has cleared the memo), so the route picks the wrapper up."""
    from agents.daemon_slayer import dps

    calls = {"n": 0, "during": None}
    orig = dps.compute_dps

    def _spy(*a, **kw):
        calls["n"] += 1
        if calls["during"] is not None:
            calls["during"]()
        return orig(*a, **kw)

    monkeypatch.setattr(dps, "compute_dps", _spy)
    return calls


def _ad(body: dict) -> float:
    return body["stats"]["ad"]


# --- the engine snapshot ----------------------------------------------------

def test_patch_flip_serves_new_snapshot_without_reset(route, ds_tree):
    first, _ = route._load_engine()
    assert first.patch == _PATCH_A
    _point(ds_tree, _PATCH_B)
    second, _ = route._load_engine()
    assert second.patch == _PATCH_B
    assert second.champions[_CHAMP]["stats"]["attackdamage"] == _BOOSTED_AD


def test_route_stats_follow_the_flip(route, ds_tree):
    before = _ad(_serve())
    _point(ds_tree, _PATCH_B)
    body = _serve()
    assert body["cached"] is False
    assert _ad(body) > before
    assert _ad(body) >= _BOOSTED_AD


def test_unchanged_pointer_loads_once(route, load_count):
    a, _ = route._load_engine()
    b, _ = route._load_engine()
    assert a is b
    assert load_count["n"] == 1


def test_first_load_strips_pointer_whitespace(route, ds_tree, load_count):
    (ds_tree / "current.txt").write_bytes(
        b"  " + _PATCH_A.encode("ascii") + b" \r\n")
    a, _ = route._load_engine()
    b, _ = route._load_engine()
    assert a is b and a.patch == _PATCH_A
    assert load_count["n"] == 1


def test_failed_rebuild_serves_loaded_and_backs_off(route, ds_tree, load_count,
                                                    caplog):
    loaded, _ = route._load_engine()
    _point(ds_tree, _MISSING)  # no such directory
    with caplog.at_level(logging.WARNING, logger="rc.web_dashboard"):
        assert route._load_engine()[0] is loaded
        assert route._load_engine()[0] is loaded
    assert load_count["n"] == 2  # the first load + ONE failed rebuild
    warnings = [r for r in caplog.records if r.levelno >= logging.WARNING]
    assert len(warnings) == 1
    # The route still answers, from the loaded patch.
    assert _ad(_serve()) < _BOOSTED_AD


def test_failed_rebuild_recovers_when_gate_reopens(route, ds_tree, monkeypatch,
                                                   caplog):
    monkeypatch.setattr(route, "_SNAPSHOT_GATE", FailedLoadGate(retry_after_s=0))
    loaded, _ = route._load_engine()
    _point(ds_tree, _MISSING)
    with caplog.at_level(logging.WARNING, logger="rc.web_dashboard"):
        assert route._load_engine()[0] is loaded
        assert route._load_engine()[0] is loaded  # retried: the gate is open
    # One warning per failure streak, not one per failed attempt.
    assert len([r for r in caplog.records if r.levelno >= logging.WARNING]) == 1
    _point(ds_tree, _PATCH_B)
    assert route._load_engine()[0].patch == _PATCH_B


def test_a_success_ends_the_streak_so_the_next_failure_warns(route, ds_tree,
                                                             monkeypatch,
                                                             caplog):
    monkeypatch.setattr(route, "_SNAPSHOT_GATE", FailedLoadGate(retry_after_s=0))
    route._load_engine()
    with caplog.at_level(logging.WARNING, logger="rc.web_dashboard"):
        _point(ds_tree, _MISSING)
        route._load_engine()
        _point(ds_tree, _PATCH_B)
        assert route._load_engine()[0].patch == _PATCH_B  # rebuilt
        _point(ds_tree, _MISSING)
        assert route._load_engine()[0].patch == _PATCH_B  # a NEW streak
    assert len([r for r in caplog.records if r.levelno >= logging.WARNING]) == 2


def test_unreadable_pointer_serves_loaded(route, ds_tree, load_count):
    loaded, _ = route._load_engine()
    (ds_tree / "current.txt").unlink()
    assert route._load_engine()[0] is loaded
    (ds_tree / "current.txt").write_bytes(b"   \n")
    assert route._load_engine()[0] is loaded
    assert load_count["n"] == 1


def test_injected_snapshot_served_as_set(route, ds_tree):
    route._load_engine()
    injected = object()
    route._SNAPSHOT = injected
    _point(ds_tree, _PATCH_B)
    assert route._load_engine()[0] is injected


def test_nothing_loaded_and_load_fails_is_503(route, ds_tree):
    _point(ds_tree, _MISSING)
    with pytest.raises(FileNotFoundError):
        route._load_engine()
    h = _Handler(_QUERY)
    route._serve_ds_statcheck(h)
    assert h.status == 503
    _point(ds_tree, _PATCH_A)
    assert route._load_engine()[0].patch == _PATCH_A


def test_pointer_dir_is_the_loader_default_root():
    """The route reads the pointer from ``_DS_DIR`` and loads with
    ``data_root=_DS_DIR``; that is the loader's own default, so the patch it
    compares is the one ``DataSnapshot.load()`` would pick."""
    from agents.daemon_slayer import data_loader

    assert R._DS_DIR.resolve() == Path(data_loader._DEFAULT_DATA_ROOT).resolve()


def test_reset_clears_the_build_record(route, load_count):
    route._load_engine()
    route._reset_caches()
    assert route._SNAPSHOT is None
    assert route._SNAPSHOT_BUILT is None
    route._load_engine()
    assert load_count["n"] == 2


# --- the response cache -----------------------------------------------------

def test_cached_answer_is_a_hit_while_the_patch_is_unchanged(route, dps_spy):
    first = _serve()
    second = _serve()
    assert dps_spy["n"] == 1
    assert first["cached"] is False and second["cached"] is True


def test_cached_answer_is_a_miss_after_the_flip(route, ds_tree, dps_spy):
    _serve()
    _point(ds_tree, _PATCH_B)
    body = _serve()
    assert dps_spy["n"] == 2
    assert body["cached"] is False
    assert _ad(body) >= _BOOSTED_AD
    assert _serve()["cached"] is True  # cached again under patch B
    assert dps_spy["n"] == 2


def test_entry_computed_across_the_flip_is_a_miss(route, ds_tree, dps_spy):
    """The patch is read BEFORE the compute: an answer whose computation
    began under patch A is never served as a patch-B answer."""
    dps_spy["during"] = lambda: _point(ds_tree, _PATCH_B)
    _serve()
    dps_spy["during"] = None
    body = _serve()
    assert dps_spy["n"] == 2
    assert body["cached"] is False
    assert _ad(body) >= _BOOSTED_AD


def test_unreadable_pointer_still_caches(route, ds_tree, dps_spy):
    _serve()  # loads patch A
    (ds_tree / "current.txt").unlink()
    _serve()
    assert _serve()["cached"] is True
    assert dps_spy["n"] == 2
    _point(ds_tree, _PATCH_A)
    assert _serve()["cached"] is True  # the patch-A entry from the first call
    assert dps_spy["n"] == 2


def test_missing_and_blank_pointer_share_one_key(route, ds_tree, dps_spy):
    """Both are "no patch named": an answer made while the pointer is missing
    is a hit while it is blank, and a miss once a patch is named."""
    route._load_engine()
    (ds_tree / "current.txt").unlink()
    _serve()
    (ds_tree / "current.txt").write_bytes(b"  \r\n")
    assert _serve()["cached"] is True
    assert dps_spy["n"] == 1
    _point(ds_tree, _PATCH_A)
    assert _serve()["cached"] is False
    assert dps_spy["n"] == 2
