"""/api/ds-knobs follows a DS patch flip without a restart (S144-Q-236).

Defect (measured at lane/queue a18d78d720): ``dashboard/routes_ds_knobs.py``
``_get_snapshot`` memoized ``DataSnapshot.load()`` in the module global
``_SNAPSHOT`` for the process lifetime, and its 300 s response cache was keyed
by (champion, mode, items, armor, mr, budget, level, fight_length) with no DS
patch. ``tools/daemon_slayer_extract.py`` rewrites
``data/daemon_slayer/current.txt`` from another process, so after an extract
the engine-knobs panel kept re-ranking from the OLD patch's items until RC
restarted, and a cached old-patch answer was served for up to the TTL. Its own
module docstring said so ("call _reset_caches() (test-only) or restart RC").
Same root as S144-R-34 (f) / S144-Q-235; the sibling routes_ds_relscore,
routes_ds_statcheck, routes_damage_mix and routes_draft_score already ship the
fix, and this module takes the same shape.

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

The temp DS tree holds two copies of the real current patch directory; patch
B adds ``_GOLD_BUMP`` to every item's ``gold.total``, so each ranked row's
``gold`` must move (the query sends no budget, so gold does not change which
rows rank).

ASCII only - use " - " for a clause break (repo hard rule).
"""
from __future__ import annotations

import json
import logging
import shutil
from pathlib import Path

import pytest

from core.failed_load_gate import FailedLoadGate
from dashboard import routes_ds_knobs as R

_REAL_DS = Path(__file__).resolve().parent.parent / "data" / "daemon_slayer"
_PATCH_A = "91.1.1"
_PATCH_B = "91.2.1"
_MISSING = "91.9.1"
_GOLD_BUMP = 50000
_QUERY = "/api/ds-knobs?champion=Caitlyn&mode=SR&level=11"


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
    R._serve_ds_knobs(h)
    body = json.loads(b"".join(h.wfile.chunks).decode("utf-8"))
    assert h.status == 200, body
    assert body["ok"] is True, body
    return body


@pytest.fixture(scope="module")
def ds_tree(tmp_path_factory) -> Path:
    real_patch = (_REAL_DS / "current.txt").read_text(encoding="utf-8").strip()
    src = _REAL_DS / real_patch
    root = tmp_path_factory.mktemp("ds_flip_knobs")
    for patch in (_PATCH_A, _PATCH_B):
        shutil.copytree(src, root / patch)
    items_b = root / _PATCH_B / "items.json"
    doc = json.loads(items_b.read_text(encoding="utf-8"))
    for item in doc["data"].values():
        gold = item.get("gold")
        if isinstance(gold, dict) and int(gold.get("total", 0) or 0) > 0:
            gold["total"] = int(gold["total"]) + _GOLD_BUMP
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
def rank_spy(monkeypatch):
    """rank_items wrapped: counts calls and can run a hook mid-compute.

    ``_compute`` imports ``rank_items`` from the module on every call, so
    patching the module attribute reaches it."""
    from agents.daemon_slayer import rank

    calls = {"n": 0, "during": None}
    orig = rank.rank_items

    def _spy(*a, **kw):
        calls["n"] += 1
        if calls["during"] is not None:
            calls["during"]()
        return orig(*a, **kw)

    monkeypatch.setattr(rank, "rank_items", _spy)
    return calls


def _min_gold(body: dict) -> int:
    return min(row["gold"] for row in body["rows"])


# --- the engine snapshot ----------------------------------------------------

def test_patch_flip_serves_new_snapshot_without_reset(route, ds_tree):
    first = route._get_snapshot()
    assert first.patch == _PATCH_A
    _point(ds_tree, _PATCH_B)
    second = route._get_snapshot()
    assert second.patch == _PATCH_B


def test_route_rows_follow_the_flip(route, ds_tree):
    before = _serve()
    assert 0 < _min_gold(before) < _GOLD_BUMP
    _point(ds_tree, _PATCH_B)
    body = _serve()
    assert body["cached"] is False
    assert _min_gold(body) > _GOLD_BUMP


