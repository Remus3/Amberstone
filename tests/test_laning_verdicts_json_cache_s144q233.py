"""S144-Q-233 (S144-R-34 (d)): ``_next_build_item`` parses each JSON file once.

``core/laning_verdicts.py`` ``_next_build_item`` read and parsed
``build_orders_<mode>.json`` and ``web/data/items_index.json`` from disk on
EVERY ``laning_choices`` call (about two full parses per 5 s game-time bucket
per live game, measured in s144 research cycle 184). The fix keeps each parsed
document keyed by its path and file identity (``st_mtime_ns``, ``st_size``):

  * three calls against unchanged files parse each file once;
  * a rewrite (an ``st_mtime_ns`` bump) is seen on the next call;
  * a file that disappears reads as absent, never as its cached copy;
  * a FAILED load (unreadable or malformed) is never cached: it is retried
    once the ``FailedLoadGate`` window ends, and inside the window the disk is
    not touched again (the RM-439 pattern, ``core/failed_load_gate.py``);
  * the cache is bounded.

Parses are counted through a module-local view of ``json``
(``tests/_module_view.py``), so no other module sees the counter.
"""
from __future__ import annotations

import json
import os
from typing import TYPE_CHECKING

import pytest

import core.laning_verdicts as lv
from tests._module_view import bind_module_view

if TYPE_CHECKING:
    from pathlib import Path

_PATCH = "16.11.1"


class _ParseCounter:
    """json.loads stand-in that counts parses per document kind."""

    def __init__(self) -> None:
        self.build_orders = 0
        self.items_index = 0
        self.other = 0

    def __call__(self, text, *args, **kwargs):
        if '"build_orders"' in text:
            self.build_orders += 1
        elif '"byId"' in text:
            self.items_index += 1
        else:
            self.other += 1
        return json.loads(text, *args, **kwargs)


@pytest.fixture
def tree(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    ds = tmp_path / "ds"
    (ds / _PATCH).mkdir(parents=True)
    (ds / "current.txt").write_text(_PATCH, encoding="utf-8")
    idx = tmp_path / "items_index.json"
    idx.write_text(json.dumps({"byId": {
        "3020": "Sorcerer's Shoes",
        "3089": "Rabadon's Deathcap",
    }}), encoding="utf-8")
    monkeypatch.setattr(lv, "_DS_DATA_DIR", ds)
    monkeypatch.setattr(lv, "_ITEMS_INDEX_PATH", idx)
    _write_orders(ds, [3020, 3089])
    return ds


@pytest.fixture
def counter(monkeypatch: pytest.MonkeyPatch) -> _ParseCounter:
    c = _ParseCounter()
    bind_module_view(monkeypatch, lv, "json", loads=c)
    return c


def _orders_path(ds: Path) -> Path:
    return ds / _PATCH / "build_orders_sr.json"


def _write_orders(ds: Path, ids: list) -> None:
    doc = {"build_orders": {"Ahri": {"balanced": ids}}}
    _orders_path(ds).write_text(json.dumps(doc), encoding="utf-8")


def _bump_mtime(path: Path) -> None:
    """Move the file's ns mtime forward so a same-size rewrite is visible
    even on a coarse clock."""
    st = path.stat()
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 2_000_000_000))


def test_three_calls_parse_each_file_once(tree: Path, counter: _ParseCounter) -> None:
    for _ in range(3):
        assert lv._next_build_item("Ahri", [], mode="sr") == "Sorcerer's Shoes"
    assert (counter.build_orders, counter.items_index) == (1, 1)


def test_build_orders_rewrite_is_seen(tree: Path, counter: _ParseCounter) -> None:
    assert lv._next_build_item("Ahri", [], mode="sr") == "Sorcerer's Shoes"
    _write_orders(tree, [3089, 3020])
    _bump_mtime(_orders_path(tree))
    assert lv._next_build_item("Ahri", [], mode="sr") == "Rabadon's Deathcap"
    assert counter.build_orders == 2
    assert counter.items_index == 1


def test_same_size_rewrite_with_mtime_bump_is_seen(
    tree: Path, counter: _ParseCounter,
) -> None:
    idx = lv._ITEMS_INDEX_PATH
    assert lv._next_build_item("Ahri", [], mode="sr") == "Sorcerer's Shoes"
    before = idx.stat().st_size
    # Same byte length: only the identity's mtime half can tell them apart.
    idx.write_text(json.dumps({"byId": {
        "3020": "Sorcerer's Shoex",
        "3089": "Rabadon's Deathcap",
    }}), encoding="utf-8")
    assert idx.stat().st_size == before
    _bump_mtime(idx)
    assert lv._next_build_item("Ahri", [], mode="sr") == "Sorcerer's Shoex"
    assert counter.items_index == 2


def test_deleted_file_reads_absent_not_cached(tree: Path, counter: _ParseCounter) -> None:
    assert lv._next_build_item("Ahri", [], mode="sr") == "Sorcerer's Shoes"
    _orders_path(tree).unlink()
    assert lv._next_build_item("Ahri", [], mode="sr") is None
    lv._ITEMS_INDEX_PATH.unlink()
    _write_orders(tree, [3020])
    assert lv._next_build_item("Ahri", [], mode="sr") is None


def test_malformed_load_is_not_cached(
    tree: Path, counter: _ParseCounter, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(lv, "_RETRY_AFTER_S", 0.0)
    bad = _orders_path(tree)
    bad.write_text("{not json", encoding="utf-8")
    assert lv._next_build_item("Ahri", [], mode="sr") is None
    assert lv._next_build_item("Ahri", [], mode="sr") is None
    # Window 0: each call retries the broken file; nothing was cached.
    assert counter.other == 2
    _write_orders(tree, [3089])
    _bump_mtime(bad)
    assert lv._next_build_item("Ahri", [], mode="sr") == "Rabadon's Deathcap"


def test_failed_load_backs_off_inside_the_window(
    tree: Path, counter: _ParseCounter, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(lv, "_RETRY_AFTER_S", 3600.0)
    _orders_path(tree).write_text("{not json", encoding="utf-8")
    for _ in range(3):
        assert lv._next_build_item("Ahri", [], mode="sr") is None
    assert counter.other == 1


def test_failure_on_one_path_does_not_gate_another(
    tree: Path, counter: _ParseCounter, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(lv, "_RETRY_AFTER_S", 3600.0)
    (tree / _PATCH / "build_orders_aram.json").write_text("[", encoding="utf-8")
    assert lv._next_build_item("Ahri", [], mode="aram") is None
    assert lv._next_build_item("Ahri", [], mode="sr") == "Sorcerer's Shoes"


def test_cache_is_bounded(tree: Path, counter: _ParseCounter) -> None:
    for i in range(lv._JSON_CACHE_MAX + 8):
        mode = f"m{i}"
        (tree / _PATCH / f"build_orders_{mode}.json").write_text(
            json.dumps({"build_orders": {"Ahri": {"balanced": [3020]}}}),
            encoding="utf-8")
        assert lv._next_build_item("Ahri", [], mode=mode) == "Sorcerer's Shoes"
    assert len(lv._JSON_CACHE) <= lv._JSON_CACHE_MAX
    assert len(lv._JSON_GATES) <= lv._JSON_CACHE_MAX
