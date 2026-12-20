"""/api/cc-blended-ehp-threat follows a DS patch flip without a restart.

S144-Q-236, the dashboard/routes_cc_blended_ehp_threat.py site.

Defect (measured at lane/queue d03cbdcbbc): ``_load_snapshot`` memoized
``DataSnapshot.load()`` in the module global ``_SNAPSHOT`` for the process
lifetime, and the 300 s response cache was keyed by (sorted allies, sorted
enemies, mode) with no DS patch. ``tools/daemon_slayer_extract.py`` rewrites
``data/daemon_slayer/current.txt`` from another process, so after an extract
the champ-select CC-threat chip kept scoring rosters from the OLD patch's
champion stats until RC restarted, and a cached old-patch answer was served
for up to the TTL. The sibling routes_ds_knobs, routes_ds_relscore,
routes_ds_statcheck and routes_damage_mix already ship the fix; this module
takes the same shape.

Contract pinned here:
  * a flip of current.txt to another patch is served on the next request,
    with no ``_reset_caches()`` call;
  * an unchanged pointer does not re-load the snapshot;
  * a failed rebuild keeps serving the loaded snapshot, warns once per
    failure streak (scrubbed) and backs off through a FailedLoadGate;
  * an unreadable or blank pointer keeps serving the loaded snapshot;
  * a snapshot assigned to ``_SNAPSHOT`` from outside is served as set;
  * with nothing loaded, a failed load still raises (the route's 503);
  * the response cache key carries the patch current.txt named when the
    request began, so an old-patch answer is a miss after the flip and an
    answer computed across a flip is a miss afterwards.

The temp DS tree holds two copies of the real current patch directory;
patch B adds ``_HP_BUMP`` to every champion's base ``stats.hp``, so the
per-side cc_blended_ehp averages must move.

ASCII only - use " - " for a clause break (repo hard rule).
"""
from __future__ import annotations

import json
import logging
import shutil
from pathlib import Path

import pytest

from core.failed_load_gate import FailedLoadGate
from dashboard import routes_cc_blended_ehp_threat as R

_REAL_DS = Path(__file__).resolve().parent.parent / "data" / "daemon_slayer"
_PATCH_A = "92.1.1"
_PATCH_B = "92.2.1"
_MISSING = "92.9.1"
_HP_BUMP = 100000
_QUERY = "/api/cc-blended-ehp-threat?ally=Annie,Galio&enemy=Leona,Garen&mode=ARAM"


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

    def _send(self, code: int, body: bytes, ctype: str) -> None:
        self.status = code
        self.wfile.write(body)

    def send_response(self, code: int) -> None:
        self.status = code

    def send_header(self, k: str, v: str) -> None:
        pass

    def end_headers(self) -> None:
        pass


def _serve(path: str = _QUERY) -> dict:
    h = _Handler(path)
    R._serve_cc_blended_ehp_threat(h)
    body = json.loads(b"".join(h.wfile.chunks).decode("utf-8"))
    assert h.status == 200, body
    assert body["ok"] is True, body
    return body


@pytest.fixture(scope="module")
def ds_tree(tmp_path_factory) -> Path:
    real_patch = (_REAL_DS / "current.txt").read_text(encoding="utf-8").strip()
    src = _REAL_DS / real_patch
    root = tmp_path_factory.mktemp("ds_flip_cc_threat")
    for patch in (_PATCH_A, _PATCH_B):
        shutil.copytree(src, root / patch)
    champs_b = root / _PATCH_B / "champions.json"
    doc = json.loads(champs_b.read_text(encoding="utf-8"))
    for champ in doc["data"].values():
        stats = champ.get("stats")
        if isinstance(stats, dict) and "hp" in stats:
            stats["hp"] = float(stats["hp"]) + _HP_BUMP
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
def compute_spy(monkeypatch):
    """``R._compute`` wrapped: counts calls and can run a hook mid-compute.

    ``_build`` looks ``_compute`` up in the module on every request, so
    patching the module attribute reaches it."""
    calls = {"n": 0, "during": None}
    orig = R._compute

    def _spy(*a, **kw):
        calls["n"] += 1
        if calls["during"] is not None:
            calls["during"]()
        return orig(*a, **kw)

    monkeypatch.setattr(R, "_compute", _spy)
    return calls


