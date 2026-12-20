"""tools/credential_history_scan.py: added content the push gate never saw.

Every case here pushed a planted key with exit 0 before the fix (S144-T-3273
and its siblings found in the same pass):

- git prints "Binary files differ" for a UTF-16 file, a file holding a NUL and
  a path marked ``-diff``, so such a file had no added line to scan;
- a ``diff.<driver>.textconv`` replaced the added text with a command's output;
- ``--no-merges`` left content written in a merge commit unread;
- ``log.showRoot=false`` printed no diff for a root commit;
- ``refs/replace`` showed the replacement while the push sends the original.

Every credential-shaped literal is assembled at run time.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from tests._module_view import bind_subprocess
from tools import credential_history_scan as chs

_NW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
FAKE_KEY = "sk-" + "ant-" + "Q7" * 12  # anthropic shape, assembled
KEY_LINE = f'KEY = "{FAKE_KEY}"\r\n'
LAN = ".".join(["10", "20", "30", "40"])  # private LAN, assembled
ENCODED = [
    pytest.param(KEY_LINE.encode("utf-16"), id="utf16-bom"),
    pytest.param(b"\xfe\xff" + KEY_LINE.encode("utf-16-be"), id="utf16be-bom"),
    pytest.param(KEY_LINE.encode("utf-16-le"), id="utf16le-no-bom"),
]
PNG = b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR" + bytes(range(256)) * 4


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=repo, capture_output=True,
                          text=True, check=True, creationflags=_NW).stdout.strip()


def _commit(r: Path, name: str, body: bytes) -> str:
    (r / name).write_bytes(body)
    _git(r, "add", "-A")
    _git(r, "commit", "-q", "-m", "c")
    return _git(r, "rev-parse", "HEAD")


@pytest.fixture
def repo(tmp_path):
    r = tmp_path / "r"
    r.mkdir()
    _git(r, "init", "-q", "-b", "trunk")
    _git(r, "config", "user.email", "t@example.invalid")
    _git(r, "config", "user.name", "t")
    _git(r, "config", "core.autocrlf", "false")
    _commit(r, "a.py", b"x = 1\n")
    return r


def _push_rc(repo: Path, base: str) -> int:
    return chs.run_push([["HEAD", "--not", base]], root=repo,
                        leak_values=(), checkout_paths=())


def _all_rc(repo: Path) -> int:
    return chs.run([["--all"]], root=repo, baseline_path=repo / "no-baseline")


@pytest.mark.parametrize("body", [
    *ENCODED,
    pytest.param(b"\0\n" + KEY_LINE.encode("ascii"), id="one-nul"),
])
def test_added_file_git_calls_binary_halts(repo, body):
    base = _git(repo, "rev-parse", "HEAD")
    _commit(repo, "notes.txt", body)
    assert _push_rc(repo, base) == chs.EXIT_HALT


def test_path_marked_no_diff_halts(repo):
    _commit(repo, ".gitattributes", b"*.cfg -diff\n")
    base = _git(repo, "rev-parse", "HEAD")
    _commit(repo, "x.cfg", KEY_LINE.encode("ascii"))
    assert _push_rc(repo, base) == chs.EXIT_HALT


def test_textconv_does_not_replace_the_added_text(repo):
    _git(repo, "config", "diff.h.textconv", "echo hidden")
    _commit(repo, ".gitattributes", b"*.cfg diff=h\n")
    base = _git(repo, "rev-parse", "HEAD")
    _commit(repo, "x.cfg", KEY_LINE.encode("ascii"))
    assert _push_rc(repo, base) == chs.EXIT_HALT


def test_utf16_leak_class_halts(repo):
    base = _git(repo, "rev-parse", "HEAD")
    _commit(repo, "notes.txt", f"HOST = {LAN}\r\n".encode("utf-16"))
    assert _push_rc(repo, base) == chs.EXIT_HALT


def test_utf16_edit_reports_only_the_added_line(repo):
    old = KEY_LINE + "Y = 1\r\n"
    base = _commit(repo, "notes.txt", old.encode("utf-16"))
    _commit(repo, "notes.txt", (old + "Z = 2\r\n").encode("utf-16"))
    found = chs.added_lines(["HEAD", "--not", base], root=repo)
    assert list(found.values()) == [["Z = 2"]]


def test_image_is_still_not_a_finding(repo):
    base = _git(repo, "rev-parse", "HEAD")
    _commit(repo, "logo.png", PNG)
    _commit(repo, "noext", PNG)
    assert _push_rc(repo, base) == chs.EXIT_CLEAN


def test_skipped_suffixes_yield_no_lines_in_a_commit_or_a_merge(repo):
    base = _git(repo, "rev-parse", "HEAD")
    _commit(repo, "one.png", PNG + KEY_LINE.encode("ascii"))
    _merge(repo, {"two.PNG": PNG + KEY_LINE.encode("ascii")})
    found = chs.added_lines(["HEAD", "--not", base], root=repo)
    assert {path for _commit_id, path in found} == {"side.txt", "main.py"}


def test_path_holding_a_space_keeps_its_exact_name(repo):
    base = _git(repo, "rev-parse", "HEAD")
    commit = _commit(repo, "my notes.txt", b"n = 1\n")
    found = chs.added_lines(["HEAD", "--not", base], root=repo)
    assert found == {(commit, "my notes.txt"): ["n = 1"]}


def test_root_commit_is_scanned_when_show_root_is_off(repo):
    _git(repo, "config", "log.showRoot", "false")
    _git(repo, "checkout", "-q", "--orphan", "fresh")
    _commit(repo, "a.py", KEY_LINE.encode("ascii"))
    rc = chs.run_push([["HEAD"]], root=repo, leak_values=(), checkout_paths=())
    assert rc == chs.EXIT_HALT


def test_replace_ref_does_not_hide_what_is_pushed(repo):
    base = _git(repo, "rev-parse", "HEAD")
    _commit(repo, "k.py", KEY_LINE.encode("ascii"))
    _git(repo, "replace", _git(repo, "rev-parse", "HEAD:k.py"),
         _git(repo, "rev-parse", "HEAD:a.py"))
    assert _push_rc(repo, base) == chs.EXIT_HALT
    assert _all_rc(repo) == chs.EXIT_HALT


def _merge(repo: Path, files: dict[str, bytes], side: bytes = b"s = 1\n") -> str:
    """Merge a side branch, writing ``files`` in the merge commit itself."""
    _git(repo, "checkout", "-q", "-b", "side")
    _commit(repo, "side.txt", side)
    _git(repo, "checkout", "-q", "trunk")
    _commit(repo, "main.py", b"t = 1\n")
    _git(repo, "merge", "-q", "--no-commit", "--no-ff", "side")
    for name, body in files.items():
        (repo / name).write_bytes(body)
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "merge")
    return _git(repo, "rev-parse", "HEAD")


@pytest.mark.parametrize("body", [
    pytest.param(KEY_LINE.encode("ascii"), id="text"), *ENCODED,
])
@pytest.mark.parametrize("name", ["a.py", "new file.txt", "donn\u00e9es.txt"])
def test_key_written_in_a_merge_commit_halts(repo, name, body):
    base = _git(repo, "rev-parse", "HEAD")
    merge = _merge(repo, {name: body})
    found = chs.added_lines(["HEAD", "--not", base], root=repo)
    assert (merge, name) in found
    assert _push_rc(repo, base) == chs.EXIT_HALT


@pytest.mark.parametrize("codec", ["ascii", "utf-16"])
def test_merge_does_not_reflag_what_a_parent_already_had(repo, codec):
    old = KEY_LINE + "Y = 1\r\n"
    base = _commit(repo, "side.txt", old.encode(codec))
    merge = _merge(repo, {"side.txt": (old + "Z = 3\r\n").encode(codec)},
                   side=(old + "S = 2\r\n").encode(codec))
    found = chs.added_lines(["HEAD", "--not", base], root=repo)
    assert found[(merge, "side.txt")] == ["Z = 3"]
    assert _push_rc(repo, base) == chs.EXIT_CLEAN


def test_content_after_a_merge_diff_keeps_its_own_path(repo):
    base = _git(repo, "rev-parse", "HEAD")
    merge = _merge(repo, {"a.py": b"++ b/tests/x.py\n", "z.txt": b"last\n"})
    found = chs.added_lines(["HEAD", "--not", base], root=repo)
    assert found[(merge, "a.py")] == ["++ b/tests/x.py"]
    assert found[(merge, "z.txt")] == ["last"]


@pytest.mark.parametrize("body", ENCODED)
def test_blob_audits_read_utf16(repo, body):
    _commit(repo, "notes.txt", body)
    assert _all_rc(repo) == chs.EXIT_HALT
    _commit(repo, "lan.txt", f"HOST = {LAN}\r\n".encode("utf-16"))
    hits, _exempt, _stats = chs.sweep_leaks(root=repo, leak_values=(),
                                            checkout_paths=())
    assert [path for path, _f in hits] == ["lan.txt"]


def test_blob_audit_still_counts_an_image_as_binary(repo):
    sha = _commit(repo, "noext", PNG)
    blobs = {_git(repo, "rev-parse", f"{sha}:noext"): "noext"}
    _hits, stats = chs.scan_blobs(blobs, set(), root=repo)
    assert stats["skipped_binary"] == 1
    assert stats["scanned"] == 0


def test_blob_reader_closes_its_pipes(repo, monkeypatch):
    started = []
    real = subprocess.Popen

    def spy(*args, **kwargs):
        started.append(real(*args, **kwargs))
        return started[-1]

    bind_subprocess(monkeypatch, chs, Popen=spy)
    sha = _git(repo, "rev-parse", "HEAD:a.py")
    assert list(chs._read_blobs([sha], root=repo)) == [(sha, b"x = 1\n")]
    reader, = [proc for proc in started if "--batch" in proc.args]
    assert reader.stdout.closed
    assert reader.stdin.closed
