"""tools/sibling_name_sweep.py: pushed text the gate never read (S144-T-3276).

Every case here was published with a clean verdict before the fix:

- git prints "Binary files differ" for a UTF-16 file, a file holding a NUL and
  a path marked ``-diff``, and those were counted and skipped;
- a ``diff.<driver>.textconv`` replaced the text with a command's output;
- a merge commit's own content and paths print no diff without ``-c``;
- ``log.showRoot=false`` printed no diff for a root commit;
- ``color.ui=always`` hid the ``+`` that marks an added line;
- an added line starting ``++`` was read as a ``+++`` header;
- text after a form feed, a lone CR or a U+2028 became a line of its own with
  no ``+`` in front, and was dropped;
- a type change (file to symlink) was filtered out;
- a 0x01 byte in a commit message cut off the rest of it;
- ``refs/replace`` showed the replacement while the push sends the original.

The sibling name is invented; no real one appears here.
"""
from __future__ import annotations

import subprocess
from typing import TYPE_CHECKING

import pytest

from tools import sibling_name_sweep as sweep

if TYPE_CHECKING:
    from pathlib import Path

_NW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
NAME = "Zephyr Quarry"
CFG = sweep.config_from_parts([NAME], {})
TEXT = f"one\r\ntwo\r\nsee {NAME} here\r\n"
PNG = b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR" + bytes(range(256)) * 4


def _git(repo: Path, *args: str, stdin: bytes | None = None) -> str:
    out = subprocess.run(["git", *args], cwd=repo, input=stdin, capture_output=True,
                         check=True, creationflags=_NW).stdout
    return out.decode("utf-8", "replace").strip()


def _commit(repo: Path, name: str, body: bytes) -> str:
    (repo / name).write_bytes(body)
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "c")
    return _git(repo, "rev-parse", "HEAD")


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    r = tmp_path / "r"
    r.mkdir()
    _git(r, "init", "-q", "-b", "trunk")
    _git(r, "config", "user.email", "t@example.invalid")
    _git(r, "config", "user.name", "t")
    _git(r, "config", "core.autocrlf", "false")
    _commit(r, "a.txt", b"x = 1\n")
    return r


def _sweep(repo: Path, base: str, tip: str = "HEAD") -> tuple[list, sweep.ScanStats]:
    stats = sweep.ScanStats()
    tip = _git(repo, "rev-parse", tip)
    line = f"refs/heads/trunk {tip} refs/heads/trunk {base}"
    blobs = sweep.collect_push_blobs(repo, [line], "origin", stats)
    return sweep._run_scan(CFG, blobs, stats), stats


def _hits(repo: Path, base: str, tip: str = "HEAD") -> list[tuple[str, str, int]]:
    return [(f.source, f.path, f.line) for f in _sweep(repo, base, tip)[0]]


@pytest.mark.parametrize("body", [
    pytest.param(TEXT.encode("utf-16"), id="utf16-bom"),
    pytest.param(b"\xfe\xff" + TEXT.encode("utf-16-be"), id="utf16be-bom"),
    pytest.param(TEXT.encode("utf-16-le"), id="utf16le-no-bom"),
    pytest.param(b"a\0b\r\n\r\n" + TEXT.split("\r\n")[2].encode(), id="stray-nul"),
])
def test_a_file_git_calls_binary_is_read(repo, body):
    base = _git(repo, "rev-parse", "HEAD")
    _commit(repo, "n.txt", body)
    assert _hits(repo, base) == [("DIFF-ADDED", "n.txt", 3)]


def test_a_minus_diff_path_is_read(repo):
    base = _commit(repo, ".gitattributes", b"*.dat -diff\n")
    _commit(repo, "n.dat", TEXT.encode())
    assert _hits(repo, base) == [("DIFF-ADDED", "n.dat", 3)]


def test_only_added_lines_of_a_binary_looking_file_are_reported(repo):
    base = _commit(repo, "n.txt", TEXT.encode("utf-16"))
    _commit(repo, "n.txt", (TEXT + "four\r\n").encode("utf-16"))
    assert _hits(repo, base) == []
    _commit(repo, "n.txt", (TEXT + "four\r\n" + f"{NAME} again\r\n").encode("utf-16"))
    assert _hits(repo, base) == [("DIFF-ADDED", "n.txt", 5)]


