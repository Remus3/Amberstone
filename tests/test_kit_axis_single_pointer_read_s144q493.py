"""S144-Q-493: the kit-axis builder reads the DS patch pointer ONCE per build.

ops/audit/ds_perm_swarm/build_kit_axis_item_credit.py ``build()`` read
data/daemon_slayer/current.txt twice: once through ``_items_index`` for the
item catalog the picks are resolved against, and again at the
``_meta.ds_patch`` stamp. A pointer that moved between the two reads (a DS
patch refresh landing mid-build) wrote a table whose stamp named a patch its
picks were NOT resolved against - the S144-T-2801 shape, which lane/true-audit
fixed for the three survivability builders only.

The test moves the pointer for real, on disk, between the catalog read and
the stamp (inside ``_report_rows``, which ``build()`` calls in between), and
gives the two patches catalogs that name the same item differently, so the
picked item's name says which catalog the table was built from. The stamp
must name that same patch. Synthetic patch names and catalogs only; the
gitignored rewind DB is stubbed out; every file lives under tmp_path. ASCII.
"""
from __future__ import annotations

import json
import sys
from typing import TYPE_CHECKING

from ops.audit.ds_perm_swarm import build_kit_axis_item_credit as kit_b

if TYPE_CHECKING:
    from pathlib import Path

_OLD = "16.1.1"
_NEW = "16.2.1"
_CHAMP = next(c for c in sorted(kit_b._CHAMP_AXIS) if c != "Ezreal")
_AXIS = kit_b._CHAMP_AXIS[_CHAMP]
_IID = min(kit_b._AXIS_ITEM_IDS[_AXIS] - kit_b._OFFCLASS_STAPLE_IDS)
_N = kit_b._MIN_N + 10


def _catalog(directory: Path, name: str) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    rows = {_IID: {"name": name, "into": [], "tags": []}}
    (directory / "items.json").write_text(
        json.dumps({"data": rows}), encoding="utf-8",
    )


def _wire(tmp_path: Path, monkeypatch) -> tuple[Path, Path, list[str]]:
    """Two patch catalogs; the pointer moves _OLD -> _NEW inside _report_rows."""
    ds = tmp_path / "dir with space" / "daemon_slayer"
    _catalog(ds / _OLD, f"{_OLD} item")
    _catalog(ds / _NEW, f"{_NEW} item")
    pointer = ds / "current.txt"
    pointer.write_bytes(_OLD.encode("ascii") + b"\n")
    report = tmp_path / "dsp10_consolidated.json"
    report.write_text(json.dumps({"worst": [{
        "champion": _CHAMP,
        "buried_winners": [{
            "id": _IID, "n": _N, "wr": 60.0, "lift_over_baseline": 10.0,
        }],
    }]}), encoding="utf-8")
    out = tmp_path / "kit_axis_item_credit.json"
    monkeypatch.setattr(kit_b, "_DS_DIR", ds)
    monkeypatch.setattr(kit_b, "_REPORT", report)
    monkeypatch.setattr(kit_b, "_OUT", out)
    # Ezreal and the fresh-DB gate read the gitignored rewind DB; stub both so
    # the one synthetic pick survives without touching it.
    monkeypatch.setattr(kit_b, "_ezreal_from_rewind", lambda _items: [])
    monkeypatch.setattr(
        kit_b, "_champ_wr_all_modes",
        lambda _champ: (50.0, 100, {_IID: (_N, 60.0)}),
    )
    real_report_rows = kit_b._report_rows

    def moving_report_rows() -> dict:
        # A DS patch refresh lands mid-build: after the catalog was read.
        pointer.write_bytes(_NEW.encode("ascii") + b"\n")
        return real_report_rows()

    monkeypatch.setattr(kit_b, "_report_rows", moving_report_rows)
    reads: list[str] = []
    real_ds_patch = kit_b._ds_patch

    def counting_ds_patch() -> str:
        patch = real_ds_patch()
        reads.append(patch)
        return patch

    monkeypatch.setattr(kit_b, "_ds_patch", counting_ds_patch)
    return out, pointer, reads


def _picked_names(built: dict) -> list[str]:
    return [i["name"] for i in built["champions"][_CHAMP]["items"]]


def test_stamp_names_the_catalog_the_table_was_built_from(tmp_path, monkeypatch):
    _out, pointer, _reads = _wire(tmp_path, monkeypatch)
    built = kit_b.build()
    # The pointer really moved during the build (the fixture is live) ...
    assert pointer.read_text(encoding="ascii").strip() == _NEW
    # ... the picks were resolved against the catalog read first ...
    assert _picked_names(built) == [f"{_OLD} item"]
    # ... and the stamp names that same patch, not the one it moved to.
    assert built["_meta"]["ds_patch"] == _OLD


def test_build_reads_the_pointer_once(tmp_path, monkeypatch):
    _out, _pointer, reads = _wire(tmp_path, monkeypatch)
    kit_b.build()
    assert reads == [_OLD]


def test_items_index_uses_a_given_patch_without_reading_the_pointer(
    tmp_path, monkeypatch,
):
    _out, pointer, reads = _wire(tmp_path, monkeypatch)
    pointer.write_bytes(b"../x")  # would be refused if it were read
    rows = kit_b._items_index(_NEW)
    assert rows[_IID]["name"] == f"{_NEW} item"
    assert reads == []


def test_items_index_without_a_patch_still_follows_the_pointer(
    tmp_path, monkeypatch,
):
    # Control: the no-argument call (the S144-Q-491 tests use it) is unchanged.
    _out, _pointer, reads = _wire(tmp_path, monkeypatch)
    assert kit_b._items_index()[_IID]["name"] == f"{_OLD} item"
    assert reads == [_OLD]


def test_main_writes_a_table_whose_stamp_matches_its_picks(
    tmp_path, monkeypatch, capsys,
):
    out, _pointer, reads = _wire(tmp_path, monkeypatch)
    monkeypatch.setattr(sys, "argv", [kit_b.__name__])
    assert kit_b.main() == 0, capsys.readouterr().err
    written = json.loads(out.read_text(encoding="utf-8"))
    assert written["_meta"]["ds_patch"] == _OLD
    assert _picked_names(written) == [f"{_OLD} item"]
    assert reads == [_OLD]


def test_fixture_targets_a_real_non_staple_axis_item():
    # Guard the fixture itself: a staple id would make the pick depend on the
    # band rule instead of the catalog, and Ezreal is anchored on rewind.
    assert _CHAMP != "Ezreal"
    assert _IID in kit_b._AXIS_ITEM_IDS[_AXIS]
    assert _IID not in kit_b._OFFCLASS_STAPLE_IDS
