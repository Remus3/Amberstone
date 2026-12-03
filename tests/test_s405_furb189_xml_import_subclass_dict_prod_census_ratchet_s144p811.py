"""S144-P-811 - ruff S405 (xml.etree import) and FURB189 (subclass of a builtin, preview rules) are pinned as exact production censuses.

Measured 2026-11-12 with ``ruff --isolated --preview --target-version py39`` over every tracked ``.py`` that is not test
code (a ``tests/`` or ``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and the agent3 suite: one finding each, in
one file each, and neither rule had a ratchet (no test named either id). Both rules are preview-only: the stable rule
set reports nothing over the same files, so this is the only place the two sites are watched.

- S405 ``core/pro_match_index.py``: ``import xml.etree.ElementTree as ET``, anchored on the imported module name. It is the
  import half of the two S314 parse calls the S314 census (S144-P-756) already pins in the same file; the parsed data is
  the operator's own local roster spreadsheet (an ``.xlsx`` zip opened read-only), never network or game input. The
  module is unwired (no runtime consumer), so the sites are counted, not moved to ``defusedxml`` (a new dependency for a
  trusted local file).
- FURB189 ``dashboard/_context.py``: ``class _ThreadConnCache(dict)``, anchored on the base expression ``dict``. The
  class is a plain dict on purpose (its docstring: the builders' eviction idiom
  ``getattr(DB_CONN_LOCAL, "conns", {}).pop(str(db_path), None)`` must keep working) whose only addition is a
  ``__del__`` that closes every held connection when its thread ends. ``collections.UserDict`` keeps its data in a
  ``.data`` attribute and is not a ``dict``, so the suggestion would change what the ``{}`` fallback and the pop idiom
  are called on. Counted, not rewritten.

A NEW finding is either a real parse of untrusted XML / a real dict subclass to rethink (fix it) or another deliberate
site (add a row here on purpose).

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row.
- The per-site tests read each finding by position: the S405 import statement is exactly the aliased ElementTree import
  and the file still makes exactly the two ``ET.fromstring`` calls; the FURB189 base is the bare name ``dict``, the class
  has no other base and defines nothing but ``__del__``.

Test code is not pinned. The run uses NO config (``--isolated``).

Re-pinned at the s180 repo landing to the merged tree (FURB189 1, S405 1); counts quoted above are the original measurement, the pinned constants below are authoritative.
"""
from __future__ import annotations

import ast
import importlib.util
import json
import subprocess
import sys
from collections import Counter
from pathlib import Path

import pytest

from tests._repo_walk import REPO_ROOT, relative_posix, repo_files

pytestmark = pytest.mark.skipif(
    importlib.util.find_spec("ruff") is None,
    reason="ruff is not importable by this interpreter",
)

_RULES = "S405,FURB189"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")

# rule -> repo-relative file -> exact production finding count.
_CENSUS = {
    "FURB189": {
        "dashboard/_context.py": 1,
    },
    "S405": {
        "core/pro_match_index.py": 1,
    },
}


def _ruff(args: list[str], stdin: str | None = None, preview: bool = True) -> list[dict]:
    kwargs = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    cmd = [sys.executable, "-m", "ruff", "check", "--isolated", "--target-version", "py39", "--no-fix",
           "--no-cache", "--output-format", "json", "--select", _RULES, *args]
    if preview:
        cmd.insert(5, "--preview")
    proc = subprocess.run(
        cmd, cwd=REPO_ROOT, capture_output=True, text=True, timeout=300, input=stdin, check=False, **kwargs,
    )
    # ruff exits 1 when it reports anything; 2 is a real failure.
    assert proc.returncode in (0, 1), proc.stderr[-400:]
    return json.loads(proc.stdout)


def _is_prod(rel: str) -> bool:
    return not (rel.startswith("tests/") or "/tests/" in rel or rel.startswith(_OUT_OF_SCOPE))


def _held() -> set[str]:
    tracked = {relative_posix(p) for p in repo_files(REPO_ROOT, ("*.py",))}
    held = {t for t in tracked if _is_prod(t)}
    assert len(held) > 300, "the tracked-file walk returned almost nothing for production code"
    return held


def _prod_findings() -> list[tuple[str, str, int, int]]:
    """(rule, file, 1-based row, 0-based column) of every production finding."""
    held = _held()
    out = []
    for d in _ruff(["."]):
        rel = relative_posix(Path(d["filename"]).resolve())
        if rel in held:
            out.append((d["code"], rel, d["location"]["row"], d["location"]["column"] - 1))
    return sorted(out)


