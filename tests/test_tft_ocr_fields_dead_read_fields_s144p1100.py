"""tft.cv.ocr_fields no longer carries the dead ``read_fields`` wrapper (S144-P-1100).

``read_fields(img, **kwargs)`` was a three-line convenience added with the
TFT-04 slice (150d2c6534): it returned ``read_frame(img, **kwargs).fields``.
From that commit on, no tracked file of any extension named it outside its own
def - no import, no call, no ``tft.cv.ocr_fields:read_fields`` extractor spec
for ``tools/tft_cv_accuracy.py``, no doc. Every consumer reads the
``FrameRead`` itself: the accuracy harness goes through ``extract`` ->
``read_frame`` -> ``to_label_fields``, and the unit tests call ``read_frame``
and read ``.fields``.

What stays: ``read_frame`` (the reader), ``to_label_fields`` and ``extract``
(the harness adapter).

The tree scan is the pin, scoped to this module so an unrelated ``read_fields``
elsewhere stays legal: no tracked Python file may import ``read_fields`` from
``tft.cv.ocr_fields``, read it as an attribute of a name bound to that module,
or name it in a ``tft.cv.ocr_fields:read_fields`` extractor string.
"""
from __future__ import annotations

import ast
from pathlib import Path

from tests._repo_walk import REPO_ROOT, tracked_relpaths
from tft.cv import ocr_fields

_THIS = Path(__file__).resolve().relative_to(REPO_ROOT).as_posix()
_MODULE = "tft.cv.ocr_fields"
_DEAD = "read_fields"


def _tracked_python() -> list[str]:
    tracked = tracked_relpaths()
    assert tracked is not None, "git ls-files failed: no tracked-file list"
    return sorted(p for p in tracked if p.endswith(".py"))


def _module_aliases(tree: ast.AST) -> set[str]:
    """Local names bound to the ocr_fields module (import ... as, from tft.cv import ocr_fields)."""
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                if a.name == _MODULE and a.asname:
                    names.add(a.asname)
        elif isinstance(node, ast.ImportFrom) and node.module == "tft.cv":
            for a in node.names:
                if a.name == "ocr_fields":
                    names.add(a.asname or a.name)
    return names


def _dead_references(source: str) -> list[tuple[int, str]]:
    """Every import, module attribute or extractor string reaching ocr_fields.read_fields."""
    tree = ast.parse(source)
    aliases = _module_aliases(tree)
    hits: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == _MODULE:
            hits.extend((node.lineno, f"from {_MODULE} import {a.name}")
                        for a in node.names if a.name in {_DEAD, "*"})
        elif isinstance(node, ast.Attribute) and node.attr == _DEAD:
            base = node.value
            if isinstance(base, ast.Name) and base.id in aliases:
                hits.append((node.lineno, f"{base.id}.{_DEAD}"))
            elif ast.unparse(base) == _MODULE:
                hits.append((node.lineno, f"{_MODULE}.{_DEAD}"))
        elif (isinstance(node, ast.Constant) and isinstance(node.value, str)
              and f"{_MODULE}:{_DEAD}" in node.value):
            hits.append((node.lineno, repr(node.value)))
    return hits


def test_module_no_longer_defines_read_fields():
    assert not hasattr(ocr_fields, _DEAD)


def test_the_live_readers_stay():
    assert callable(ocr_fields.read_frame)
    assert callable(ocr_fields.to_label_fields)
    assert callable(ocr_fields.extract)


def test_no_tracked_python_reaches_read_fields():
    files = _tracked_python()
    assert len(files) > 1000, "the tracked-file walk returned almost nothing"
    offenders = []
    for rel in files:
        if rel == _THIS:
            continue
        try:
            source = (REPO_ROOT / rel).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        if _DEAD not in source and "import *" not in source:
            continue
        try:
            hits = _dead_references(source)
        except SyntaxError:
            continue
        offenders.extend(f"{rel}:{line} {what}" for line, what in hits)
    assert not offenders, offenders


def test_scanner_controls():
    flagged = (
        "from tft.cv.ocr_fields import read_fields",
        "from tft.cv.ocr_fields import read_frame, read_fields as rf",
        "from tft.cv.ocr_fields import *",
        "from tft.cv import ocr_fields as of\nof.read_fields(img)",
        "from tft.cv import ocr_fields\nx = ocr_fields.read_fields",
        "import tft.cv.ocr_fields as m\nm.read_fields(img)",
        "import tft.cv.ocr_fields\ntft.cv.ocr_fields.read_fields(img)",
        "spec = 'tft.cv.ocr_fields:read_fields'",
    )
    quiet = (
        "def read_fields(img): pass",
        "from tft.cv.ocr_fields import read_frame",
        "from tft.cv import ocr_fields as of\nof.read_frame(img).fields",
        "from other import parser\nparser.read_fields(img)",
        "spec = 'tft.cv.ocr_fields:extract'",
        "# tft.cv.ocr_fields.read_fields",
    )
    for src in flagged:
        assert _dead_references(src), src
    for src in quiet:
        assert not _dead_references(src), src
