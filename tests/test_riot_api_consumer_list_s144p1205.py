"""S144-P-1205: core/riot_api.py names every production module that imports it.

Before this slice the module docstring said "the only consumers are
champ-select team-context fan-out + post-game timeline review", while the
tracked tree held seven non-test importers outside tools/ and scripts/: the
pre-game lobby PARTY MAINS enrichment (dashboard/_party_mains.py), the
POST /api/scouting roster ranks (dashboard/routes_scouting.py), the TFT
opponent digest (tft/tft_scouting.py) and the RM-484 retry wrapper
(core/riot_retry.py) among them, plus eight offline pullers. A reader of
that list, checking what an ADR-006 change to this module reaches, would
have missed most of them.

The importers are DERIVED from the tracked tree (tests/_repo_walk, ADR-015),
not restated here: every non-test ``.py`` that imports ``core.riot_api`` (``import core.riot_api``,
``from core import riot_api`` or ``from core.riot_api import ...``).
  (a) each importer outside tools/ and scripts/ must be named by path in the
      docstring's importer list;
  (b) the tools/ and scripts/ importers are covered by the list's "offline
      pullers under tools/ and scripts/" line, which must stay while any
      exists;
  (c) every path the list names must be tracked and must still import the
      module (the list cannot outlive a consumer).
Anchors keep an empty derivation from passing, and a positive control runs
check (a) on the pre-fix sentence.
"""
from __future__ import annotations

import ast
import functools
import re

import core.riot_api as riot_api
from tests._repo_walk import REPO_ROOT, iter_repo_files, relative_posix

LIST_HEAD = "Importers (every production module that imports core.riot_api):"
OFFLINE_LINE = "offline pullers under tools/ and scripts/"

# The consumer sentence as it stood before S144-P-1205 (positive control).
PRE_FIX_TEXT = (
    "Live-coaching loop must NOT call this module per ADR-006;\n"
    "the only consumers are champ-select team-context fan-out + post-game\n"
    "timeline review.\n"
)

_PATH = re.compile(r"(?<![\w/.])((?:core|dashboard|lib|tft|app|game_reader|coaches|modes|lcu|vision_server)"
                   r"/[A-Za-z0-9_/]+\.py)")


def _tracked() -> list[str]:
    return [relative_posix(p) for p in iter_repo_files(REPO_ROOT, ("*.py",))]


def _is_test_path(rel: str) -> bool:
    parts = rel.split("/")
    return "tests" in parts[:-1] or parts[-1].startswith("test_") or parts[-1] == "conftest.py"


def _imports_riot_api(tree: ast.AST) -> bool:
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            if any(a.name == "core.riot_api" for a in node.names):
                return True
        elif isinstance(node, ast.ImportFrom):
            if node.module == "core.riot_api":
                return True
            if node.module == "core" and any(a.name == "riot_api" for a in node.names):
                return True
    return False


@functools.lru_cache(maxsize=1)
def _importers() -> tuple[str, ...]:
    hits = []
    for rel in _tracked():
        if _is_test_path(rel) or rel.startswith("ops/fleet_kit/"):
            continue
        try:
            tree = ast.parse((REPO_ROOT / rel).read_text(encoding="utf-8"))
        except (OSError, SyntaxError, UnicodeDecodeError):
            continue
        if _imports_riot_api(tree):
            hits.append(rel)
    return tuple(sorted(hits))


def _runtime_importers() -> list[str]:
    return [r for r in _importers() if not r.startswith(("tools/", "scripts/"))]


def _offline_importers() -> list[str]:
    return [r for r in _importers() if r.startswith(("tools/", "scripts/"))]


def _importer_list(doc: str) -> str:
    """The docstring block from LIST_HEAD to the next blank line."""
    assert LIST_HEAD in doc, f"core/riot_api.py docstring lost its list head {LIST_HEAD!r}"
    block = doc.split(LIST_HEAD, 1)[1]
    return block.split("\n\n", 1)[0]


def _unnamed(text: str) -> list[str]:
    named = set(_PATH.findall(text))
    return [r for r in _runtime_importers() if r not in named]


def test_derivation_is_anchored():
    """An empty or narrowed derivation must not pass vacuously."""
    runtime = _runtime_importers()
    for anchor in ("dashboard/routes_team_context.py", "dashboard/builders_lcu_enrich.py"):
        assert anchor in runtime, f"derivation lost a known importer: {anchor}"
    assert "tools/timeline_ingest.py" in _offline_importers()


def test_every_runtime_importer_is_named():
    missing = _unnamed(_importer_list(riot_api.__doc__ or ""))
    assert missing == [], (
        f"core/riot_api.py imports from {missing} but its docstring importer list "
        "does not name them; add each with its role")


def test_offline_importers_are_covered_by_the_offline_line():
    block = _importer_list(riot_api.__doc__ or "")
    assert _offline_importers(), "anchor: tools/ and scripts/ import core.riot_api today"
    assert OFFLINE_LINE in " ".join(block.split()), (
        "tools/ and scripts/ import core.riot_api, so the importer list must keep "
        f"its {OFFLINE_LINE!r} line")


def test_every_named_path_still_imports_the_module():
    named = sorted(set(_PATH.findall(_importer_list(riot_api.__doc__ or ""))))
    assert named, "the importer list names no path"
    tracked = set(_tracked())
    stale = [p for p in named if p not in tracked or p not in _importers()]
    assert stale == [], f"the importer list names non-importers: {stale}"


def test_the_retired_only_consumers_sentence_is_gone():
    doc = " ".join((riot_api.__doc__ or "").split())
    assert "the only consumers are" not in doc


def test_positive_control_pre_fix_text_misses_importers():
    """The check fails on the pre-fix sentence: it named no importer path."""
    missing = _unnamed(PRE_FIX_TEXT)
    assert "dashboard/_party_mains.py" in missing
    assert "tft/tft_scouting.py" in missing
    assert len(missing) == len(_runtime_importers())
