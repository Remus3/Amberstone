"""S144-Q-481: the live focus board follows a DS patch flip with no reset.

``core/focus_board_live.py`` memoized ``(DataSnapshot.load(),
compute_focus_board)`` in ``_ENGINE`` for the process lifetime, and cached
boards by roster signature only. ``tools/daemon_slayer_extract.py`` rewrites
``data/daemon_slayer/current.txt`` from another process, so after an extract
the Arena shadow's focus board kept scoring the old patch until RC restarted.

These tests drive the module against a temp DS tree (``_DS_DIR``) and a fake
loader that reads that tree's pointer, so the patch a board was scored from
is visible in its ``top_kill`` name. The rebuild respects the module's worker
contract: a non-waiting read never loads on the caller's thread (it kicks the
``rc-focus-board-warm`` thread and serves the loaded engine meanwhile), and a
failed rebuild keeps the loaded engine behind the existing ``_ENGINE_GATE``
backoff.

ASCII only - use " - " for a clause break (repo hard rule).
"""
from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field

import pytest

from agents.daemon_slayer import data_loader
from core import focus_board_live as fbl
from tests._timing_budget import fleet_test_guard

_WARM_NAME = "rc-focus-board-warm"


@dataclass
class _FakeSnap:
    patch: str
    champions: dict = field(default_factory=lambda: {
        "Ashe": {"name": "Ashe"}, "Zed": {"name": "Zed"}})


class _Board:
    def __init__(self, data: dict) -> None:
        self._data = data

    def to_dict(self) -> dict:
        return dict(self._data)


def _compute(snapshot, me, enemies, allies, *, mode, apply_mode_modifiers):
    del allies, mode, apply_mode_modifiers
    foe = enemies[0][0]
    return _Board({
        "me": me[0], "me_level": me[1], "allies": [],
        "kill_order": [foe], "danger_order": [foe],
        "rows": [{"champion_id": foe,
                  "champion_name": f"{foe}@{snapshot.patch}"}],
        "notes": [], "apply_mode_modifiers": False,
    })


def _lc() -> dict:
    return {
        "champion": "Ashe",
        "activePlayer": {"summonerName": "Me#1"},
        "allPlayers": [
            {"summonerName": "Me#1", "championName": "Ashe",
             "team": "ORDER", "level": 5, "items": []},
            {"summonerName": "Foe#2", "championName": "Zed",
             "team": "CHAOS", "level": 5, "items": []},
        ],
    }


def _served_patch(out: dict) -> str:
    assert out["status"] == fbl.STATUS_OK, out
    return out["top_kill"]["champion_name"].split("@", 1)[1]


class _Loader:
    """A fake ``_load_engine`` reading the temp tree's pointer."""

    def __init__(self, root) -> None:
        self.root = root
        self.calls: list = []          # (patch, thread name) per load
        self.fail: set = set()
        self.hold: dict = {}

    def __call__(self):
        patch = (self.root / "current.txt").read_text(encoding="utf-8").strip()
        self.calls.append((patch, threading.current_thread().name))
        gate = self.hold.get(patch)
        if gate is not None:
            gate.wait(10)
        if patch in self.fail:
            raise OSError(f"SECRET-PATH-MARKER {patch} torn")
        return _FakeSnap(patch), _compute


@pytest.fixture(autouse=True)
def _isolated(monkeypatch):
    monkeypatch.delenv(fbl.KILL_SWITCH_ENV, raising=False)
    fbl.reset_for_tests()
    yield
    fbl.reset_for_tests()


@pytest.fixture
def tree(tmp_path, monkeypatch):
    root = tmp_path / "daemon_slayer"
    for patch in ("16.1.1", "16.2.1"):
        (root / patch).mkdir(parents=True)
    (root / "current.txt").write_bytes(b"16.1.1\n")
    monkeypatch.setattr(fbl, "_DS_DIR", root, raising=False)
    loader = _Loader(root)
    monkeypatch.setattr(fbl, "_load_engine", loader)
    return root, loader


