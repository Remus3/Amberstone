"""S144-Q-492: two test helpers read the live DS patch pointer BOM-tolerant.

``_live_patch()`` in tests/test_ds_feed_index.py and in
agents/daemon_slayer/tests/test_artifact_patch_marker_guard.py read
``data/daemon_slayer/current.txt`` as plain utf-8. A Windows editor that saves
the pointer as "UTF-8 with BOM" prefixes U+FEFF, which str.strip() keeps (it
is not whitespace), so each helper named a patch directory that does not
exist and the tests built on it failed with a mismatch that pointed away from
the pointer. The product readers already decode the pointer utf-8-sig
(S144-Q-483 .. S144-Q-491); these helpers now read it the same way.

Each test points the helper's own module-level data root at a tmp_path root
that holds a real space and writes the pointer bytes there, so the live
pointer is never read or written. A plain pointer is unchanged (controls).
Synthetic patch names only. ASCII only.
"""
from __future__ import annotations

import importlib
from pathlib import Path

import pytest

_BOM = b"\xef\xbb\xbf"
_PATCH = "16.22.1"

# (module, name of the module-level data root that _live_patch() reads)
_HELPERS = (
    ("tests.test_ds_feed_index", "_DATA"),
    ("agents.daemon_slayer.tests.test_artifact_patch_marker_guard", "_DATA_ROOT"),
)


def _live_patch_for(module_name, root_attr, raw, tmp_path, monkeypatch):
    mod = importlib.import_module(module_name)
    root = tmp_path / "dir with space" / "data" / "daemon_slayer"
    root.mkdir(parents=True)
    (root / "current.txt").write_bytes(raw)
    assert isinstance(getattr(mod, root_attr), Path)
    monkeypatch.setattr(mod, root_attr, root)
    return mod._live_patch()


@pytest.mark.parametrize(("module_name", "root_attr"), _HELPERS,
                         ids=["ds_feed_index", "artifact_patch_marker_guard"])
@pytest.mark.parametrize("raw", [
    _BOM + b"16.22.1", _BOM + b"16.22.1\n", _BOM + b"16.22.1\r\n",
], ids=["bom", "bom_lf", "bom_crlf"])
def test_live_patch_reads_a_bomd_pointer_as_the_patch(
        module_name, root_attr, raw, tmp_path, monkeypatch):
    got = _live_patch_for(module_name, root_attr, raw, tmp_path, monkeypatch)
    assert got == _PATCH


@pytest.mark.parametrize(("module_name", "root_attr"), _HELPERS,
                         ids=["ds_feed_index", "artifact_patch_marker_guard"])
@pytest.mark.parametrize("raw", [
    b"16.22.1", b"16.22.1\n", b"16.22.1\r\n", b"  16.22.1  \n",
], ids=["plain", "lf", "crlf", "padded"])
def test_live_patch_plain_pointer_is_unchanged(
        module_name, root_attr, raw, tmp_path, monkeypatch):
    # Control: a pointer the base already read keeps reading the same way.
    got = _live_patch_for(module_name, root_attr, raw, tmp_path, monkeypatch)
    assert got == _PATCH
