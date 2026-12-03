"""S144-P-1018: tests/test_rm443_core_loader_retry.py cites its census by symbol.

Slice 15 of the S144-P-998 series (position cites in test files), acting on
the S144-P-1017 next-candidate note.

The RM-443 module docstring carries a 60-row census of core/ loaders, each row
written ``file:line | function | class | reason``. The ``:line`` was the ``def``
line at base 6c42caf48 and has moved with every edit to those modules since. The
function name already identifies the row, so the line is dropped and the rows
read ``file | function | class | reason``.

This guard pins the repair:

  1. no ``name.ext:NNN`` cite and no space- or paren-led `` :NNN`` cite in the
     file (a regex positive control proves the patterns still match the old
     shapes);
  2. the census header and the replacement prose are present and the old
     ``line = the def line`` sentence is gone;
  3. the census holds exactly 60 rows, one per (file, function), and the TOTALS
     line equals the class counts computed from the rows;
  4. every row names a file that exists and a function that resolves against the
     AST of that file (a resolver positive control proves a missing name fails);
  5. the file is ASCII and LF.

Tier-1, read-only.
"""
from __future__ import annotations

import ast
import re
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TARGET = ROOT / "tests" / "test_rm443_core_loader_retry.py"

_POSITION_CITE = re.compile(r"\b[\w./-]+\.(?:js|mjs|html|py|css|json|ps1):\d+")
# ``:2999`` is the Live Client port, not a line number.
_BARE_CITE = re.compile(r"(?<=[\s(/]):(?!2999\b)\d{2,}\b")
_ROW = re.compile(r"^  ([\w/]+\.py) \| (\w+) \| ([A-Z-]+) \| .+$")
_TOTALS = re.compile(
    r"TOTALS: DEFECT-FIXED (\d+) \| DEFECT-UNFIXED (\d+) \| FIXED-ELSEWHERE (\d+)"
    r" \| BENIGN (\d+) \| NOT-A-LOADER (\d+) \| rows (\d+)")

_REPLACEMENT_PROSE = (
    "  file | function | class | reason\n",
    "rows cite file and\nfunction, never a line: a def line moves with every edit to the module.",
)
_GONE_PROSE = (
    "line = the ``def`` line",
    "file:line | function",
)


def _text() -> str:
    return TARGET.read_bytes().decode("ascii")


def _rows() -> list[tuple[str, str, str]]:
    out = []
    for line in _text().splitlines():
        m = _ROW.match(line)
        if m:
            out.append(m.groups())
    return out


def _resolves(path: Path, name: str) -> bool:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return any(
        isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name
        for n in ast.walk(tree))


def test_target_carries_no_position_cite():
    text = _text()
    assert not _POSITION_CITE.findall(text), _POSITION_CITE.findall(text)[:5]
    assert not _BARE_CITE.findall(text), _BARE_CITE.findall(text)[:5]


def test_cite_regexes_still_match_the_old_shapes():
    assert _POSITION_CITE.findall(
        "  core/anvil_shadow.py:94 | log_anvil_advice | NOT-A-LOADER | x"
    ) == ["core/anvil_shadow.py:94"]
    assert _BARE_CITE.findall("(see :94 here)") == [":94"]
    assert not _BARE_CITE.findall("Live Client :2999 port")
    assert _ROW.match("  core/anvil_shadow.py | log_anvil_advice | NOT-A-LOADER | x")
    assert not _ROW.match("  core/anvil_shadow.py:94 | log_anvil_advice | NOT-A-LOADER | x")


def test_header_and_prose_by_symbol():
    text = _text()
    missing = [s for s in _REPLACEMENT_PROSE if s not in text]
    assert not missing, missing
    stale = [s for s in _GONE_PROSE if s in text]
    assert not stale, stale


def test_census_rows_are_unique_and_totals_match():
    rows = _rows()
    assert len(rows) == 60, len(rows)
    assert len({(f, fn) for f, fn, _ in rows}) == 60
    m = _TOTALS.search(_text())
    assert m, "TOTALS line missing"
    fixed, unfixed, elsewhere, benign, notloader, n = (int(g) for g in m.groups())
    counts = Counter(c for _, _, c in rows)
    assert counts == Counter({
        "DEFECT-FIXED": fixed, "FIXED-ELSEWHERE": elsewhere,
        "BENIGN": benign, "NOT-A-LOADER": notloader}), counts
    assert unfixed == 0 and n == len(rows)


def test_every_row_names_an_existing_function():
    unresolved = []
    for f, fn, _ in _rows():
        path = ROOT / f
        if not path.is_file() or not _resolves(path, fn):
            unresolved.append((f, fn))
    assert not unresolved, unresolved


def test_resolver_positive_control():
    assert _resolves(ROOT / "core" / "anvil_shadow.py", "log_anvil_advice")
    assert not _resolves(ROOT / "core" / "anvil_shadow.py", "no_such_function_s144p930")


def test_target_is_ascii_and_lf():
    raw = TARGET.read_bytes()
    assert all(b < 128 for b in raw)
    assert b"\r" not in raw