def _flip(root, patch: str) -> None:
    (root / "current.txt").write_bytes(patch.encode("ascii") + b"\n")


def test_flip_serves_the_new_patch_on_the_next_waiting_fetch(tree):
    root, loader = tree
    lc = _lc()
    assert _served_patch(fbl.board_for_lc(lc, "arena", now=100.0,
                                          wait_engine=True)) == "16.1.1"
    _flip(root, "16.2.1")
    # Same roster, no reset call: the engine AND the roster board follow.
    out = fbl.board_for_lc(lc, "arena", now=200.0, wait_engine=True)
    assert _served_patch(out) == "16.2.1"
    assert [p for p, _ in loader.calls] == ["16.1.1", "16.2.1"]


def test_unchanged_pointer_does_not_reload(tree):
    _root, loader = tree
    lc = _lc()
    for t in (100.0, 200.0, 300.0):
        assert _served_patch(fbl.board_for_lc(lc, "arena", now=t,
                                              wait_engine=True)) == "16.1.1"
    assert len(loader.calls) == 1


def test_background_read_rebuilds_off_the_caller_and_serves_loaded_meanwhile(tree):
    root, loader = tree
    lc = _lc()
    assert _served_patch(fbl.board_for_lc(lc, "arena", now=100.0,
                                          wait_engine=True)) == "16.1.1"
    _flip(root, "16.2.1")
    gate = threading.Event()
    loader.hold["16.2.1"] = gate
    try:
        t0 = time.monotonic()
        out = fbl.board_for_lc(lc, "arena", now=200.0)
        took = time.monotonic() - t0
        # The loaded engine is kept while the rebuild runs: never "warming",
        # and the caller never waits on the held load.
        assert took < min(fleet_test_guard.budget(0.5), 5.0)
        assert _served_patch(out) == "16.1.1"
        # A second read while that rebuild is still running: same answer,
        # and no second load is started.
        again = fbl.board_for_lc(lc, "arena", now=250.0)
        assert _served_patch(again) == "16.1.1"
    finally:
        gate.set()
    fbl._join_warm_for_tests(10)
    assert loader.calls[-1] == ("16.2.1", _WARM_NAME)
    assert _served_patch(fbl.board_for_lc(lc, "arena", now=300.0)) == "16.2.1"
    assert [p for p, _ in loader.calls] == ["16.1.1", "16.2.1"]


def test_shadow_background_read_follows_the_flip(tree):
    root, _loader = tree
    lc = _lc()
    fbl.board_for_lc(lc, "arena", now=100.0, wait_engine=True)
    _flip(root, "16.2.1")
    fbl.board_for_lc(lc, "arena", now=200.0)       # kicks the rebuild
    fbl._join_warm_for_tests(10)
    out = fbl.board_for_lc(lc, "arena", background=True)
    # The cached 16.1.1 board for this roster is not a hit under 16.2.1: the
    # worker is handed the roster instead.
    assert out["status"] == fbl.STATUS_PENDING
    assert fbl._wait_worker_idle_for_tests(10)
    assert _served_patch(fbl.board_for_lc(lc, "arena", background=True)) == "16.2.1"


def test_failed_rebuild_keeps_loaded_engine_and_backs_off(tree, caplog):
    root, loader = tree
    lc = _lc()
    fbl.board_for_lc(lc, "arena", now=100.0, wait_engine=True)
    _flip(root, "16.2.1")
    loader.fail.add("16.2.1")
    with caplog.at_level(logging.WARNING, logger="rc.focus_board_live"):
        for t in (200.0, 300.0, 400.0):
            out = fbl.board_for_lc(lc, "arena", now=t, wait_engine=True)
            assert _served_patch(out) == "16.1.1"
    # The existing _ENGINE_GATE backoff: one rebuild attempt in the window.
    assert [p for p, _ in loader.calls] == ["16.1.1", "16.2.1"]
    warned = [r for r in caplog.records if r.levelno >= logging.WARNING]
    assert len(warned) == 1
    assert "SECRET-PATH-MARKER" not in warned[0].getMessage()
    assert "16.1.1" in warned[0].getMessage()