def _bumped(body: dict) -> bool:
    """True when both side averages carry patch B's base-HP bump."""
    return (body["ally_avg_cc_blended_ehp"] > _HP_BUMP
            and body["enemy_avg_cc_blended_ehp"] > _HP_BUMP)


def _unbumped(body: dict) -> bool:
    return (0.0 < body["ally_avg_cc_blended_ehp"] < _HP_BUMP
            and 0.0 < body["enemy_avg_cc_blended_ehp"] < _HP_BUMP)


# --- the engine snapshot ----------------------------------------------------

def test_patch_flip_serves_new_snapshot_without_reset(route, ds_tree):
    first = route._load_snapshot()
    assert first.patch == _PATCH_A
    _point(ds_tree, _PATCH_B)
    second = route._load_snapshot()
    assert second.patch == _PATCH_B


def test_route_body_follows_the_flip(route, ds_tree):
    assert _unbumped(_serve())
    _point(ds_tree, _PATCH_B)
    body = _serve()
    assert body["cached"] is False
    assert _bumped(body)


def test_unchanged_pointer_loads_once(route, load_count):
    a = route._load_snapshot()
    b = route._load_snapshot()
    assert a is b
    assert load_count["n"] == 1


def test_first_load_strips_pointer_whitespace(route, ds_tree, load_count):
    (ds_tree / "current.txt").write_bytes(
        b"  " + _PATCH_A.encode("ascii") + b" \r\n")
    a = route._load_snapshot()
    b = route._load_snapshot()
    assert a is b and a.patch == _PATCH_A
    assert load_count["n"] == 1


def test_failed_rebuild_serves_loaded_and_backs_off(route, ds_tree, load_count,
                                                    caplog):
    loaded = route._load_snapshot()
    _point(ds_tree, _MISSING)  # no such directory
    with caplog.at_level(logging.WARNING, logger="rc.web_dashboard"):
        assert route._load_snapshot() is loaded
        assert route._load_snapshot() is loaded
    assert load_count["n"] == 2  # the first load + ONE failed rebuild
    warnings = [r for r in caplog.records if r.levelno >= logging.WARNING]
    assert len(warnings) == 1
    # The route still answers, from the loaded patch.
    assert _unbumped(_serve())


def test_failed_rebuild_recovers_when_gate_reopens(route, ds_tree, monkeypatch,
                                                   caplog):
    monkeypatch.setattr(route, "_SNAPSHOT_GATE", FailedLoadGate(retry_after_s=0))
    loaded = route._load_snapshot()
    _point(ds_tree, _MISSING)
    with caplog.at_level(logging.WARNING, logger="rc.web_dashboard"):
        assert route._load_snapshot() is loaded
        assert route._load_snapshot() is loaded  # retried: the gate is open
    # One warning per failure streak, not one per failed attempt.
    assert len([r for r in caplog.records if r.levelno >= logging.WARNING]) == 1
    _point(ds_tree, _PATCH_B)
    assert route._load_snapshot().patch == _PATCH_B


def test_a_success_ends_the_streak_so_the_next_failure_warns(route, ds_tree,
                                                             monkeypatch,
                                                             caplog):
    monkeypatch.setattr(route, "_SNAPSHOT_GATE", FailedLoadGate(retry_after_s=0))
    route._load_snapshot()
    with caplog.at_level(logging.WARNING, logger="rc.web_dashboard"):
        _point(ds_tree, _MISSING)
        route._load_snapshot()
        _point(ds_tree, _PATCH_B)
        assert route._load_snapshot().patch == _PATCH_B  # rebuilt
        _point(ds_tree, _MISSING)
        assert route._load_snapshot().patch == _PATCH_B  # a NEW streak
    assert len([r for r in caplog.records if r.levelno >= logging.WARNING]) == 2