@pytest.mark.parametrize("comment", [0, 9000])
def test_an_image_is_still_counted_as_binary(repo, comment):
    base = _git(repo, "rev-parse", "HEAD")
    body = PNG[:16] + b"plain " * (comment // 6) + PNG[16:] * 20 + NAME.encode()
    _commit(repo, "i.png", body)
    findings, stats = _sweep(repo, base)
    assert findings == []
    assert stats.binary_blobs == 1
    assert stats.unscanned_bytes == len(body)


def test_a_textconv_does_not_stand_in_for_the_content(repo):
    _git(repo, "config", "diff.mask.textconv", "git --version #")
    base = _commit(repo, ".gitattributes", b"*.dat diff=mask\n")
    _commit(repo, "n.dat", TEXT.encode())
    assert _hits(repo, base) == [("DIFF-ADDED", "n.dat", 3)]


def _merge(repo: Path, files: dict[str, bytes]) -> str:
    """Merge two branches, writing ``files`` in the merge commit only."""
    _git(repo, "checkout", "-q", "-b", "side")
    _commit(repo, "side.txt", b"side\n")
    _git(repo, "checkout", "-q", "trunk")
    base = _commit(repo, "main.txt", b"main\n")
    _git(repo, "merge", "-q", "--no-commit", "--no-ff", "side")
    for name, body in files.items():
        (repo / name).write_bytes(body)
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "m")
    return base


@pytest.mark.parametrize("encoding", ["utf-8", "utf-16"])
def test_content_written_in_a_merge_commit_is_read(repo, encoding):
    base = _merge(repo, {"a.txt": TEXT.encode(encoding)})
    assert _hits(repo, base) == [("DIFF-ADDED", "a.txt", 3)]


def test_a_path_added_in_a_merge_commit_is_read(repo):
    base = _merge(repo, {f"{NAME}.txt": b"plain\n"})
    assert ("PATH", f"{NAME}.txt", 1) in _hits(repo, base)


def test_a_merge_does_not_repeat_a_line_a_parent_has(repo):
    _commit(repo, "a.txt", TEXT.encode())
    base = _merge(repo, {"a.txt": (TEXT + "more\r\n").encode()})
    assert _hits(repo, base) == []


def test_a_merge_reports_only_lines_no_parent_has(repo):
    _git(repo, "checkout", "-q", "-b", "side")
    base = _commit(repo, "a.txt", f"s\n{NAME}\n".encode())
    _git(repo, "checkout", "-q", "trunk")
    _commit(repo, "a.txt", b"t\nu\n")
    _git(repo, "merge", "-q", "--no-commit", "-s", "ours", "side")
    _commit(repo, "a.txt", f"new\n{NAME}\n{NAME} more\n".encode())
    assert _hits(repo, base) == [("DIFF-ADDED", "a.txt", 3)]


def test_a_line_ending_change_is_not_an_added_line(repo):
    base = _commit(repo, "n.txt", TEXT.replace("\r\n", "\n").encode("utf-16"))
    _commit(repo, "n.txt", TEXT.encode("utf-16"))
    assert _hits(repo, base) == []


def test_added_text_carries_no_line_ending_cr():
    patch = "diff --git a/n b/n\n+++ b/n\n@@ -0,0 +1,2 @@\n+one\r\n+two\r\n"
    blobs = sweep._parse_diff(patch, sweep.ScanStats())
    assert [b.text for b in blobs] == ["one\ntwo"]


def test_a_root_commit_is_read_when_show_root_is_off(repo):
    base = _git(repo, "rev-parse", "HEAD")
    _git(repo, "config", "log.showRoot", "false")
    _git(repo, "checkout", "-q", "--orphan", "fresh")
    _commit(repo, f"{NAME}.txt", TEXT.encode())
    assert {h[0] for h in _hits(repo, base)} == {"PATH", "DIFF-ADDED"}


@pytest.mark.parametrize("setting", [
    ("color.ui", "always"), ("diff.noprefix", "true"), ("diff.mnemonicPrefix", "true"),
])
def test_a_user_git_setting_does_not_hide_added_lines(repo, setting):
    base = _git(repo, "rev-parse", "HEAD")
    _git(repo, "config", *setting)
    _commit(repo, "n.txt", TEXT.encode())
    assert _hits(repo, base) == [("DIFF-ADDED", "n.txt", 3)]


