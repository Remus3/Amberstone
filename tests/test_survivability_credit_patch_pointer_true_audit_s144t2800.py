"""S144-T-2800..2801 - the ``current.txt`` pointer of the survivability builders.

Second true-audit pass on ``ops/audit/ds_perm_swarm/build_survivability_item_credit_enchanter.py``
(RF2). Its two siblings (RF1 ``build_survivability_item_credit.py``, RF3
``_tank``) carried the same ``_ds_patch`` / ``_items_index`` / ``build`` body,
so both findings were measured on all three (2026-12-17, synthetic data dir):

* S144-T-2800: ``_ds_patch`` returned the stripped pointer text and
  ``_items_index`` joined it into the catalog path unvalidated. An empty or
  blank pointer collapsed to ``<ds>/items.json`` and ``../x`` read a catalog
  OUTSIDE ``data/daemon_slayer``; either way write mode published a table
  built from a file that is not the vendored snapshot. The DS loaders refuse
  the same pointer shapes (``agents/daemon_slayer/_champion_ally_reach.py``
  ``_PATCH_RE``, S144-T-1594); the builders now share that rule through
  ``credit_table_check.read_ds_patch`` and exit 3 on a bad pointer.
* S144-T-2801: ``build`` read the pointer TWICE - once to pick the catalog,
  once for the ``_meta.ds_patch`` stamp - so a pointer that moved between the
  two reads stamped a patch the table was not built from. ``build`` now reads
  it once and passes it down.

ALREADY-BAD STATE: none. The committed tables stamp ``16.12.1``, a vendored
snapshot directory, and ``--check`` still passes on all three
(tests/test_item_credit_builders_s144d236.py).
"""
from __future__ import annotations

import json
import sys

import pytest

from ops.audit.ds_perm_swarm import (
    build_survivability_item_credit as rf1_b,
)
from ops.audit.ds_perm_swarm import (
    build_survivability_item_credit_enchanter as rf2_b,
)
from ops.audit.ds_perm_swarm import (
    build_survivability_item_credit_tank as rf3_b,
)
from ops.audit.ds_perm_swarm import credit_table_check

_MODS = {"rf1": rf1_b, "rf2": rf2_b, "rf3": rf3_b}
_LABELS = sorted(_MODS)

_CATALOG = b'{"data": {"9001": {"name": "x", "into": [], "tags": []}}}'


def _ds(tmp_path, pointer: bytes):
    ds = tmp_path / "data" / "ds"
    (ds / "9.9.9").mkdir(parents=True)
    (ds / "9.9.9" / "items.json").write_bytes(_CATALOG)
    (ds / "current.txt").write_bytes(pointer)
    return ds


_BAD_POINTERS = [
    b"",
    b"   \n",
    b"..",
    b".",
    b"../9.9.9",
    b"..\\9.9.9",
    b"9.9.9/../9.9.9",
    b"/abs",
    b"C:x",
    b"9.9 .9",
    b"9.9.9\x00",
    b"\xef\xbb\xbf9.9.9",
    b"9" * 65,
]


@pytest.mark.parametrize("pointer", _BAD_POINTERS)
def test_read_ds_patch_refuses_a_pointer_that_is_not_one_plain_component(tmp_path, pointer):
    ds = _ds(tmp_path, pointer)
    with pytest.raises(ValueError, match=r"current\.txt"):
        credit_table_check.read_ds_patch(ds)


@pytest.mark.parametrize("pointer", [b"9.9.9", b"9.9.9\n", b"  9.9.9\r\n", b"16.24.1", b"no-such_patch"])
def test_read_ds_patch_accepts_a_plain_patch_name(tmp_path, pointer):
    ds = _ds(tmp_path, pointer)
    assert credit_table_check.read_ds_patch(ds) == pointer.decode().strip()


def test_read_ds_patch_absent_pointer_is_an_oserror(tmp_path):
    with pytest.raises(OSError, match=r"current\.txt"):
        credit_table_check.read_ds_patch(tmp_path)