def test_rebuild_warning_is_scrubbed(route, ds_tree, monkeypatch, caplog):
    """The rebuild failure text goes through the module's own scrub_log
    call, not only the logger's ScrubFilter backstop (the spy marks the
    explicit call)."""
    from agents.daemon_slayer.data_loader import DataSnapshot

    route._load_snapshot()
    _point(ds_tree, _PATCH_B)

    def _boom(cls, *a, **kw):
        raise ValueError("torn\nline")

    monkeypatch.setattr(DataSnapshot, "load", classmethod(_boom))
    monkeypatch.setattr(route, "scrub_log", lambda text: "<scrubbed>")
    with caplog.at_level(logging.WARNING, logger="rc.web_dashboard"):
        assert route._load_snapshot().patch == _PATCH_A
    msgs = [r.getMessage() for r in caplog.records
            if r.levelno >= logging.WARNING]
    assert len(msgs) == 1
    assert "<scrubbed>" in msgs[0]
    assert "torn" not in msgs[0]
    assert "ValueError" in msgs[0]
    assert "api/cc-blended-ehp-threat" in msgs[0]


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


def test_nothing_loaded_and_load_fails_is_503(route, ds_tree):
    _point(ds_tree, _MISSING)
    with pytest.raises(FileNotFoundError):
        route._load_snapshot()
    h = _Handler(_QUERY)
    route._serve_cc_blended_ehp_threat(h)
    assert h.status == 503
    _point(ds_tree, _PATCH_A)
    assert route._load_snapshot().patch == _PATCH_A


def test_pointer_dir_is_the_loader_default_root():
    """The route reads the pointer from ``_DS_DIR`` and loads with
    ``data_root=_DS_DIR``; that is the loader's own default, so the patch it
    compares is the one ``DataSnapshot.load()`` would pick."""
    from agents.daemon_slayer import data_loader

    assert Path(R._DS_DIR).resolve() == Path(
        data_loader._DEFAULT_DATA_ROOT).resolve()


def test_load_passes_the_pointer_dir_as_data_root(route, monkeypatch):
    """The snapshot is loaded from the directory whose pointer was compared,
    not from whatever the loader's module default holds at call time."""
    from agents.daemon_slayer.data_loader import DataSnapshot

    seen: list = []
    orig = DataSnapshot.load.__func__

    def _spy(cls, *a, **kw):
        seen.append(kw.get("data_root"))
        return orig(cls, *a, **kw)

    monkeypatch.setattr(DataSnapshot, "load", classmethod(_spy))
    route._load_snapshot()
    assert seen and seen[0] is not None
    assert Path(seen[0]).resolve() == Path(route._DS_DIR).resolve()


def test_rebuild_also_passes_the_pointer_dir_as_data_root(route, ds_tree,
                                                          monkeypatch):
    """The REBUILD after a flip loads from ``_DS_DIR`` too, not only the
    first load (the fixture points the loader default at the same tree, so
    only the recorded keyword can tell the two apart)."""
    from agents.daemon_slayer.data_loader import DataSnapshot

    route._load_snapshot()
    seen: list = []
    orig = DataSnapshot.load.__func__

    def _spy(cls, *a, **kw):
        seen.append(kw.get("data_root"))
        return orig(cls, *a, **kw)

    monkeypatch.setattr(DataSnapshot, "load", classmethod(_spy))
    _point(ds_tree, _PATCH_B)
    assert route._load_snapshot().patch == _PATCH_B
    assert len(seen) == 1 and seen[0] is not None
    assert Path(seen[0]).resolve() == Path(route._DS_DIR).resolve()


def test_reset_clears_the_build_record(route, load_count):
    route._load_snapshot()
    route._reset_caches()
    assert route._SNAPSHOT is None
    assert route._SNAPSHOT_BUILT is None
    route._load_snapshot()
    assert load_count["n"] == 2


