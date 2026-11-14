"""S144-T-1435: true-audit of tools/strip_em_dashes.py (the dash purge tool).

Findings pinned here, each with the state the tool was in before the fix:

1. THIRD-PARTY MIRRORS. Every dash the dry-run reported on the tree at
   audit time (139 in 27 files) sat in a tracked third-party mirror -
   data/meta/ddragon_*.json and the per-patch Daemon Slayer extractions of
   DDragon / Meraki / wiki / CommunityDragon payloads. Riot's own prose
   ("<br>" + EM + "Noxian Reckoner") is legitimate there and RC joins on it
   byte-for-byte (tests/test_data_meta_ascii.py SCOPE note), so the report
   was 100 percent false alarm and `--apply` would have rewritten all 27.
   RC-generated files in the same patch dirs (build_orders_*.json,
   scenarios.json) stay in scope.
2. `_archive` was matched against the ABSOLUTE path parts, so a checkout
   living under any directory named `_archive` skipped every file and
   reported a clean tree.
3. The mojibake ladder only modelled latin-1 re-decoding. The commonest
   Windows corruption is cp1252 (the PS 5.1 ANSI decode CLAUDE.md names),
   which turns an em-dash into U+00E2 U+20AC U+201D; the tool walked past it.
   cp1252 is modelled the way WINDOWS decodes it: 0x81 0x8D 0x8F 0x90 0x9D
   become C1 controls, so an em-dash mangled twice is a real on-disk form
   even though Python's strict codec would raise on its 0x9D.
4. A tracked file the tool could not read (deleted in the working tree, a
   gitlink directory) was dropped silently, so the report claimed a scan it
   never made. It is now counted and printed.
5. A tracked symlink was followed for the read (possibly outside the repo)
   and, on --apply, REPLACED by a regular file. Symlinks are now skipped.
6. A refused write on --apply raised out of main() part-way through, with
   no summary of what had already been rewritten. Each refusal is now
   counted, the run finishes, the summary prints and the exit code is 1.
7. `--top -3` silently printed all but the last three files. Negative
   values are now a usage error.

Every test points ROOT and the tracked-file list at tmp_path; no tracked
file is read or written.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from core import polled_json
from tools import strip_em_dashes as tool

_DIRTY = ("x " + tool.EM + " y\n").encode("utf-8")
_CLEAN = b"x - y\n"


@pytest.fixture
def tree(tmp_path, monkeypatch):
    files: list[Path] = []
    monkeypatch.setattr(tool, "ROOT", tmp_path)
    monkeypatch.setattr(tool, "_tracked_files", lambda: list(files))
    return tmp_path, files


def _add(root: Path, files: list[Path], rel: str, data: bytes = _DIRTY) -> Path:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    files.append(p)
    return p


def _run(monkeypatch, *argv: str) -> int:
    monkeypatch.setattr(sys, "argv", ["strip_em_dashes.py", *argv])
    return tool.main()


# -- 1. third-party mirrors -------------------------------------------------

@pytest.mark.parametrize("rel", [
    "data/meta/ddragon_champions.json",
    "data/meta/ddragon_runes.json",
    "data/daemon_slayer/16.22.1/items.json",
    "data/daemon_slayer/16.22.1/champions.json",
    "data/daemon_slayer/16.22.1/champion_abilities.json",
    "data/daemon_slayer/16.22.1/items_meraki.json",
    "data/daemon_slayer/16.14.1/wiki_ability_stats.json",
    "data/daemon_slayer/16.14.1/wiki_stats.json",
    "data/daemon_slayer/16.22.1/cdragon_spell_stats.json",
    "data/daemon_slayer/16.22.1/cdragon_ability_ratios.json",
    "data/daemon_slayer/16.22.1/arena_augments.json",
    "data/daemon_slayer/16.22.1/cherry_augments.json",
    "data/daemon_slayer/16.22.1/mayhem_augments.json",
])
def test_third_party_mirror_is_never_rewritten(tree, monkeypatch, capsys, rel):
    root, files = tree
    p = _add(root, files, rel)
    assert _run(monkeypatch, "--apply") == 0
    assert p.read_bytes() == _DIRTY
    out = capsys.readouterr().out
    assert "files with dashes    : 0" in out
    assert "skipped (3rd-party)  : 1" in out


@pytest.mark.parametrize("rel", [
    "data/daemon_slayer/16.22.1/build_orders_sr.json",
    "data/daemon_slayer/16.22.1/scenarios.json",
    "data/daemon_slayer/spell_cast_rates.json",
    "data/meta/tft_set17_meta.json",
    "data/meta/x/ddragon_champions.json",
    "data/daemon_slayer/latest/items.json",
])
def test_rc_authored_neighbours_stay_in_scope(tree, monkeypatch, rel):
    root, files = tree
    p = _add(root, files, rel)
    assert _run(monkeypatch, "--apply") == 0
    assert p.read_bytes() == _CLEAN


# -- 2. _archive is a REPO-RELATIVE component -------------------------------

def test_checkout_under_an_archive_dir_is_still_scanned(tmp_path, monkeypatch):
    root = tmp_path / "_archive" / "checkout"
    root.mkdir(parents=True)
    files: list[Path] = []
    monkeypatch.setattr(tool, "ROOT", root)
    monkeypatch.setattr(tool, "_tracked_files", lambda: list(files))
    p = _add(root, files, "doc.md")
    assert _run(monkeypatch, "--apply") == 0
    assert p.read_bytes() == _CLEAN


def test_archive_inside_the_repo_is_still_skipped(tree, monkeypatch):
    root, files = tree
    p = _add(root, files, "docs/_archive/2026-10/note.md")
    assert _run(monkeypatch, "--apply") == 0
    assert p.read_bytes() == _DIRTY


# -- 3. cp1252 mojibake -----------------------------------------------------

def _windows_decode(raw: bytes, codec: str) -> str:
    """Decode as Windows does: cp1252's five undefined bytes become the C1
    control of the same value (PS 5.1 GetEncoding(1252) behaviour) instead
    of raising like Python's strict codec."""
    if codec != "cp1252":
        return raw.decode(codec)
    out = []
    for b in raw:
        try:
            out.append(bytes([b]).decode("cp1252"))
        except UnicodeDecodeError:
            out.append(chr(b))
    return "".join(out)


