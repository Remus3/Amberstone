"""S144-P-1380: the coach shadow logs append through core/jsonl_append.py.

Each shadow log used to carry its own copy of the code that ends a half-written
last line before the next row. ``core.jsonl_append.append_lines`` is that code
now, so a fix there reaches every log. A new private copy fails here.

What each log writes after a half line is pinned by its own test file.
"""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

CORE = Path(__file__).resolve().parent.parent / "core"


def _append_opens(source: str) -> list[int]:
    """Return the line of each open() call whose mode appends."""
    lines = []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call):
            continue
        name = getattr(node.func, "attr", getattr(node.func, "id", ""))
        if name != "open":
            continue
        words = [*node.args, *(k.value for k in node.keywords if k.arg == "mode")]
        modes = [w.value for w in words
                 if isinstance(w, ast.Constant) and isinstance(w.value, str)]
        if any("a" in mode and set(mode) <= set("abt+") for mode in modes):
            lines.append(node.lineno)
    return lines


@pytest.mark.parametrize(("source", "found"), [
    ("p.open('a+b')", [1]),
    ("p.open(mode='ab')", [1]),
    ("open(p, 'a', encoding='utf-8')", [1]),
    ("p.open('rb')", []),
    ("p.open('w', encoding='ascii')", []),
    ("append_lines(p, 'a')", []),
])
def test_the_scan_sees_an_append_and_nothing_else(source, found):
    assert _append_opens(source) == found


def test_no_shadow_log_opens_its_own_file_to_append():
    logs = sorted(CORE.glob("*_shadow.py"))
    assert {"aram_coach_shadow.py", "det_coach_shadow.py"} <= {p.name for p in logs}
    own = [p.name for p in logs if _append_opens(p.read_text(encoding="utf-8"))]
    assert own == []