@pytest.mark.parametrize("label", _LABELS)
@pytest.mark.parametrize("pointer", [b"", b"..", b"../9.9.9", b"9.9.9/../9.9.9"])
def test_a_bad_pointer_never_reaches_a_catalog_path(label, pointer, tmp_path, monkeypatch):
    mod = _MODS[label]
    ds = _ds(tmp_path, pointer)
    # Plant a catalog where each bad pointer used to resolve.
    (ds / "items.json").write_bytes(_CATALOG)
    (ds.parent / "9.9.9").mkdir()
    (ds.parent / "9.9.9" / "items.json").write_bytes(_CATALOG)
    (ds.parent / "items.json").write_bytes(_CATALOG)
    monkeypatch.setattr(mod, "_DS_DIR", ds)
    with pytest.raises(ValueError, match=r"current\.txt"):
        mod._items_index()


@pytest.mark.parametrize("label", _LABELS)
@pytest.mark.parametrize("check", [False, True])
def test_a_bad_pointer_exits_3_and_writes_nothing(label, check, tmp_path, monkeypatch, capsys):
    mod = _MODS[label]
    ds = _ds(tmp_path, b"../9.9.9")
    (ds.parent / "9.9.9").mkdir()
    (ds.parent / "9.9.9" / "items.json").write_bytes(_CATALOG)
    rep = tmp_path / "report.json"
    rep.write_bytes(b'{"worst": []}')
    out = tmp_path / "table.json"
    old = b'{"champions": {"Garen": {}}}\n'
    out.write_bytes(old)
    monkeypatch.setattr(mod, "_DS_DIR", ds)
    monkeypatch.setattr(mod, "_REPORT", rep)
    monkeypatch.setattr(mod, "_OUT", out)
    monkeypatch.setattr(sys, "argv", [mod.__name__, *(["--check"] if check else [])])
    rc = mod.main()
    err = capsys.readouterr().err
    assert rc == 3
    assert len(err.strip().splitlines()) == 1
    assert "Traceback" not in err
    assert out.read_bytes() == old


@pytest.mark.parametrize("label", _LABELS)
def test_build_reads_the_pointer_once_and_stamps_the_patch_it_read(label, tmp_path, monkeypatch):
    mod = _MODS[label]
    ds = _ds(tmp_path, b"9.9.9\n")
    (ds / "1.1.1").mkdir()
    (ds / "1.1.1" / "items.json").write_bytes(_CATALOG)
    rep = tmp_path / "report.json"
    rep.write_bytes(b'{"worst": []}')
    monkeypatch.setattr(mod, "_DS_DIR", ds)
    monkeypatch.setattr(mod, "_REPORT", rep)
    seen: list[str] = []
    real = mod._ds_patch

    def moving_pointer():
        # The pointer moves right after every read: a second read sees 1.1.1.
        patch = real()
        seen.append(patch)
        (ds / "current.txt").write_bytes(b"1.1.1\n")
        return patch

    monkeypatch.setattr(mod, "_ds_patch", moving_pointer)
    read_paths: list[str] = []
    real_reader = mod.read_items_index

    def spy(path):
        read_paths.append(path.parent.name)
        return real_reader(path)

    monkeypatch.setattr(mod, "read_items_index", spy)
    built = mod.build()
    assert seen == ["9.9.9"]
    assert read_paths == ["9.9.9"]
    assert built["_meta"]["ds_patch"] == "9.9.9"


@pytest.mark.parametrize("label", _LABELS)
def test_the_builders_share_one_pointer_reader(label):
    mod = _MODS[label]
    assert "read_ds_patch" in mod._ds_patch.__code__.co_names


def test_the_real_pointer_still_reads():
    # The vendored pointer passes the rule (no live table would stop building).
    patch = credit_table_check.read_ds_patch(rf2_b._DS_DIR)
    assert (rf2_b._DS_DIR / patch / "items.json").is_file()
    json.loads((rf2_b._DS_DIR / patch / "items.json").read_text(encoding="utf-8"))
