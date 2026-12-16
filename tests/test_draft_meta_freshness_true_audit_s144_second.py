r"""S144-T-2674..2675: second true-audit pass of core/draft_meta_freshness.py.

First pass: tests/test_draft_meta_freshness_hardening_s144.py (S144-T-740).
Each test below marked RED was red against the module at the start of this
pass:

- S144-T-2674: a padded ``updated`` stamp (" 2026-05-15 ", "2026-05-15\n",
  what a hand edit or a PowerShell write leaves) read as an unknown date, so
  ``age_days`` and ``source_updated`` went None, while the SAME padding on
  ``patch`` is accepted and stripped (the module's own canonicalisation rule).
  A date in non-ASCII digits, or with anything but whitespace around it, still
  reads unknown, and the returned date is always canonical ASCII.
- S144-T-2675: ``current_ddragon_patch`` raised AttributeError when given a
  ``str`` path (only a ``Path`` has ``read_text``), against its own "or None
  when it cannot be read" contract; a str / PathLike path is now read like a
  Path and a non-path argument reads None.
"""
from __future__ import annotations

import datetime as dt
import os

import pytest

from core import draft_meta_freshness as f

_TODAY = dt.date(2026, 11, 8)


def _fresh(doc, cur="16.22.1", today=_TODAY):
    return f.meta_freshness(doc, current_patch=cur, today=today)


# --- S144-T-2674: padded ``updated`` ---------------------------------------

@pytest.mark.parametrize("raw", [
    " 2026-05-15 ", "2026-05-15\n", "\t2026-05-15\r\n", "2026-05-15 ",
])
def test_padded_updated_is_read_and_returned_canonical(raw):  # RED
    out = _fresh({"patch": "16.10.1", "updated": raw})
    assert out["source_updated"] == "2026-05-15"
    assert out["age_days"] == (_TODAY - dt.date(2026, 5, 15)).days


@pytest.mark.parametrize("raw", [
    "\uff12\uff10\uff12\uff16-05-15",          # fullwidth digits
    "\u0662\u0660\u0662\u0666-05-15",          # Arabic-Indic digits
    "2026-05-15x", "x2026-05-15", "2026-5-15", "20260515", "2026-05-15T00:00",
    "2026-02-30", "", "   ",
])
def test_bad_updated_still_reads_unknown(raw):
    out = _fresh({"updated": raw})
    assert out["source_updated"] is None
    assert out["age_days"] is None


def test_unpadded_updated_unchanged():
    out = _fresh({"updated": "2026-05-15"})
    assert out["source_updated"] == "2026-05-15"
    assert out["age_days"] == 177


# --- S144-T-2675: current_ddragon_patch path argument ------------------------

def _version_file(tmp_path):
    p = tmp_path / "ddragon_version.json"
    p.write_bytes(b'{"version": "16.22.1"}')
    return p


def test_str_path_is_read(tmp_path):  # RED
    assert f.current_ddragon_patch(str(_version_file(tmp_path))) == "16.22.1"


def test_pathlike_path_is_read(tmp_path):  # RED
    class _PL:
        def __init__(self, p):
            self._p = p

        def __fspath__(self):
            return os.fspath(self._p)

    assert f.current_ddragon_patch(_PL(_version_file(tmp_path))) == "16.22.1"


def test_path_object_unchanged(tmp_path):
    assert f.current_ddragon_patch(_version_file(tmp_path)) == "16.22.1"


@pytest.mark.parametrize("junk", [12, 1.5, ["a"], {"p": 1}, object(), b"\x00"])
def test_non_path_argument_reads_none(junk):
    assert f.current_ddragon_patch(junk) is None


def test_missing_str_path_reads_none(tmp_path):
    assert f.current_ddragon_patch(str(tmp_path / "absent.json")) is None