def test_production_census_matches_exactly():
    actual: dict[str, dict[str, int]] = {}
    for rule, rel, _, _ in _prod_findings():
        actual.setdefault(rule, {}).setdefault(rel, 0)
        actual[rule][rel] += 1
    assert actual == _CENSUS, (
        "production S405 / FURB189 census moved: a new finding is a real XML import or builtin subclass to rethink "
        f"(fix it) or another deliberate site (add a row here on purpose), a missing one means the row is stale. "
        f"actual={actual}"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted(rel for rows in _CENSUS.values() for rel in rows if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    """The pinned totals, so a row edited by hand cannot quietly trade one file's count for another's."""
    assert sorted(_CENSUS) == ["FURB189", "S405"]
    assert [sum(rows.values()) for _, rows in sorted(_CENSUS.items())] == [1, 1]
    assert [len(rows) for _, rows in sorted(_CENSUS.items())] == [1, 1]
    reserved = ("main.py", "core/log_setup.py", "core/moon_proxy.py", "lcu/lcu_client.py", "core/game_snapshot.py",
                "ops/rc_dev_runtime.py", "ops/rc_supervisor.py")
    files = [rel for rows in _CENSUS.values() for rel in rows]
    assert not [rel for rel in files if rel in reserved or rel.startswith("app/")], "a frozen file carries a row"


def test_s405_site_is_the_aliased_elementtree_import_feeding_two_parses():
    """The one S405 finding is ``import xml.etree.ElementTree as ET``; the file still parses its two zip members through one fromstring call."""
    findings = [f for f in _prod_findings() if f[0] == "S405"]
    assert len(findings) == 1
    _, rel, row, col = findings[0]
    tree = ast.parse((REPO_ROOT / rel).read_text(encoding="utf-8"))
    imports = [n for n in ast.walk(tree) if isinstance(n, ast.Import) and n.lineno == row]
    assert len(imports) == 1, f"{rel}:{row} is not an import statement"
    assert col == imports[0].col_offset + len("import "), "ruff no longer anchors on the imported module name"
    assert [(a.name, a.asname) for a in imports[0].names] == [("xml.etree.ElementTree", "ET")]
    calls = [n for n in ast.walk(tree)
             if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
             and isinstance(n.func.value, ast.Name) and n.func.value.id == "ET"]
    assert sorted(c.func.attr for c in calls) == ["fromstring"], (
        "the module does more with ET than the one fromstring call (in _read_part) the S314 census pins; re-pinned at the s180 repo landing, the two parts now share one parse helper"
    )


def test_furb189_site_is_a_pure_dict_subclass_that_only_closes_on_release():
    """The one FURB189 finding is the bare ``dict`` base of a class that defines only ``__del__``."""
    findings = [f for f in _prod_findings() if f[0] == "FURB189"]
    assert len(findings) == 1
    _, rel, row, col = findings[0]
    tree = ast.parse((REPO_ROOT / rel).read_text(encoding="utf-8"))
    classes = [n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)
               and any((b.lineno, b.col_offset) == (row, col) for b in n.bases)]
    assert len(classes) == 1, f"{rel}:{row} is not a class base"
    cls = classes[0]
    assert cls.name == "_ThreadConnCache"
    assert len(cls.bases) == 1 and isinstance(cls.bases[0], ast.Name) and cls.bases[0].id == "dict"
    assert not cls.keywords and not cls.decorator_list
    methods = [n.name for n in cls.body if isinstance(n, ast.FunctionDef)]
    assert methods == ["__del__"], f"{cls.name}: methods are {methods}"


def test_rules_are_preview_only():
    """The stable rule set reports nothing over the same two files, so a preview-off run would see no site."""
    assert _ruff(["core/pro_match_index.py", "dashboard/_context.py"], preview=False) == []


def test_probe_flags_a_builtin_subclass_and_an_xml_etree_import_but_not_a_user_class_or_defusedxml():
    """Positive control: both rules see their shape, and skip the near misses."""
    src = (
        "import xml.etree.ElementTree as ET\n"
        "import defusedxml.ElementTree as safe\n"
        "\n"
        "\n"
        "class Cache(dict):\n"
        "    pass\n"
        "\n"
        "\n"
        "class Plain:\n"
        "    pass\n"
        "\n"
        "\n"
        "class Child(Plain):\n"
        "    pass\n"
    )
    found = sorted((d["code"], d["location"]["row"]) for d in _ruff(["--stdin-filename", "probe.py", "-"], stdin=src))
    assert found == [("FURB189", 5), ("S405", 1)]
    assert Counter(code for code, _ in found) == Counter({"FURB189": 1, "S405": 1})
