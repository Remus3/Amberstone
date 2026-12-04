"""S144-T-2369..2374: tools/strip_u2500.py rewrites only what it was granted, and its exit code tells the truth.

The tool rewrites operator-granted files in place (it exists to sweep FROZEN files), so a path it should not touch
or a failure it does not report is the whole risk. Measured before this fix:

- S144-T-2369: a granted path was joined to ROOT unchecked, so ``../x`` or an absolute path rewrote a file OUTSIDE
  the repo.
- S144-T-2370: a granted symlink was followed for the read and then REPLACED by a regular file holding the
  target's rewritten bytes (the link was destroyed, its target left unswept).
- S144-T-2371: a listed file the tool could not sweep (missing, unreadable, not UTF-8) was a skip, so a typo
  beside one good path exited 0, and a lone non-UTF-8 file carrying the U+2500 bytes exited 0 having written
  nothing (its pre-count still reached the total).
- S144-T-2372: a refused write (WinError 5) raised out of main(): the rest of the granted list was never swept
  and no totals were printed.
- S144-T-2373: a path listed twice was counted twice (a dry-run reported 2 files and a doubled pre-count for one
  file).
- S144-T-2374: the _HARD_SKIP_FROZEN check compared the raw argument string, so ``./x`` or ``sub\\x`` walked
  past a hard-skipped ``x``.

Every test points the tool's ROOT at a fresh directory under tmp_path; no tracked file is read or written.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from core import polled_json
from tools import strip_u2500 as tool

_U = tool.U2500_BYTES
_SRC = b"# " + _U * 3 + b" rule\r\n" + b"caf\xc3\xa9 " + _U + b"\n"
_OUT = b"# --- rule\r\ncaf\xc3\xa9 -\n"


@pytest.fixture
def root(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    monkeypatch.setattr(tool, "ROOT", repo)
    return repo


def _run(monkeypatch, *argv: str) -> int:
    monkeypatch.setattr(sys, "argv", ["strip_u2500.py", *argv])
    return tool.main()


# S144-T-2369 - containment ---------------------------------------------------------------------------------------


def test_parent_escape_is_refused_and_the_outside_file_is_untouched(root, monkeypatch, capsys):
    outside = root.parent / "outside.py"
    outside.write_bytes(_SRC)
    assert _run(monkeypatch, "--allow-frozen", "../outside.py") == 2
    assert outside.read_bytes() == _SRC
    assert "[outside-root]" in capsys.readouterr().out


def test_absolute_outside_path_is_refused(root, monkeypatch, capsys):
    outside = root.parent / "abs.py"
    outside.write_bytes(_SRC)
    assert _run(monkeypatch, "--allow-frozen", str(outside)) == 2
    assert outside.read_bytes() == _SRC
    assert "[outside-root]" in capsys.readouterr().out


def test_absolute_path_inside_the_repo_is_still_swept(root, monkeypatch):
    target = root / "doc.py"
    target.write_bytes(_SRC)
    assert _run(monkeypatch, "--allow-frozen", str(target)) == 0
    assert target.read_bytes() == _OUT


def test_a_directory_is_refused_as_not_a_file(root, monkeypatch, capsys):
    (root / "pkg").mkdir()
    assert _run(monkeypatch, "--allow-frozen", "pkg") == 2
    assert "[not-a-file]" in capsys.readouterr().out


# S144-T-2370 - symlinks -----------------------------------------------------------------------------------------


def _symlink_or_skip(link: Path, target: Path) -> None:
    try:
        os.symlink(target, link)
    except (OSError, NotImplementedError) as exc:  # Windows without the symlink privilege
        pytest.skip(f"symlink not creatable here: {exc}")


def test_symlink_is_refused_and_neither_link_nor_target_changes(root, monkeypatch, capsys):
    target = root / "real.py"
    target.write_bytes(_SRC)
    link = root / "link.py"
    _symlink_or_skip(link, target)
    assert _run(monkeypatch, "--allow-frozen", "link.py") == 2
    assert link.is_symlink()
    assert target.read_bytes() == _SRC
    assert "[symlink]" in capsys.readouterr().out


# S144-T-2371 - exit code ----------------------------------------------------------------------------------------


def test_missing_path_beside_a_good_one_fails_the_run_but_the_good_one_is_swept(root, monkeypatch, capsys):
    target = root / "doc.py"
    target.write_bytes(_SRC)
    assert _run(monkeypatch, "--allow-frozen", "doc.py,typo.py") == 2
    assert target.read_bytes() == _OUT
    captured = capsys.readouterr()
    assert "[missing]" in captured.out
    assert "could not be swept" in captured.err


def test_lone_missing_path_is_an_error_not_nothing_to_sweep(root, monkeypatch):
    assert _run(monkeypatch, "--allow-frozen", "typo.py") == 2


def test_non_utf8_file_is_refused_uncounted_and_unwritten(root, monkeypatch, capsys):
    target = root / "cp1252.py"
    raw = b"caf\xe9 " + _U + b"\n"
    target.write_bytes(raw)
    assert _run(monkeypatch, "--allow-frozen", "cp1252.py") == 2
    assert target.read_bytes() == raw
    out = capsys.readouterr().out
    assert "[decode-fail]" in out
    assert "total pre-count     : 0" in out


def test_unreadable_file_is_counted_as_a_failure(root, monkeypatch, capsys):
    target = root / "doc.py"
    target.write_bytes(_SRC)
    real = Path.read_bytes

    def _deny(self):
        if self.name == "doc.py":
            raise PermissionError(13, "denied")
        return real(self)

    monkeypatch.setattr(Path, "read_bytes", _deny)
    assert _run(monkeypatch, "--allow-frozen", "doc.py") == 2
    assert "[read-fail]" in capsys.readouterr().out


def test_no_hits_only_is_still_exit_1(root, monkeypatch):
    (root / "clean.py").write_bytes(b"x = 1\n")
    assert _run(monkeypatch, "--allow-frozen", "clean.py") == 1


def test_bom_file_is_swept_and_keeps_its_bom(root, monkeypatch):
    target = root / "bom.py"
    target.write_bytes(b"\xef\xbb\xbf" + _SRC)
    assert _run(monkeypatch, "--allow-frozen", "bom.py") == 0
    assert target.read_bytes() == b"\xef\xbb\xbf" + _OUT


# S144-T-2372 - a refused write ----------------------------------------------------------------------------------


def test_refused_write_is_reported_and_the_rest_of_the_list_is_still_swept(root, monkeypatch, capsys):
    first = root / "a.py"
    second = root / "b.py"
    first.write_bytes(_SRC)
    second.write_bytes(_SRC)
    real = polled_json.atomic_write_bytes

    def _refuse_a(path, data):
        if Path(path).name == "a.py":
            raise PermissionError(5, "Access is denied")
        real(path, data)

    monkeypatch.setattr(polled_json, "atomic_write_bytes", _refuse_a)
    assert _run(monkeypatch, "--allow-frozen", "a.py,b.py") == 2
    assert first.read_bytes() == _SRC
    assert second.read_bytes() == _OUT
    out = capsys.readouterr().out
    assert "[write-fail]" in out
    assert "files rewritten     : 1" in out
    # the refused file's post-count is what is still on disk, not the would-be 0
    assert "total pre-count     : 8" in out
    assert "total post-count    : 4" in out


# S144-T-2373 - duplicates ---------------------------------------------------------------------------------------


def test_a_path_listed_twice_is_counted_once(root, monkeypatch, capsys):
    target = root / "doc.py"
    target.write_bytes(_SRC)
    assert _run(monkeypatch, "--allow-frozen", "doc.py,./doc.py,doc.py", "--dry-run") == 0
    out = capsys.readouterr().out
    assert "target files        : 1" in out
    assert "total pre-count     : 4" in out
    assert "files rewritten     : 1" in out


# S144-T-2374 - hard skip is matched on the resolved path --------------------------------------------------------


@pytest.mark.parametrize("spelling", ["./sub/doc.py", "sub/../sub/doc.py", "sub\\doc.py"])
def test_hard_skip_holds_for_every_spelling_of_the_path(root, monkeypatch, capsys, spelling):
    if "\\" in spelling and os.sep != "\\":
        pytest.skip("backslash is a separator only on Windows")
    (root / "sub").mkdir()
    target = root / "sub" / "doc.py"
    target.write_bytes(_SRC)
    monkeypatch.setattr(tool, "_HARD_SKIP_FROZEN", frozenset({"sub/doc.py"}))
    assert _run(monkeypatch, "--allow-frozen", spelling) == 1
    assert target.read_bytes() == _SRC
    # main() itself filters it out (its own layer, not only _process_file's)
    out = capsys.readouterr().out
    assert "HARD-SKIP from --allow-frozen" in out
    assert "target files        : 0" in out


def test_a_result_that_is_not_utf8_is_never_written(root, monkeypatch, capsys):
    target = root / "doc.py"
    target.write_bytes(_SRC)
    # Force the defense-in-depth branch: a replacement byte that breaks UTF-8.
    monkeypatch.setattr(tool, "ASCII_HYPHEN", b"\xff")
    assert _run(monkeypatch, "--allow-frozen", "doc.py") == 2
    assert target.read_bytes() == _SRC
    assert "[ascii-mismatch]" in capsys.readouterr().out


def test_hard_skip_is_refused_inside_process_file_too(root, monkeypatch):
    target = root / "doc.py"
    target.write_bytes(_SRC)
    monkeypatch.setattr(tool, "_HARD_SKIP_FROZEN", frozenset({"doc.py"}))
    assert tool._process_file("./doc.py", False) == (0, 0, "hard-skip")
    assert target.read_bytes() == _SRC
