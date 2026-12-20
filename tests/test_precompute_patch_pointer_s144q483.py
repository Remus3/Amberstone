"""S144-Q-483 slice B1: the two HZ precompute modules read current.txt safely.

``core/build_order_precompute.py`` and ``core/laning_scenario_precompute.py``
each carry a ``resolve_patch()`` that used to return the current.txt token
verbatim (plain utf-8, any non-blank text). That token is joined onto the DS
data root by every reader and writer in both modules (``_db_path``,
``out_dir_for``, the champion registry read, the build-orders bucket read), so:

* a UTF-8 BOM (a PowerShell 5.1 ``-Encoding UTF8`` write) stayed inside the
  token: the current table read as missing, and the laning loader served the
  SAME patch's table tagged ``_stale_patch`` (a live-flip gate declines it);
* a path token (``../../evil``, ``a/b``, a drive path, two lines) was joined
  as is: tables were read from, and the default output dir pointed at, a
  directory outside the DS data root.

The fix takes the shape the two generator tools already use
(``tools/daemon_slayer_build_orders_generate.py`` /
``tools/daemon_slayer_pickban_targets_generate.py`` ``resolve_patch``):
utf-8-sig, and only a ``core.ds_patch_resolver.is_patch_name`` token is used;
anything else falls back to the newest patch directory.
"""
from __future__ import annotations

import importlib
import json
from pathlib import Path
from unittest import mock

import pytest

_MODULES = ("core.build_order_precompute", "core.laning_scenario_precompute")
_NEWEST = "16.10.1"


def _root(tmp_path: Path, current: bytes | None) -> Path:
    """A DS data root holding 16.9.1 and 16.10.1 and the given pointer bytes."""
    root = tmp_path / "data" / "daemon_slayer"
    for patch in ("16.9.1", _NEWEST):
        (root / patch).mkdir(parents=True)
    if current is not None:
        (root / "current.txt").write_bytes(current)
    return root


def _patched(mod, root: Path):
    return mock.patch.multiple(mod, _DS_DIR=root, _CURRENT_TXT=root / "current.txt")


# --------------------------------------------------------------------------- #
# resolve_patch itself
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("modname", _MODULES)
@pytest.mark.parametrize("raw", [
    b"\xef\xbb\xbf16.9.1",
    b"\xef\xbb\xbf16.9.1\r\n",
    b"  16.9.1\n",
])
def test_bom_and_whitespace_are_tolerated(tmp_path, modname, raw):
    mod = importlib.import_module(modname)
    root = _root(tmp_path, raw)
    with _patched(mod, root):
        assert mod.resolve_patch() == "16.9.1"


@pytest.mark.parametrize("modname", _MODULES)
@pytest.mark.parametrize("raw", [
    b"../../evil",
    b"..",
    b".",
    b"16.9.1/../../evil",
    b"a/b",
    b"16.9.1\\..\\..\\evil",
    b"C:evil",
    b"16.9.1\n16.10.1",
    b"16.9.1\x00",
    b"016.9.1",
    b"\xef\xbb\xbf\xef\xbb\xbf16.9.1",
])
def test_a_token_that_is_not_one_patch_name_falls_back(tmp_path, modname, raw):
    mod = importlib.import_module(modname)
    root = _root(tmp_path, raw)
    with _patched(mod, root):
        assert mod.resolve_patch() == _NEWEST


@pytest.mark.parametrize("modname", _MODULES)
def test_non_utf8_pointer_falls_back(tmp_path, modname):
    mod = importlib.import_module(modname)
    root = _root(tmp_path, b"\xff\xfe1\x006\x00")
    with _patched(mod, root):
        assert mod.resolve_patch() == _NEWEST


@pytest.mark.parametrize("modname", _MODULES)
def test_a_named_patch_without_a_directory_is_still_named(tmp_path, modname):
    # The laning loader's prior-patch fallback needs the REQUESTED patch even
    # before its directory exists (the post-bump regen gap): not narrowed.
    mod = importlib.import_module(modname)
    root = _root(tmp_path, b"16.99.1\n")
    with _patched(mod, root):
        assert mod.resolve_patch() == "16.99.1"


