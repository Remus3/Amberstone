"""tools/bytecode_hygiene.py first true-audit pass (S144-T-2906..2908).

- S144-T-2906: a ``__pycache__`` .pyc whose source name holds a dot
  (``foo.bar.py`` compiles to ``foo.bar.cpython-314.pyc``) was called an
  orphan because the stem was cut at the FIRST dot, so ``--apply`` deleted
  live bytecode - the direction the module itself calls costly.
- S144-T-2907: ``--apply`` exited 0 when a removal failed, so a caller could
  not tell "removed" from "some left behind"; it is now exit 1.
- S144-T-2908: a path the stdout encoding cannot carry (a non-ASCII module
  name on a cp1252 pipe) raised UnicodeEncodeError mid-listing, a traceback
  before anything was removed; listed paths are now printed ASCII-escaped.

Every test builds its own tree under tmp_path; nothing reads the live checkout.
"""

from __future__ import annotations

import io
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))

import bytecode_hygiene as bh


def _touch(root: Path, rel: str, data: bytes = b"x") -> Path:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    return p


def _rels(root: Path) -> list[str]:
    return [c.rel for c in bh.find_candidates(root, tracked=set())]


# S144-T-2906 ---------------------------------------------------------------

def test_a_dotted_source_keeps_its_bytecode(tmp_path: Path) -> None:
    _touch(tmp_path, "pkg/foo.bar.py")
    _touch(tmp_path, "pkg/__pycache__/foo.bar.cpython-314.pyc")
    assert _rels(tmp_path) == []


def test_a_dotted_source_keeps_its_optimized_bytecode(tmp_path: Path) -> None:
    _touch(tmp_path, "pkg/foo.bar.pyw")
    _touch(tmp_path, "pkg/__pycache__/foo.bar.cpython-314.opt-2.pyc")
    assert _rels(tmp_path) == []


def test_a_dotted_source_keeps_its_pytest_rewrite_bytecode(tmp_path: Path) -> None:
    _touch(tmp_path, "tests/test_a.b.py")
    _touch(tmp_path, "tests/__pycache__/test_a.b.cpython-314-pytest-9.0.1.pyc")
    assert _rels(tmp_path) == []


def test_a_dotted_orphan_is_still_an_orphan(tmp_path: Path) -> None:
    # Only the undotted prefix exists: foo.py is not foo.bar.py's source.
    _touch(tmp_path, "pkg/foo.py")
    _touch(tmp_path, "pkg/__pycache__/foo.bar.cpython-314.pyc")
    got = bh.find_candidates(tmp_path, tracked=set())
    assert [(c.rel, c.cls) for c in got] == [
        ("pkg/__pycache__/foo.bar.cpython-314.pyc", "orphan_pyc")]


def test_an_untagged_name_is_kept_when_any_dot_prefix_names_a_source(tmp_path: Path) -> None:
    # Outside the cache-tag grammar the stem is unknown, so keeping wins.
    _touch(tmp_path, "pkg/weird.py")
    _touch(tmp_path, "pkg/__pycache__/weird.name.pyc")
    _touch(tmp_path, "pkg/__pycache__/lost.name.pyc")
    assert _rels(tmp_path) == ["pkg/__pycache__/lost.name.pyc"]


def test_apply_never_deletes_a_dotted_sources_bytecode(tmp_path: Path, capsys) -> None:
    _touch(tmp_path, "pkg/foo.bar.py")
    live = _touch(tmp_path, "pkg/__pycache__/foo.bar.cpython-314.pyc")
    assert bh.main(["--root", str(tmp_path), "--apply"]) == 0
    assert live.exists()


# S144-T-2907 ---------------------------------------------------------------

def test_a_failed_removal_is_exit_1_and_names_the_path(tmp_path: Path, monkeypatch,
                                                      capsys) -> None:
    stuck = _touch(tmp_path, "pkg/__pycache__/stuck.cpython-314.pyc")
    gone = _touch(tmp_path, "pkg/__pycache__/gone.cpython-314.pyc")
    real_unlink = Path.unlink

    def unlink(self: Path, missing_ok: bool = False) -> None:
        if self.name == stuck.name:
            raise PermissionError(13, "in use")
        real_unlink(self, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", unlink)
    rc = bh.main(["--root", str(tmp_path), "--apply"])
    out, err = capsys.readouterr()
    assert rc == 1
    assert stuck.exists() and not gone.exists()
    assert "# removed 1 of 2" in out
    assert "pkg/__pycache__/stuck.cpython-314.pyc" in err


def test_a_clean_apply_is_still_exit_0(tmp_path: Path, capsys) -> None:
    _touch(tmp_path, "pkg/__pycache__/gone.cpython-314.pyc")
    assert bh.main(["--root", str(tmp_path), "--apply"]) == 0
    assert "# removed 1 of 1" in capsys.readouterr().out


def test_a_candidate_already_gone_is_not_a_failure(tmp_path: Path, monkeypatch,
                                                  capsys) -> None:
    _touch(tmp_path, "pkg/__pycache__/gone.cpython-314.pyc")

    def unlink(self: Path, missing_ok: bool = False) -> None:
        raise FileNotFoundError(2, "gone")

    monkeypatch.setattr(Path, "unlink", unlink)
    assert bh.main(["--root", str(tmp_path), "--apply"]) == 0


# S144-T-2908 ---------------------------------------------------------------

def _cp1252_streams(monkeypatch) -> tuple[io.BytesIO, io.BytesIO]:
    out, err = io.BytesIO(), io.BytesIO()
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(out, encoding="cp1252",
                                                        errors="strict", newline="\n"))
    monkeypatch.setattr(sys, "stderr", io.TextIOWrapper(err, encoding="cp1252",
                                                        errors="strict", newline="\n"))
    return out, err


@pytest.mark.parametrize("apply", [False, True])
def test_an_unencodable_path_is_listed_escaped_not_a_traceback(tmp_path: Path, monkeypatch,
                                                               apply: bool) -> None:
    orphan = _touch(tmp_path, "pkg/__pycache__/\u6a21\u5757.cpython-314.pyc")
    out, _err = _cp1252_streams(monkeypatch)
    argv = ["--root", str(tmp_path)] + (["--apply"] if apply else [])
    rc = bh.main(argv)
    sys.stdout.flush()
    text = out.getvalue().decode("ascii")
    assert rc == 0
    assert "pkg/__pycache__/\\u6a21\\u5757.cpython-314.pyc" in text
    assert orphan.exists() is (not apply)


def test_an_unencodable_failed_path_reaches_stderr_escaped(tmp_path: Path,
                                                          monkeypatch) -> None:
    _touch(tmp_path, "pkg/__pycache__/\u6a21.cpython-314.pyc")

    def unlink(self: Path, missing_ok: bool = False) -> None:
        raise PermissionError(13, "in use")

    monkeypatch.setattr(Path, "unlink", unlink)
    _out, err = _cp1252_streams(monkeypatch)
    rc = bh.main(["--root", str(tmp_path), "--apply"])
    sys.stderr.flush()
    assert rc == 1
    assert "\\u6a21.cpython-314.pyc" in err.getvalue().decode("ascii")