def test_rebuild_retried_after_the_backoff_window(tree, monkeypatch):
    root, loader = tree
    lc = _lc()
    fbl.board_for_lc(lc, "arena", now=100.0, wait_engine=True)
    _flip(root, "16.2.1")
    loader.fail.add("16.2.1")
    fbl.board_for_lc(lc, "arena", now=200.0, wait_engine=True)
    loader.fail.discard("16.2.1")
    monkeypatch.setattr(fbl._ENGINE_GATE, "retry_after_s", 0.0)
    out = fbl.board_for_lc(lc, "arena", now=300.0, wait_engine=True)
    assert _served_patch(out) == "16.2.1"


def test_background_failed_rebuild_never_drops_to_warming(tree):
    root, loader = tree
    lc = _lc()
    fbl.board_for_lc(lc, "arena", now=100.0, wait_engine=True)
    _flip(root, "16.2.1")
    loader.fail.add("16.2.1")
    for t in (200.0, 300.0):
        out = fbl.board_for_lc(lc, "arena", now=t)
        fbl._join_warm_for_tests(10)
        assert _served_patch(out) == "16.1.1"
    assert [p for p, _ in loader.calls] == ["16.1.1", "16.2.1"]


@pytest.mark.parametrize("pointer", [None, b"", b"  \n"])
def test_unreadable_or_blank_pointer_serves_the_loaded_engine(tree, pointer):
    root, loader = tree
    lc = _lc()
    fbl.board_for_lc(lc, "arena", now=100.0, wait_engine=True)
    if pointer is None:
        (root / "current.txt").unlink()
    else:
        (root / "current.txt").write_bytes(pointer)
    out = fbl.board_for_lc(lc, "arena", now=200.0, wait_engine=True)
    assert _served_patch(out) == "16.1.1"
    assert len(loader.calls) == 1


def test_injected_engine_is_served_as_set(tree):
    root, loader = tree
    _flip(root, "16.2.1")
    fbl._set_engine_for_tests((_FakeSnap("16.1.1"), _compute))
    out = fbl.board_for_lc(_lc(), "arena", now=100.0, wait_engine=True)
    assert _served_patch(out) == "16.1.1"
    assert loader.calls == []


def test_first_load_failure_is_still_unavailable(tree):
    _root, loader = tree
    loader.fail.add("16.1.1")
    out = fbl.board_for_lc(_lc(), "arena", wait_engine=True)
    assert out["status"] == fbl.STATUS_UNAVAILABLE
    assert out["top_kill"] is None


def test_reset_clears_the_build_record(tree):
    fbl.board_for_lc(_lc(), "arena", now=100.0, wait_engine=True)
    assert fbl._ENGINE_BUILT is not None
    assert fbl._ENGINE_BUILT[0] == "16.1.1"
    fbl.reset_for_tests()
    assert fbl._ENGINE_BUILT is None


def test_load_engine_loads_from_the_module_ds_dir(tmp_path, monkeypatch):
    seen = {}

    def fake_load(patch=None, data_root=None):
        seen["patch"], seen["root"] = patch, data_root
        return _FakeSnap("16.9.1")

    monkeypatch.setattr(data_loader.DataSnapshot, "load", fake_load)
    monkeypatch.setattr(fbl, "_DS_DIR", tmp_path, raising=False)
    snap, _compute_fn = fbl._load_engine()
    assert snap.patch == "16.9.1"
    assert seen == {"patch": None, "root": tmp_path}


def test_ds_dir_is_the_loader_default_root():
    assert fbl._DS_DIR.resolve() == data_loader._DEFAULT_DATA_ROOT.resolve()
