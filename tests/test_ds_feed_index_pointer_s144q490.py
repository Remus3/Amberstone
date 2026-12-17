"""S144-Q-490 (Q-483 slice E2b): tools/ds_feed_index.py reads the DS patch pointer.

``live_patch`` read data/daemon_slayer/current.txt as plain utf-8 and returned
the stripped text unchecked. Two consequences, both measured on the base:

- A pointer saved with a UTF-8 BOM keeps U+FEFF through ``str.strip()``, so
  ``--check`` reported ``current.txt: stored=<patch> -> live=<BOM><patch>``
  drift (exit 1) against an index built from the same patch, and ``--write``
  stamped the BOM into the tracked index's ``generated_from_current_txt``.
- An empty or path-shaped pointer ("", "../x", two names) was stamped into the
  index as if it named a patch.

The fix reads utf-8-sig and refuses (``_PointerError``, exit 2, nothing
written) any pointer that is not one patch directory name by the rule the
index already applies to the directories it walks (``SEMVER_DIR``).

Hermetic: every test points the module at a tmp_path data root and pointer;
the live data/daemon_slayer tree and the tracked index are never read or
written.
"""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]
_TOOL = _ROOT / "tools" / "ds_feed_index.py"

BOM = "\ufeff"
BAD_POINTERS = (
    "",
    "../x",
    "16.24.1/../..",
    "..\\16.24.1",
    "latest",
    "16.24.1 16.23.1",
    "16.24",
)


def _load():
    spec = importlib.util.spec_from_file_location("_ds_feed_index_q490", _TOOL)
    assert spec is not None
    assert spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def fi(tmp_path, monkeypatch):
    mod = _load()
    data = tmp_path / "ds"
    (data / "16.24.1").mkdir(parents=True)
    (data / "16.24.1" / "feed.json").write_bytes(
        b'{"patch": "16.24.1", "rows": [1, 2]}\n',
    )
    monkeypatch.setattr(mod, "_DATA", data)
    monkeypatch.setattr(mod, "_CURRENT_TXT", data / "current.txt")
    monkeypatch.setattr(mod, "_INDEX_PATH", data / "ds_feed_index.json")
    monkeypatch.setattr(mod, "_tracked_feeds", set)
    return mod


def _point(mod, text: str) -> None:
    mod._CURRENT_TXT.write_bytes(text.encode("utf-8"))


def _run(mod, monkeypatch, mode: str) -> int:
    monkeypatch.setattr(sys, "argv", ["ds_feed_index.py", mode])
    return mod.main()


@pytest.mark.parametrize("text", ["16.24.1", "16.24.1\n", "16.24.1\r\n"])
def test_plain_pointer_reads_as_the_patch(fi, text):
    _point(fi, text)
    assert fi.live_patch() == "16.24.1"


@pytest.mark.parametrize("text", [BOM + "16.24.1", BOM + "16.24.1\r\n"])
def test_bom_pointer_reads_as_the_patch(fi, text):
    _point(fi, text)
    assert fi.live_patch() == "16.24.1"


@pytest.mark.parametrize("text", BAD_POINTERS + tuple(BOM + t for t in BAD_POINTERS))
def test_a_pointer_that_is_not_one_patch_name_is_refused(fi, text):
    _point(fi, text)
    with pytest.raises(fi._PointerError):
        fi.live_patch()


def test_pointer_error_is_a_value_error(fi):
    assert issubclass(fi._PointerError, ValueError)


def test_write_under_a_bom_pointer_stamps_the_bare_patch(fi, monkeypatch):
    _point(fi, BOM + "16.24.1\n")
    assert _run(fi, monkeypatch, "--write") == 0
    stored = json.loads(fi._INDEX_PATH.read_text(encoding="utf-8"))
    assert stored["generated_from_current_txt"] == "16.24.1"
    assert b"ufeff" not in fi._INDEX_PATH.read_bytes()


def test_check_under_a_bom_pointer_is_in_sync(fi, monkeypatch, capsys):
    _point(fi, "16.24.1\n")
    assert _run(fi, monkeypatch, "--write") == 0
    _point(fi, BOM + "16.24.1\n")
    capsys.readouterr()
    assert _run(fi, monkeypatch, "--check") == 0
    out = capsys.readouterr().out
    assert "IN SYNC" in out
    assert "current.txt" not in out


def test_check_still_reports_a_real_pointer_move(fi, monkeypatch, capsys):
    """Positive control: the BOM tolerance does not blind the pointer compare."""
    _point(fi, "16.24.1\n")
    assert _run(fi, monkeypatch, "--write") == 0
    (fi._DATA / "16.25.1").mkdir()
    _point(fi, BOM + "16.25.1\n")
    capsys.readouterr()
    assert _run(fi, monkeypatch, "--check") == 1
    out = capsys.readouterr().out
    assert "current.txt: stored=16.24.1 -> live=16.25.1" in out


@pytest.mark.parametrize("mode", ["--write", "--check"])
@pytest.mark.parametrize("text", ["", "../x", BOM + "../x"])
def test_bad_pointer_exits_2_and_writes_nothing(fi, monkeypatch, capsys, mode, text):
    _point(fi, text)
    before = sorted(p.name for p in fi._DATA.iterdir())
    capsys.readouterr()
    assert _run(fi, monkeypatch, mode) == 2
    err = capsys.readouterr().err
    assert "current.txt" in err
    assert sorted(p.name for p in fi._DATA.iterdir()) == before


def test_a_corrupt_feed_is_not_reported_as_a_pointer_error(fi, monkeypatch):
    """Only the pointer refusal maps to exit 2: a feed that fails to parse
    (json.JSONDecodeError is a ValueError) still raises, as on the base."""
    _point(fi, "16.24.1\n")
    (fi._DATA / "16.24.1" / "broken.json").write_bytes(b"{not json\n")
    with pytest.raises(json.JSONDecodeError):
        _run(fi, monkeypatch, "--check")
