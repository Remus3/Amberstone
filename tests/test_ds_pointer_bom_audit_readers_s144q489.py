"""S144-Q-489 slice E2a: three audit readers take a BOM'd DS patch pointer as the patch.

data/daemon_slayer/current.txt names the live DS patch. A Windows editor that
saves it as "UTF-8 with BOM" prefixes U+FEFF, and str.strip() keeps that mark
(it is not whitespace), so a plain utf-8 read hands the shape check a token
that no longer matches a dotted version. These three readers already refuse a
path-shaped token; the defect is only the BOM:

  ops/audit/item_ah_drift_check.py  _default_item_json  raised CatalogError,
      so the no-arg drift guard exited 2 (INPUT ERROR) on a good patch.
  ops/audit/item_pen_drift_check.py _default_item_json  same.
  tools/ds_cross_eval/probe_champion.py _ds_patch  read "" and _item_names
      fell back to the newest DDragon dir instead of the DS patch's names.

Each reader now decodes utf-8-sig. A BOM'd path-shaped token is still refused,
and a plain pointer is unchanged (controls). Synthetic patch names and item
ids only; every file lives under tmp_path. ASCII only.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

import ops.audit.item_ah_drift_check as ahc
import ops.audit.item_pen_drift_check as pdc
from tools.ds_cross_eval import probe_champion as pc

_BOM = b"\xef\xbb\xbf"
_PATCH = "16.22.1"


def _pointer(tmp_path: Path, raw: bytes) -> Path:
    f = tmp_path / "current.txt"
    f.write_bytes(raw)
    return f


def _catalog(root: Path, patch: str, rows: dict) -> Path:
    d = root / "data" / "meta_build" / "ddragon" / patch
    d.mkdir(parents=True)
    p = d / "item.json"
    p.write_text(json.dumps({"version": patch, "data": rows}), encoding="utf-8")
    return p


# --------------------------------------------------- the two drift checkers

@pytest.mark.parametrize("mod", [ahc, pdc], ids=["ah", "pen"])
@pytest.mark.parametrize("raw", [
    _BOM + b"16.22.1", _BOM + b"16.22.1\n", _BOM + b"16.22.1\r\n",
], ids=["bom", "bom_lf", "bom_crlf"])
def test_default_item_json_reads_a_bomd_pointer_as_the_patch(
        tmp_path: Path, monkeypatch, mod, raw: bytes) -> None:
    monkeypatch.setattr(mod, "_CURRENT_TXT", _pointer(tmp_path, raw))
    want = mod.ROOT / "data" / "meta_build" / "ddragon" / _PATCH / "item.json"
    assert mod._default_item_json() == want


@pytest.mark.parametrize("mod", [ahc, pdc], ids=["ah", "pen"])
def test_default_item_json_plain_pointer_control(
        tmp_path: Path, monkeypatch, mod) -> None:
    monkeypatch.setattr(mod, "_CURRENT_TXT", _pointer(tmp_path, b"16.22.1\n"))
    want = mod.ROOT / "data" / "meta_build" / "ddragon" / _PATCH / "item.json"
    assert mod._default_item_json() == want


@pytest.mark.parametrize("mod", [ahc, pdc], ids=["ah", "pen"])
@pytest.mark.parametrize("token", [
    b"../evil", b"..\\evil", b"16.22.1/../../evil", b"evil", b"", b"\xef\xbb\xbf",
], ids=["dotdot", "backslash", "nested", "word", "empty", "double_bom"])
def test_default_item_json_still_refuses_a_bomd_bad_token(
        tmp_path: Path, monkeypatch, mod, token: bytes) -> None:
    monkeypatch.setattr(mod, "_CURRENT_TXT", _pointer(tmp_path, _BOM + token))
    with pytest.raises(mod.CatalogError):
        mod._default_item_json()


def test_ah_main_no_arg_reads_the_catalog_behind_a_bomd_pointer(
        tmp_path: Path, monkeypatch, capsys) -> None:
    """End to end: the no-arg guard reaches the catalog, it does not exit 2."""
    rows = {"3100": {"name": "Synthetic AH", "description":
                     "<mainText><stats><attention>15</attention> Ability Haste"
                     "</stats></mainText>"}}
    _catalog(tmp_path, _PATCH, rows)
    monkeypatch.setattr(ahc, "ROOT", tmp_path)
    monkeypatch.setattr(ahc, "_CURRENT_TXT", _pointer(tmp_path, _BOM + b"16.22.1\n"))
    monkeypatch.setattr(ahc, "_load_pin", lambda: {"3100": 15.0})
    monkeypatch.setattr("sys.argv", ["item_ah_drift_check.py"])
    assert ahc.main() == 0
    out = capsys.readouterr()
    assert "INPUT ERROR" not in out.err
    assert f"DDragon {_PATCH}:" in out.out


def test_pen_main_no_arg_reads_the_catalog_behind_a_bomd_pointer(
        tmp_path: Path, monkeypatch, capsys) -> None:
    """End to end: the no-arg guard reaches the catalog, it does not exit 2."""
    _catalog(tmp_path, _PATCH, {"1001": {"name": "Synthetic Boots",
                                         "description": "<mainText></mainText>"}})
    monkeypatch.setattr(pdc, "ROOT", tmp_path)
    monkeypatch.setattr(pdc, "_CURRENT_TXT", _pointer(tmp_path, _BOM + b"16.22.1\n"))
    monkeypatch.setattr(pdc, "load_engine", dict)
    monkeypatch.setattr("sys.argv", ["item_pen_drift_check.py"])
    rc = pdc.main()
    out = capsys.readouterr()
    assert "INPUT ERROR" not in out.err
    assert f"DDragon {_PATCH}:" in out.out
    assert rc in (0, 1)


# ------------------------------------------------------ the champion probe

@pytest.mark.parametrize("raw", [
    _BOM + b"16.22.1", _BOM + b"16.22.1\n", _BOM + b"16.22.1\r\n",
], ids=["bom", "bom_lf", "bom_crlf"])
def test_probe_ds_patch_reads_a_bomd_pointer(tmp_path: Path, monkeypatch, raw: bytes) -> None:
    monkeypatch.setattr(pc, "DS_PATCH_FILE", _pointer(tmp_path, raw))
    assert pc._ds_patch() == _PATCH


@pytest.mark.parametrize("token", [
    b"../evil", b"..\\evil", b"16.22.1/../../evil", b"evil", b"", b"\xef\xbb\xbf",
], ids=["dotdot", "backslash", "nested", "word", "empty", "double_bom"])
def test_probe_ds_patch_still_refuses_a_bomd_bad_token(
        tmp_path: Path, monkeypatch, token: bytes) -> None:
    monkeypatch.setattr(pc, "DS_PATCH_FILE", _pointer(tmp_path, _BOM + token))
    assert pc._ds_patch() == ""


def test_probe_ds_patch_plain_pointer_control(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(pc, "DS_PATCH_FILE", _pointer(tmp_path, b"16.22.1\n"))
    assert pc._ds_patch() == _PATCH


def test_probe_item_names_use_the_ds_patch_behind_a_bomd_pointer(
        tmp_path: Path, monkeypatch) -> None:
    """End to end: the DS patch's names win over a newer DDragon dir."""
    _catalog(tmp_path, _PATCH, {"1": {"name": "From DS patch"}})
    _catalog(tmp_path, "25.1.1", {"1": {"name": "From newest dir"}})
    monkeypatch.setattr(pc, "ROOT", tmp_path)
    monkeypatch.setattr(pc, "DS_PATCH_FILE", _pointer(tmp_path, _BOM + b"16.22.1\n"))
    assert pc._item_names() == {"1": "From DS patch"}
