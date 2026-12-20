"""True-audit pass on tools/rewrite_sha_citations.py (S144-T-2848..2853).

The tool rewrites the repo's durable citation record in place, once, with no
undo, so every failure below is one that either changes bytes it was not asked
to change or carries on after it should have refused:

- S144-T-2848: a CRLF doc came back LF (read_text translated the newlines and
  the write kept the translation) - every line of the file changed.
- S144-T-2849: an unreadable later file (not UTF-8, a directory) raised AFTER
  the earlier files were already rewritten - a half-applied run.
- S144-T-2850: a missing / empty / non-UTF-8 --map raised a traceback.
- S144-T-2851: --skip-resolvable trusted git's output shape: a short or
  unexpected reply silently treated live commits as dead (they were then
  remapped), and a git failure raised a traceback; no timeout either.
- S144-T-2852: a commit-map row with a non-hex sha was accepted, and two rows
  mapping one old sha to different new shas silently kept the last one.
- S144-T-2853: a negative --max-problems sliced the problem list from the end.

Every test builds its own map and docs under tmp_path; no tracked doc is read
or written, and git runs are stubbed.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from tests._module_view import bind_subprocess
from tools import rewrite_sha_citations as tool

OLD_A = "aaaaaaaa" + "1" * 32
NEW_A = "bbbbbbbb" + "2" * 32
OLD_B = "cccccccc" + "3" * 32
NEW_B = "dddddddd" + "4" * 32


@pytest.fixture
def cmap_file(tmp_path) -> Path:
    p = tmp_path / "commit-map"
    p.write_bytes(f"old new\n{OLD_A} {NEW_A}\n{OLD_B} {NEW_B}\n".encode("ascii"))
    return p


# S144-T-2848 ---------------------------------------------------------------

def test_crlf_doc_keeps_its_line_endings_on_apply(tmp_path, cmap_file):
    doc = tmp_path / "doc.md"
    doc.write_bytes(f"# h\r\n\r\nsee `{OLD_A[:8]}`\r\nend\r\n".encode("ascii"))
    assert tool.main(["--map", str(cmap_file), "--apply", str(doc)]) == 0
    assert doc.read_bytes() == f"# h\r\n\r\nsee `{NEW_A[:8]}`\r\nend\r\n".encode("ascii")


def test_lone_cr_is_kept_and_line_numbers_still_count_lf(tmp_path, cmap_file, capsys):
    doc = tmp_path / "doc.md"
    body = "a\rb\r\nc\nbad `deadbeef9`\n"
    doc.write_bytes(body.encode("ascii"))
    tool.main(["--map", str(cmap_file), "--apply", str(doc)])
    assert doc.read_bytes() == body.encode("ascii")
    assert f"{doc}:3: deadbeef9 -> UNKNOWN" in capsys.readouterr().out


# S144-T-2849 ---------------------------------------------------------------

@pytest.mark.parametrize("bad", ["not_utf8", "directory"])
def test_an_unreadable_file_refuses_before_any_write(tmp_path, cmap_file, bad, capsys):
    good = tmp_path / "a_good.md"
    good.write_bytes(f"`{OLD_A[:8]}`\n".encode("ascii"))
    other = tmp_path / "z_bad.md"
    if bad == "not_utf8":
        other.write_bytes(b"`" + OLD_B[:8].encode("ascii") + b"` \xff\xfe\n")
    else:
        other.mkdir()
    rc = tool.main(["--map", str(cmap_file), "--apply", str(good), str(other)])
    assert rc == 2
    assert good.read_bytes() == f"`{OLD_A[:8]}`\n".encode("ascii"), "nothing may be written"
    err = capsys.readouterr().err
    assert "z_bad.md" in err
    assert "Traceback" not in err


def test_a_file_named_twice_is_counted_once(tmp_path, cmap_file, capsys):
    doc = tmp_path / "doc.md"
    doc.write_bytes(f"`{OLD_A[:8]}`\n".encode("ascii"))
    assert tool.main(["--map", str(cmap_file), str(doc), str(doc)]) == 0
    assert "TOTAL: remapped 1," in capsys.readouterr().out


# S144-T-2850 ---------------------------------------------------------------

@pytest.mark.parametrize("shape", ["missing", "empty", "not_utf8", "directory"])
def test_a_bad_map_is_a_clean_refusal(tmp_path, shape, capsys):
    m = tmp_path / "commit-map"
    if shape == "empty":
        m.write_bytes(b"old new\n")
    elif shape == "not_utf8":
        m.write_bytes(b"\xff\xfe" + f"{OLD_A} {NEW_A}\n".encode("ascii"))
    elif shape == "directory":
        m.mkdir()
    doc = tmp_path / "doc.md"
    doc.write_bytes(f"`{OLD_A[:8]}`\n".encode("ascii"))
    assert tool.main(["--map", str(m), "--apply", str(doc)]) == 2
    err = capsys.readouterr().err
    assert err.startswith("error: ")
    assert doc.read_bytes() == f"`{OLD_A[:8]}`\n".encode("ascii")


# S144-T-2851 ---------------------------------------------------------------

def _fake_git(stdout: bytes, returncode: int = 0, exc: BaseException | None = None):
    calls = []

    def run(cmd, **kw):
        calls.append(kw)
        if exc is not None:
            raise exc
        if returncode:
            raise subprocess.CalledProcessError(returncode, cmd, b"", b"fatal: not a git repository")
        return subprocess.CompletedProcess(cmd, 0, stdout, b"")

    return run, calls


def test_resolvable_parses_each_reply_shape(monkeypatch, tmp_path):
    live = "1234567"
    dead = "abcdef0"
    amb = "fedcba9"
    reply = (f"{'1' * 40} commit 240\n{dead}^{{commit}} missing\n"
             f"{amb}^{{commit}} ambiguous\n").encode("ascii")
    run, calls = _fake_git(reply)
    bind_subprocess(monkeypatch, tool, run=run)
    # sorted order: 1234567, abcdef0, fedcba9
    assert tool.resolvable_in_repo({live, dead, amb}, tmp_path) == {live}
    assert calls[0]["timeout"] > 0
    assert calls[0]["creationflags"] == getattr(subprocess, "CREATE_NO_WINDOW", 0)


def test_short_git_reply_refuses_instead_of_treating_live_as_dead(monkeypatch, tmp_path):
    run, _ = _fake_git(f"{'1' * 40} commit 240\n".encode("ascii"))
    bind_subprocess(monkeypatch, tool, run=run)
    with pytest.raises(tool.SkipCheckError):
        tool.resolvable_in_repo({"1234567", "abcdef0"}, tmp_path)


def test_unexpected_git_reply_line_refuses(monkeypatch, tmp_path):
    run, _ = _fake_git(b"warning: something odd\n")
    bind_subprocess(monkeypatch, tool, run=run)
    with pytest.raises(tool.SkipCheckError):
        tool.resolvable_in_repo({"1234567"}, tmp_path)


def test_a_non_commit_object_is_not_live(monkeypatch, tmp_path):
    # ^{commit} on a blob prints an error-shaped line; never "live".
    run, _ = _fake_git(b"1234567^{commit} missing\n")
    bind_subprocess(monkeypatch, tool, run=run)
    assert tool.resolvable_in_repo({"1234567"}, tmp_path) == set()


@pytest.mark.parametrize("failure", ["rc", "timeout", "nogit"])
def test_git_failure_refuses_cleanly_before_any_write(monkeypatch, tmp_path, cmap_file,
                                                      failure, capsys):
    if failure == "rc":
        run, _ = _fake_git(b"", returncode=128)
    elif failure == "timeout":
        run, _ = _fake_git(b"", exc=subprocess.TimeoutExpired(["git"], 1))
    else:
        run, _ = _fake_git(b"", exc=FileNotFoundError(2, "git"))
    bind_subprocess(monkeypatch, tool, run=run)
    doc = tmp_path / "doc.md"
    doc.write_bytes(f"`{OLD_A[:8]}`\n".encode("ascii"))
    rc = tool.main(["--map", str(cmap_file), "--apply", "--skip-resolvable", str(tmp_path), str(doc)])
    assert rc == 2
    assert doc.read_bytes() == f"`{OLD_A[:8]}`\n".encode("ascii")
    assert capsys.readouterr().err.startswith("error: ")


# S144-T-2852 ---------------------------------------------------------------

def test_non_hex_rows_are_not_loaded(tmp_path):
    p = tmp_path / "commit-map"
    junk_old = "g" * 40
    p.write_bytes(f"{junk_old} {NEW_A}\n{OLD_A} {'z' * 40}\n{OLD_B} {NEW_B}\n".encode("ascii"))
    cm = tool.CommitMap.from_file(p)
    assert cm.resolve(junk_old)[0] == "unknown"
    assert cm.resolve(OLD_A[:8])[0] == "unknown"
    assert cm.resolve(OLD_B[:8]) == ("ok", NEW_B)


def test_conflicting_duplicate_old_rows_are_ambiguous_not_last_wins(tmp_path):
    p = tmp_path / "commit-map"
    p.write_bytes(f"{OLD_A} {NEW_A}\n{OLD_A} {NEW_B}\n".encode("ascii"))
    cm = tool.CommitMap.from_file(p)
    assert cm.resolve(OLD_A) == ("ambiguous", "")
    assert cm.resolve(OLD_A[:8]) == ("ambiguous", "")


def test_an_identical_duplicate_row_is_harmless(tmp_path):
    p = tmp_path / "commit-map"
    p.write_bytes(f"{OLD_A} {NEW_A}\n{OLD_A.upper()} {NEW_A}\n".encode("ascii"))
    assert tool.CommitMap.from_file(p).resolve(OLD_A[:8]) == ("ok", NEW_A)


# S144-T-2853 ---------------------------------------------------------------

def test_negative_max_problems_is_refused(tmp_path, cmap_file):
    doc = tmp_path / "doc.md"
    doc.write_bytes(b"x\n")
    with pytest.raises(SystemExit) as exc:
        tool.main(["--map", str(cmap_file), "--max-problems", "-1", str(doc)])
    assert exc.value.code == 2


def test_zero_max_problems_prints_only_the_overflow_line(tmp_path, cmap_file, capsys):
    doc = tmp_path / "doc.md"
    doc.write_bytes(b"`deadbeef1` `deadbeef2`\n")
    tool.main(["--map", str(cmap_file), "--max-problems", "0", str(doc)])
    out = capsys.readouterr().out
    assert "-> UNKNOWN" not in out
    assert "... and 2 more" in out