def test_unchanged_pointer_loads_once(route, load_count):
    a = route._get_snapshot()
    b = route._get_snapshot()
    assert a is b
    assert load_count["n"] == 1


def test_first_load_strips_pointer_whitespace(route, ds_tree, load_count):
    (ds_tree / "current.txt").write_bytes(
        b"  " + _PATCH_A.encode("ascii") + b" \r\n")
    a = route._get_snapshot()
    b = route._get_snapshot()
    assert a is b and a.patch == _PATCH_A
    assert load_count["n"] == 1


def test_failed_rebuild_serves_loaded_and_backs_off(route, ds_tree, load_count,
                                                    caplog):
    loaded = route._get_snapshot()
    _point(ds_tree, _MISSING)  # no such directory
    with caplog.at_level(logging.WARNING, logger="rc.web_dashboard"):
        assert route._get_snapshot() is loaded
        assert route._get_snapshot() is loaded
    assert load_count["n"] == 2  # the first load + ONE failed rebuild
    warnings = [r for r in caplog.records if r.levelno >= logging.WARNING]
    assert len(warnings) == 1
    # The route still answers, from the loaded patch.
    assert _min_gold(_serve()) < _GOLD_BUMP


def test_failed_rebuild_recovers_when_gate_reopens(route, ds_tree, monkeypatch,
                                                   caplog):
    monkeypatch.setattr(route, "_SNAPSHOT_GATE", FailedLoadGate(retry_after_s=0))
    loaded = route._get_snapshot()
    _point(ds_tree, _MISSING)
    with caplog.at_level(logging.WARNING, logger="rc.web_dashboard"):
        assert route._get_snapshot() is loaded
        assert route._get_snapshot() is loaded  # retried: the gate is open
    # One warning per failure streak, not one per failed attempt.
    assert len([r for r in caplog.records if r.levelno >= logging.WARNING]) == 1
    _point(ds_tree, _PATCH_B)
    assert route._get_snapshot().patch == _PATCH_B


def test_a_success_ends_the_streak_so_the_next_failure_warns(route, ds_tree,
                                                             monkeypatch,
                                                             caplog):
    monkeypatch.setattr(route, "_SNAPSHOT_GATE", FailedLoadGate(retry_after_s=0))
    route._get_snapshot()
    with caplog.at_level(logging.WARNING, logger="rc.web_dashboard"):
        _point(ds_tree, _MISSING)
        route._get_snapshot()
        _point(ds_tree, _PATCH_B)
        assert route._get_snapshot().patch == _PATCH_B  # rebuilt
        _point(ds_tree, _MISSING)
        assert route._get_snapshot().patch == _PATCH_B  # a NEW streak
    assert len([r for r in caplog.records if r.levelno >= logging.WARNING]) == 2


def test_rebuild_warning_is_scrubbed(route, ds_tree, monkeypatch, caplog):
    """The rebuild failure text goes through the module's own scrub_log
    call, not only the logger's ScrubFilter backstop (dashboard/__init__.py
    installs that on rc.web_dashboard, so a newline alone cannot tell the
    two apart: the spy marks the explicit call)."""
    from agents.daemon_slayer.data_loader import DataSnapshot

    route._get_snapshot()
    _point(ds_tree, _PATCH_B)

    def _boom(cls, *a, **kw):
        raise ValueError("torn\nline")

    monkeypatch.setattr(DataSnapshot, "load", classmethod(_boom))
    monkeypatch.setattr(route, "scrub_log", lambda text: "<scrubbed>",
                        raising=False)
    with caplog.at_level(logging.WARNING, logger="rc.web_dashboard"):
        assert route._get_snapshot().patch == _PATCH_A
    msgs = [r.getMessage() for r in caplog.records
            if r.levelno >= logging.WARNING]
    assert len(msgs) == 1
    assert "<scrubbed>" in msgs[0]
    assert "torn" not in msgs[0]
    assert "ValueError" in msgs[0]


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