def test_reset_reopens_the_rebuild_gate(route, ds_tree):
    """A gate left backing off by a failed rebuild is reopened by the reset,
    so a caller starting over is never held by the old window."""
    route._load_snapshot()
    _point(ds_tree, _MISSING)
    route._load_snapshot()  # the failed rebuild opens the backoff window
    assert route._SNAPSHOT_GATE.should_attempt() is False
    route._reset_caches()
    assert route._SNAPSHOT_GATE.should_attempt() is True


def test_module_docstring_records_the_patch_key():
    doc = R.__doc__ or ""
    assert "S144-Q-236" in doc


# --- the response cache -----------------------------------------------------

def test_cache_key_starts_with_the_named_patch(route, ds_tree):
    assert route._cache_key(["Annie"], ["Leona"], "ARAM")[0] == _PATCH_A
    _point(ds_tree, _PATCH_B)
    assert route._cache_key(["Annie"], ["Leona"], "ARAM")[0] == _PATCH_B
    (ds_tree / "current.txt").write_bytes(b"  \n")
    assert route._cache_key(["Annie"], ["Leona"], "ARAM")[0] is None
    (ds_tree / "current.txt").unlink()
    assert route._cache_key(["Annie"], ["Leona"], "ARAM")[0] is None


def test_cached_answer_is_a_hit_while_the_patch_is_unchanged(route,
                                                             compute_spy):
    first = _serve()
    second = _serve()
    assert compute_spy["n"] == 1
    assert first["cached"] is False and second["cached"] is True


def test_cached_answer_is_a_miss_after_the_flip(route, ds_tree, compute_spy):
    _serve()
    _point(ds_tree, _PATCH_B)
    body = _serve()
    assert compute_spy["n"] == 2
    assert body["cached"] is False
    assert _bumped(body)
    assert _serve()["cached"] is True  # cached again under patch B
    assert compute_spy["n"] == 2


def test_entry_computed_across_the_flip_is_a_miss(route, ds_tree, compute_spy):
    """The patch is read BEFORE the compute: an answer whose computation
    began under patch A is never served as a patch-B answer."""
    compute_spy["during"] = lambda: _point(ds_tree, _PATCH_B)
    _serve()
    compute_spy["during"] = None
    body = _serve()
    assert compute_spy["n"] == 2
    assert body["cached"] is False
    assert _bumped(body)


def test_unreadable_pointer_still_caches(route, ds_tree, compute_spy):
    _serve()  # loads patch A
    (ds_tree / "current.txt").unlink()
    _serve()
    assert _serve()["cached"] is True
    assert compute_spy["n"] == 2
    _point(ds_tree, _PATCH_A)
    assert _serve()["cached"] is True  # the patch-A entry from the first call
    assert compute_spy["n"] == 2


def test_missing_and_blank_pointer_share_one_key(route, ds_tree, compute_spy):
    """Both are "no patch named": an answer made while the pointer is missing
    is a hit while it is blank, and a miss once a patch is named."""
    route._load_snapshot()
    (ds_tree / "current.txt").unlink()
    _serve()
    (ds_tree / "current.txt").write_bytes(b"  \r\n")
    assert _serve()["cached"] is True
    assert compute_spy["n"] == 1
    _point(ds_tree, _PATCH_A)
    assert _serve()["cached"] is False
    assert compute_spy["n"] == 2


def test_empty_rosters_read_no_pointer(route, ds_tree):
    """Both rosters empty answers before the cache and the snapshot: a
    broken pointer never turns that graceful 200 into an error."""
    (ds_tree / "current.txt").unlink()
    h = _Handler("/api/cc-blended-ehp-threat?ally=&enemy=")
    route._serve_cc_blended_ehp_threat(h)
    body = json.loads(b"".join(h.wfile.chunks).decode("utf-8"))
    assert h.status == 200
    assert body["reason"] == "no_champions"