@pytest.mark.parametrize("lead", ["++ ", "++", "-- "])
def test_an_added_line_that_looks_like_a_header_is_read(repo, lead):
    base = _git(repo, "rev-parse", "HEAD")
    _commit(repo, "n.txt", f"one\n{lead}{NAME}\n".encode())
    assert _hits(repo, base) == [("DIFF-ADDED", "n.txt", 2)]


@pytest.mark.parametrize("sep", ["\f", "\r", "\v", "\x1c", "\x85", "\u2028"])
def test_text_after_an_unusual_line_break_is_read(repo, sep):
    base = _git(repo, "rev-parse", "HEAD")
    _commit(repo, "n.txt", f"one{sep}{NAME}\n".encode())
    assert [h[:2] for h in _hits(repo, base)] == [("DIFF-ADDED", "n.txt")]


def test_a_path_after_an_unusual_line_break_is_read(repo):
    base = _git(repo, "rev-parse", "HEAD")
    _commit(repo, f"x\u2028{NAME}.txt", b"plain\n")
    assert [h[0] for h in _hits(repo, base)] == ["PATH"]


def test_a_file_turned_into_a_symlink_is_read(repo):
    base = _git(repo, "rev-parse", "HEAD")
    blob = _git(repo, "hash-object", "-w", "--stdin", stdin=f"../{NAME}/x".encode())
    _git(repo, "update-index", "--cacheinfo", f"120000,{blob},a.txt")
    _git(repo, "commit", "-q", "-m", "t")
    assert _hits(repo, base) == [("DIFF-ADDED", "a.txt", 1)]


def test_deleting_a_path_that_holds_the_name_is_not_a_finding(repo):
    base = _commit(repo, f"{NAME}.txt", TEXT.encode())
    _git(repo, "rm", "-q", f"{NAME}.txt")
    _git(repo, "commit", "-q", "-m", "d")
    assert _hits(repo, base) == []


def test_a_control_byte_does_not_cut_a_commit_message(repo):
    base = _git(repo, "rev-parse", "HEAD")
    message = f"subject\n\n\x02a\x01b {NAME}\n".encode()
    _git(repo, "commit", "-q", "--allow-empty", "-F", "-", stdin=message)
    assert [h[0] for h in _hits(repo, base)] == ["COMMIT-MSG"]


def test_the_original_of_a_replaced_commit_is_read(repo):
    base = _git(repo, "rev-parse", "HEAD")
    dirty = _commit(repo, "n.txt", TEXT.encode())
    _git(repo, "checkout", "-q", base)
    clean = _commit(repo, "n.txt", b"clean\n")
    _git(repo, "replace", dirty, clean)
    assert _hits(repo, base, "trunk") == [("DIFF-ADDED", "n.txt", 3)]


def test_lines_far_apart_are_not_joined_and_keep_their_numbers(repo):
    body = [f"line {i}" for i in range(1, 21)]
    base = _commit(repo, "n.txt", "\n".join(body).encode("utf-16"))
    body[4], body[9] = "Zephyr", "Quarry"
    _commit(repo, "n.txt", "\n".join(body).encode("utf-16"))
    assert _hits(repo, base) == []
    body[14] = NAME
    _commit(repo, "n.txt", "\n".join(body).encode("utf-16"))
    assert _hits(repo, base) == [("DIFF-ADDED", "n.txt", 15)]


def test_the_tree_arm_reads_utf16_and_still_skips_images(repo):
    (repo / "n.txt").write_bytes(TEXT.encode("utf-16"))
    (repo / "i.png").write_bytes(PNG + NAME.encode())
    stats = sweep.ScanStats()
    findings = sweep._run_scan(CFG, sweep.iter_tree_blobs(repo, stats), stats)
    assert [(f.source, f.path, f.line) for f in findings] == [("TREE", "n.txt", 3)]
    assert stats.binary_blobs == 1


def test_scan_file_reads_utf16(tmp_path, monkeypatch):
    target = tmp_path / "n.txt"
    target.write_bytes(TEXT.encode("utf-16"))
    monkeypatch.setattr(sweep, "load_config", lambda root: CFG)
    assert sweep.main(["--scan-file", str(target)]) == sweep.EXIT_HALT
