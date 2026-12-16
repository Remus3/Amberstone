"""S144-P-1219 - tft/engine/compare.py says it is unwired, and the claim is re-derived from the import graph.

TFT-13 (docs/TFT_PROGRAM.md, the tft/engine row) shipped ``tft/engine/compare.py`` as the board-compare deliverable
(section 5 output 4, category 17), but no route or runtime module imports it: measured 2026-12-16, only
``tests/test_tft_engine_compare.py`` and ``tests/test_tft_engine_compare_true_audit_s134.py`` do, while
``dashboard/routes_tft.py`` imports comps, milestones, recommend and compbook from the same package. Nothing in the
module said so, so a reader of ``board_power`` / ``compare_lobby`` could not tell a served payload from a library
awaiting wiring. Unwired is the wiring state, not a defect, so the module stays; its docstring now carries an
"Unwired:" line (the core/pro_match_index.py pattern, tests/test_stale_prose_claims_s144p227.py).

That sibling guard finds importers by SUBSTRING, which cannot work here: "compare" is an ordinary word in hundreds of
runtime files. This guard reads the import graph with ``ast`` instead and accepts every spelling that loads the
module: ``import tft.engine.compare``, ``from tft.engine.compare import ...``, ``from tft.engine import compare``, a
relative ``from .compare import ...`` / ``from . import compare`` inside tft/engine/, and the dotted name as a string
constant (``importlib.import_module`` / the routes' ``_mod("tft.engine.<name>")`` loader). Wiring the module fails
the first test until the docstring line is dropped; the positive controls prove the scan finds real importers.
"""

from __future__ import annotations

import ast

from tests._repo_walk import REPO_ROOT, relative_posix, repo_files

MODULE_REL = "tft/engine/compare.py"
DOTTED = "tft.engine.compare"
CLAIM = "Unwired: no runtime module imports this one"


def _is_test_code(rel: str) -> bool:
    return rel.startswith("tests/") or "/tests/" in rel


def imports_compare(rel: str, src: str) -> bool:
    """True when the source at repo-relative ``rel`` loads tft.engine.compare by any spelling."""
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return False
    in_package = rel.startswith("tft/engine/")
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            if any(a.name == DOTTED or a.name.startswith(DOTTED + ".") for a in node.names):
                return True
        elif isinstance(node, ast.ImportFrom):
            names = {a.name for a in node.names}
            if node.level == 0:
                if node.module == DOTTED or (node.module == "tft.engine" and "compare" in names):
                    return True
            elif node.level == 1 and in_package and (
                node.module == "compare" or (node.module is None and "compare" in names)
            ):
                return True
        elif isinstance(node, ast.Constant) and node.value == DOTTED:
            return True
    return False


def _tracked_py() -> dict[str, str]:
    out = {relative_posix(p): p.read_text(encoding="utf-8", errors="replace") for p in repo_files(REPO_ROOT, ("*.py",))}
    assert len(out) > 100, "the tracked-file walk returned almost nothing"
    assert MODULE_REL in out, f"{MODULE_REL} is not tracked any more; retire this guard with it"
    return out


def test_the_unwired_claim_matches_the_import_graph():
    files = _tracked_py()
    importers = sorted(
        r for r, src in files.items() if r != MODULE_REL and not _is_test_code(r) and imports_compare(r, src)
    )
    doc = ast.get_docstring(ast.parse(files[MODULE_REL])) or ""
    claims_unwired = CLAIM in doc
    if importers:
        assert not claims_unwired, f"{MODULE_REL} is imported by {importers} but its docstring still says Unwired"
    else:
        assert claims_unwired, f"{MODULE_REL} has no runtime importer and its docstring does not say so"


def test_scan_sees_the_test_importers():
    """Positive control on the real tree: the same scan finds both dedicated test files."""
    files = _tracked_py()
    found = {r for r, src in files.items() if _is_test_code(r) and imports_compare(r, src)}
    assert {"tests/test_tft_engine_compare.py", "tests/test_tft_engine_compare_true_audit_s134.py"} <= found


def test_scan_reads_every_import_spelling():
    """Positive and negative controls on synthetic sources, so an empty runtime result is a real scan."""
    loads = [
        ("x.py", "import tft.engine.compare\n"),
        ("x.py", "import tft.engine.compare as c\n"),
        ("x.py", "from tft.engine.compare import board_power\n"),
        ("x.py", "from tft.engine import comps, compare\n"),
        ("x.py", "def f():\n    from tft.engine import compare as c\n"),
        ("x.py", "import importlib\nm = importlib.import_module('tft.engine.compare')\n"),
        ("tft/engine/recommend.py", "from .compare import compare_lobby\n"),
        ("tft/engine/recommend.py", "from . import compare\n"),
    ]
    for rel, src in loads:
        assert imports_compare(rel, src), src
    misses = [
        ("x.py", "def compare(a, b):\n    return a == b\n"),
        ("x.py", "from tft.engine import comps, milestones, recommend\n"),
        ("x.py", "x = 'compare'\n# tft.engine.compare is unwired\n"),
        ("x.py", "from .compare import thing\n"),
        ("x.py", "import tft.engine.comps\n"),
        ("x.py", "this is not python (\n"),
    ]
    for rel, src in misses:
        assert not imports_compare(rel, src), src
