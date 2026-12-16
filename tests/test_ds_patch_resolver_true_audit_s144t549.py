r"""True-audit s144t549: core/ds_patch_resolver.py, the shared DS patch fallback.

Every DS reader that finds ``data/daemon_slayer/current.txt`` missing or empty
asks this module which patch directory to read. Measured defects at HEAD:

* S144-T-2166 - ``is_patch_name`` used ``\d``, which matches every Unicode
  decimal digit, so an Arabic-Indic or fullwidth directory name was a patch
  name here while ``core/ops_panels`` and ``core/patch_impact`` (``[0-9]``)
  call it invalid.
* S144-T-2167 - a leading-zero alias (``16.022.1``) shared the numeric key of
  ``16.22.1``, so the winner of the tie was whichever ``iterdir`` listed first.
* S144-T-2168 - ``require=`` was joined to the patch directory unchecked: an
  absolute path or ``../current.txt`` named one file OUTSIDE the patch
  directory, so every patch directory "held" it.
* S144-T-2169 - ``fallback_patch(require=...)`` went straight to
  ``LAST_RESORT_PATCH`` when patch directories existed but none held the
  file, contradicting the module docstring ("Only a checkout with NO numeric
  patch directory reaches LAST_RESORT_PATCH").
* S144-T-2170 - ``patch_key`` keyed any dotted text (``"16. 22"`` -> (16, 22))
  instead of refusing a non-patch name.
* S144-T-2171 - ``newest_patch`` raised ``ValueError`` for a root holding a
  NUL byte instead of answering None like any other unreadable root.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from core import ds_patch_resolver as r


def _dirs(root: Path, *names: str) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    for name in names:
        (root / name).mkdir()
    return root


# --------------------------------------------------------------------------- #
# Characterization (behaviour kept)
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("name", ["16.22.1", "16.9", "0.1.0", "16.10.1", "999.999.999"])
def test_canonical_ascii_patch_names_are_patch_names(name):
    assert r.is_patch_name(name)


@pytest.mark.parametrize("name", [None, 16.22, b"16.22.1", "", "16", "16.22.1.0",
                                  "16.22.1\n", " 16.22.1", "v16.22.1", "1000.1.1"])
def test_non_patch_names_stay_refused(name):
    assert not r.is_patch_name(name)


def test_numeric_order_and_files_skipped(tmp_path):
    root = _dirs(tmp_path / "ds", "16.9.1", "16.10.1", "build_orders")
    (root / "16.99.1").write_text("a file, not a dir", encoding="utf-8")
    assert r.newest_patch(root) == "16.10.1"
    assert r.fallback_patch(root) == "16.10.1"


def test_require_plain_file_name_still_filters(tmp_path):
    root = _dirs(tmp_path / "ds", "16.9.1", "16.10.1")
    (root / "16.9.1" / "t.db").write_bytes(b"x")
    assert r.newest_patch(root, require="t.db") == "16.9.1"
    assert r.fallback_patch(root, require="t.db") == "16.9.1"


def test_missing_or_file_root_answers_none(tmp_path):
    assert r.newest_patch(tmp_path / "absent") is None
    f = tmp_path / "file"
    f.write_text("x", encoding="utf-8")
    assert r.newest_patch(f) is None
    assert r.fallback_patch(tmp_path / "absent") == r.LAST_RESORT_PATCH


# --------------------------------------------------------------------------- #
# S144-T-2166: ASCII digits only
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("name", [
    "\u0661\u0666.\u0662\u0662.\u0661",   # Arabic-Indic 16.22.1
    "\uff11\uff16.\uff12\uff12.\uff11",   # fullwidth 16.22.1
    "16.\u0662\u0662.1",                  # one non-ASCII component
    "16.22.\u00b9",                       # superscript one (not even \d)
    "1\u0666.22.1",                       # ASCII lead digit, Arabic-Indic tail
    "16.2\uff12.1",                       # ASCII lead digit, fullwidth tail
])
def test_unicode_digit_names_are_not_patch_names(name):
    assert not r.is_patch_name(name)


def test_unicode_digit_dir_never_wins(tmp_path):
    root = _dirs(tmp_path / "ds", "16.20.1", "\u0669\u0669.\u0661.\u0661", "1\u0669.99.1")
    assert r.newest_patch(root) == "16.20.1"


# --------------------------------------------------------------------------- #
# S144-T-2167: one spelling per patch, so no iteration-order tie
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("name", ["016.22.1", "16.022.1", "16.22.01", "00.1.1", "16.00.1"])
def test_leading_zero_aliases_are_not_patch_names(name):
    assert not r.is_patch_name(name)


def test_leading_zero_alias_dir_is_ignored(tmp_path):
    root = _dirs(tmp_path / "ds", "16.21.1", "16.022.1")
    assert r.newest_patch(root) == "16.21.1"


# --------------------------------------------------------------------------- #
# S144-T-2168: require names one file INSIDE the patch dir
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("bad", ["../current.txt", "..", ".", "sub/t.db", "sub\\t.db",
                                 "C:t.db", "t.db:ads", "t\x00.db", ""])
def test_require_that_is_not_one_plain_file_name_is_refused(tmp_path, bad):
    root = _dirs(tmp_path / "ds", "16.20.1")
    with pytest.raises(ValueError, match="require must be"):
        r.newest_patch(root, require=bad)
    with pytest.raises(ValueError, match="require must be"):
        r.fallback_patch(root, require=bad)


def test_absolute_require_is_refused(tmp_path):
    root = _dirs(tmp_path / "ds", "16.20.1")
    outside = tmp_path / "outside.db"
    outside.write_bytes(b"x")
    with pytest.raises(ValueError, match="require must be"):
        r.newest_patch(root, require=str(outside))


@pytest.mark.parametrize("bad", [b"t.db", 3, Path("t.db")])
def test_non_str_require_is_refused(tmp_path, bad):
    root = _dirs(tmp_path / "ds", "16.20.1")
    with pytest.raises(TypeError, match="require must be a file name"):
        r.newest_patch(root, require=bad)


def test_parent_relative_require_no_longer_matches_every_dir(tmp_path):
    """The measured escape: ../current.txt exists beside every patch dir."""
    root = _dirs(tmp_path / "ds", "16.20.1", "16.21.1")
    (root / "current.txt").write_text("16.21.1", encoding="utf-8")
    with pytest.raises(ValueError, match="require must be"):
        r.newest_patch(root, require="../current.txt")


# --------------------------------------------------------------------------- #
# S144-T-2169: the last resort only when NO patch dir exists at all
# --------------------------------------------------------------------------- #
def test_fallback_with_require_falls_back_to_newest_dir_before_last_resort(tmp_path):
    root = _dirs(tmp_path / "ds", "16.20.1", "16.23.1")
    assert r.newest_patch(root, require="t.db") is None
    assert r.fallback_patch(root, require="t.db") == "16.23.1"


def test_fallback_with_require_on_patchless_root_is_last_resort(tmp_path):
    root = _dirs(tmp_path / "ds", "build_orders")
    assert r.fallback_patch(root, require="t.db") == r.LAST_RESORT_PATCH


# --------------------------------------------------------------------------- #
# S144-T-2170: patch_key refuses a non-patch name
# --------------------------------------------------------------------------- #
def test_patch_key_orders_numerically():
    assert r.patch_key("16.10.1") > r.patch_key("16.9.1")
    assert r.patch_key("16.22") == (16, 22)


@pytest.mark.parametrize("bad", ["16. 22", " 16.22.1", "16.22.1 ", "16_22", "16.022.1",
                                 "\u0661\u0666.\u0662", "", "16"])
def test_patch_key_refuses_a_non_patch_name(bad):
    with pytest.raises(ValueError, match="not a patch name"):
        r.patch_key(bad)


def test_patch_key_refuses_a_non_str():
    with pytest.raises(ValueError, match="not a patch name"):
        r.patch_key(16.22)  # type: ignore[arg-type]


# --------------------------------------------------------------------------- #
# S144-T-2171: an unopenable root answers None, never raises
# --------------------------------------------------------------------------- #
def test_nul_root_answers_none():
    assert r.newest_patch("bad\x00root") is None
    assert r.fallback_patch("bad\x00root") == r.LAST_RESORT_PATCH
