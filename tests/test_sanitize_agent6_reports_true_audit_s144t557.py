"""S144-T-2198 - true-audit of tools/sanitize_agent6_reports.py (s144 cycle 557).

Each test pins one finding of the audit. All of them were red before the fix:

- Tier 2 (NFKD) glued a number to its neighbour: "1" + VULGAR FRACTION ONE
  HALF read "112", "10" + SUPERSCRIPT THREE read "103", and a bare FRACTION
  SLASH was dropped so "1/2" spelled with it read "12". Each counted as a
  faithful MAPPING, so the run said nothing.
- MICRO SIGN and GREEK SMALL LETTER MU were dropped: "5 us" read "5 s", a
  latency a million times too large.
- --apply decoded with errors="replace", so a report that is not UTF-8 (a
  cp1252 save, a binary attachment) was rewritten with every undecodable byte
  dropped: irreversible data loss reported as success.
- A link inside the reports dir, or a junction out of it, was read and its
  target's sanitised text written INTO the reports dir.
- One refused write raised out of main, so every later report stayed dirty.
- A non-ASCII report name raised UnicodeEncodeError on a cp1252 stdout.
- argparse read __doc__, which is None under python -OO.

Everything runs against tmp_path; the tracked reports dir is never touched.
"""
from __future__ import annotations

import io
import os
import sys
from pathlib import Path

import pytest

from core import polled_json
from tools import sanitize_agent6_reports as tool
from tools.sanitize_agent6_reports import sanitize_text

_HALF = chr(0x00BD)
_THIRD = chr(0x2153)
_SUP1 = chr(0x00B9)
_SUP2 = chr(0x00B2)
_SUP3 = chr(0x00B3)
_MICRO = chr(0x00B5)
_MU = chr(0x03BC)
_FRAC_SLASH = chr(0x2044)
_CHECK = chr(0x2713)


@pytest.fixture
def reports(tmp_path, monkeypatch) -> Path:
    d = tmp_path / "reports"
    d.mkdir()
    monkeypatch.setattr(tool, "REPORTS_DIR", d)
    return d


# --- Tier 2 keeps a number's meaning ---------------------------------------

def test_vulgar_fraction_after_a_digit_is_separated():
    out, mapped, dropped = sanitize_text("1" + _HALF + " cups")
    assert out == "1 1/2 cups"
    assert mapped == {"U+00BD": 1}
    assert dropped == {}


def test_vulgar_fraction_alone_keeps_its_slash():
    assert sanitize_text(_HALF + " cup")[0] == "1/2 cup"
    assert sanitize_text("a " + _THIRD)[0] == "a 1/3"


@pytest.mark.parametrize("slash", [_FRAC_SLASH, chr(0x2215)])
def test_bare_fraction_or_division_slash_becomes_a_slash(slash):
    out, mapped, dropped = sanitize_text("1" + slash + "2")
    assert out == "1/2"
    assert mapped == {f"U+{ord(slash):04X}": 1}
    assert dropped == {}


def test_superscript_digit_reads_as_an_exponent():
    assert sanitize_text("10" + _SUP3 + " B")[0] == "10^3 B"
    assert sanitize_text("m" + _SUP2)[0] == "m^2"


def test_a_run_of_superscript_digits_is_one_exponent():
    out, mapped, _ = sanitize_text("10" + _SUP1 + _SUP2 + " ops")
    assert out == "10^12 ops"
    assert mapped == {"U+00B9": 1, "U+00B2": 1}


def test_subscript_and_circled_digits_still_fold_plainly():
    # Tier 2 is unchanged outside the two number-gluing shapes.
    assert sanitize_text("CO" + chr(0x2082))[0] == "CO2"
    assert sanitize_text(chr(0x2460) + " step")[0] == "1 step"


@pytest.mark.parametrize("mu", [_MICRO, _MU])
def test_micro_prefix_is_kept(mu):
    out, mapped, dropped = sanitize_text("5 " + mu + "s")
    assert out == "5 us"
    assert dropped == {}
    assert mapped == {f"U+{ord(mu):04X}": 1}


# --- --apply never destroys bytes it cannot decode -------------------------

def test_apply_leaves_a_non_utf8_report_untouched(reports, capsys):
    cp1252 = b"caf\xe9 \x97 ok\r\n"
    (reports / "cp1252.md").write_bytes(cp1252)
    assert tool.main(["--apply"]) == 1
    assert (reports / "cp1252.md").read_bytes() == cp1252
    out = capsys.readouterr().out
    assert "not valid UTF-8 at byte 3" in out
    assert "left untouched" in out


def test_apply_leaves_a_binary_file_untouched_and_fixes_the_rest(reports):
    png = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
    (reports / "chart.png").write_bytes(png)
    (reports / "dirty.md").write_bytes(("x " + _CHECK).encode("utf-8"))
    assert tool.main(["--apply"]) == 1
    assert (reports / "chart.png").read_bytes() == png
    assert (reports / "dirty.md").read_bytes() == b"x OK"