def test_nothing_loaded_and_load_fails_is_503(route, ds_tree):
    _point(ds_tree, _MISSING)
    with pytest.raises(FileNotFoundError):
        route._get_snapshot()
    h = _Handler(_QUERY)
    route._serve_ds_knobs(h)
    assert h.status == 503
    _point(ds_tree, _PATCH_A)
    assert route._get_snapshot().patch == _PATCH_A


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
    route._get_snapshot()
    assert seen and seen[0] is not None
    assert Path(seen[0]).resolve() == Path(route._DS_DIR).resolve()


def test_reset_clears_the_build_record(route, load_count):
    route._get_snapshot()
    route._reset_caches()
    assert route._SNAPSHOT is None
    assert route._SNAPSHOT_BUILT is None
    route._get_snapshot()
    assert load_count["n"] == 2


def test_reset_reopens_the_rebuild_gate(route, ds_tree):
    """A gate left backing off by a failed rebuild is reopened by the reset,
    so a caller starting over is never held by the old window."""
    route._get_snapshot()
    _point(ds_tree, _MISSING)
    route._get_snapshot()  # the failed rebuild opens the backoff window
    assert route._SNAPSHOT_GATE.should_attempt() is False
    route._reset_caches()
    assert route._SNAPSHOT_GATE.should_attempt() is True


def test_module_docstring_no_longer_asks_for_a_restart():
    """The don't-redo note used to say a patch bump needs _reset_caches()
    or an RC restart; that is no longer true and must not be re-learned."""
    doc = R.__doc__ or ""
    assert "restart RC to pick up a new patch" not in doc
    assert "S144-Q-236" in doc


# --- the response cache -----------------------------------------------------

def test_cached_answer_is_a_hit_while_the_patch_is_unchanged(route, rank_spy):
    first = _serve()
    second = _serve()
    assert rank_spy["n"] == 1
    assert first["cached"] is False and second["cached"] is True


def test_cached_answer_is_a_miss_after_the_flip(route, ds_tree, rank_spy):
    _serve()
    _point(ds_tree, _PATCH_B)
    body = _serve()
    assert rank_spy["n"] == 2
    assert body["cached"] is False
    assert _min_gold(body) > _GOLD_BUMP
    assert _serve()["cached"] is True  # cached again under patch B
    assert rank_spy["n"] == 2


def test_entry_computed_across_the_flip_is_a_miss(route, ds_tree, rank_spy):
    """The patch is read BEFORE the compute: an answer whose computation
    began under patch A is never served as a patch-B answer."""
    rank_spy["during"] = lambda: _point(ds_tree, _PATCH_B)
    _serve()
    rank_spy["during"] = None
    body = _serve()
    assert rank_spy["n"] == 2
    assert body["cached"] is False
    assert _min_gold(body) > _GOLD_BUMP


def test_unreadable_pointer_still_caches(route, ds_tree, rank_spy):
    _serve()  # loads patch A
    (ds_tree / "current.txt").unlink()
    _serve()
    assert _serve()["cached"] is True
    assert rank_spy["n"] == 2
    _point(ds_tree, _PATCH_A)
    assert _serve()["cached"] is True  # the patch-A entry from the first call
    assert rank_spy["n"] == 2


def test_missing_and_blank_pointer_share_one_key(route, ds_tree, rank_spy):
    """Both are "no patch named": an answer made while the pointer is missing
    is a hit while it is blank, and a miss once a patch is named."""
    route._get_snapshot()
    (ds_tree / "current.txt").unlink()
    _serve()
    (ds_tree / "current.txt").write_bytes(b"  \r\n")
    assert _serve()["cached"] is True
    assert rank_spy["n"] == 1
    _point(ds_tree, _PATCH_A)
    assert _serve()["cached"] is False
    assert rank_spy["n"] == 2


def test_build_complete_reply_reads_no_pointer(route, ds_tree, monkeypatch):
    """A full build answers before the cache and the snapshot: a broken
    pointer never turns that graceful 200 into an error."""
    (ds_tree / "current.txt").unlink()
    items = ",".join(["3031", "3006", "3046", "3094", "3036", "3072"])
    h = _Handler(_QUERY + "&items=" + items)
    route._serve_ds_knobs(h)
    body = json.loads(b"".join(h.wfile.chunks).decode("utf-8"))
    assert h.status == 200
    assert body["reason"] == "build_complete"
