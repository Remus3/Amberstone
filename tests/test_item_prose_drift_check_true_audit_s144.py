"""True-audit (s144) of ops/audit/item_prose_drift_check.py (closes S144-T-1693).

The checker reads two DDragon items.json snapshots RC did not author. Before
this audit a malformed snapshot either crashed it with a traceback - and a
crash exits 1, the same code the tool uses for DRIFT - or, worse, read as a
clean result. Each test below was red on the pre-audit module.

  S144-T-1694  an unreadable, non-UTF-8 or non-JSON snapshot, and a non-UTF-8
               current.txt, exit 2 (input error) with a stderr line, never 1
  S144-T-1695  a snapshot with no `data` object is an input error: the
               previous one read as {} and printed IN SYNC (exit 0, 0 rows
               compared), the current one reported every engine row DROPPED;
               a previous snapshot holding none of the engine rows is no
               baseline either
  S144-T-1696  a non-object engine row or a non-string description is an
               input error naming the row, not an AttributeError / TypeError
  S144-T-1697  current.txt (or an explicit current) must be a dotted patch
               version: a non-version name with an items.json crashed in
               patch_key, and a ".." segment walked out of the data root

Synthetic data roots only. ASCII only.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

import ops.audit.item_prose_drift_check as pdc

_A = "3153"
_B = "6697"


def _desc(prose: str) -> str:
    return f"<mainText><stats>40 AD</stats><br>{prose}</mainText>"


def _write_blob(root: Path, patch: str, blob) -> None:
    d = root / patch
    d.mkdir(parents=True, exist_ok=True)
    (d / "items.json").write_text(json.dumps(blob), encoding="utf-8")


def _rows(rows: dict) -> dict:
    return {"version": "x", "data": rows}


def _good_rows() -> dict:
    return {
        _A: {"name": "A", "description": _desc("Deal 9% for 1.5 s")},
        _B: {"name": "B", "description": _desc("gain 12 AD for 90 s")},
    }


_DEFAULT = object()


def _root(tmp_path: Path, old=_DEFAULT, new=_DEFAULT, current: str = "16.11.1") -> Path:
    root = tmp_path / "ds"
    _write_blob(root, "16.10.1", _rows(_good_rows()) if old is _DEFAULT else old)
    _write_blob(root, "16.11.1", _rows(_good_rows()) if new is _DEFAULT else new)
    (root / "current.txt").write_text(current + "\n", encoding="utf-8")
    return root


def _main(monkeypatch, root: Path) -> int:
    monkeypatch.setattr(pdc, "load_engine_ids", lambda: {_A, _B})
    monkeypatch.setattr(pdc, "REVIEWED", {})
    return pdc.main(["--data-root", str(root)])


def _check(root: Path, **kw):
    return pdc.check(data_root=root, engine_ids={_A, _B}, reviewed={}, **kw)


# ------------------------------------------------------------- S144-T-1694


@pytest.mark.parametrize("which", ["16.10.1", "16.11.1"])
def test_non_json_snapshot_is_an_input_error(tmp_path: Path, monkeypatch, capsys, which: str) -> None:
    root = _root(tmp_path)
    (root / which / "items.json").write_text("{not json", encoding="utf-8")
    with pytest.raises(pdc.CatalogError, match="not JSON"):
        _check(root)
    assert _main(monkeypatch, root) == 2
    err = capsys.readouterr().err
    assert "INPUT ERROR" in err and which in err


def test_non_utf8_snapshot_is_an_input_error(tmp_path: Path, monkeypatch) -> None:
    root = _root(tmp_path)
    (root / "16.10.1" / "items.json").write_bytes(b'{"data": {"\xff": 1}}')
    with pytest.raises(pdc.CatalogError, match="not UTF-8"):
        _check(root)
    assert _main(monkeypatch, root) == 2


def test_unreadable_snapshot_is_an_input_error(tmp_path: Path, monkeypatch) -> None:
    root = _root(tmp_path)

    real = Path.read_bytes

    def boom(self):
        if self.name == "items.json" and self.parent.name == "16.10.1":
            raise PermissionError(13, "denied", str(self))
        return real(self)

    monkeypatch.setattr(Path, "read_bytes", boom)
    with pytest.raises(pdc.CatalogError, match="unreadable"):
        _check(root)
    assert _main(monkeypatch, root) == 2


def test_non_utf8_current_txt_is_an_input_error(tmp_path: Path, monkeypatch, capsys) -> None:
    root = _root(tmp_path)
    (root / "current.txt").write_bytes(b"16.11.1\xff\n")
    assert _main(monkeypatch, root) == 2
    assert "INPUT ERROR" in capsys.readouterr().err


# ------------------------------------------------------------- S144-T-1695


@pytest.mark.parametrize("blob", [{}, {"data": None}, {"data": []}, [], "x", None])
def test_previous_snapshot_without_data_is_not_in_sync(tmp_path: Path, monkeypatch, capsys, blob) -> None:
    root = _root(tmp_path, old=blob)
    with pytest.raises(pdc.CatalogError):
        _check(root)
    assert _main(monkeypatch, root) == 2
    assert "IN SYNC" not in capsys.readouterr().out


@pytest.mark.parametrize("blob", [{}, {"data": "x"}, []])
def test_current_snapshot_without_data_is_not_every_row_dropped(tmp_path: Path, monkeypatch, capsys, blob) -> None:
    root = _root(tmp_path, new=blob)
    with pytest.raises(pdc.CatalogError):
        _check(root)
    assert _main(monkeypatch, root) == 2
    assert "DROPPED" not in capsys.readouterr().out


def test_previous_snapshot_with_no_engine_row_is_no_baseline(tmp_path: Path, monkeypatch) -> None:
    root = _root(tmp_path, old=_rows({"999999": {"name": "Z", "description": _desc("5")}}))
    with pytest.raises(pdc.CatalogError, match="none of"):
        _check(root)
    assert _main(monkeypatch, root) == 2


def test_empty_engine_set_is_not_an_input_error(tmp_path: Path) -> None:
    root = _root(tmp_path)
    rep = pdc.check(data_root=root, engine_ids=set(), reviewed={})
    assert rep.compared == 0 and rep.drift is False


# ------------------------------------------------------------- S144-T-1696


@pytest.mark.parametrize("side", ["old", "new"])
@pytest.mark.parametrize("row", [None, [], "row", 7])
def test_non_object_engine_row_is_an_input_error(tmp_path: Path, monkeypatch, capsys, side: str, row) -> None:
    rows = _good_rows()
    rows[_A] = row
    root = _root(tmp_path, **{side: _rows(rows)})
    with pytest.raises(pdc.CatalogError, match=_A):
        _check(root)
    assert _main(monkeypatch, root) == 2
    assert _A in capsys.readouterr().err


@pytest.mark.parametrize("side", ["old", "new"])
@pytest.mark.parametrize("desc", [7, ["9%"], {"t": "9"}, True])
def test_non_string_description_is_an_input_error(tmp_path: Path, monkeypatch, side: str, desc) -> None:
    rows = _good_rows()
    rows[_A] = {"name": "A", "description": desc}
    root = _root(tmp_path, **{side: _rows(rows)})
    with pytest.raises(pdc.CatalogError, match=_A):
        _check(root)
    assert _main(monkeypatch, root) == 2


def test_malformed_non_engine_row_is_ignored(tmp_path: Path) -> None:
    rows = _good_rows()
    rows["999999"] = None
    rows["999998"] = {"name": "Y", "description": 7}
    root = _root(tmp_path, old=_rows(dict(rows)), new=_rows(dict(rows)))
    rep = _check(root)
    assert rep.compared == 2 and rep.drift is False


def test_missing_description_is_still_prose_that_vanished(tmp_path: Path) -> None:
    # Characterization: a row whose description disappears moved to ().
    rows = _good_rows()
    rows[_A] = {"name": "A"}
    rep = _check(_root(tmp_path, new=_rows(rows)))
    assert rep.unreviewed == {_A: (("9", "1.5"), ())}


def test_non_string_name_still_prints(tmp_path: Path, monkeypatch, capsys) -> None:
    rows = _good_rows()
    rows[_A] = {"name": ["A"], "description": _desc("Deal 12% for 1.5 s")}
    root = _root(tmp_path, new=_rows(rows))
    assert _main(monkeypatch, root) == 1
    assert "['A']" in capsys.readouterr().out


# ------------------------------------------------------------- S144-T-1697


@pytest.mark.parametrize("bad", ["latest", "16", "16.11.1/..", "../ds/16.11.1", "16..1"])
def test_non_version_current_txt_is_an_input_error(tmp_path: Path, monkeypatch, capsys, bad: str) -> None:
    root = _root(tmp_path)
    # Give the bad name an items.json where it resolves, so only validation stops it.
    target = root / bad
    if not (target / "items.json").is_file():
        _write_blob(root, bad, _rows(_good_rows()))
    (root / "current.txt").write_text(bad + "\n", encoding="utf-8")
    with pytest.raises(pdc.CatalogError, match="patch version"):
        _check(root)
    assert _main(monkeypatch, root) == 2
    assert "INPUT ERROR" in capsys.readouterr().err


@pytest.mark.parametrize("bad", ["latest", "../16.11.1"])
def test_explicit_non_version_current_is_an_input_error(tmp_path: Path, bad: str) -> None:
    root = _root(tmp_path)
    _write_blob(root, bad, _rows(_good_rows()))
    with pytest.raises(pdc.CatalogError, match="patch version"):
        _check(root, current=bad)


def test_blank_or_missing_current_txt_is_still_no_snapshot(tmp_path: Path, monkeypatch, capsys) -> None:
    root = _root(tmp_path)
    (root / "current.txt").write_text("  \n", encoding="utf-8")
    assert _check(root).missing_snapshot
    assert _main(monkeypatch, root) == 2
    assert "NO SNAPSHOT PAIR" in capsys.readouterr().err
    (root / "current.txt").unlink()
    assert _check(root).missing_snapshot


def test_current_patch_reads_a_dotted_version(tmp_path: Path) -> None:
    root = _root(tmp_path)
    assert pdc.current_patch(root) == "16.11.1"


# ------------------------------------------------------------- REVIEWED shape


def test_reviewed_table_shape() -> None:
    # Characterization of the module's own review table: a mistyped key or a
    # list of numbers would read as a stale review or crash the sort.
    for patch, table in pdc.REVIEWED.items():
        assert pdc._PATCH_RE.match(patch), patch
        for iid, nums in table.items():
            assert isinstance(iid, str) and iid.isdigit() and iid.isascii(), iid
            assert nums is None or (
                isinstance(nums, tuple) and all(isinstance(n, str) for n in nums)
            ), (patch, iid, nums)
