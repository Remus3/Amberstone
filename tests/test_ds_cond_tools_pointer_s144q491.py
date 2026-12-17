"""S144-Q-491 (Q-483 slice E2b2, ds_cond tools sites): the DS pointer read.

Three conditional-block DS tools read data/daemon_slayer/current.txt at
module level (cwd-relative, run from the repo root) and join the stripped
text into ``data/daemon_slayer/<patch>/champion_abilities.json``:

* tools/ds_cond_inspect.py
* tools/ds_cond_pair_prefilter.py
* tools/ds_execute_prefilter.py

Measured on the base:

* The read was plain utf-8. A Windows editor that saves the pointer as
  "UTF-8 with BOM" prefixes U+FEFF, which str.strip() keeps (it is not
  whitespace), so each tool looked for a snapshot under a U+FEFF-marked
  directory and died with FileNotFoundError on a good patch.
* ANY text was joined: an empty pointer read
  ``data/daemon_slayer/champion_abilities.json`` and ``../x`` read a snapshot
  outside the DS data dir, and the tool reported on it as if it were a patch.

The pointer is now decoded utf-8-sig and refused unless it is one patch name
(core.ds_patch_resolver's rule, restated in each tool and pinned equal here);
a refused pointer exits with a one-line SystemExit naming current.txt before
any snapshot is read. A plain pointer is unchanged (controls).

Each test chdirs into a tmp_path root that holds a real space and runs the
real tool file with runpy.run_path under a non-__main__ name, so only the
module-level load runs. Synthetic patch names and champion data only; every
file lives under tmp_path. ASCII only.
"""
from __future__ import annotations

import json
import runpy
from pathlib import Path

import pytest

from core import ds_patch_resolver

_REPO = Path(__file__).resolve().parents[1]
_TOOLS = ("ds_cond_inspect", "ds_cond_pair_prefilter", "ds_execute_prefilter")
_BOM = b"\xef\xbb\xbf"
_PATCH = "16.22.1"
_ABILITIES = {"Synthetic": {"Q": [{"name": "Synthetic Q", "damage_blocks": []}]}}
_REG = {"champions": {}}


def _root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "dir with space"
    (root / "data" / "daemon_slayer").mkdir(parents=True)
    reg = root / "agents" / "daemon_slayer" / "champion_block_index.json"
    reg.parent.mkdir(parents=True)
    reg.write_text(json.dumps(_REG), encoding="utf-8")
    monkeypatch.chdir(root)
    return root


def _ds(root: Path) -> Path:
    return root / "data" / "daemon_slayer"


def _seed(snapshot_dir: Path) -> None:
    snapshot_dir.mkdir(parents=True, exist_ok=True)
    (snapshot_dir / "champion_abilities.json").write_text(
        json.dumps({"data": _ABILITIES}), encoding="utf-8")


def _run(tool: str) -> dict:
    path = _REPO / "tools" / f"{tool}.py"
    return runpy.run_path(str(path), run_name=f"{tool}_under_test")


# ------------------------------------------------------------- the reader


@pytest.mark.parametrize("tool", _TOOLS)
@pytest.mark.parametrize("raw", [
    _BOM + b"16.22.1", _BOM + b"16.22.1\n", _BOM + b"16.22.1\r\n",
], ids=["bom", "bom_lf", "bom_crlf"])
def test_tool_reads_a_bomd_pointer_as_the_patch(
        tool, raw, tmp_path, monkeypatch):
    root = _root(tmp_path, monkeypatch)
    (_ds(root) / "current.txt").write_bytes(raw)
    _seed(_ds(root) / _PATCH)
    ns = _run(tool)
    assert ns["PATCH"] == _PATCH
    assert ns["D"] == _ABILITIES


@pytest.mark.parametrize("tool", _TOOLS)
@pytest.mark.parametrize("raw", [
    b"16.22.1", b"16.22.1\n", b"16.22.1\r\n", b"  16.22.1  \n",
], ids=["plain", "lf", "crlf", "padded"])
def test_tool_plain_pointer_is_unchanged(tool, raw, tmp_path, monkeypatch):
    # Control: a pointer the base already read keeps reading the same way.
    root = _root(tmp_path, monkeypatch)
    (_ds(root) / "current.txt").write_bytes(raw)
    _seed(_ds(root) / _PATCH)
    ns = _run(tool)
    assert ns["PATCH"] == _PATCH
    assert ns["D"] == _ABILITIES


@pytest.mark.parametrize("tool", _TOOLS)
@pytest.mark.parametrize("raw", [
    b"", b"\n", _BOM, b"../x", _BOM + b"../x", b"..", b".", b"x/16.22.1",
    b"16.22.1\n16.23.1", b"16.22.1/..", b"latest", b"16.022.1",
], ids=[
    "empty", "newline", "bom_only", "dotdot_x", "bom_dotdot_x", "dotdot",
    "dot", "nested", "two_lines", "trailing_dotdot", "word", "leading_zero",
])
def test_tool_refuses_a_pointer_that_is_not_one_patch_name(
        tool, raw, tmp_path, monkeypatch, capsys):
    root = _root(tmp_path, monkeypatch)
    ds = _ds(root)
    (ds / "current.txt").write_bytes(raw)
    # Seed what the base would have joined, so a refusal is the tool's check
    # and not a missing file: the DS dir itself (empty pointer), the escaped
    # "../x" target, and the single-line tokens' own directories.
    _seed(ds)
    _seed(ds.parent / "x")
    token = raw.decode("utf-8-sig").strip()
    if token and "\n" not in token:
        _seed(ds / token)
    with pytest.raises(SystemExit, match=r"current\.txt") as exc:
        _run(tool)
    assert exc.value.code != 0
    assert capsys.readouterr().out == ""


@pytest.mark.parametrize("tool", _TOOLS)
def test_tool_pattern_matches_the_resolver_rule(tool, tmp_path, monkeypatch):
    # Each tool restates core.ds_patch_resolver's _PATCH_RE (an import of
    # core from a path-run tools/ script would need a sys.path insert and an
    # E402 / PLC0415 census move for nothing); this pins them equal and
    # checks they agree on edge names.
    root = _root(tmp_path, monkeypatch)
    (_ds(root) / "current.txt").write_bytes(_PATCH.encode("ascii"))
    _seed(_ds(root) / _PATCH)
    tool_re = _run(tool)["_PATCH_RE"]
    assert tool_re.pattern == ds_patch_resolver._PATCH_RE.pattern
    for name in ("16.22.1", "16.2", "0.0.0", "16.022.1", "16.22.1.1", "v16"):
        assert (tool_re.fullmatch(name) is not None) == (
            ds_patch_resolver.is_patch_name(name))