@pytest.mark.parametrize("modname", _MODULES)
def test_the_default_output_dir_stays_inside_the_ds_root(tmp_path, modname):
    mod = importlib.import_module(modname)
    root = _root(tmp_path, b"../../../evil")
    with _patched(mod, root):
        out = mod.out_dir_for(mod.resolve_patch())
    out.resolve().relative_to(root.resolve())
    assert out.name == _NEWEST


# --------------------------------------------------------------------------- #
# Consumers: the table readers
# --------------------------------------------------------------------------- #
def _plant(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")


def test_build_order_reader_never_reads_outside_the_ds_root(tmp_path):
    bop = importlib.import_module("core.build_order_precompute")
    root = _root(tmp_path, b"../../evil")
    # _DS_DIR / build_orders / ../../evil -> <tmp>/data/evil
    _plant(tmp_path / "data" / "evil" / "build_orders_sr.json",
           {"build_orders": {"PLANTED": {}}})
    with _patched(bop, root), mock.patch.dict(bop._CACHE, clear=True):
        payload = bop.load_build_order_precompute("sr")
    assert "PLANTED" not in json.dumps(payload)


def test_laning_reader_never_reads_outside_the_ds_root(tmp_path):
    lsp = importlib.import_module("core.laning_scenario_precompute")
    root = _root(tmp_path, b"../../evil")
    _plant(tmp_path / "data" / "evil" / "laning_scenarios_sr.json",
           {"version": "evil", "scenarios": {"PLANTED": {}}})
    with _patched(lsp, root), mock.patch.dict(lsp._CACHE, clear=True):
        payload = lsp.load_laning_scenarios("sr")
    assert "PLANTED" not in json.dumps(payload)


def test_laning_reader_does_not_tag_a_bom_pointer_table_stale(tmp_path):
    lsp = importlib.import_module("core.laning_scenario_precompute")
    root = _root(tmp_path, b"\xef\xbb\xbf16.9.1\r\n")
    _plant(root / lsp._OUT_SUBDIR / "16.9.1" / "laning_scenarios_sr.json",
           {"version": "16.9.1", "scenarios": {"Garen": {}}})
    with _patched(lsp, root), mock.patch.dict(lsp._CACHE, clear=True):
        payload = lsp.load_laning_scenarios("sr")
    assert payload.get("version") == "16.9.1"
    assert not payload.get("_stale_patch")


def test_build_order_reader_serves_a_bom_pointer_table(tmp_path):
    bop = importlib.import_module("core.build_order_precompute")
    root = _root(tmp_path, b"\xef\xbb\xbf16.9.1\n")
    _plant(root / bop._OUT_SUBDIR / "16.9.1" / "build_orders_sr.json",
           {"version": "16.9.1", "build_orders": {"Garen": {}}})
    with _patched(bop, root), mock.patch.dict(bop._CACHE, clear=True):
        payload = bop.load_build_order_precompute("sr")
    assert payload.get("version") == "16.9.1"


def test_laning_bucket_reader_never_reads_outside_the_ds_root(tmp_path):
    lsp = importlib.import_module("core.laning_scenario_precompute")
    root = _root(tmp_path, b"../evil")
    # _DS_DIR / ../evil -> <tmp>/data/evil
    _plant(tmp_path / "data" / "evil" / "build_orders_sr.json",
           {"build_orders": {"PLANTED": {"balanced": ["1"]}}})
    with _patched(lsp, root), \
            mock.patch.dict(lsp._BUILD_ORDERS_CACHE, clear=True), \
            mock.patch.dict(lsp._BUILD_ORDERS_GATES, clear=True):
        out = lsp.load_build_orders("sr")
    assert "PLANTED" not in out


def test_roster_read_never_reads_outside_the_ds_root(tmp_path):
    bop = importlib.import_module("core.build_order_precompute")
    root = _root(tmp_path, b"../evil")
    # _DS_DIR / ../evil / champions.json -> <tmp>/data/evil/champions.json
    _plant(tmp_path / "data" / "evil" / "champions.json",
           {"data": {"Planted": {"id": "Planted"}}})
    _plant(root / _NEWEST / "champions.json",
           {"data": {"Garen": {"id": "Garen"}}})
    with _patched(bop, root):
        assert bop.full_roster() == ["Garen"]