def test_check_still_fails_on_a_non_utf8_report(reports):
    (reports / "bad.md").write_bytes(b"\xff")
    assert tool.main(["--check"]) == 1


# --- links never pull an outside file into the reports dir -----------------

def _outside(tmp_path: Path) -> Path:
    o = tmp_path / "outside"
    o.mkdir()
    (o / "secret.md").write_bytes(("s " + _CHECK).encode("utf-8"))
    return o


def test_junction_out_of_the_reports_dir_is_never_read_or_written(
        reports, tmp_path, monkeypatch):
    winapi = pytest.importorskip("_winapi")
    outside = _outside(tmp_path)
    winapi.CreateJunction(str(outside), str(reports / "sub"))
    reads: list[Path] = []
    real = Path.read_bytes

    def _spy(self):
        reads.append(self)
        return real(self)

    monkeypatch.setattr(Path, "read_bytes", _spy)
    assert tool.main(["--apply"]) == 1
    tool_reads = list(reads)
    assert not [p for p in tool_reads if p.name == "secret.md"]
    assert (outside / "secret.md").read_bytes() == ("s " + _CHECK).encode()
    assert sorted(p.name for p in outside.iterdir()) == ["secret.md"]


def test_symlink_is_never_followed(reports, tmp_path, capsys):
    outside = _outside(tmp_path)
    link = reports / "link.md"
    try:
        os.symlink(str(outside / "secret.md"), str(link))
    except (OSError, NotImplementedError):
        pytest.skip("this account cannot create a symlink")
    assert tool.main(["--apply"]) == 1
    assert link.is_symlink()
    assert (outside / "secret.md").read_bytes() == ("s " + _CHECK).encode()
    assert "a link" in capsys.readouterr().out


# --- one failure never aborts the run --------------------------------------

def test_a_refused_write_is_reported_and_the_next_report_is_still_fixed(
        reports, monkeypatch, capsys):
    (reports / "a.md").write_bytes(("a " + _CHECK).encode("utf-8"))
    (reports / "b.md").write_bytes(("b " + _CHECK).encode("utf-8"))
    real = polled_json.atomic_write_bytes

    def _refuse_a(path, data):
        if Path(path).name == "a.md":
            raise PermissionError(5, "Access is denied")
        real(path, data)

    monkeypatch.setattr(polled_json, "atomic_write_bytes", _refuse_a)
    assert tool.main(["--apply"]) == 1
    assert (reports / "a.md").read_bytes() == ("a " + _CHECK).encode("utf-8")
    assert (reports / "b.md").read_bytes() == b"b OK"
    out = capsys.readouterr().out
    assert "NOT rewritten (PermissionError)" in out
    assert "rewrote 1 file(s), 1 left" in out


def test_an_unreadable_report_is_listed_and_the_rest_still_fixed(
        reports, monkeypatch, capsys):
    (reports / "locked.md").write_bytes(("l " + _CHECK).encode("utf-8"))
    (reports / "ok.md").write_bytes(("o " + _CHECK).encode("utf-8"))
    real = Path.read_bytes

    def _locked(self):
        if self.name == "locked.md":
            raise PermissionError(13, "Permission denied")
        return real(self)

    monkeypatch.setattr(Path, "read_bytes", _locked)
    assert tool.main(["--apply"]) == 1
    monkeypatch.setattr(Path, "read_bytes", real)
    assert (reports / "ok.md").read_bytes() == b"o OK"
    assert "unreadable (PermissionError)" in capsys.readouterr().out


def test_a_report_in_a_subdirectory_is_fixed(reports):
    sub = reports / "2026"
    sub.mkdir()
    (sub / "a.md").write_bytes(("a " + _CHECK).encode("utf-8"))
    assert tool.main(["--apply"]) == 0
    assert (sub / "a.md").read_bytes() == b"a OK"
    assert tool.main(["--check"]) == 0


# --- the report itself never raises ----------------------------------------

def test_non_ascii_report_name_prints_on_a_cp1252_stdout(reports, monkeypatch):
    (reports / ("r" + chr(0x4E2D) + ".md")).write_bytes(
        ("x " + _CHECK).encode("utf-8"))
    buf = io.BytesIO()
    stream = io.TextIOWrapper(buf, encoding="cp1252", errors="strict")
    monkeypatch.setattr(sys, "stdout", stream)
    assert tool.main(["--check"]) == 1
    stream.flush()
    assert b"r\\u4e2d.md" in buf.getvalue()


def test_cli_works_without_a_module_docstring(reports, monkeypatch):
    # python -OO strips __doc__; the parser description must not depend on it.
    monkeypatch.setattr(tool, "__doc__", None)
    assert tool.main(["--check"]) == 0
