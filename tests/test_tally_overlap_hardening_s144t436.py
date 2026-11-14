"""True-audit hardening of docs/_overlap/tally_overlap.py (s144 cycle 436).

The tally's docstring promises it FAILS LOUDLY: a row missing, a field that does
not parse, or a value outside the convention's declared vocabulary is counted and
NAMED, never silently dropped. These tests pin that promise on the paths where it
did not hold:

- S144-T-1562: `\\d` matches every Unicode digit, so a fix_chain of "\\uff13"
  (fullwidth three) parsed as the integer 3 and a heading "## chunk\\u0663-01"
  was accepted as a row id. Both are outside the convention's ASCII vocabulary.
- S144-T-1563: a "## chunk..." heading that is not a well-formed row id (a
  suffix, a typo) was taken as a non-row section: the row and its fields were
  dropped without being named.
- S144-T-1564: an unreadable or undecodable scorer file escaped as a raw
  traceback (exit 1) instead of a TallyError (exit 2) naming the file; a UTF-8
  BOM (PowerShell 5.1) hid the first row heading.
- S144-T-1565: the non-ASCII output check ran AFTER print, so refused output was
  emitted first (and could crash the print on a narrow console codepage).
"""

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
SCRIPT = REPO / "docs" / "_overlap" / "tally_overlap.py"


