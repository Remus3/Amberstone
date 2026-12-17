"""S144-Q-491 (Q-483 slice E2b2, g5 site): the G5 pool probe's DS pointer.

ops/audit/lolmath_ds_sweep/g5_pool_probe.py reads data/daemon_slayer/current.txt
at module level and joins the stripped text into two paths: the items catalog
``<ds>/<patch>/items.json`` and the HZ-B1 table
``<ds>/build_orders/<patch>/build_orders_sr.json``. Measured on the base:

* The read was plain utf-8. A Windows editor that saves the pointer as
  "UTF-8 with BOM" prefixes U+FEFF, which str.strip() keeps (it is not
  whitespace), so the probe looked for a catalog under a U+FEFF-marked
  directory and died with FileNotFoundError on a good patch.
* ANY text was joined: an empty pointer read ``<ds>/items.json`` and
  ``../x`` read a catalog outside the DS data dir, and the probe printed its
  verdicts as if they described a patch.

The pointer is now decoded utf-8-sig and refused unless it is one patch name
(core.ds_patch_resolver's rule, restated in the probe and pinned equal here);
a refused pointer exits with a one-line SystemExit naming current.txt before
any catalog is read. A plain pointer is unchanged (controls).

The probe is a module-level script, so each test copies it under tmp_path at
its real depth (ROOT is parents[3] of the file) and runs the copy with
runpy.run_path. Synthetic patch names and item ids only; every file lives
under tmp_path. ASCII only.
"""
from __future__ import annotations

import json
import runpy
import shutil
from pathlib import Path

import pytest

from core import ds_patch_resolver

_REPO = Path(__file__).resolve().parents[1]
_PROBE = _REPO / "ops" / "audit" / "lolmath_ds_sweep" / "g5_pool_probe.py"
_BOM = b"\xef\xbb\xbf"
_PATCH = "16.22.1"
_ITEMS = {
    "9001": {
        "name": "Hubris",
        "gold": {"purchasable": True, "total": 3000},
        "maps": {"11": True},
    },
}
_ORDERS = {"build_orders": {"Synthetic": {"v1": {"order": [9001]}}}}


def _root(tmp_path: Path) -> Path:
    root = tmp_path / "dir with space"
    probe = root / "ops" / "audit" / "lolmath_ds_sweep" / "g5_pool_probe.py"
    probe.parent.mkdir(parents=True)
    shutil.copyfile(_PROBE, probe)
    (root / "data" / "daemon_slayer").mkdir(parents=True)
    return root


def _ds(root: Path) -> Path:
    return root / "data" / "daemon_slayer"


def _seed(directory: Path, patch_dir: Path, orders_dir: Path) -> None:
    patch_dir.mkdir(parents=True, exist_ok=True)
    (patch_dir / "items.json").write_text(
        json.dumps({"data": _ITEMS}), encoding="utf-8")
    orders_dir.mkdir(parents=True, exist_ok=True)
    (orders_dir / "build_orders_sr.json").write_text(
        json.dumps(_ORDERS), encoding="utf-8")
    assert directory.is_dir()


def _seed_patch(root: Path, patch: str = _PATCH) -> None:
    ds = _ds(root)
    _seed(ds, ds / patch, ds / "build_orders" / patch)


def _run(root: Path) -> dict:
    probe = root / "ops" / "audit" / "lolmath_ds_sweep" / "g5_pool_probe.py"
    return runpy.run_path(str(probe), run_name="g5_pool_probe_under_test")


# ------------------------------------------------------------- the reader


@pytest.mark.parametrize("raw", [
    _BOM + b"16.22.1", _BOM + b"16.22.1\n", _BOM + b"16.22.1\r\n",
], ids=["bom", "bom_lf", "bom_crlf"])
def test_probe_reads_a_bomd_pointer_as_the_patch(raw, tmp_path, capsys):
    root = _root(tmp_path)
    (_ds(root) / "current.txt").write_bytes(raw)
    _seed_patch(root)
    ns = _run(root)
    assert ns["PATCH"] == _PATCH
    assert ns["ITEMS"] == _ITEMS
    out = capsys.readouterr().out
    assert f"PATCH={_PATCH}  items=1" in out


@pytest.mark.parametrize("raw", [
    b"16.22.1", b"16.22.1\n", b"16.22.1\r\n", b"  16.22.1  \n",
], ids=["plain", "lf", "crlf", "padded"])
def test_probe_plain_pointer_is_unchanged(raw, tmp_path, capsys):
    # Control: a pointer the base already read keeps reading the same way.
    root = _root(tmp_path)
    (_ds(root) / "current.txt").write_bytes(raw)
    _seed_patch(root)
    ns = _run(root)
    assert ns["PATCH"] == _PATCH
    assert ns["ds_recd_names"] == {"Hubris"}
    assert f"PATCH={_PATCH}" in capsys.readouterr().out


@pytest.mark.parametrize("raw", [
    b"", b"\n", _BOM, b"../x", _BOM + b"../x", b"..", b".", b"x/16.22.1",
    b"16.22.1\n16.23.1", b"16.22.1/..", b"latest", b"16.022.1",
], ids=[
    "empty", "newline", "bom_only", "dotdot_x", "bom_dotdot_x", "dotdot",
    "dot", "nested", "two_lines", "trailing_dotdot", "word", "leading_zero",
])
def test_probe_refuses_a_pointer_that_is_not_one_patch_name(
        raw, tmp_path, capsys):
    root = _root(tmp_path)
    ds = _ds(root)
    (ds / "current.txt").write_bytes(raw)
    # Seed what the base would have joined, so a refusal is the probe's
    # check and not a missing file: the DS dir itself (empty pointer), the
    # escaped "../x" target, and the nested / two-line tokens' directories.
    _seed(ds, ds, ds / "build_orders")
    _seed(ds, ds.parent / "x", ds / "build_orders" / ".." / "x")
    token = raw.decode("utf-8-sig").strip()
    if token and "\n" not in token:
        _seed(ds, ds / token, ds / "build_orders" / token)
    with pytest.raises(SystemExit, match=r"current\.txt") as exc:
        _run(root)
    assert exc.value.code != 0
    assert "PATCH=" not in capsys.readouterr().out


def test_probe_pattern_matches_the_resolver_rule(tmp_path, capsys):
    # The probe restates core.ds_patch_resolver's _PATCH_RE (an import of
    # core here would need a sys.path insert and an E402 / PLC0415 census
    # move for nothing); this pins the two equal and checks they agree.
    root = _root(tmp_path)
    (_ds(root) / "current.txt").write_bytes(_PATCH.encode("ascii"))
    _seed_patch(root)
    probe_re = _run(root)["_PATCH_RE"]
    capsys.readouterr()
    assert probe_re.pattern == ds_patch_resolver._PATCH_RE.pattern
    for name in ("16.22.1", "16.2", "0.0.0", "16.022.1", "16.22.1.1", "v16"):
        assert (probe_re.fullmatch(name) is not None) == (
            ds_patch_resolver.is_patch_name(name))