def _mangle(ch: str, *codecs: str) -> str:
    for c in codecs:
        ch = _windows_decode(ch.encode("utf-8"), c)
    return ch


@pytest.mark.parametrize("codecs", [
    ("cp1252",),
    ("cp1252", "cp1252"),
    ("cp1252", "cp1252", "cp1252"),
    ("latin-1", "cp1252"),
    ("cp1252", "latin-1"),
    ("latin-1", "cp1252", "latin-1"),
    ("cp1252", "latin-1", "cp1252"),
])
@pytest.mark.parametrize("dash", ["EM", "EN"])
def test_cp1252_mojibake_is_stripped(codecs, dash):
    bad = _mangle(getattr(tool, dash), *codecs)
    text, n = tool.strip_dashes("a " + bad + " b")
    assert (text, n) == ("a - b", 1)


def test_em_dash_twice_through_windows_cp1252_literal():
    # e2 80 94 -> cp1252 -> c3 a2 e2 82 ac e2 80 9d -> Windows cp1252, whose
    # 0x9D is U+009D (a strict Python decode raises on it).
    bad = "".join(chr(c) for c in (
        0xC3, 0xA2, 0xE2, 0x201A, 0xAC, 0xE2, 0x20AC, 0x9D))
    assert bad in tool.DASHES
    assert tool.strip_dashes("q" + bad + "r") == ("q-r", 1)


def test_cp1252_once_mangled_em_dash_literal():
    bad = chr(0x00E2) + chr(0x20AC) + chr(0x201D)
    assert bad in tool.DASHES
    assert tool.strip_dashes("q" + bad + "r") == ("q-r", 1)


def test_ladder_holds_no_short_or_ascii_form():
    for d in tool.DASHES:
        assert len(d) == 1 or len(d) >= 3
        assert not d.isascii()


def test_cp1252_mojibake_file_is_rewritten(tree, monkeypatch):
    root, files = tree
    bad = _mangle(tool.EN, "cp1252")
    p = _add(root, files, "notes.md", ("1 " + bad + " 2\r\n").encode("utf-8"))
    assert _run(monkeypatch, "--apply") == 0
    assert p.read_bytes() == b"1 - 2\r\n"


# -- 4. unreadable tracked file is reported, not dropped --------------------

def test_missing_tracked_file_is_counted(tree, monkeypatch, capsys):
    root, files = tree
    files.append(root / "gone.md")
    (root / "gitlink").mkdir()
    files.append(root / "gitlink")
    assert _run(monkeypatch) == 0
    assert "skipped (unreadable) : 2" in capsys.readouterr().out


# -- 5. symlinks are never followed or replaced -----------------------------

def test_symlink_is_neither_read_nor_replaced(tree, tmp_path, monkeypatch,
                                              capsys):
    root, files = tree
    outside = tmp_path.parent / (tmp_path.name + "_outside.md")
    outside.write_bytes(_DIRTY)
    link = root / "link.md"
    try:
        os.symlink(outside, link)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks not creatable here")
    try:
        files.append(link)
        assert _run(monkeypatch, "--apply") == 0
        assert link.is_symlink()
        assert outside.read_bytes() == _DIRTY
        out = capsys.readouterr().out
        assert "files with dashes    : 0" in out
        assert "skipped (symlink)    : 1" in out
    finally:
        outside.unlink()


# -- 6. a refused write is counted, the run finishes, exit 1 ----------------

def test_refused_write_finishes_the_run_and_exits_one(tree, monkeypatch,
                                                      capsys):
    root, files = tree
    a = _add(root, files, "a.md")
    b = _add(root, files, "b.md")
    real = polled_json.atomic_write_bytes

    def _write(path, data):
        if Path(path).name == "a.md":
            raise PermissionError(5, "Access is denied")
        real(path, data)

    monkeypatch.setattr(polled_json, "atomic_write_bytes", _write)
    assert _run(monkeypatch, "--apply") == 1
    assert a.read_bytes() == _DIRTY
    assert b.read_bytes() == _CLEAN
    out = capsys.readouterr().out
    assert "write failures       : 1" in out
    assert "a.md" in out
    assert "files with dashes    : 2" in out


# -- 7. --top must be non-negative ------------------------------------------

def test_negative_top_is_a_usage_error(tree, monkeypatch):
    with pytest.raises(SystemExit) as exc:
        _run(monkeypatch, "--top", "-3")
    assert exc.value.code == 2


def test_top_zero_lists_no_file(tree, monkeypatch, capsys):
    root, files = tree
    _add(root, files, "doc.md")
    assert _run(monkeypatch, "--top", "0") == 0
    out = capsys.readouterr().out
    assert "doc.md" not in out