def _load():
    spec = importlib.util.spec_from_file_location("tally_overlap_s144t436", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture()
def tally():
    return _load()


def _row(rid: str, prevention="GATE-ABSENT", origin="FRESH", fix_chain="0") -> str:
    return f"## {rid}\n- `prevention`: {prevention}\n- `origin_time`: {origin}\n- `fix_chain`: {fix_chain}\n\n"


IDS = [f"chunk{1 + i // 15}-{1 + i % 15:02d}" for i in range(60)]


def _write_scorers(base: Path, override=None) -> None:
    """Write three well-formed 60-row scorer files; override(scorer, rid) -> kwargs."""
    for s in ("A", "B", "C"):
        parts = [f"# Blind scorer {s}\n\n"]
        for rid in IDS:
            kwargs = override(s, rid) if override else {}
            parts.append(_row(rid, **(kwargs or {})))
        parts.append("## Ambiguities I resolved\n\nnone\n")
        (base / f"scores_{s}.md").write_bytes("".join(parts).encode("utf-8"))


# ---- characterization: the real tree is unchanged by the hardening ----


def test_real_scorer_files_tally_unchanged(tally, capsys):
    assert tally.main() == 0
    out = capsys.readouterr().out
    assert out.startswith("rows compared: 60; scorers: A, B, C; pairs: 3; pairwise comparisons pooled: 180\n")
    assert "  pooled p = 47 of 180 = 26.1111 pct\n" in out
    assert "  VERDICT: CONFIRMED\n" in out
    assert "  total distinct rows with any SET disagreement: 23/60\n" in out


def test_synthetic_clean_fixture_tallies(tally, tmp_path, capsys):
    _write_scorers(tmp_path)
    assert tally.main(base_dir=tmp_path) == 0
    out = capsys.readouterr().out
    assert "  VERDICT: REFUTED\n" in out
    assert "total distinct rows with any SET disagreement: 0/60" in out


def test_script_exit_code_zero_on_real_files():
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    proc = subprocess.run(
        [sys.executable, str(SCRIPT)],
        capture_output=True,
        text=True,
        timeout=120,
        creationflags=flags,
        cwd=str(REPO),
        env={**os.environ, "PYTHONIOENCODING": "ascii"},
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert "VERDICT: CONFIRMED" in proc.stdout


# ---- S144-T-1562: non-ASCII digits are outside the vocabulary ----


def test_fullwidth_fix_chain_digit_is_named(tally, tmp_path):
    def ov(s, rid):
        return {"fix_chain": "\uff13"} if (s, rid) == ("B", IDS[5]) else None

    _write_scorers(tmp_path, ov)
    with pytest.raises(tally.TallyError) as exc:
        tally.main(base_dir=tmp_path)
    msg = str(exc.value)
    assert "scores_B.md" in msg
    assert f"{IDS[5]} fix_chain" in msg


def test_arabic_indic_digit_row_id_is_named(tally, tmp_path):
    path = tmp_path / "scores_A.md"
    path.write_bytes(_row("chunk\u0663-01").encode("utf-8"))
    with pytest.raises(tally.TallyError) as exc:
        tally.parse_scorer(path)
    assert "scores_A.md:1" in str(exc.value)


# ---- S144-T-1563: a malformed row heading is named, not dropped ----


@pytest.mark.parametrize(
    "heading",
    ["## chunk1-01 (rescored)", "## chunk1-1a", "## chunk1_01", "## Chunk1-01"],
)
def test_malformed_row_heading_is_named(tally, tmp_path, heading):
    path = tmp_path / "scores_A.md"
    text = _row("chunk1-02") + heading + "\n- `prevention`: GATE-ABSENT\n"
    path.write_bytes(text.encode("utf-8"))
    with pytest.raises(tally.TallyError) as exc:
        tally.parse_scorer(path)
    assert "scores_A.md:6" in str(exc.value)
    assert "row heading" in str(exc.value)


def test_non_row_section_heading_still_ends_rows(tally, tmp_path):
    path = tmp_path / "scores_A.md"
    text = _row("chunk1-01") + "## Ambiguities I resolved\n- `prevention`: ADVERSARY\n"
    path.write_bytes(text.encode("utf-8"))
    order, rows = tally.parse_scorer(path)
    assert order == ["chunk1-01"]
    assert rows["chunk1-01"]["prevention"] == frozenset({"GATE-ABSENT"})


# ---- S144-T-1564: unreadable / undecodable / BOM files ----


def test_undecodable_scorer_file_is_tally_error(tally, tmp_path):
    path = tmp_path / "scores_A.md"
    path.write_bytes(b"## chunk1-01\n- `prevention`: \xff\xfe\n")
    with pytest.raises(tally.TallyError) as exc:
        tally.parse_scorer(path)
    assert "scores_A.md" in str(exc.value)


def test_directory_in_place_of_scorer_file_is_tally_error(tally, tmp_path):
    _write_scorers(tmp_path)
    (tmp_path / "scores_C.md").unlink()
    (tmp_path / "scores_C.md").mkdir()
    with pytest.raises(tally.TallyError) as exc:
        tally.main(base_dir=tmp_path)
    assert "scores_C.md" in str(exc.value)


def test_missing_scorer_file_names_file_not_machine_path(tally, tmp_path):
    _write_scorers(tmp_path)
    (tmp_path / "scores_B.md").unlink()
    with pytest.raises(tally.TallyError) as exc:
        tally.main(base_dir=tmp_path)
    assert "scores_B.md" in str(exc.value)
    assert str(tmp_path) not in str(exc.value)


def test_bom_prefixed_file_keeps_first_row(tally, tmp_path):
    path = tmp_path / "scores_A.md"
    path.write_bytes(b"\xef\xbb\xbf" + _row("chunk1-01").encode("utf-8"))
    order, rows = tally.parse_scorer(path)
    assert order == ["chunk1-01"]
    assert rows["chunk1-01"]["fix_chain"] == 0


# ---- S144-T-1565: refused output is never printed ----


def test_non_ascii_output_refused_before_print(tally, tmp_path, capsys, monkeypatch):
    def ov(s, rid):
        return {"prevention": "ADVERSARY"} if (s, rid) == ("C", IDS[0]) else None

    # One disagreeing row, so the family label is printed in the SET block.
    _write_scorers(tmp_path, ov)
    monkeypatch.setattr(tally, "family", lambda values: "TR\u00dcE")
    with pytest.raises(tally.TallyError) as exc:
        tally.main(base_dir=tmp_path)
    assert "non-ASCII" in str(exc.value)
    assert capsys.readouterr().out == ""


def test_script_exits_2_on_tally_failure(tmp_path):
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    code = (
        "import importlib.util, sys, pathlib\n"
        f"spec = importlib.util.spec_from_file_location('t', r'{SCRIPT}')\n"
        "m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)\n"
        f"sys.exit(m.run(base_dir=pathlib.Path(r'{tmp_path}')))\n"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        timeout=120,
        creationflags=flags,
        check=False,
    )
    assert proc.returncode == 2
    assert proc.stderr.startswith("TALLY FAILED: ")
    assert "scores_A.md" in proc.stderr
    assert "Traceback" not in proc.stderr
