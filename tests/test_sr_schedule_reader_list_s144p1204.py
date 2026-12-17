"""S144-P-1204: core/sr_schedule.py names every reader it claims.

The module docstring says "Every SR timer in the repo reads THIS module" and
lists the readers. Before this slice it named one literal web mirror,
web/js/panels/objective_gauges.js, while web/js/panels/objective_chips.js
also copies the respawn rows (its OBJ_CYCLE table cites core/sr_schedule.py
and objective_chips.test.mjs pins it to objective_gauges.js OG_SCHED), so a
reader of the list would miss a second copy to update.

The readers are DERIVED from the tracked tree, not restated here:
  (a) production Python modules that import core.sr_schedule;
  (b) production Python modules that import an SR_* constant from
      core.event_callouts (the "via event_callouts" readers);
  (c) production web/ JavaScript files that cite core/sr_schedule.py (the
      literal mirrors).
Each derived reader must be named in the docstring's reader list, and every
path the list names must be tracked. Anchors keep an empty derivation from
passing, and a positive control runs the check on the pre-fix list.
"""
from __future__ import annotations

import ast
import functools
import subprocess
from pathlib import Path

import core.sr_schedule as sched

ROOT = Path(__file__).resolve().parent.parent
MODULE = ROOT / "core" / "sr_schedule.py"
LIST_HEAD = "Every SR timer in the repo reads THIS module:"

# The reader list as it stood before S144-P-1204 (positive control input).
PRE_FIX_LIST = """\
  - core/event_callouts.py  (served callouts, `_SR_OBJECTIVES`, SR_* constants)
  - game_reader/snapshot_normalizer.py  (obj_timers / obj_timers_dict)
  - core/decision_detector.py, core/macro_context.py  (via event_callouts)
  - web/js/panels/objective_gauges.js  (a literal mirror, pinned by
    tests/test_sr_schedule_s156.py)
"""


def _tracked() -> list[str]:
    out = subprocess.run(
        ["git", "ls-files"], cwd=ROOT, capture_output=True, text=True,
        check=True,
    ).stdout
    return [line for line in out.splitlines() if line]


def _is_test_path(rel: str) -> bool:
    parts = rel.split("/")
    name = parts[-1]
    return ("tests" in parts[:-1] or name.startswith("test_")
            or name.endswith((".test.mjs", ".test.js")))


def _imports_schedule(tree: ast.AST) -> bool:
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            if any(a.name == "core.sr_schedule" for a in node.names):
                return True
        elif isinstance(node, ast.ImportFrom):
            if node.module == "core.sr_schedule":
                return True
            if node.module == "core" and any(
                    a.name == "sr_schedule" for a in node.names):
                return True
    return False


def _imports_sr_constant(tree: ast.AST) -> bool:
    for node in ast.walk(tree):
        if (isinstance(node, ast.ImportFrom)
                and node.module == "core.event_callouts"
                and any(a.name.startswith("SR_") for a in node.names)):
            return True
    return False


@functools.cache
def _derive_readers() -> dict[str, frozenset[str]]:
    direct: set[str] = set()
    via: set[str] = set()
    mirrors: set[str] = set()
    for rel in _tracked():
        if _is_test_path(rel) or rel == "core/sr_schedule.py":
            continue
        path = ROOT / rel
        if rel.endswith(".py"):
            try:
                tree = ast.parse(path.read_text(encoding="utf-8"))
            except (OSError, SyntaxError, UnicodeDecodeError):
                continue
            if _imports_schedule(tree):
                direct.add(rel)
            if _imports_sr_constant(tree):
                via.add(rel)
        elif rel.startswith("web/") and rel.endswith((".js", ".mjs")):
            text = path.read_text(encoding="utf-8")
            if "core/sr_schedule.py" in text:
                mirrors.add(rel)
    return {"direct": frozenset(direct), "via": frozenset(via),
            "mirrors": frozenset(mirrors)}


def _reader_list(doc: str) -> str:
    start = doc.index(LIST_HEAD) + len(LIST_HEAD)
    end = doc.index("\n\n", start)
    return doc[start:end]


def _missing(readers: dict[str, frozenset[str]], block: str) -> list[str]:
    every = set().union(*readers.values())
    return sorted(rel for rel in every if rel not in block)


def test_derivation_is_anchored():
    readers = _derive_readers()
    assert {"core/event_callouts.py",
            "game_reader/snapshot_normalizer.py"} <= readers["direct"]
    assert {"core/decision_detector.py",
            "core/macro_context.py"} <= readers["via"]
    assert {"web/js/panels/objective_gauges.js",
            "web/js/panels/objective_chips.js"} <= readers["mirrors"]


def test_every_reader_is_named_in_the_docstring():
    block = _reader_list(sched.__doc__)
    assert _missing(_derive_readers(), block) == []


def test_every_named_path_is_tracked():
    block = _reader_list(sched.__doc__)
    tracked = set(_tracked())
    named = [tok.strip("(),`") for tok in block.split()
             if "/" in tok and tok.strip("(),`").endswith((".py", ".js"))]
    assert len(named) >= 6
    assert [n for n in named if n not in tracked] == []


def test_positive_control_pre_fix_list_misses_the_chips_mirror():
    assert _missing(_derive_readers(), PRE_FIX_LIST) == [
        "web/js/panels/objective_chips.js"]


def test_each_mirror_pin_named_in_the_docstring_really_pins_it():
    block = _reader_list(sched.__doc__)
    assert "tests/test_sr_schedule_s156.py" in block
    assert "objective_chips.test.mjs" in block
    s156 = (ROOT / "tests" / "test_sr_schedule_s156.py").read_text(
        encoding="utf-8")
    assert '"objective_gauges.js"' in s156
    chips_test = (ROOT / "web" / "js" / "panels"
                  / "objective_chips.test.mjs").read_text(encoding="utf-8")
    assert 'from "./objective_gauges.js"' in chips_test
    assert "gaugesTest.OG_SCHED" in chips_test


def test_module_docstring_is_the_one_python_reads():
    # The check reads the imported module's __doc__; it must be the file's
    # own module docstring (not, say, an empty string under -OO).
    file_doc = ast.get_docstring(
        ast.parse(MODULE.read_text(encoding="utf-8")), clean=False)
    assert sched.__doc__ == file_doc
    assert LIST_HEAD in file_doc
