"""S144-Q-491 (Q-483 slice E2b2, first site): the kit-axis builder's DS pointer.

ops/audit/ds_perm_swarm/build_kit_axis_item_credit.py ``_ds_patch`` read
data/daemon_slayer/current.txt as plain utf-8 and returned the stripped text
unchecked. Two defects followed, both measured on the base:

* A Windows editor that saves the pointer as "UTF-8 with BOM" prefixes U+FEFF,
  which str.strip() keeps (it is not whitespace). ``_items_index`` then joined
  the marked token into the catalog path, found no catalog, and the builder
  exited 3 ("cannot build") on a good patch, in write and --check mode alike.
* ``_items_index`` joined ANY text into the path: an empty pointer read
  ``<ds>/items.json`` and ``../x`` read a catalog outside the DS data dir,
  and the write mode stamped that text into the committed table's
  ``_meta.ds_patch``.

The pointer is now decoded utf-8-sig and refused unless it is one patch name
(core.ds_patch_resolver's rule, restated in the builder); main() reports a
refused pointer on one line and exits 3 with nothing written, as it does for
an absent rewind DB.
A plain pointer is unchanged (controls). Synthetic patch names and item ids
only; every file lives under tmp_path. ASCII only.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from ops.audit.ds_perm_swarm import build_kit_axis_item_credit as kit_b

_BOM = b"\xef\xbb\xbf"
_PATCH = "16.22.1"
_ROWS = {"9001": {"name": "Synthetic Edge", "into": [], "tags": []}}


def _ds_dir(tmp_path: Path, raw: bytes) -> Path:
    ds = tmp_path / "dir with space" / "daemon_slayer"
    ds.mkdir(parents=True)
    (ds / "current.txt").write_bytes(raw)
    return ds


def _catalog(directory: Path, rows: dict) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    p = directory / "items.json"
    p.write_text(json.dumps({"data": rows}), encoding="utf-8")
    return p


# ------------------------------------------------------------- the reader


@pytest.mark.parametrize("raw", [
    _BOM + b"16.22.1", _BOM + b"16.22.1\n", _BOM + b"16.22.1\r\n",
], ids=["bom", "bom_lf", "bom_crlf"])
def test_ds_patch_reads_a_bomd_pointer_as_the_patch(raw, tmp_path, monkeypatch):
    ds = _ds_dir(tmp_path, raw)
    _catalog(ds / _PATCH, _ROWS)
    monkeypatch.setattr(kit_b, "_DS_DIR", ds)
    assert kit_b._ds_patch() == _PATCH
    assert kit_b._items_index() == _ROWS


@pytest.mark.parametrize("raw", [
    b"16.22.1", b"16.22.1\n", b"16.22.1\r\n", b"  16.22.1  \n",
], ids=["plain", "lf", "crlf", "padded"])
def test_ds_patch_plain_pointer_is_unchanged(raw, tmp_path, monkeypatch):
    # Control: a pointer the base already read keeps reading the same way.
    ds = _ds_dir(tmp_path, raw)
    _catalog(ds / _PATCH, _ROWS)
    monkeypatch.setattr(kit_b, "_DS_DIR", ds)
    assert kit_b._ds_patch() == _PATCH
    assert kit_b._items_index() == _ROWS


@pytest.mark.parametrize("raw", [
    b"", b"\n", _BOM, b"../x", _BOM + b"../x", b"..", b".", b"x/16.22.1",
    b"16.22.1\n16.23.1", b"C:x", b"16.22.1/..", b"latest",
], ids=[
    "empty", "newline", "bom_only", "parent", "bom_parent", "dotdot", "dot",
    "nested", "two_lines", "drive", "trailing_parent", "word",
])
def test_ds_patch_refuses_a_pointer_that_is_not_one_patch_name(
    raw, tmp_path, monkeypatch,
):
    ds = _ds_dir(tmp_path, raw)
    # Plant a catalog everywhere a bad token could resolve, so the base read
    # SUCCEEDS on an escaped or collapsed path instead of failing by luck.
    _catalog(ds, _ROWS)
    _catalog(ds.parent / "x", _ROWS)
    monkeypatch.setattr(kit_b, "_DS_DIR", ds)
    with pytest.raises(ValueError, match=r"current\.txt"):
        kit_b._ds_patch()
    with pytest.raises(ValueError, match=r"current\.txt"):
        kit_b._items_index()


def test_patch_rule_is_the_resolvers_rule():
    # The builder restates core.ds_patch_resolver's rule (a second sys.path
    # import would cost a noqa); pin the two equal so they cannot drift.
    from core import ds_patch_resolver

    assert kit_b._PATCH_RE.pattern == ds_patch_resolver._PATCH_RE.pattern
    for name in ("16.22.1", "16.24", "0.0.0", "16.022.1", "16.22.1.0", "x"):
        expected = ds_patch_resolver.is_patch_name(name)
        assert (kit_b._PATCH_RE.fullmatch(name) is not None) is expected, name


def test_refused_pointer_is_not_a_bare_value_error(tmp_path, monkeypatch):
    # main() must catch the refusal without also swallowing an unrelated
    # ValueError (a corrupt catalog's JSONDecodeError, a bad float) as exit 3.
    ds = _ds_dir(tmp_path, b"../x")
    monkeypatch.setattr(kit_b, "_DS_DIR", ds)
    with pytest.raises(ValueError, match=r"current\.txt") as info:
        kit_b._ds_patch()
    assert type(info.value) is not ValueError


# ------------------------------------------------------------- main()


def _wire_build(tmp_path: Path, monkeypatch, raw: bytes) -> Path:
    ds = _ds_dir(tmp_path, raw)
    _catalog(ds / _PATCH, _ROWS)
    _catalog(ds, _ROWS)
    _catalog(ds.parent / "x", _ROWS)
    report = tmp_path / "dsp10_consolidated.json"
    report.write_text(json.dumps({"worst": []}), encoding="utf-8")
    out = tmp_path / "kit_axis_item_credit.json"
    monkeypatch.setattr(kit_b, "_DS_DIR", ds)
    monkeypatch.setattr(kit_b, "_REPORT", report)
    monkeypatch.setattr(kit_b, "_OUT", out)
    # Ezreal is anchored on the gitignored rewind DB; no pick -> no DB read.
    monkeypatch.setattr(kit_b, "_ezreal_from_rewind", lambda _items: [])
    return out


def _main(monkeypatch, *args: str) -> int:
    monkeypatch.setattr(sys, "argv", [kit_b.__name__, *args])
    return kit_b.main()


@pytest.mark.parametrize("raw", [_BOM + b"16.22.1\r\n", b"16.22.1\n"],
                         ids=["bom", "plain"])
def test_main_writes_a_table_stamped_with_the_bare_patch(
    raw, tmp_path, monkeypatch, capsys,
):
    out = _wire_build(tmp_path, monkeypatch, raw)
    assert _main(monkeypatch) == 0, capsys.readouterr().err
    stamp = json.loads(out.read_text(encoding="utf-8"))["_meta"]["ds_patch"]
    assert stamp == _PATCH


@pytest.mark.parametrize("raw", [b"", b"../x", _BOM + b"../x", b"latest"],
                         ids=["empty", "parent", "bom_parent", "word"])
@pytest.mark.parametrize("mode", [(), ("--check",)], ids=["write", "check"])
def test_main_exits_3_on_a_refused_pointer_and_writes_nothing(
    raw, mode, tmp_path, monkeypatch, capsys,
):
    out = _wire_build(tmp_path, monkeypatch, raw)
    assert _main(monkeypatch, *mode) == 3
    err = capsys.readouterr().err
    assert "cannot build kit_axis_item_credit.json" in err
    assert "current.txt" in err
    assert len(err.strip().splitlines()) == 1
    assert not out.exists()
