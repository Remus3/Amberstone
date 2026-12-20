r"""core/version.py first true-audit pass (S144-T-2774..2776).

- S144-T-2774: SEMVER_RE used `$`, which also matches before a trailing
  newline, so "1.0.0\n" passed tools/stamp_version.py's gate and could be
  stamped into a package.json.
- S144-T-2775: read_rc_version parsed decoded TEXT, so a version.py saved
  with a UTF-8 BOM (which Python imports fine) read as None, and so did a
  file whose source ast.parse refuses by recursion depth (an uncaught raise).
- S144-T-2776: read_rc_version returned the FIRST top-level RC_VERSION
  literal while an import binds the LAST one, and it ignored an annotated
  `RC_VERSION: str = "..."`; it now follows the last top-level binding and
  reads None when that binding is not a string literal.
"""
from __future__ import annotations

import pytest

from core import version as version_mod


def _tree(tmp_path, body: bytes):
    (tmp_path / "core").mkdir()
    (tmp_path / "core" / "version.py").write_bytes(body)
    return tmp_path


@pytest.mark.parametrize("bad", ["1.0.0\n", "1.0.0-beta.1\n", "1.0.0\r\n"])
def test_semver_re_refuses_a_trailing_newline(bad):
    assert version_mod.SEMVER_RE.match(bad) is None
    assert version_mod.SEMVER_RE.fullmatch(bad) is None


@pytest.mark.parametrize("good", ["1.0.0", "1.0.0-beta.1", "10.20.30-rc.1.2"])
def test_semver_re_still_accepts(good):
    assert version_mod.SEMVER_RE.match(good)


def test_the_live_version_is_still_semver():
    assert version_mod.SEMVER_RE.match(version_mod.RC_VERSION)


def test_a_bom_saved_version_file_is_read(tmp_path):
    root = _tree(tmp_path, b'\xef\xbb\xbfRC_VERSION = "2.0.0"\n')
    assert version_mod.read_rc_version(root) == "2.0.0"


def test_a_coding_cookie_is_honoured(tmp_path):
    root = _tree(tmp_path, b'# -*- coding: latin-1 -*-\nX = "\xe9"\nRC_VERSION = "2.0.1"\n')
    assert version_mod.read_rc_version(root) == "2.0.1"


def test_undecodable_bytes_read_as_none(tmp_path):
    root = _tree(tmp_path, b'RC_VERSION = "2.0.0"\nX = "\xff\xfe"\n')
    assert version_mod.read_rc_version(root) is None


def test_a_pathologically_nested_file_reads_as_none_not_a_raise(tmp_path):
    root = _tree(tmp_path, b'RC_VERSION = "2.0.0"\nX = ' + b"(" * 200000 + b")" * 200000 + b"\n")
    assert version_mod.read_rc_version(root) is None


def test_the_last_binding_wins_like_an_import(tmp_path):
    root = _tree(tmp_path, b'RC_VERSION = "1.0.0"\nRC_VERSION = "1.0.1"\n')
    assert version_mod.read_rc_version(root) == "1.0.1"


def test_an_annotated_assignment_is_read(tmp_path):
    root = _tree(tmp_path, b'RC_VERSION: str = "3.1.4"\n')
    assert version_mod.read_rc_version(root) == "3.1.4"


def test_a_bare_annotation_does_not_rebind(tmp_path):
    root = _tree(tmp_path, b'RC_VERSION = "3.1.4"\nRC_VERSION: str\n')
    assert version_mod.read_rc_version(root) == "3.1.4"


@pytest.mark.parametrize("tail", [
    b'RC_VERSION = compute()\n',
    b'RC_VERSION += "-x"\n',
    b'RC_VERSION = 5\n',
    b'RC_VERSION, OTHER = "a", "b"\n',
    b'RC_VERSION, OTHER = "ab"\n',
])
def test_a_later_non_literal_binding_reads_as_none(tmp_path, tail):
    root = _tree(tmp_path, b'RC_VERSION = "1.0.0"\n' + tail)
    assert version_mod.read_rc_version(root) is None


def test_chained_assignment_still_reads(tmp_path):
    root = _tree(tmp_path, b'RC_VERSION = OTHER = "4.0.0"\n')
    assert version_mod.read_rc_version(root) == "4.0.0"


def test_a_nested_binding_is_not_a_top_level_one(tmp_path):
    root = _tree(tmp_path, b'RC_VERSION = "1.0.0"\ndef f():\n    RC_VERSION = "9.9.9"\n')
    assert version_mod.read_rc_version(root) == "1.0.0"


def test_no_binding_and_missing_file_read_as_none(tmp_path):
    assert version_mod.read_rc_version(tmp_path / "missing") is None
    root = _tree(tmp_path, b'OTHER = "1.0.0"\n')
    assert version_mod.read_rc_version(root) is None


def test_the_repo_file_reads_the_imported_value():
    from pathlib import Path
    root = Path(version_mod.__file__).resolve().parent.parent
    assert version_mod.read_rc_version(root) == version_mod.RC_VERSION
